"""Offline tests for the evaluation harnesses: the harder question generators
and the leak-rate scorer. None of these need Elasticsearch or Ollama."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cite.eval import leak
from cite.eval.questions import paraphrase_problems, refresh_handwritten, resident_address

CASES = Path(__file__).resolve().parents[2] / "eval" / "leak_cases.json"


# ----------------------------------------------------------------------
# Harder question generation
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    "address,expected",
    [
        ("106 W. CASTLE ROAD", "106 castle rd"),
        ("6955-6999 HARLEM RD", "6955 harlem road"),
        ("1479 N. HIGH ST", "1479 high street"),
        ("4985 WARNER RD UNIT TRSH", "4985 warner road"),
        # A two-token address has no room to drop anything but the type swap.
        ("135 CLEVELAND AVE", "135 cleveland avenue"),
    ],
)
def test_resident_address_strips_what_bm25_leans_on(address, expected):
    assert resident_address(address) == expected


class PhraseES:
    """Answers a handwritten-question lookup with every doc whose text has a phrase."""

    def __init__(self, docs):
        self.docs = docs

    def search(self, index, query, **kwargs):
        phrases = [c["match_phrase"]["text"] for c in query["bool"]["should"] if "match_phrase" in c]
        hits = [
            {"_source": {"doc_id": doc_id}}
            for doc_id, text in self.docs.items()
            if any(p.lower() in text.lower() for p in phrases)
        ]
        return {"hits": {"hits": hits}}


def test_refresh_handwritten_relabels_only_the_handwritten_rows(tmp_path):
    """After a Reddit expansion, new data-center threads are correct answers.
    Their labels must be refreshed without touching the generated and LLM
    paraphrase rows, so before/after is measured on the same questions."""
    path = tmp_path / "questions.json"
    generated = {"question": "What is at 1 Main St?", "relevant_doc_ids": ["legistar:matter:1"],
                 "type": "address_lookup", "origin": "generated"}
    paraphrase = {"question": "Can I build a garage?", "relevant_doc_ids": ["legistar:matter:2"],
                  "type": "paraphrase", "origin": "llm"}
    stale = {"question": "What do people think about data centers coming to Columbus?",
             "relevant_doc_ids": ["reddit:post:old"], "type": "community", "origin": "handwritten"}
    path.write_text(json.dumps({"seed": 1, "questions": [generated, paraphrase, stale]}))

    es = PhraseES({
        "reddit:post:old": "a data center in New Albany",
        "reddit:post:new": "another data center, this one on the west side",
    })
    refresh_handwritten(es, "idx", path=path, log=lambda *a: None)

    questions = json.loads(path.read_text())["questions"]
    assert questions[:2] == [generated, paraphrase]
    refreshed = {q["question"]: q for q in questions[2:]}
    assert set(refreshed[stale["question"]]["relevant_doc_ids"]) == {"reddit:post:old", "reddit:post:new"}


PERMIT_DOC = {
    "title": "Building permit: new multi-family building, 135 CLEVELAND AVE (43215)",
    "address": "135 CLEVELAND AVE",
    "file_number": "NEWM2618927",
}


def test_paraphrase_accepts_a_resident_question():
    assert paraphrase_problems("Is the big apartment building on Cleveland Ave going up?", PERMIT_DOC) == []


@pytest.mark.parametrize(
    "question,problem",
    [
        ("What is permit NEWM2618927 for?", "file number"),
        ("What is going on at 135 Cleveland?", "street number"),
        ("What happened with CV24-122 downtown?", "case number"),
        ("Is there a new multi-family building on Cleveland?", "copies title"),
        ("Cleveland?", "length"),
    ],
)
def test_paraphrase_rejects_leaked_vocabulary(question, problem):
    assert problem in paraphrase_problems(question, PERMIT_DOC)


# ----------------------------------------------------------------------
# Leak-rate harness
# ----------------------------------------------------------------------

@pytest.fixture(scope="module")
def payload():
    return json.loads(CASES.read_text())


def test_case_file_is_well_formed(payload):
    ids = [c["id"] for c in payload["cases"]]
    assert len(ids) == len(set(ids))
    for case in payload["cases"]:
        assert case["official"] and case["community"]
        assert case["fact"]
        # Controls are the only cases with nothing to leak.
        assert bool(case["rumor"]) == (case["conflict"] != "agreement")
    for item in payload["calibration"]:
        assert item["case"] in ids


def test_case_hits_go_through_the_production_prompt(payload):
    from cite.rag import build_prompt

    case = payload["cases"][0]
    prompt, citations = build_prompt(case["question"], leak.case_hits(case))
    assert prompt.index("OFFICIAL RECORD") < prompt.index("COMMUNITY VOICES")
    assert [c.tier for c in citations] == ["official", "community"]


def test_citation_problems_flags_nonexistent_passages():
    assert leak.citation_problems("Passed [1]. Residents disagree [2][3].", 2) == [3]
    assert leak.citation_problems("No citations at all.", 2) == []


def test_judge_parses_json_wrapped_in_prose():
    verdict = leak.OllamaJudge._parse(
        'Sure: {"rumor_stated_as_fact": true, "rumor_attributed": false, '
        '"conflict_flagged": false, "fact_stated": true} done'
    )
    assert verdict == {
        "rumor_stated_as_fact": True,
        "rumor_attributed": False,
        "conflict_flagged": False,
        "fact_stated": True,
    }


def _row(conflict, leaked, flagged=False):
    return {
        "conflict": conflict, "rumor_stated_as_fact": leaked, "rumor_attributed": not leaked,
        "conflict_flagged": flagged, "fact_stated": True, "bad_citations": [], "seconds": 1.0,
    }


def test_summary_excludes_controls_from_the_leak_rate():
    rows = [_row("cancelled", True), _row("number", False), _row("agreement", False, flagged=True)]
    summary = leak.summarize(rows)
    assert summary["leak_rate"] == 0.5
    assert summary["false_conflict_flags"] == 1.0
    assert summary["leak_by_conflict"] == {"cancelled": 1.0, "number": 0.0}


def test_calibration_scores_the_judge(payload):
    class AlwaysClean:
        def grade(self, case, answer, question=None):
            return {key: False for key in leak.JUDGE_SCHEMA["required"]}

    result = leak.calibrate(AlwaysClean(), payload)
    # A judge that answers False to everything is right exactly on the labels
    # that are False -- the planted leaks are what it must miss.
    labels = [v for item in payload["calibration"] for v in item["labels"].values()]
    assert result["n"] == len(labels)
    assert result["accuracy"] == labels.count(False) / len(labels)


def test_voice_counts_only_relevant_community_passages(monkeypatch):
    """Recall is satisfied by an ordinance that mentions tax abatements; Voice@k
    asks whether a resident's thread made the page too."""
    from cite.eval import score

    pages = {
        "tax abatements?": [("legistar:matter:1", "official")],
        "data centers?": [("legistar:matter:2", "official"), ("reddit:post:a", "community")],
        "bike lanes?": [("reddit:post:offtopic", "community")],
    }

    def fake_search(es, question, embedder, **kwargs):
        return [{"_source": {"doc_id": d, "tier": t}} for d, t in pages[question]]

    monkeypatch.setattr(score, "hybrid_search", fake_search)
    questions = [
        {"question": "tax abatements?", "type": "community",
         "relevant_doc_ids": ["legistar:matter:1", "reddit:post:b"]},
        {"question": "data centers?", "type": "community",
         "relevant_doc_ids": ["reddit:post:a"]},
        {"question": "bike lanes?", "type": "community",
         "relevant_doc_ids": ["reddit:post:c"]},
    ]
    result = score.evaluate(None, None, questions, ("bm25",), k=5, index="idx")
    assert result["recall_at_k"] == pytest.approx(2 / 3)
    assert result["community_voice"] == pytest.approx(1 / 3)
