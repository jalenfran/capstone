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


def _optional_float(name: str) -> float | None:
    value = os.getenv(name, "").strip()
    return float(value) if value else None


@dataclass(frozen=True)
class Settings:
    es_url: str = os.getenv("CITE_ES_URL", "http://localhost:9200")
    index: str = os.getenv("CITE_INDEX", "columbus_docs")
    embedder: str = os.getenv("CITE_EMBEDDER", "auto")
    llm: str = os.getenv("CITE_LLM", "")
    top_k: int = int(os.getenv("CITE_TOP_K", "6"))
    # Cosine similarity a community passage needs to be cited at all. Unset
    # means "use the calibrated floor for whichever embedder the index was
    # built with" (esindex.COMMUNITY_FLOORS, or OPINION_COMMUNITY_FLOORS for a
    # question asking what residents think); set it to force one value for
    # every question.
    community_min_similarity: float | None = _optional_float("CITE_COMMUNITY_MIN_SIMILARITY")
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
    # Per-retriever weights in Reciprocal Rank Fusion, tuned with
    # `cite eval --bm25-weight/--knn-weight` (docs/DESIGN.md section 2h). kNN
    # 1.0 -> 1.5 raised semantic precision 0.550 -> 0.725 with no recall lost;
    # 1.25-2.0 is a plateau. BM25 no longer needs to win ties to protect
    # literal lookups, because named identifiers are pinned.
    rrf_weight_bm25: float = float(os.getenv("CITE_RRF_WEIGHT_BM25", "1.0"))
    rrf_weight_knn: float = float(os.getenv("CITE_RRF_WEIGHT_KNN", "1.5"))
    # Interactive API docs at /docs, /redoc and /openapi.json. Handy in
    # development; set CITE_API_DOCS=0 on anything reachable by the public.
    api_docs: bool = os.getenv("CITE_API_DOCS", "1").strip().lower() not in ("0", "false", "no", "off")


settings = Settings()
