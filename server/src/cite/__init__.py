"""Cite Columbus — RAG over City of Columbus, Ohio public records.

The pipeline, end to end:

    sources/*  ->  chunking  ->  embeddings  ->  esindex  ->  rag  ->  cli / app
    (ingest)      (split)       (vectorize)     (store +     (ground   (present)
                                                 retrieve)    + cite)

The one idea worth knowing before reading any of it: every document carries a
`tier` of either `official` (the legally binding record) or `community`
(resident opinion). Retrieval weights them differently, the prompt keeps them in
separate labelled blocks, and the UI renders them with different badges. See
docs/DESIGN.md, "Context weighting".
"""

from .chunking import Chunk, chunk_document
from .config import settings
from .embeddings import get_embedder
from .esindex import create_index, hybrid_search, index_chunks, make_client
from .llm import get_llm
from .rag import Answer, Citation, answer_question
from .security import sanitize_query
from .sources.base import SourceDocument, Tier

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "settings",
    # ingestion
    "SourceDocument",
    "Tier",
    "Chunk",
    "chunk_document",
    # retrieval
    "make_client",
    "create_index",
    "index_chunks",
    "hybrid_search",
    "get_embedder",
    # generation
    "get_llm",
    "answer_question",
    "Answer",
    "Citation",
    # safety
    "sanitize_query",
]
