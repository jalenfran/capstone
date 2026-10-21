"""Elasticsearch index management and hybrid retrieval.

RETRIEVAL DESIGN
----------------
Pure vector search is the wrong default for this corpus. Users search for
things like "1214 MADISON AVE" or "CV24-134" -- rare literal tokens where BM25
is near-perfect and a 256-dimension static embedding is mediocre. But users
*also* ask "are they building apartments near me?", where BM25 fails because
the ordinance says "multi-unit residential dwellings" and never the word
"apartments".

So we run both and fuse with Reciprocal Rank Fusion:

    score(d) = SUM over each ranked list L of  weight_L / (RRF_K + rank_L(d))

We implement RRF in Python rather than using Elasticsearch's built-in `rrf`
retriever, for two reasons:
  1. Licensing -- the built-in retriever is not available on the free Basic
     license we run in the classroom, and we refuse to build a demo that dies
     on the grader's machine.
  2. It is ~15 lines, and it lets us apply the tier weighting below inside the
     same fusion pass instead of bolting on a second rerank.

RECENCY
-------
Council repeals and amends itself constantly, so between two equally good
matches the newer one is usually the answer the resident wants. `recency_weight`
decays a document's contribution with age, with a floor -- see RECENCY_FLOOR.

CONTEXT WEIGHTING (the project's core problem)
---------------------------------------------
A Reddit rant is not a zoning resolution. `tier_weights` scales each source
tier's contribution during fusion, so official records outrank community chatter
by default without ever *excluding* community voices -- which are the whole
point of the second half of the product.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import date, datetime
from typing import Any

from elasticsearch import Elasticsearch, helpers

from .chunking import Chunk
from .config import settings
from .embeddings import Embedder, encode_query
from .query import understand

log = logging.getLogger(__name__)

# Derived from Settings so that CITE_INDEX is honoured everywhere. Previously
# this was a hardcoded literal and the CLI defaulted its --index to it, which
# meant setting CITE_INDEX changed the Streamlit app's index but silently did
# nothing for `cite ingest` / `cite ask`.
DEFAULT_INDEX = settings.index

# RRF smoothing constant. 60 is the value from the original Cormack et al.
# paper and is what Elasticsearch itself defaults to.
RRF_K = 60

# How much each tier's evidence counts during fusion. Tuned by hand against
# the eval questions in eval/questions.json (`make eval`).
DEFAULT_TIER_WEIGHTS = {"official": 1.0, "community": 0.55}

# Oldest a document's recency weight can fall to. Decay without a floor makes a
# 2019 ordinance effectively unreachable, which is wrong: "what was the original
# zoning on Parsons?" is a legitimate question whose answer is old by nature.
# The floor keeps age a tiebreaker between comparable matches rather than a
# filter that silently hides history.
RECENCY_FLOOR = 0.6


def recency_weight(
    doc_date: object,
    half_life_days: float,
    today: date | None = None,
) -> float:
    """Multiplier in [RECENCY_FLOOR, 1.0] for a document of this age.

    Exponential decay: a document `half_life_days` old scores halfway between
    1.0 and the floor. Undated documents get 1.0 -- absence of a date is not
    evidence of age, and penalising it would quietly demote whole sources.
    """
    if not half_life_days or half_life_days <= 0 or not doc_date:
        return 1.0
    try:
        parsed = datetime.fromisoformat(str(doc_date)[:10]).date()
    except ValueError:
        return 1.0

    age_days = ((today or date.today()) - parsed).days
    if age_days <= 0:  # today, or a future-dated council agenda
        return 1.0
    decay = 0.5 ** (age_days / half_life_days)
    return RECENCY_FLOOR + (1.0 - RECENCY_FLOOR) * decay


def make_client(url: str = "http://localhost:9200", **kwargs: Any) -> Elasticsearch:
    """Elasticsearch client. Security is disabled on our local dev container."""
    return Elasticsearch(url, request_timeout=30, **kwargs)


def index_mapping(dims: int) -> dict[str, Any]:
    """Mapping for the chunk index.

    `text` gets the english analyzer (stemming + stopwords) so that "apartments"
    matches "apartment". `text.exact` keeps a standard-analyzed copy so street
    names and file numbers survive stemming intact.
    """
    return {
        "mappings": {
            "properties": {
                "chunk_id": {"type": "keyword"},
                "doc_id": {"type": "keyword"},
                "tier": {"type": "keyword"},
                "source": {"type": "keyword"},
                "title": {"type": "text", "analyzer": "english"},
                "text": {
                    "type": "text",
                    "analyzer": "english",
                    "fields": {"exact": {"type": "text", "analyzer": "standard"}},
                },
                "url": {"type": "keyword", "index": False},
                "date": {"type": "date", "format": "yyyy-MM-dd||strict_date_optional_time"},
                "body_name": {"type": "keyword"},
                "status": {"type": "keyword"},
                # `keyword` for exact filtering and aggregation, plus an
                # analyzed `.text` sub-field so a file number embedded in a
                # natural question still matches. Without the sub-field, the
                # multi_match below compared the WHOLE query string against the
                # keyword value, so "What is ordinance 0263-2025 about?" matched
                # nothing and the file_number^3 boost was silently dead weight.
                # Measured Recall@5 on file-number lookups: 0.06 before, and
                # this was the single worst category in the eval.
                "file_number": {
                    "type": "keyword",
                    "fields": {"text": {"type": "text", "analyzer": "standard"}},
                },
                "section": {"type": "keyword"},
                "chunk_index": {"type": "integer"},
                # `flattened` indexes every key/value in the bag as a keyword
                # without a mapping entry per key, so a source can declare new
                # filterable attributes with no migration.
                "attributes": {"type": "flattened"},
                "embedding": {
                    "type": "dense_vector",
                    "dims": dims,
                    "index": True,
                    "similarity": "cosine",
                },
            }
        },
        "settings": {"number_of_shards": 1, "number_of_replicas": 0},
    }


def create_index(es: Elasticsearch, dims: int, index: str = DEFAULT_INDEX, recreate: bool = False) -> None:
    if recreate and es.indices.exists(index=index):
        es.indices.delete(index=index)
        log.info("deleted existing index %s", index)
    if not es.indices.exists(index=index):
        es.indices.create(index=index, **index_mapping(dims))
        log.info("created index %s (%dd vectors)", index, dims)


def index_chunks(
    es: Elasticsearch,
    chunks: Sequence[Chunk],
    embedder: Embedder,
    index: str = DEFAULT_INDEX,
    batch_size: int = 128,
) -> int:
    """Embed and bulk-index chunks. Returns the number successfully indexed."""
    if not chunks:
        return 0

    total = 0
    for start in range(0, len(chunks), batch_size):
        batch = chunks[start : start + batch_size]
        vectors = embedder.encode([c.text for c in batch])

        actions: list[dict[str, Any]] = []
        # strict=True: a length mismatch here would silently drop chunks
        # from the index rather than failing loudly.
        for chunk, vector in zip(batch, vectors, strict=True):
            doc = {
                "attributes": chunk.attributes,
                "chunk_id": chunk.chunk_id,
                "doc_id": chunk.doc_id,
                "tier": chunk.tier,
                "source": chunk.source,
                "title": chunk.title,
                "text": chunk.text,
                "url": chunk.url,
                "body_name": chunk.body_name,
                "status": chunk.status,
                "file_number": chunk.file_number,
                "section": chunk.section,
                "chunk_index": chunk.chunk_index,
                "embedding": vector.tolist(),
            }
            if chunk.date:
                doc["date"] = chunk.date
            actions.append({"_index": index, "_id": chunk.chunk_id, "_source": doc})

        # `_id` is the deterministic chunk_id, so re-running ingest updates in
        # place instead of creating duplicates.
        success, errors = helpers.bulk(es, actions, raise_on_error=False, stats_only=False)
        total += success
        if errors:
            log.warning("%d chunks failed to index; first: %s", len(errors), errors[0])

    es.indices.refresh(index=index)
    return total


# ----------------------------------------------------------------------
# Retrieval
# ----------------------------------------------------------------------

def _build_filter(
    tiers: Sequence[str] | None,
    sources: Sequence[str] | None,
    attributes: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Structured filter clauses.

    Note these are dicts, never interpolated strings -- which is why the
    Big List of Naughty Strings cannot inject anything into our queries.
    """
    clauses: list[dict[str, Any]] = []
    if tiers:
        clauses.append({"terms": {"tier": list(tiers)}})
    if sources:
        clauses.append({"terms": {"source": list(sources)}})
    for key, value in (attributes or {}).items():
        clauses.append({"term": {f"attributes.{key}": value}})
    return clauses


