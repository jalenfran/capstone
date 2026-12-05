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

(weight_L defaults to 1.0 per retriever; Settings.rrf_weight_* override it.)

We implement RRF in Python rather than using Elasticsearch's built-in `rrf`
retriever, for two reasons:
  1. Licensing -- the built-in retriever is not available on the free Basic
     license we run in the classroom, and we refuse to build a demo that dies
     on the grader's machine.
  2. It is ~15 lines, and we need the per-retriever ranks and similarity it
     exposes for the tier allocation below and the demo's "why?" panel.

CONTEXT WEIGHTING (the project's core problem)
---------------------------------------------
A Reddit rant is not a zoning resolution. Each tier is retrieved separately and
given a fixed number of the k slots: `community_share` of them go to community,
the rest to the official record. A shared candidate pool with a score
multiplier does not work -- RRF scores are rank-based, so a down-weighted
community hit still fills every slot official results cannot, and weight 0
merely sorts Reddit to the bottom instead of removing it.

Unused slots spill to the other tier only if its share is non-zero, and a
community passage must clear a cosine-similarity floor, so an off-topic thread
is never cited just to fill a slot.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from datetime import date, datetime
from typing import Any

from elasticsearch import Elasticsearch, helpers

from .chunking import Chunk
from .config import settings
from .embeddings import Embedder, embedder_from_model_name, encode_query, get_embedder
from .query import (
    UNASKED_HEALTH_RECORDS,
    address_candidates,
    cap_per_premises,
    date_range_has_documents,
    exact_address_matches,
    exact_identifier_matches,
    parse_date_range,
    understand,
    wants_community,
    wants_health_records,
    wants_recency,
)

log = logging.getLogger(__name__)

# Derived from Settings so that CITE_INDEX is honoured everywhere. Previously
# this was a hardcoded literal and the CLI defaulted its --index to it, which
# meant setting CITE_INDEX changed the Streamlit app's index but silently did
# nothing for `cite ingest` / `cite ask`.
DEFAULT_INDEX = settings.index

# RRF smoothing constant. 60 is the value from the original Cormack et al.
# paper and is what Elasticsearch itself defaults to.
RRF_K = 60

TIERS = ("official", "community")

# Sources whose every record is about one premises and nothing else: a food
# facility, a liquor permit, an area commission listing. When a question names
# a street address, these are only relevant AT that address. Two sentences of
# "<name> at 819 MOHAWK ST" sit very close to "what's going on at 910 mohawk
# street?" in embedding space, so without this they took up to five of the
# top-5 slots on address questions about other records.
PREMISES_SOURCES = frozenset({"inspections", "violations", "liquor", "commissions"})

# Sources whose documents are long and structured -- a code section, a use
# table -- where the second-best chunk of a document often holds the answer.
# "Can I open a bar in UGN-2?" ranked the use table's Adult Entertainment chunk
# (its definition lists "bar ... nightclub") first and the Eating and Drinking
# chunk, the answer, second of ALL chunks; one-chunk-per-document dropped it.
# A second chunk ranking within the top MERGE_WITHIN is folded into the first.
MERGE_SOURCES = frozenset({"zoning_code"})
MERGE_WITHIN = 10

# Fraction of the k result slots reserved for community posts. At the default
# k=6 this is 2 community and 4 official.
DEFAULT_COMMUNITY_SHARE = 0.35

# Cosine similarity a community passage needs to be cited at all, per embedder.
# Cosine scales are not comparable across models: under nomic-embed-text the
# best Reddit match for a question with NO community answer (an address or
# file-number lookup) has a median cosine of ~0.66, so the original single
# floor of 0.45 admitted every off-topic thread -- it was a no-op. Each value
# here is calibrated by `cite eval-embedders`; see docs/DESIGN.md section 2h.
# Unknown models fall back to DEFAULT_COMMUNITY_FLOOR, the original value.
# Kept at calibration precision on purpose: rounding nomic's 0.698 to 0.70
# loses a community question -- several real threads sit right at the line.
#
# nomic is the one hand-set value. After the Reddit corpus grew 6x (160 -> 1,058
# threads) the calibration still gave 0.698, but the rule only looks at
# address/file-number lookups, and on broad official-record questions ("which
# properties have open code enforcement cases?") two of five slots went to
# off-topic threads. A sweep put 0.71 where semantic and temporal precision are
# back at or above their pre-expansion values while Voice@5 stays at 0.905;
# see docs/DESIGN.md section 15. The other values are as `cite eval-embedders`
# calibrated them on the expanded corpus.
COMMUNITY_FLOORS: dict[str, float] = {
    "ollama:nomic-embed-text": 0.71,
    "ollama:mxbai-embed-large": 0.702,
    "ollama:embeddinggemma": 0.488,
    "ollama:qwen3-embedding:0.6b": 0.513,
    "ollama:bge-m3": 0.546,
    "minishlab/potion-base-8M": 0.535,
}
DEFAULT_COMMUNITY_FLOOR = 0.45

# Floors for questions that ask what residents think (query.wants_community).
# nomic's 0.71 above was raised by hand to keep borderline threads out of
# FACTUAL answers; for an opinion question those threads are the answer. Broad
# opinion questions had their best match at 0.700-0.701 ("what do residents
# think about the new apartments being built?" -> "Southeast Area development
# boom"), so they got no community posts at all. These questions use the
# calibrated value instead: on the 16 opinion-phrased eval questions Voice@5
# goes 0.812 -> 1.000, and 0.68 starts admitting off-topic threads. Only
# hand-raised floors need an entry; the others are already calibrated.
OPINION_COMMUNITY_FLOORS: dict[str, float] = {
    "ollama:nomic-embed-text": 0.698,
}


def community_floor(embedder: Embedder, opinion: bool = False) -> float:
    """The community similarity floor for `embedder`, unless overridden.

    `opinion` selects the floor for a question asking what residents think.
    CITE_COMMUNITY_MIN_SIMILARITY overrides both.
    """
    if settings.community_min_similarity is not None:
        return settings.community_min_similarity
    name = getattr(embedder, "model_name", "")
    if opinion and name in OPINION_COMMUNITY_FLOORS:
        return OPINION_COMMUNITY_FLOORS[name]
    return COMMUNITY_FLOORS.get(name, DEFAULT_COMMUNITY_FLOOR)


# Recency half-life applied to a question that asks for the latest records
# ("most recent rezonings"), when no global half-life is configured.
RECENT_QUERY_HALF_LIFE_DAYS = 90

# Oldest a document's recency weight can fall to.
RECENCY_FLOOR = 0.6


def recency_weight(
    doc_date: object,
    half_life_days: float,
    today: date | None = None,
) -> float:
    """Multiplier in [RECENCY_FLOOR, 1.0] for a document of this age."""
    if not half_life_days or half_life_days <= 0 or not doc_date:
        return 1.0
    try:
        parsed = datetime.fromisoformat(str(doc_date)[:10]).date()
    except ValueError:
        return 1.0

    age_days = ((today or date.today()) - parsed).days
    if age_days <= 0:
        return 1.0
    decay = 0.5 ** (age_days / half_life_days)
    return RECENCY_FLOOR + (1.0 - RECENCY_FLOOR) * decay


def make_client(url: str = "http://localhost:9200", **kwargs: Any) -> Elasticsearch:
    """Elasticsearch client. Security is disabled on our local dev container."""
    return Elasticsearch(url, request_timeout=30, **kwargs)


def index_mapping(dims: int, embedder_name: str | None = None) -> dict[str, Any]:
    """Mapping for the chunk index.

    `text` gets the english analyzer (stemming + stopwords) so that "apartments"
    matches "apartment". `text.exact` keeps a standard-analyzed copy so street
    names and file numbers survive stemming intact.

    `_meta.embedder` records which model produced the vectors, so later searches
    can insist on the same one (see `resolve_embedder`).
    """
    return {
        "mappings": {
            "_meta": {"embedder": embedder_name, "dims": dims} if embedder_name else {},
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
                "passed_date": {"type": "date", "format": "yyyy-MM-dd||strict_date_optional_time"},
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


def create_index(
    es: Elasticsearch,
    dims: int,
    index: str = DEFAULT_INDEX,
    recreate: bool = False,
    embedder_name: str | None = None,
) -> None:
    if recreate and es.indices.exists(index=index):
        es.indices.delete(index=index)
        log.info("deleted existing index %s", index)
    if not es.indices.exists(index=index):
        es.indices.create(index=index, **index_mapping(dims, embedder_name))
        log.info("created index %s (%dd vectors, %s)", index, dims, embedder_name or "embedder unrecorded")


# ----------------------------------------------------------------------
# Embedder <-> index consistency
# ----------------------------------------------------------------------
# Vectors are only comparable when the query and the documents were embedded
# by the same model. Previously the embedder was auto-detected at startup, so
# an API started while Ollama was down silently switched to model2vec (256d)
# against a nomic-embed-text index (768d). Every kNN query then failed with a
# dimension error that hybrid_search caught and logged, and the app quietly ran
# on BM25 alone. These helpers make that a loud, explained failure instead.

class EmbedderError(RuntimeError):
    """The embedder needed for an index is unavailable or does not match it."""


class QueryEmbeddingError(EmbedderError):
    """The question could not be embedded mid-session (e.g. Ollama stopped
    after the API started). The startup check cannot see this case."""


class SearchUnavailableError(RuntimeError):
    """Every retriever failed, so there is no ranking to return.

    Distinct from an empty result: "nothing matches" and "search is down" need
    different messages, and the second must never be reported as the first.
    """


def index_embedder_info(es: Elasticsearch, index: str = DEFAULT_INDEX) -> dict[str, Any] | None:
    """What the index says about its vectors, or None if the index does not exist.

    `embedder` is None for indexes built before it was recorded; `dims` always
    comes from the mapping itself, so it is known either way.
    """
    if not es.indices.exists(index=index):
        return None
    resp = es.indices.get_mapping(index=index)
    body = getattr(resp, "body", resp)
    mappings = next(iter(body.values()))["mappings"]
    meta = mappings.get("_meta") or {}
    dims = mappings.get("properties", {}).get("embedding", {}).get("dims")
    return {"embedder": meta.get("embedder"), "dims": int(dims) if dims else None}


def stamp_embedder(es: Elasticsearch, embedder: Embedder, index: str = DEFAULT_INDEX) -> None:
    """Record the embedder on an existing index (one built before we recorded it)."""
    name = getattr(embedder, "model_name", "?")
    es.indices.put_mapping(index=index, meta={"embedder": name, "dims": embedder.dimensions})
    log.info("recorded embedder %s on index %s", name, index)


def _mismatch(info: dict[str, Any], embedder: Embedder, index: str) -> str | None:
    name = getattr(embedder, "model_name", "?")
    recorded = info.get("embedder")
    if info.get("dims") and embedder.dimensions != info["dims"]:
        built_with = f" from {recorded}" if recorded else ""
        return (
            f"Index '{index}' holds {info['dims']}-dimension vectors{built_with}, but the "
            f"embedder in use is {name} ({embedder.dimensions}d), so vector search would fail "
            "on every query. Start the model the index was built with, set CITE_EMBEDDER to "
            "match it, or rebuild the index with `make reindex`."
        )
    if recorded and name != recorded:
        return (
            f"Index '{index}' was built with {recorded}, but the embedder in use is {name}. "
            "Vectors from different models are not comparable, even at the same size. Set "
            "CITE_EMBEDDER to match the index or rebuild it with `make reindex`."
        )
    return None


def resolve_embedder(
    es: Elasticsearch, index: str = DEFAULT_INDEX, configured: str | None = "auto"
) -> Embedder:
    """The embedder to search (or add to) `index` with. Never silently substitutes.

    * No index yet          -> the configured embedder; indexing records it.
    * Index records a model -> that exact model when CITE_EMBEDDER is auto, or
                               the configured one if it matches.
    * Legacy index          -> the configured embedder, if its dimensions match.

    Raises EmbedderError with a fix-it message when the right model is not
    available or does not match.
    """
    configured = (configured or "auto").lower()
    try:
        info = index_embedder_info(es, index)
    except Exception as exc:
        raise EmbedderError(
            f"Could not read index '{index}' to check its embedder "
            f"({type(exc).__name__}). Is Elasticsearch running? Try `make up`."
        ) from exc

    if info is None:
        return get_embedder(configured)

    recorded = info.get("embedder")
    wanted = recorded if (recorded and configured == "auto") else configured
    try:
        embedder = embedder_from_model_name(recorded) if wanted == recorded else get_embedder(configured)
    except Exception as exc:
        raise EmbedderError(
            f"Index '{index}' needs the {wanted} embedder, which could not be loaded "
            f"({type(exc).__name__}: {exc}). If it runs in Ollama, start Ollama and retry."
        ) from exc

    problem = _mismatch(info, embedder, index)
    if problem:
        raise EmbedderError(problem)
    if not recorded:
        log.warning(
            "index %s does not record its embedder; dimensions match %s, so using it. "
            "Run `cite index` once to record it.",
            index,
            getattr(embedder, "model_name", "?"),
        )
    return embedder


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
            if chunk.passed_date:
                doc["passed_date"] = chunk.passed_date
            actions.append({"_index": index, "_id": chunk.chunk_id, "_source": doc})

        # `_id` is the deterministic chunk_id, so re-running ingest updates in
        # place instead of creating duplicates.
        success, errors = helpers.bulk(es, actions, raise_on_error=False, stats_only=False)
        total += success
        if errors:
            log.warning("%d chunks failed to index; first: %s", len(errors), errors[0])

    es.indices.refresh(index=index)
    return total


def delete_stale_chunks(
    es: Elasticsearch,
    chunk_ids_by_doc: dict[str, list[str]],
    index: str = DEFAULT_INDEX,
    max_terms: int = 10_000,
) -> int:
    """Delete chunks of these documents that this indexing run did not write.

    Chunk ids are "<doc_id>#<n>". When a re-fetched or re-chunked document now
    splits into fewer chunks, its old higher-numbered chunks used to stay in the
    index forever and keep being retrieved. Run after a document's chunks are
    indexed: anything carrying its doc_id but not one of its current chunk ids
    is stale. A chunk that failed to index keeps its old copy (its id is still
    in the current set), so a failed run never loses a document.

    Returns the number of chunks deleted.
    """
    deleted = 0
    docs: list[str] = []
    ids: list[str] = []

    def flush() -> int:
        if not docs:
            return 0
        resp = es.delete_by_query(
            index=index,
            query={"bool": {
                "filter": [{"terms": {"doc_id": docs}}],
                "must_not": [{"terms": {"chunk_id": ids}}],
            }},
            conflicts="proceed",
            refresh=True,
        )
        return int(resp.get("deleted", 0))

    for doc_id, chunk_ids in chunk_ids_by_doc.items():
        # Keep each query's terms lists under Elasticsearch's terms limit.
        if docs and len(ids) + len(chunk_ids) > max_terms:
            deleted += flush()
            docs, ids = [], []
        docs.append(doc_id)
        ids.extend(chunk_ids)
    deleted += flush()
    return deleted


# ----------------------------------------------------------------------
# Retrieval
# ----------------------------------------------------------------------

def _build_filter(
    tiers: Sequence[str] | None,
    sources: Sequence[str] | None,
    attributes: dict[str, str] | None = None,
    date_range: tuple[str, str] | None = None,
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
    if date_range:
        clauses.append({"range": {"date": {"gte": date_range[0], "lte": date_range[1]}}})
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


# Exact vector search up to this many chunks, approximate (HNSW) beyond it.
#
# At 63k chunks the HNSW graph missed real neighbours: measured against exact
# cosine over all 162 eval questions, a force-merged index returned 0.859 of
# the true top 30 on average and NONE of it on some questions ("Can a
# restaurant with a drive-thru open in a CAC district?" lost the use table,
# the exact #1, even at num_candidates=2000). Thousands of near-identical
# inspection records make the graph's neighbourhoods poorly connected. The
# result also changed with segment layout, which is most of the ~0.02
# build-to-build variance in DESIGN.md section 16. Exact search over all 63k
# took 12 ms per query against 4-7 ms for HNSW, so below this size there is
# nothing to trade. See docs/DESIGN.md section 17.
EXACT_KNN_MAX_CHUNKS = 250_000


def _knn_search(
    es: Elasticsearch,
    vector: Sequence[float],
    index: str,
    size: int,
    filters: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Nearest chunks by cosine. Each hit's `_similarity` is the plain cosine."""
    if _chunk_count(es, index) <= EXACT_KNN_MAX_CHUNKS:
        resp = es.search(
            index=index,
            size=size,
            query={"script_score": {
                "query": {"bool": {"filter": filters}} if filters else {"match_all": {}},
                # script_score needs a non-negative score; cosine is in [-1, 1].
                "script": {"source": "cosineSimilarity(params.v, 'embedding') + 1.0",
                           "params": {"v": list(vector)}},
            }},
            _source={"excludes": ["embedding"]},
        )
        hits = list(resp["hits"]["hits"])
        for hit in hits:
            hit["_similarity"] = float(hit["_score"]) - 1.0
        return hits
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
    hits = list(resp["hits"]["hits"])
    for hit in hits:
        # ES reports cosine kNN hits as (1 + cos) / 2.
        hit["_similarity"] = 2.0 * float(hit["_score"]) - 1.0
    return hits


_CHUNK_COUNTS: dict[str, tuple[float, int]] = {}


def _chunk_count(es: Elasticsearch, index: str, ttl: float = 300.0) -> int:
    """Chunks in `index`, cached for a few minutes: it only decides exact vs
    approximate search, and an index grows by whole sources at a time."""
    now = time.monotonic()
    cached = _CHUNK_COUNTS.get(index)
    if cached and now - cached[0] < ttl:
        return cached[1]
    try:
        count = int(es.count(index=index)["count"])
    except Exception:
        return 0  # unknown: exact search is always correct, only slower
    _CHUNK_COUNTS[index] = (now, count)
    return count


def _fused_ranking(
    es: Elasticsearch,
    query: str,
    query_vector: Sequence[float] | None,
    index: str,
    candidates: int,
    filters: list[dict[str, Any]],
    retrievers: Sequence[str],
    recency_half_life_days: float,
    rrf_weights: dict[str, float] | None = None,
    pin_identifiers: bool = True,
) -> list[dict[str, Any]]:
    """BM25 + kNN over one filter set, fused with RRF and deduplicated by
    document. Returns every surviving candidate, best first.

    Records whose file number or street address is named in the query are
    pinned ahead of the fused list (see query.exact_identifier_matches and
    query.exact_address_matches)."""
    weights = rrf_weights or {}
    # On an address question a premises record only answers through the pin
    # (below), so keep them out of retrieval itself. Removing them after
    # fusion was too late: 16k inspection records at other "3RD" addresses
    # filled kNN's candidate list, and the council variance at 898-900 S. 3RD
    # ST., BM25's #1, lost its kNN rank and fell out of the top 5.
    premises_gate = pin_identifiers and bool(address_candidates(query))
    retrieval_filters = filters + (
        [{"bool": {"must_not": [{"terms": {"source": sorted(PREMISES_SOURCES)}}]}}] if premises_gate else []
    )

    # One retriever failing degrades the ranking; every retriever failing means
    # Elasticsearch is down (or the index is gone). Returning [] then would be
    # reported to the user as "nothing matches", which is false -- so raise.
    attempted = 0
    failures: list[Exception] = []

    lexical: list[dict[str, Any]] = []
    if "bm25" in retrievers:
        attempted += 1
        try:
            lexical = _bm25_search(es, query, index, candidates, retrieval_filters)
        except Exception as exc:  # a malformed query must not 500 the whole app
            log.warning("bm25 search failed: %s", exc)
            failures.append(exc)

    semantic: list[dict[str, Any]] = []
    if query_vector is not None:
        attempted += 1
        try:
            semantic = _knn_search(es, query_vector, index, candidates, retrieval_filters)
        except Exception as exc:
            log.warning("knn search failed: %s", exc)
            failures.append(exc)

    if attempted and len(failures) == attempted:
        raise SearchUnavailableError(
            f"Search is unavailable: Elasticsearch did not answer ({type(failures[-1]).__name__}). "
            "Is it running? Try `make up`."
        ) from failures[-1]

    # --- Reciprocal Rank Fusion ---------------------------------------
    fused: dict[str, dict[str, Any]] = {}
    for list_name, hits in (("bm25", lexical), ("knn", semantic)):
        for rank, hit in enumerate(hits, start=1):
            entry = fused.setdefault(
                hit["_id"], {"hit": hit, "score": 0.0, "ranks": {}, "similarity": None}
            )
            entry["ranks"][list_name] = rank
            entry["score"] += weights.get(list_name, 1.0) / (RRF_K + rank)
            if list_name == "knn":
                # A plain cosine, so the floor means the same in both modes.
                entry["similarity"] = hit["_similarity"]

    results: list[dict[str, Any]] = []
    for entry in fused.values():
        hit = entry["hit"]
        recency = recency_weight(hit["_source"].get("date"), recency_half_life_days)
        hit["_rrf_score"] = entry["score"] * recency
        hit["_recency_weight"] = recency
        hit["_ranks"] = entry["ranks"]
        hit["_similarity"] = entry["similarity"]
        results.append(hit)

    results.sort(key=lambda h: h["_rrf_score"], reverse=True)

    # Pinning is a lookup, not a retriever, so it applies in every mode --
    # including knn-only, which otherwise scores 0.000 on file numbers. The
    # ablation is `cite eval --no-pin`.
    if pin_identifiers:
        exact = exact_identifier_matches(es, index, query, filters)
        exact += exact_address_matches(es, index, query, filters)
        if exact:
            # Several records can share an address (an annexation, its
            # acceptance, the rezoning). Pinning decides they go first; the
            # fused ranking still decides their order among themselves.
            position: dict[str, int] = {}
            for i, hit in enumerate(results):
                position.setdefault(hit["_source"].get("doc_id"), i)
            exact.sort(key=lambda h: position.get(h["_source"].get("doc_id"), len(results)))
            top = results[0]["_rrf_score"] if results else 0.0
            for hit in exact:
                hit["_rrf_score"] = top + 1.0 / (RRF_K + 1)
                hit["_recency_weight"] = 1.0
                hit["_ranks"] = {"exact": 1}
                hit["_similarity"] = None
            results = exact + results

    # Deduplicate by parent document so the LLM sees six *different* ordinances
    # rather than six adjacent chunks of the same one. A code section is the
    # exception: its second-best chunk, if it ranks near the top, is folded into
    # the first one's text (one citation, both passages).
    seen_docs: dict[str, dict[str, Any]] = {}
    deduped: list[dict[str, Any]] = []
    for position, hit in enumerate(results):
        doc_id = hit["_source"].get("doc_id")
        first = seen_docs.get(doc_id)
        if first is None:
            seen_docs[doc_id] = hit
            deduped.append(hit)
        elif (hit["_source"].get("source") in MERGE_SOURCES and position < MERGE_WITHIN
              and not first.get("_merged")):
            first["_source"] = {**first["_source"], "text": _merged_text(first, hit)}
            first["_merged"] = True
    return cap_per_premises(deduped)


def _merged_text(first: dict[str, Any], second: dict[str, Any]) -> str:
    """Two chunks of one document as one passage, in document order, with the
    title prefix (chunking.chunk_document) kept once."""
    title = first["_source"].get("title") or ""
    parts = sorted((first, second), key=lambda h: h["_source"].get("chunk_index", 0))
    bodies = []
    for hit in parts:
        text = hit["_source"].get("text") or ""
        if title and text.startswith(title):
            text = text[len(title):].lstrip()
        bodies.append(text)
    return f"{title}\n\n" + "\n\n[...]\n\n".join(bodies) if title else "\n\n[...]\n\n".join(bodies)


def _cap_source(hits: list[dict[str, Any]], source: str, cap: int) -> list[dict[str, Any]]:
    """Keep the first `cap` hits from `source`, and every hit from the others."""
    kept, seen = [], 0
    for hit in hits:
        if hit["_source"].get("source") == source:
            seen += 1
            if seen > cap:
                continue
        kept.append(hit)
    return kept


def allocate_slots(k: int, shares: dict[str, float], available: dict[str, int]) -> dict[str, int]:
    """Split `k` result slots across tiers.

    Each tier is first given round(k * share) slots. Slots a tier cannot fill
    then go to the other tiers, but only to tiers with a non-zero share, so
    share 0 always means zero results from that tier.
    """
    quota: dict[str, int] = {}
    remaining = k
    for tier in list(shares)[1:]:
        # int(x + 0.5) rather than round(): banker's rounding would give
        # round(2.5) == 2 and disagree with the UI's Math.round.
        quota[tier] = min(remaining, int(k * shares[tier] + 0.5))
        remaining -= quota[tier]
    quota[next(iter(shares))] = remaining

    taken = {tier: min(quota[tier], available.get(tier, 0)) for tier in shares}
    spare = k - sum(taken.values())
    for tier in shares:
        if spare <= 0:
            break
        if shares[tier] <= 0:
            continue
        extra = min(spare, available.get(tier, 0) - taken[tier])
        taken[tier] += extra
        spare -= extra
    return taken


def hybrid_search(
    es: Elasticsearch,
    query: str,
    embedder: Embedder,
    index: str = DEFAULT_INDEX,
    k: int = 6,
    candidates: int = 30,
    tiers: Sequence[str] | None = None,
    sources: Sequence[str] | None = None,
    community_share: float | None = None,
    retrievers: Sequence[str] = ("bm25", "knn"),
    attributes: dict[str, str] | None = None,
    min_community_similarity: float | None = None,
    recency_half_life_days: float | None = None,
    rrf_weights: dict[str, float] | None = None,
    pin_identifiers: bool = True,
) -> list[dict[str, Any]]:
    """BM25 + kNN fused with Reciprocal Rank Fusion, run once per tier, then
    merged by slot allocation (see the module docstring).

    `community_share` is the fraction of the `k` slots given to community
    posts; the official record gets the rest. When `tiers` narrows the search
    to one tier, that tier gets every slot.

    `retrievers` selects which ranked lists take part. It exists so the
    evaluation harness can measure bm25-only and knn-only against the hybrid
    through the exact same fusion and dedup path -- an A/B where the only
    variable is the retriever set. Production always uses both. The community
    similarity floor needs kNN scores, so it is skipped when kNN is excluded.

    Returns up to `k` hit dicts, official first, each with `_source`,
    `_rrf_score`, `_similarity` (cosine, or None if kNN did not return it), and
    the per-retriever ranks that produced it (useful for the demo's "why did it
    pick this?" panel).

    Raises QueryEmbeddingError if kNN is requested but the question cannot be
    embedded, and SearchUnavailableError if every retriever fails (Elasticsearch
    down), so an outage is never mistaken for "no results".
    """
    share = DEFAULT_COMMUNITY_SHARE if community_share is None else community_share
    share = min(max(share, 0.0), 1.0)
    if min_community_similarity is None:
        floor = community_floor(embedder, opinion=wants_community(query))
    else:
        floor = min_community_similarity
    if rrf_weights is None:
        rrf_weights = {"bm25": settings.rrf_weight_bm25, "knn": settings.rrf_weight_knn}

    # Structured signals in the question become filters. "Which property was
    # rezoned to R-4?" is an attribute lookup wearing the clothes of a text
    # query; matching words on it returns noise, because "Residential" and
    # "District" appear in nearly every ordinance. Dates are the same problem:
    # "in March 2025" is a range, not two words to match.
    date_range: tuple[str, str] | None = None
    if attributes is None:
        attributes = understand(es, index, query)
        date_range = parse_date_range(query)
        if date_range and not date_range_has_documents(es, index, date_range):
            date_range = None
        if attributes or date_range:
            log.debug("query understood as %s, dates %s", attributes, date_range)

    # Deliberately OUTSIDE the block above. Passing `attributes` is how the
    # harness ablates structured filtering (`cite eval --no-filters`), and while
    # this lived inside, that one flag also silenced the per-query recency boost
    # -- so the temporal questions' share of the "structured filters" number was
    # really recency's, and `--no-recency` was not the only recency switch its
    # docstring says it is. Two ablations have to move independently or neither
    # measures what it claims.
    if recency_half_life_days is None and not settings.recency_half_life_days \
            and wants_recency(query):
        recency_half_life_days = RECENT_QUERY_HALF_LIFE_DAYS
    if recency_half_life_days is None:
        recency_half_life_days = settings.recency_half_life_days

    if not query.strip():
        return []

    query_vector: Sequence[float] | None = None
    if "knn" in retrievers:
        try:
            # encode_query() applies the query-side prefix for asymmetric
            # models like nomic-embed-text; a no-op for symmetric ones.
            query_vector = encode_query(embedder, [query])[0]
        except Exception as exc:
            # Fail loudly rather than carry on without a vector. Continuing
            # used to drop EVERY community hit -- they must clear a similarity
            # floor, and without kNN no hit has a similarity -- and quietly
            # reduced the official tier to BM25. The user saw official-only,
            # keyword-only results with no sign anything was wrong.
            name = getattr(embedder, "model_name", "?")
            raise QueryEmbeddingError(
                f"Could not embed the question with {name} ({type(exc).__name__}). "
                "If it runs in Ollama, check that Ollama is still running, then ask again."
            ) from exc

    in_scope = [t for t in TIERS if not tiers or t in tiers]
    if not in_scope:
        return []
    if len(in_scope) == 1:
        shares = {in_scope[0]: 1.0}
    else:
        shares = {"official": 1.0 - share, "community": share}

    ranked: dict[str, list[dict[str, Any]]] = {}
    for tier in shares:
        # District codes are attributes only official records carry (parsed
        # from an ordinance's From:/To: clause), so filtering the community
        # tier on them excluded every Reddit post: "what do people think about
        # the rezoning to AR-1?" got zero community candidates. Residents
        # discussing that rezoning are found by the text query instead.
        tier_attributes = attributes if tier == "official" else None
        # A date range is official-only for the same reason, and it is the
        # sharper version of the problem: residents discuss a March decision in
        # April, so restricting Reddit to the month named in the question drops
        # exactly the posts that answer "what did people think about it?".
        tier_dates = date_range if tier == "official" else None
        filters = _build_filter([tier], sources, tier_attributes, tier_dates)
        hits = _fused_ranking(
            es,
            query,
            query_vector,
            index,
            candidates,
            filters,
            retrievers,
            recency_half_life_days,
            rrf_weights,
            pin_identifiers,
        )
        if tier == "community" and "knn" in retrievers:
            hits = [h for h in hits if h["_similarity"] is not None and h["_similarity"] >= floor]
        if tier == "official" and not wants_health_records(query):
            hits = _cap_source(hits, "violations", UNASKED_HEALTH_RECORDS)
        ranked[tier] = hits

    slots = allocate_slots(k, shares, {tier: len(hits) for tier, hits in ranked.items()})
    return [hit for tier in shares for hit in ranked[tier][: slots[tier]]]
