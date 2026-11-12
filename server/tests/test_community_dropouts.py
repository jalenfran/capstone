"""Two ways the community tier silently disappeared from answers.

1. District filters: "rezoned to AR-1" became a filter on attributes only
   official records carry, so it was applied to the community search too and
   excluded every Reddit post (31 community candidates -> 0, measured).
2. A mid-session embedding failure: hybrid_search caught it and carried on
   without a query vector. Community hits must clear a similarity floor, and
   without kNN none has a similarity, so all of them were dropped -- while the
   official tier quietly fell back to BM25. Now it is an explained error.

No Elasticsearch needed: retrieval is stubbed at `_fused_ranking`.
"""

from __future__ import annotations

import json

import numpy as np
import pytest

from cite import api, esindex, rag
from cite.esindex import QueryEmbeddingError, hybrid_search


class FakeEmbedder:
    model_name = "ollama:nomic-embed-text"
    dimensions = 4

    def encode_query(self, texts):
        return np.ones((len(texts), self.dimensions), dtype=np.float32)


class DownEmbedder(FakeEmbedder):
    def encode_query(self, texts):
        raise ConnectionError("connection refused")


def _hit(doc_id: str, tier: str, similarity: float = 0.9) -> dict:
    return {
        "_id": f"{doc_id}#0",
        "_source": {"doc_id": doc_id, "tier": tier, "title": doc_id, "text": doc_id},
        "_rrf_score": 0.01,
        "_similarity": similarity,
        "_ranks": {"knn": 1},
    }


@pytest.fixture
def recorded(monkeypatch):
    """Stub retrieval; record the filters each tier was searched with."""
    calls: list[list[dict]] = []

    def fake_fused(es, query, vector, index, candidates, filters, *rest):
        calls.append(filters)
        tier = next(c["terms"]["tier"][0] for c in filters if "terms" in c and "tier" in c["terms"])
        return [_hit(f"{tier}-{i}", tier) for i in range(6)]

    monkeypatch.setattr(esindex, "_fused_ranking", fake_fused)
    return calls


def _tier_of(filters: list[dict]) -> str:
    return next(c["terms"]["tier"][0] for c in filters if "terms" in c and "tier" in c["terms"])


def _has_district(filters: list[dict]) -> bool:
    return any("term" in c and "attributes.to_district" in c["term"] for c in filters)


# ----------------------------------------------------------------------
# 1. District filters apply to the official tier only
# ----------------------------------------------------------------------

def test_district_filter_applies_to_official_only(recorded):
    hits = hybrid_search(
        object(), "what do people think about the rezoning to AR-1?", FakeEmbedder(),
        k=6, community_share=0.5, attributes={"to_district": "AR-1"},
    )
    by_tier = {_tier_of(f): f for f in recorded}
    assert _has_district(by_tier["official"])
    assert not _has_district(by_tier["community"])
    # ...so community posts still reach the answer.
    assert sum(h["_source"]["tier"] == "community" for h in hits) == 3


def test_community_only_scope_ignores_the_district_filter(recorded):
    hybrid_search(
        object(), "rezoned to AR-1", FakeEmbedder(),
        tiers=["community"], attributes={"to_district": "AR-1"},
    )
    assert len(recorded) == 1 and not _has_district(recorded[0])


# ----------------------------------------------------------------------
# 1b. Date ranges apply to the official tier only, for the same reason
# ----------------------------------------------------------------------

class DateAwareES:
    """A client that reports the index as non-empty for any date range."""

    def search(self, **kwargs):
        return {"aggregations": {"districts": {"buckets": []}}, "hits": {"hits": []}}

    def count(self, **kwargs):
        return {"count": 1}


def _has_date_range(filters: list[dict]) -> bool:
    return any("range" in c and "date" in c["range"] for c in filters)


def test_date_range_applies_to_official_only(recorded):
    """Residents discuss a March decision in April. Restricting the community
    tier to the month named in the question drops exactly the posts that
    answer "what did people think about it?"."""
    hybrid_search(
        DateAwareES(), "What do people think about what was rezoned in March 2025?",
        FakeEmbedder(), k=6, community_share=0.5,
    )
    by_tier = {_tier_of(f): f for f in recorded}
    assert _has_date_range(by_tier["official"]), "the official tier still gets the range"
    assert not _has_date_range(by_tier["community"])


# ----------------------------------------------------------------------
# 2. A failed query embedding is an error, not a silent downgrade
# ----------------------------------------------------------------------

def test_failed_query_embedding_raises_instead_of_dropping_community(recorded):
    with pytest.raises(QueryEmbeddingError, match="nomic-embed-text"):
        hybrid_search(object(), "homelessness", DownEmbedder(), attributes={})
    assert recorded == []  # nothing was searched with a missing vector


def test_bm25_only_mode_never_embeds(recorded):
    # The eval's BM25 ablation must keep working without an embedder.
    hits = hybrid_search(object(), "homelessness", DownEmbedder(), retrievers=("bm25",), attributes={})
    assert hits


def test_stream_explains_the_embedding_failure(monkeypatch):
    def down(*args, **kwargs):
        raise QueryEmbeddingError("Could not embed the question with ollama:nomic-embed-text")

    monkeypatch.setattr(rag, "hybrid_search", down)
    events = list(rag.answer_question_stream("homelessness?", object(), FakeEmbedder(), llm=None))

    assert len(events) == 1
    assert events[0]["type"] == "error"
    assert events[0]["code"] == "embedder_unavailable"
    assert "nomic-embed-text" in events[0]["message"]
    assert "Elasticsearch" not in events[0]["message"]  # not the generic message


def test_answer_question_explains_the_embedding_failure(monkeypatch):
    def down(*args, **kwargs):
        raise QueryEmbeddingError("Could not embed the question with ollama:nomic-embed-text")

    monkeypatch.setattr(rag, "hybrid_search", down)
    answer = rag.answer_question("homelessness?", object(), FakeEmbedder(), llm=None)
    assert "nomic-embed-text" in answer.text
    assert not answer.citations


def test_search_endpoint_returns_503_on_embedding_failure(monkeypatch):
    testclient = pytest.importorskip("fastapi.testclient")
    monkeypatch.setattr(api, "backends", lambda: (object(), FakeEmbedder(), None))

    def down(*args, **kwargs):
        raise QueryEmbeddingError("Could not embed the question with ollama:nomic-embed-text")

    monkeypatch.setattr(api, "hybrid_search", down)
    resp = testclient.TestClient(api.app).post("/api/search", json={"query": "homelessness"})

    assert resp.status_code == 503
    assert "nomic-embed-text" in json.dumps(resp.json())
