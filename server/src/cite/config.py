"""Central configuration, all overridable by environment variable.

Loads a `.env` file if present so teammates can keep local settings out of git.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # dotenv is optional
    pass


@dataclass(frozen=True)
class Settings:
    es_url: str = os.getenv("CITE_ES_URL", "http://localhost:9200")
    index: str = os.getenv("CITE_INDEX", "columbus_docs")
    embedder: str = os.getenv("CITE_EMBEDDER", "auto")
    llm: str = os.getenv("CITE_LLM", "")
    top_k: int = int(os.getenv("CITE_TOP_K", "6"))
    # Cosine similarity a community passage needs to be cited at all. Scale
    # depends on the embedding model, so re-tune it when CITE_EMBEDDER changes.
    community_min_similarity: float = float(os.getenv("CITE_COMMUNITY_MIN_SIMILARITY", "0.45"))
    ingest_since: str = os.getenv("CITE_INGEST_SINCE", "2024-01-01")


settings = Settings()