def _bm25_search(
    es: Elasticsearch, query: str, index: str, size: int, filters: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    body: dict[str, Any] = {
        "query": {
            "bool": {
                "must": [
                    {
                        "multi_match": {
                            "query": query,
                            # title^2: a match in the ordinance title (which
                            # holds the street address) is worth more than the
                            # same word buried in WHEREAS boilerplate.
                            "fields": [
                                "title^2",
                                "text",
                                "text.exact^1.5",
                                "file_number.text^4",
                            ],
                            "type": "best_fields",
                        }
                    }
                ],
                "filter": filters,
            }
        },
        "size": size,
        "_source": {"excludes": ["embedding"]},
    }
    resp = es.search(index=index, **body)
    return list(resp["hits"]["hits"])


def _knn_search(
    es: Elasticsearch,
    vector: Sequence[float],
    index: str,
    size: int,
    filters: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    knn: dict[str, Any] = {
        "field": "embedding",
        "query_vector": list(vector),
        "k": size,
        # Scan a wider candidate pool than we return; standard HNSW recall knob.
        "num_candidates": max(size * 10, 100),
    }
    if filters:
        knn["filter"] = {"bool": {"filter": filters}}
    resp = es.search(index=index, knn=knn, size=size, _source={"excludes": ["embedding"]})
    return list(resp["hits"]["hits"])


def hybrid_search(
    es: Elasticsearch,
    query: str,
    embedder: Embedder,
    index: str = DEFAULT_INDEX,
    k: int = 6,
    candidates: int = 30,
    tiers: Sequence[str] | None = None,
    sources: Sequence[str] | None = None,
    tier_weights: dict[str, float] | None = None,
    retrievers: Sequence[str] = ("bm25", "knn"),
    attributes: dict[str, str] | None = None,
    recency_half_life_days: float | None = None,
) -> list[dict[str, Any]]:
    """BM25 + kNN, fused with tier-weighted Reciprocal Rank Fusion.

    `retrievers` selects which ranked lists take part. It exists so the
    evaluation harness can measure bm25-only and knn-only against the hybrid
    through the exact same fusion and dedup path -- an A/B where the only
    variable is the retriever set. Production always uses both.

    Returns up to `k` hit dicts, each with `_source`, `_rrf_score`, and the
    per-retriever ranks that produced it (useful for the demo's "why did it
    pick this?" panel).
    """
    tier_weights = tier_weights or DEFAULT_TIER_WEIGHTS
    if recency_half_life_days is None:
        recency_half_life_days = settings.recency_half_life_days

    # Structured signals in the question become filters. "Which property was
    # rezoned to R-4?" is an attribute lookup wearing the clothes of a text
    # query; matching words on it returns noise, because "Residential" and
    # "District" appear in nearly every ordinance.
    if attributes is None:
        attributes = understand(es, index, query)
        if attributes:
            log.debug("query understood as %s", attributes)

    filters = _build_filter(tiers, sources, attributes)

    if not query.strip():
        return []

    # Two independent ranked lists.
    lexical: list[dict[str, Any]] = []
    if "bm25" in retrievers:
        try:
            lexical = _bm25_search(es, query, index, candidates, filters)
        except Exception as exc:  # a malformed query must not 500 the whole app
            log.warning("bm25 search failed: %s", exc)

    semantic: list[dict[str, Any]] = []
    if "knn" in retrievers:
        try:
            # encode_query() applies the query-side prefix for asymmetric
            # models like nomic-embed-text; a no-op for symmetric ones.
            query_vector = encode_query(embedder, [query])[0]
            semantic = _knn_search(es, query_vector, index, candidates, filters)
        except Exception as exc:
            log.warning("knn search failed: %s", exc)

    # --- Reciprocal Rank Fusion ---------------------------------------
    fused: dict[str, dict[str, Any]] = {}
    for list_name, hits in (("bm25", lexical), ("knn", semantic)):
        for rank, hit in enumerate(hits, start=1):
            hit_id = hit["_id"]
            entry = fused.setdefault(
                hit_id, {"hit": hit, "score": 0.0, "ranks": {}}
            )
            entry["ranks"][list_name] = rank
            entry["score"] += 1.0 / (RRF_K + rank)

    # --- Tier weighting ------------------------------------------------
    # Applied after fusion so it scales a source's whole contribution rather
    # than distorting either retriever's internal ranking.
    results: list[dict[str, Any]] = []
    for entry in fused.values():
        hit = entry["hit"]
        tier = hit["_source"].get("tier", "official")
        # Recency is applied in the same pass as the tier weight, for the same
        # reason: it scales a document's whole contribution instead of
        # distorting either retriever's internal ranking.
        recency = recency_weight(hit["_source"].get("date"), recency_half_life_days)
        weighted = entry["score"] * tier_weights.get(tier, 1.0) * recency
        hit["_rrf_score"] = weighted
        hit["_recency_weight"] = recency
        hit["_ranks"] = entry["ranks"]
        results.append(hit)

    results.sort(key=lambda h: h["_rrf_score"], reverse=True)

    # Deduplicate by parent document so the LLM sees six *different* ordinances
    # rather than six adjacent chunks of the same one.
    seen_docs: set[str] = set()
    deduped: list[dict[str, Any]] = []
    for hit in results:
        doc_id = hit["_source"].get("doc_id")
        if doc_id in seen_docs:
            continue
        seen_docs.add(doc_id)
        deduped.append(hit)
        if len(deduped) >= k:
            break

    return deduped
