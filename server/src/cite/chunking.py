"""Split documents into retrievable chunks.

Naive fixed-width chunking hurts us badly on this corpus. A Columbus ordinance
has a rigid internal structure:

    ..Title         -> one dense paragraph: the address, acreage, and the
                       From:/To: zoning change. This is the single most
                       answerable piece of text in the whole document.
    ..Explanation   -> applicant, proposed use, staff + commission
                       recommendations, and the reasoning.
    ..Body          -> the WHEREAS/THEREFORE legalese.

Cutting blindly every 500 words splits an address away from its "From: R,
Rural District, To: PUD-6" clause, which is exactly the fact users ask about.
So we split on those section markers first, then pack each section into
overlapping windows only if it is too long.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from .sources.base import SourceDocument

# Target chunk size in characters. ~1200 chars ≈ 250 tokens, which keeps 6
# retrieved chunks comfortably inside a small free-tier LLM context window.
TARGET_CHARS = 1_200
OVERLAP_CHARS = 200
MIN_CHARS = 100

# Legistar's own section markers, e.g. "..Title", "..Explanation", "..Body".
_SECTION_RE = re.compile(r"^\.\.(\w[\w ]*)\s*$", re.MULTILINE)


@dataclass
class Chunk:
    """One indexed unit. Carries enough parent metadata to cite itself."""

    chunk_id: str
    doc_id: str
    tier: str
    source: str
    title: str
    text: str
    url: str
    date: str | None
    body_name: str
    status: str
    file_number: str
    section: str          # 'Title' | 'Explanation' | 'Body' | 'text'
    chunk_index: int
    attributes: dict[str, str] = field(default_factory=dict)
    # When City Council passed the record (Legistar only). `date` is the
    # introduction date, which the model used to report as the day it passed.
    passed_date: str | None = None


def _split_sections(text: str) -> list[tuple[str, str]]:
    """Split Legistar text on its `..Section` markers.

    Returns [(section_name, section_text), ...]. Documents without markers
    (Reddit posts, blog text) come back as a single ('text', ...) section.
    """
    matches = list(_SECTION_RE.finditer(text))
    if not matches:
        return [("text", text)]

    sections: list[tuple[str, str]] = []
    # Anything before the first marker is the long title we prepended. Keep it
    # even when it is short -- for a rezoning it is a single sentence carrying
    # the address AND the From:/To: districts, i.e. the most answerable text in
    # the document. An earlier version dropped it under MIN_CHARS and the bot
    # could not answer "what was 2618 Bethesda rezoned to?".
    preamble = text[: matches[0].start()].strip()
    if preamble:
        sections.append(("Title", preamble))

    for i, match in enumerate(matches):
        name = match.group(1).strip() or "text"
        start = match.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = text[start:end].strip()
        if body:
            sections.append((name, body))
    return sections


def _window(text: str, target: int = TARGET_CHARS, overlap: int = OVERLAP_CHARS) -> Iterator[str]:
    """Pack text into overlapping windows, preferring paragraph/sentence breaks."""
    text = text.strip()
    if len(text) <= target:
        if text:
            yield text
        return

    start = 0
    while start < len(text):
        end = min(start + target, len(text))
        if end < len(text):
            # Back off to the nearest clean break so we do not cut mid-sentence.
            window = text[start:end]
            for sep in ("\n\n", "\n", ". ", "; ", ", "):
                idx = window.rfind(sep)
                # Only accept a break in the last third; otherwise we make
                # uselessly tiny chunks.
                if idx > target * 0.6:
                    end = start + idx + len(sep)
                    break
        piece = text[start:end].strip()
        if len(piece) >= MIN_CHARS or start == 0:
            yield piece
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
        # Start the next window at a clean break too, inside the overlap. A raw
        # offset began chunks mid-word ("q ft; bicycle parking required."): the
        # parking table's restaurant row was split across two chunks, retrieval
        # picked the one holding only its tail, and the model answered with the
        # Retail rows that followed.
        lead = text[start:end]
        for sep in ("\n\n", "\n", ". ", "; "):
            idx = lead.find(sep)
            if idx != -1:
                start += idx + len(sep)
                break


def chunk_document(doc: SourceDocument) -> list[Chunk]:
    """Turn one SourceDocument into a list of indexable chunks."""
    chunks: list[Chunk] = []
    index = 0

    for section_name, section_text in _split_sections(doc.text):
        for piece in _window(section_text):
            # Prefix each chunk with its document title. This costs a few
            # tokens but massively improves both BM25 recall and embedding
            # quality, because a mid-ordinance chunk otherwise never mentions
            # the street address it is about.
            body = f"{doc.title}\n\n{piece}" if doc.title else piece
            chunks.append(
                Chunk(
                    chunk_id=f"{doc.doc_id}#{index}",
                    doc_id=doc.doc_id,
                    tier=doc.tier,
                    source=doc.source,
                    title=doc.title,
                    text=body,
                    url=doc.url,
                    date=doc.date,
                    body_name=doc.body_name,
                    status=doc.status,
                    file_number=doc.file_number,
                    section=section_name,
                    chunk_index=index,
                    attributes=doc.attributes,
                    passed_date=(doc.extra or {}).get("passed_date") or None,
                )
            )
            index += 1

    return chunks
