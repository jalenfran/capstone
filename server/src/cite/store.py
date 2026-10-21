"""Durable raw-document store.

WHY THIS EXISTS
---------------
Ingestion used to be a single pass: fetch from the network, chunk, embed, index.
That couples two operations with wildly different costs and failure modes.

  fetching   minutes, rate-limited, occasionally fails, NOT reproducible
  indexing   seconds, local, deterministic, changes every time we touch chunking

Fusing them had three concrete consequences:

  1. Every chunking experiment cost a full re-fetch. Re-ingesting Legistar is
     ~20 minutes; Reddit is ~5 minutes of deliberate self-throttling.
  2. The corpus was not reproducible. Two Reddit ingests with identical
     arguments produced 654 chunks and then 515, because the archive throttled
     differently -- so an evaluation number moved for reasons that had nothing
     to do with retrieval.
  3. Rate limits became a development constraint rather than a networking
     detail.

So fetching now writes normalized `SourceDocument`s to `data/raw/<source>.jsonl`
and stops. Indexing reads from there. Fetch once, re-index as often as you like,
offline and in seconds.

FORMAT
------
One JSON object per line, one file per source. Append-only: a re-fetch appends
rather than rewrites, and `load` keeps the LAST entry for a given `doc_id`, so
re-fetching a document updates it. `compact()` rewrites a file to drop
superseded lines when that grows wasteful.

JSONL rather than one-file-per-document because the corpus is heading for six
figures if we ever ingest a full subreddit dump, and 100k tiny files is a bad
time on every filesystem. It also stays greppable, which matters more than it
sounds when you are trying to work out why a document did not come back.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable, Iterator
from dataclasses import asdict
from pathlib import Path

from .sources.base import SourceDocument

log = logging.getLogger(__name__)

DEFAULT_RAW_DIR = Path("data/raw")


class RawStore:
    """Append-only JSONL store of normalized documents, one file per source."""

    def __init__(self, root: Path | str = DEFAULT_RAW_DIR):
        self.root = Path(root)

    # ------------------------------------------------------------------
    def path_for(self, source: str) -> Path:
        return self.root / f"{source}.jsonl"

    def sources(self) -> list[str]:
        """Which sources have anything stored."""
        if not self.root.is_dir():
            return []
        # Dotfiles are skipped: archives made on macOS carry `._<name>` AppleDouble
        # metadata files that match the glob but are binary, not JSONL.
        return sorted(p.stem for p in self.root.glob("*.jsonl") if not p.name.startswith("."))

    # ------------------------------------------------------------------
    def write(self, documents: Iterable[SourceDocument], source: str) -> int:
        """Append documents for one source. Returns how many were written.

        Writes are streamed and flushed per document: an interrupted fetch
        leaves a valid, usable file rather than nothing.
        """
        path = self.path_for(source)
        path.parent.mkdir(parents=True, exist_ok=True)

        written = 0
        with path.open("a", encoding="utf-8") as handle:
            for document in documents:
                handle.write(json.dumps(asdict(document), ensure_ascii=False) + "\n")
                handle.flush()
                written += 1
        return written

    def load(self, source: str) -> list[SourceDocument]:
        """All documents for a source, de-duplicated with last-write-wins."""
        path = self.path_for(source)
        if not path.is_file():
            return []

        by_id: dict[str, SourceDocument] = {}
        for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            line = line.strip()
            if not line:
                continue
            try:
                payload = json.loads(line)
                by_id[payload["doc_id"]] = SourceDocument(**payload)
            except (ValueError, KeyError, TypeError) as exc:
                # One malformed line must not cost us the whole corpus.
                log.warning("%s:%d is unreadable (%s); skipping", path, line_number, exc)
        return list(by_id.values())

    def load_all(self, sources: Iterable[str] | None = None) -> Iterator[SourceDocument]:
        for source in sources if sources is not None else self.sources():
            yield from self.load(source)

    def doc_ids(self, source: str) -> set[str]:
        """Ids already stored, so a fetch can skip what it already has."""
        path = self.path_for(source)
        if not path.is_file():
            return set()

        ids: set[str] = set()
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                ids.add(json.loads(line)["doc_id"])
            except (ValueError, KeyError):
                continue
        return ids

    # ------------------------------------------------------------------
    def compact(self, source: str) -> tuple[int, int]:
        """Rewrite a file keeping only the surviving version of each document.

        Returns (lines_before, lines_after).
        """
        path = self.path_for(source)
        if not path.is_file():
            return (0, 0)

        before = sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
        documents = self.load(source)

        tmp = path.with_suffix(".jsonl.tmp")
        with tmp.open("w", encoding="utf-8") as handle:
            for document in documents:
                handle.write(json.dumps(asdict(document), ensure_ascii=False) + "\n")
        tmp.replace(path)  # atomic
        return (before, len(documents))

    def stats(self) -> dict[str, dict[str, int]]:
        """Per-source document counts and file size, for `cite status`."""
        out: dict[str, dict[str, int]] = {}
        for source in self.sources():
            path = self.path_for(source)
            out[source] = {
                "documents": len(self.doc_ids(source)),
                "lines": sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip()),
                "bytes": path.stat().st_size,
            }
        return out
