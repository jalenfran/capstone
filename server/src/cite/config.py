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
    # Recency half-life in days: a document this old counts half as much as one
    # published today (subject to esindex.RECENCY_FLOOR).
    #
    # DEFAULT IS 0 -- OFF -- AND THAT IS A MEASURED DECISION, NOT AN OVERSIGHT.
    # Every setting we tried lost MRR against `cite eval --no-recency`: 0.891
    # baseline vs 0.850 at the gentlest decay and 0.734 at the steepest. RRF
    # scores for adjacent ranks differ by ~1.6%, so even a 2% age multiplier
    # reorders results that were correctly ordered. Turn it on per-query, or
    # set this, once we have an eval set where recency is part of ground truth.
    recency_half_life_days: float = float(os.getenv("CITE_RECENCY_HALF_LIFE_DAYS", "0"))


settings = Settings()
