"""Pluggable text embedding.

DECISION (for the sprint demo "explain your choices" slide):
we default to model2vec / potion-base-8M rather than the usual
sentence-transformers all-MiniLM-L6-v2.

    all-MiniLM-L6-v2  384d  needs PyTorch  ~2.5 GB install  ~50ms/batch cold
    potion-base-8M    256d  numpy only     ~30 MB install   ~1ms/batch

model2vec distills a transformer into a static embedding table, so encoding is
a lookup-and-average instead of a forward pass. For a 6-person team on mixed
laptops, "pip install works for everyone in under a minute and the demo starts
instantly" beat the few points of retrieval quality we give up -- and our
hybrid search leans on BM25 for exact address matching anyway.

The Embedder protocol keeps the swap cheap: set CITE_EMBEDDER=minilm to switch
back if quality ever becomes the bottleneck.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Sequence
from typing import Protocol

import numpy as np
import requests

log = logging.getLogger(__name__)


class Embedder(Protocol):
    """Anything that can turn text into vectors."""

    dimensions: int

    def encode(self, texts: Sequence[str]) -> np.ndarray: ...


def _l2_normalize(vectors: np.ndarray) -> np.ndarray:
    """Normalize so that a dot product IS cosine similarity.

    Elasticsearch's `cosine` similarity normalizes internally, but we do it
    here too so that scores are stable if we ever switch the index to
    `dot_product` (which is faster but requires unit vectors).
    """
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    norms = np.where(norms == 0, 1.0, norms)  # never divide by zero
    return vectors / norms


# How each Ollama embedding model wants its input framed: (document, query).
# These come from each model's card, and getting them wrong fails QUIETLY --
# no error, just worse retrieval. Before this table existed every Ollama model
# was given nomic's `search_document:` / `search_query:` prefixes, which mean
# nothing to the others. Unknown models get no prefix, the safe default for a
# symmetric model.
OLLAMA_PREFIXES: dict[str, tuple[str, str]] = {
    "nomic-embed-text": ("search_document: ", "search_query: "),
    "mxbai-embed-large": ("", "Represent this sentence for searching relevant passages: "),
    "embeddinggemma": ("title: none | text: ", "task: search result | query: "),
    "qwen3-embedding": (
        "",
        "Instruct: Given a question about City of Columbus public records, "
        "retrieve the records that answer it\nQuery: ",
    ),
    "bge-m3": ("", ""),
}


def ollama_prefixes(model: str) -> tuple[str, str]:
    """(document_prefix, query_prefix) for an Ollama model name like 'bge-m3:latest'."""
    return OLLAMA_PREFIXES.get(model.split(":")[0], ("", ""))


class OllamaEmbedder:
    """Embeddings from a locally running Ollama server.

    `nomic-embed-text` is a real 768-dimension transformer embedding model, so
    retrieval quality is meaningfully better than the 256d static table below --
    and because Ollama runs the model in its own process, we still never install
    PyTorch into the project venv. This is our default when Ollama is up.

    Note the asymmetric prefixes: nomic-embed-text is trained with
    `search_document:` / `search_query:` prefixes, and omitting them measurably
    degrades retrieval. This is easy to miss because it fails *quietly* -- you
    just get slightly worse results. Other models frame input differently; see
    OLLAMA_PREFIXES.
    """

    def __init__(self, model: str = "nomic-embed-text", host: str | None = None):
        self.host = (host or os.getenv("OLLAMA_HOST") or "http://localhost:11434").rstrip("/")
        self.model = model
        self.model_name = f"ollama:{model}"
        self.document_prefix, self.query_prefix = ollama_prefixes(model)
        probe = self._embed(["dimension probe"], prefix=self.query_prefix)
        self.dimensions = int(probe.shape[1])
        log.info("loaded %s (%dd)", self.model_name, self.dimensions)

    def _embed(self, texts: Sequence[str], prefix: str) -> np.ndarray:
        payload = {"model": self.model, "input": [f"{prefix}{t}" for t in texts]}
        resp = requests.post(f"{self.host}/api/embed", json=payload, timeout=120)
        resp.raise_for_status()
        vectors = resp.json().get("embeddings") or []
        if not vectors:
            raise RuntimeError(f"ollama returned no embeddings for {len(texts)} inputs")
        return _l2_normalize(np.asarray(vectors, dtype=np.float32))

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        """Encode passages for indexing."""
        if not texts:
            return np.zeros((0, self.dimensions), dtype=np.float32)
        return self._embed(texts, prefix=self.document_prefix)

    def encode_query(self, texts: Sequence[str]) -> np.ndarray:
        """Encode a user query. Uses the query-side prefix."""
        if not texts:
            return np.zeros((0, self.dimensions), dtype=np.float32)
        return self._embed(texts, prefix=self.query_prefix)


class Model2VecEmbedder:
    """Static embeddings. No torch, no GPU, no model-loading stall."""

    def __init__(self, model_name: str = "minishlab/potion-base-8M"):
        from model2vec import StaticModel

        self.model = StaticModel.from_pretrained(model_name)
        self.model_name = model_name
        probe = self.model.encode(["dimension probe"])
        self.dimensions = int(np.asarray(probe).shape[1])
        log.info("loaded %s (%dd)", model_name, self.dimensions)

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dimensions), dtype=np.float32)
        vectors = np.asarray(self.model.encode(list(texts)), dtype=np.float32)
        return _l2_normalize(vectors)


class MiniLMEmbedder:
    """sentence-transformers fallback. Higher quality, much heavier install."""

    def __init__(self, model_name: str = "sentence-transformers/all-MiniLM-L6-v2"):
        from sentence_transformers import SentenceTransformer

        self.model = SentenceTransformer(model_name)
        self.model_name = model_name
        self.dimensions = int(self.model.get_sentence_embedding_dimension())

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dimensions), dtype=np.float32)
        vectors = self.model.encode(list(texts), convert_to_numpy=True, show_progress_bar=False)
        return _l2_normalize(np.asarray(vectors, dtype=np.float32))


def _ollama_available(host: str | None = None) -> bool:
    host = (host or os.getenv("OLLAMA_HOST") or "http://localhost:11434").rstrip("/")
    try:
        resp = requests.get(f"{host}/api/tags", timeout=2)
        return resp.status_code == 200
    except requests.RequestException:
        return False


def get_embedder(name: str | None = None) -> Embedder:
    """Factory with graceful degradation.

    Order: explicit CITE_EMBEDDER -> Ollama if it is running -> model2vec.
    We auto-detect rather than hard-requiring Ollama so that a teammate who has
    not installed it can still `make ingest` and get a working demo.
    """
    name = (name or os.getenv("CITE_EMBEDDER") or "auto").lower()

    if name in ("minilm", "sentence-transformers", "st"):
        return MiniLMEmbedder()
    if name == "model2vec":
        return Model2VecEmbedder()
    if name == "ollama":
        return OllamaEmbedder()
    if name.startswith("ollama:"):
        # e.g. CITE_EMBEDDER=ollama:mxbai-embed-large
        return OllamaEmbedder(model=name.removeprefix("ollama:"))

    # auto
    if _ollama_available():
        try:
            return OllamaEmbedder()
        except Exception as exc:
            log.warning("ollama embedder unavailable (%s); using model2vec", exc)
    return Model2VecEmbedder()


def embedder_from_model_name(model_name: str) -> Embedder:
    """Rebuild the exact embedder an index was built with, from its recorded
    `model_name` (see esindex.resolve_embedder).

    Deliberately NO fallback: an index built with nomic-embed-text can only be
    searched with nomic-embed-text, so if Ollama is down this raises rather
    than handing back a model whose vectors live in a different space.
    """
    if model_name.startswith("ollama:"):
        return OllamaEmbedder(model=model_name.removeprefix("ollama:"))
    if model_name.startswith("sentence-transformers/"):
        return MiniLMEmbedder(model_name)
    return Model2VecEmbedder(model_name)


def encode_query(embedder: Embedder, texts: Sequence[str]) -> np.ndarray:
    """Encode a query, using the embedder's query-side method when it has one."""
    fn = getattr(embedder, "encode_query", None)
    if callable(fn):
        return fn(texts)
    return embedder.encode(texts)
