"""The community similarity floor depends on whether the question asks what
residents think.

nomic's floor was hand-raised from its calibrated 0.698 to 0.71 to keep
borderline threads out of factual answers. That left broad opinion questions
-- "what do residents think about the new apartments being built?", best
thread at 0.700 -- with no community posts at all. Opinion questions now use
the calibrated floor; every other question keeps 0.71.

No Elasticsearch needed.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from cite import esindex, rag
from cite.esindex import COMMUNITY_FLOORS, community_floor, hybrid_search
from cite.query import wants_community

NOMIC = "ollama:nomic-embed-text"
QUESTIONS = Path(__file__).resolve().parents[2] / "eval" / "questions.json"


class FakeEmbedder:
    dimensions = 4

    def __init__(self, model_name: str = NOMIC):
        self.model_name = model_name

    def encode_query(self, texts):
        return np.ones((len(texts), self.dimensions), dtype=np.float32)


# ----------------------------------------------------------------------
# Detecting opinion questions
# ----------------------------------------------------------------------

@pytest.mark.parametrize("question", [
    "What do residents think about the new apartments being built?",
    "How do people feel about traffic on High Street?",
    "What are students saying about Taylor Tower?",
    "Are people complaining about slumlords on the west side?",
    "Is anyone talking about Vision Zero and traffic deaths?",
    "What's the reaction to the Flock cameras?",
    "Any thoughts on the Short North?",
])
def test_opinion_questions_are_detected(question):
    assert wants_community(question)


@pytest.mark.parametrize("question", [
    "Which properties have open code enforcement cases?",
    "What parking variances has council granted?",
    "What is ordinance 0263-2025 about?",
    "Which property was rezoned to AR-1?",
    "Did the city approve something at 2405 mccutcheon road?",
    "What are the most recent rezonings?",
    "",
    # Factual questions that mention people without asking what they think.
    "What do residents need to get a building permit?",
    "What do residents have to pay for a variance?",
    "Are people allowed to park on the sidewalk?",
    "Are residents required to shovel sidewalks?",
    "Has anyone applied for a liquor permit at 1200 N High St?",
    "Is anyone allowed to build an ADU in R-3?",
    "What are students required to register for parking?",
    "What did residents vote on in the 2024 levy?",
    "Has anyone been cited for code violations on Parsons Avenue?",
])
def test_factual_questions_are_not(question):
    assert not wants_community(question)


def test_no_official_record_eval_question_reads_as_an_opinion_question():
    # The guarantee that official-record precision cannot move: if a
    # non-community eval question ever matched, it would get the lower floor.
    questions = json.loads(QUESTIONS.read_text())["questions"]
    leaks = [q["question"] for q in questions if q["type"] != "community" and wants_community(q["question"])]
    assert leaks == []


# ----------------------------------------------------------------------
# Choosing the floor
# ----------------------------------------------------------------------

def test_opinion_questions_get_the_calibrated_nomic_floor():
    assert community_floor(FakeEmbedder(), opinion=True) == 0.698
    assert community_floor(FakeEmbedder(), opinion=False) == COMMUNITY_FLOORS[NOMIC] == 0.71


def test_embedders_without_a_hand_raised_floor_use_the_same_floor_for_both():
    embedder = FakeEmbedder("ollama:bge-m3")
    assert community_floor(embedder, opinion=True) == community_floor(embedder) == COMMUNITY_FLOORS["ollama:bge-m3"]


def test_the_env_override_applies_to_every_question(monkeypatch):
    monkeypatch.setattr(esindex, "settings", SimpleNamespace(community_min_similarity=0.5))
    assert community_floor(FakeEmbedder(), opinion=True) == 0.5
    assert community_floor(FakeEmbedder(), opinion=False) == 0.5


@pytest.fixture
def borderline_thread(monkeypatch):
    """Every tier's search returns one hit at cosine 0.700: between the floors."""
    def fake_fused(es, query, vector, index, candidates, filters, *rest):
        tier = next(c["terms"]["tier"][0] for c in filters if "terms" in c and "tier" in c["terms"])
        return [{
            "_id": f"{tier}#0",
            "_source": {"doc_id": tier, "tier": tier, "title": tier, "text": tier},
            "_rrf_score": 0.01, "_similarity": 0.700, "_ranks": {"knn": 1},
        }]

    monkeypatch.setattr(esindex, "_fused_ranking", fake_fused)


def _community_count(question: str) -> int:
    hits = hybrid_search(object(), question, FakeEmbedder(), k=6, community_share=0.5, attributes={})
    return sum(h["_source"]["tier"] == "community" for h in hits)


def test_opinion_question_keeps_a_borderline_thread(borderline_thread):
    assert _community_count("What do residents think about the new apartments being built?") == 1


def test_factual_question_still_drops_it(borderline_thread):
    assert _community_count("Which properties have open code enforcement cases?") == 0


# ----------------------------------------------------------------------
# An empty community-only search says so
# ----------------------------------------------------------------------

@pytest.fixture
def no_hits(monkeypatch):
    monkeypatch.setattr(rag, "hybrid_search", lambda *args, **kwargs: [])


@pytest.mark.parametrize("kwargs", [{"community_share": 1.0}, {"tiers": ["community"]}])
def test_empty_community_only_search_names_the_community(no_hits, kwargs):
    events = list(rag.answer_question_stream("traffic?", object(), FakeEmbedder(), llm=None, **kwargs))
    assert events == [{
        "type": "error", "code": "no_community_results", "message": rag.NO_COMMUNITY_MESSAGE,
    }]
    answer = rag.answer_question("traffic?", object(), FakeEmbedder(), llm=None, **kwargs)
    assert answer.text == rag.NO_COMMUNITY_MESSAGE


def test_empty_mixed_search_keeps_the_general_message(no_hits):
    events = list(rag.answer_question_stream("traffic?", object(), FakeEmbedder(), llm=None))
    assert events[0]["code"] == "no_results"
    assert "resident posts" not in events[0]["message"]
