"""`--no-filters` must not also switch off the per-query recency boost.

Both lived inside `if attributes is None:` in hybrid_search, so passing
`attributes` -- which is exactly how `cite eval --no-filters` ablates
structured filtering -- silently disabled the recency boost as well. The
reported contribution of structured filters therefore included recency's work
on the temporal questions, and `--no-recency` was not the only recency switch
its docstring claims it is.

An ablation that moves two things at once measures neither. No Elasticsearch:
retrieval is stubbed at `_fused_ranking`, as in test_community_dropouts.
"""

from __future__ import annotations

import numpy as np
import pytest

from cite import esindex
from cite.esindex import RECENT_QUERY_HALF_LIFE_DAYS, hybrid_search


class FakeEmbedder:
    model_name = "ollama:nomic-embed-text"
    dimensions = 4

    def encode_query(self, texts):
        return np.ones((len(texts), self.dimensions), dtype=np.float32)


class FakeES:
    """Enough of the client for query understanding: no districts, no dates."""

    def search(self, **kwargs):
        return {"aggregations": {"districts": {"buckets": []}}, "hits": {"hits": []}}

    def count(self, **kwargs):
        return {"count": 1}


@pytest.fixture
def half_lives(monkeypatch):
    """Record the half-life each tier's search was run with."""
    seen: list[float] = []

    def fake_fused(es, query, vector, index, candidates, filters,
                   retrievers, recency_half_life_days, *rest):
        seen.append(recency_half_life_days)
        return []

    monkeypatch.setattr(esindex, "_fused_ranking", fake_fused)
    assert esindex.settings.recency_half_life_days == 0, \
        "these tests assume the global decay is off, which is the shipped default"
    return seen


RECENCY_QUESTION = "What are the most recent rezonings?"


def test_recency_boost_applies_with_filters_on(half_lives):
    hybrid_search(FakeES(), RECENCY_QUESTION, FakeEmbedder(), index="i", k=5)

    assert half_lives and all(hl == RECENT_QUERY_HALF_LIFE_DAYS for hl in half_lives)


def test_recency_boost_survives_the_structured_filter_ablation(half_lives):
    # `attributes={}` is what eval.score.evaluate passes for --no-filters.
    hybrid_search(FakeES(), RECENCY_QUESTION, FakeEmbedder(), index="i", k=5, attributes={})

    assert half_lives and all(hl == RECENT_QUERY_HALF_LIFE_DAYS for hl in half_lives)


def test_no_recency_ablation_still_switches_it_off(half_lives):
    hybrid_search(FakeES(), RECENCY_QUESTION, FakeEmbedder(), index="i", k=5,
                  recency_half_life_days=0)

    assert half_lives and all(hl == 0 for hl in half_lives)


def test_an_ordinary_question_gets_no_decay(half_lives):
    hybrid_search(FakeES(), "what was rezoned on Parsons Ave?", FakeEmbedder(), index="i", k=5)

    assert half_lives and all(hl == 0 for hl in half_lives)
