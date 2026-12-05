"""Regression tests for the 2026-12-03 audit's backend fixes.

Each test pins a failure that was reproduced against the live stack:
  * an Elasticsearch outage reported to users as "nothing matches"
  * answers stating an ordinance's introduction date as the day it passed
  * NaN / Infinity in a request turning a 422 into a 500
  * the district-code cache storing a failed lookup forever
  * the extractive fallback showing HTML escape codes
  * the LLM fallback lasting until the API was restarted
  * stale chunks surviving a re-index
  * unchecked Reddit permalinks

No Elasticsearch or Ollama needed: fakes stand in for both.
"""

from __future__ import annotations

import json

import numpy as np
import pytest

from cite import api, esindex, llm, query, rag
from cite.chunking import chunk_document
from cite.esindex import SearchUnavailableError, delete_stale_chunks
from cite.sources.base import SourceDocument
from cite.sources.reddit import post_to_document, post_url

testclient = pytest.importorskip("fastapi.testclient")


class FakeEmbedder:
    model_name = "ollama:nomic-embed-text"
    dimensions = 4

    def encode_query(self, texts):
        return np.ones((len(texts), self.dimensions), dtype=np.float32)


class DeadES:
    """Every request fails, as when Elasticsearch stops mid-session."""

    def search(self, *args, **kwargs):
        raise ConnectionError("connection refused")

    def count(self, *args, **kwargs):
        raise ConnectionError("connection refused")


def _hit(doc_id: str, tier: str = "official") -> dict:
    return {"_id": f"{doc_id}#0", "_score": 0.9,
            "_source": {"doc_id": doc_id, "tier": tier, "title": doc_id, "text": doc_id}}


# ----------------------------------------------------------------------
# Elasticsearch outage is not "no results"
# ----------------------------------------------------------------------
def test_every_retriever_failing_raises():
    with pytest.raises(SearchUnavailableError, match="make up"):
        esindex.hybrid_search(DeadES(), "rezonings on Parsons Avenue", FakeEmbedder())


def test_one_retriever_failing_still_returns_results(monkeypatch):
    monkeypatch.setattr(esindex, "_bm25_search", lambda *a, **k: (_ for _ in ()).throw(ValueError("bad")))
    # The real _knn_search stamps each hit with its cosine as `_similarity`.
    monkeypatch.setattr(esindex, "_knn_search", lambda *a, **k: [{**_hit("legistar:1"), "_similarity": 0.8}])
    hits = esindex._fused_ranking(
        object(), "q", [1.0] * 4, "idx", 30, [], ("bm25", "knn"), 0, pin_identifiers=False
    )
    assert [h["_source"]["doc_id"] for h in hits] == ["legistar:1"]


def test_stream_reports_the_outage_not_no_results(monkeypatch):
    monkeypatch.setattr(rag, "hybrid_search", lambda *a, **k: (_ for _ in ()).throw(
        SearchUnavailableError("Search is unavailable: Elasticsearch did not answer")))
    events = list(rag.answer_question_stream("anything?", object(), FakeEmbedder(), llm=None))
    assert events == [{
        "type": "error",
        "code": "search_unavailable",
        "message": "Search is unavailable: Elasticsearch did not answer",
    }]


def test_search_endpoint_returns_503_on_outage(monkeypatch):
    monkeypatch.setattr(api, "backends", lambda: (object(), FakeEmbedder(), None))
    monkeypatch.setattr(api, "hybrid_search", lambda *a, **k: (_ for _ in ()).throw(
        SearchUnavailableError("Search is unavailable")))
    resp = testclient.TestClient(api.app).post("/api/search", json={"query": "x"})
    assert resp.status_code == 503


# ----------------------------------------------------------------------
# NaN / Infinity
# ----------------------------------------------------------------------
@pytest.mark.parametrize("path,field", [("/api/search", "query"), ("/api/ask", "question")])
@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
def test_non_finite_weight_is_a_422_not_a_500(path, field, value):
    client = testclient.TestClient(api.app, raise_server_exceptions=False)
    body = f'{{"{field}": "x", "community_weight": {value}}}'
    resp = client.post(path, content=body, headers={"content-type": "application/json"})
    assert resp.status_code == 422


# ----------------------------------------------------------------------
# Dates
# ----------------------------------------------------------------------
ORDINANCE = {
    "source": "legistar", "tier": "official", "title": "Rezoning #Z25-015",
    "text": "To rezone 4020 PARSONS AVE.", "status": "Passed",
    "date": "2025-06-26", "passed_date": "2025-07-17",
}


def test_passage_labels_introduction_and_passage_dates():
    passage = rag._format_passage(1, ORDINANCE)
    assert "introduced 2025-06-26" in passage
    assert "passed 2025-07-17" in passage


@pytest.mark.parametrize("source,label", [
    ("reddit", "posted"), ("permits", "issued"), ("coldata", "filed"), ("new-source", "dated"),
])
def test_every_date_is_labelled(source, label):
    passage = rag._format_passage(1, {"source": source, "title": "t", "text": "x", "date": "2025-01-02"})
    assert f"{label} 2025-01-02" in passage


def test_citation_shows_the_passage_date():
    _, citations = rag.build_prompt("q", [{"_source": ORDINANCE}])
    assert citations[0].date == "2025-07-17"


def test_chunks_carry_the_passed_date():
    doc = SourceDocument(
        doc_id="legistar:matter:1", tier="official", source="legistar", title="t",
        text="To rezone 4020 PARSONS AVE. from C-2 to R-2.", url="https://columbus.legistar.com/x",
        date="2025-06-26", body_name="Zoning Committee", status="Passed", file_number="1-2025",
        extra={"passed_date": "2025-07-17"},
    )
    assert {c.passed_date for c in chunk_document(doc)} == {"2025-07-17"}


# ----------------------------------------------------------------------
# District vocabulary cache
# ----------------------------------------------------------------------
class VocabES:
    def __init__(self, fail: bool):
        self.fail = fail
        self.calls = 0

    def search(self, **kwargs):
        self.calls += 1
        if self.fail:
            raise ConnectionError("not up yet")
        return {"aggregations": {
            "to_district": {"buckets": [{"key": "R-4"}]},
            "from_district": {"buckets": [{"key": "c-2"}]},
        }}


@pytest.fixture
def empty_vocab_cache():
    query._vocabulary_cache.clear()
    yield
    query._vocabulary_cache.clear()


def test_failed_vocabulary_lookup_is_not_cached(empty_vocab_cache):
    es = VocabES(fail=True)
    assert query.district_vocabulary(es, "idx") == frozenset()
    es.fail = False  # Elasticsearch finished starting
    assert query.district_vocabulary(es, "idx") == {"R-4", "C-2"}


def test_vocabulary_is_cached_then_expires(empty_vocab_cache, monkeypatch):
    es = VocabES(fail=False)
    query.district_vocabulary(es, "idx")
    query.district_vocabulary(es, "idx")
    assert es.calls == 1
    now = query.time.monotonic()
    monkeypatch.setattr(query.time, "monotonic", lambda: now + query.VOCABULARY_TTL_SECONDS + 1)
    query.district_vocabulary(es, "idx")
    assert es.calls == 2


# ----------------------------------------------------------------------
# LLM fallbacks
# ----------------------------------------------------------------------
def test_extractive_fallback_unescapes_passages():
    prompt, _ = rag.build_prompt("q", [{"_source": {
        "tier": "official", "title": "t",
        "text": 'Housing, Homelessness, & Building Committee <approved> "ok"',
    }}])
    out = llm.ExtractiveLLM().generate("", prompt)
    assert 'Housing, Homelessness, & Building Committee <approved> "ok"' in out
    assert "&amp;" not in out and "&lt;" not in out


class FakeStream:
    def __init__(self, lines):
        self.lines = lines

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def raise_for_status(self):
        pass

    def iter_lines(self, decode_unicode=True):
        return iter(json.dumps(line) for line in self.lines)


def _ollama(monkeypatch, lines):
    model = object.__new__(llm.OllamaLLM)  # skip the network probe in __init__
    model.host, model.model = "http://ollama", "m"
    monkeypatch.setattr(llm.requests, "post", lambda *a, **k: FakeStream(lines))
    return "".join(model.stream("s", "u"))


def test_ollama_stream_salvages_thinking_when_content_is_empty(monkeypatch):
    lines = [{"message": {"thinking": "The answer "}}, {"message": {"thinking": "is 4."}}, {"done": True}]
    assert _ollama(monkeypatch, lines) == "The answer is 4."


def test_ollama_stream_never_mixes_thinking_into_a_real_answer(monkeypatch):
    lines = [{"message": {"thinking": "hmm"}}, {"message": {"content": "Four."}}, {"done": True}]
    assert _ollama(monkeypatch, lines) == "Four."


def test_extractive_by_choice_is_not_a_fallback():
    assert llm.get_llm("extractive").fallback_reason is None


def test_failed_provider_is_marked_as_a_fallback(monkeypatch):
    monkeypatch.setattr(llm, "OllamaLLM", lambda: (_ for _ in ()).throw(ConnectionError("down")))
    chosen = llm.get_llm("ollama")
    assert isinstance(chosen, llm.ExtractiveLLM)
    assert "ollama" in chosen.fallback_reason


class RealLLM:
    name = "ollama:real"


@pytest.fixture
def fallback_backends():
    api._backends.clear()
    api._backends.update(
        es=object(), embedder=FakeEmbedder(),
        llm=llm.ExtractiveLLM(fallback_reason="no LLM provider was reachable"),
    )
    yield
    api._backends.clear()


def test_backends_retry_the_llm_after_a_fallback(fallback_backends, monkeypatch):
    monkeypatch.setattr(api, "get_llm", lambda name=None: RealLLM())

    monkeypatch.setattr(api, "_llm_retry_at", float("inf"))
    assert isinstance(api.backends()[2], llm.ExtractiveLLM)  # not due yet

    monkeypatch.setattr(api, "_llm_retry_at", 0.0)
    assert isinstance(api.backends()[2], RealLLM)  # Ollama came back


class PingES:
    def ping(self):
        return True


def test_health_is_degraded_while_serving_the_fallback(fallback_backends, monkeypatch):
    api._backends["es"] = PingES()
    monkeypatch.setattr(api, "_llm_retry_at", float("inf"))
    resp = testclient.TestClient(api.app).get("/api/health")
    assert resp.status_code == 503
    assert resp.json()["status"] == "degraded"

    api._backends["llm"] = RealLLM()
    resp = testclient.TestClient(api.app).get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["llm"] == "ollama:real"


def test_unexpected_errors_do_not_leak_details(monkeypatch):
    api._backends.clear()

    def boom(*a, **k):
        raise RuntimeError("connect to http://10.0.0.5:9200 failed")

    monkeypatch.setattr(api, "resolve_embedder", boom)
    resp = testclient.TestClient(api.app).get("/api/health")
    assert resp.status_code == 503
    assert "10.0.0.5" not in resp.text
    assert "RuntimeError" in resp.json()["error"]


# ----------------------------------------------------------------------
# Security headers
# ----------------------------------------------------------------------
def test_security_headers_on_api_responses(fallback_backends):
    api._backends["es"] = PingES()
    resp = testclient.TestClient(api.app).get("/api/health")
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in resp.headers["content-security-policy"]


def test_docs_are_exempt_from_the_csp():
    resp = testclient.TestClient(api.app).get("/docs")
    if resp.status_code == 404:
        pytest.skip("docs disabled (CITE_API_DOCS=0)")
    assert "content-security-policy" not in resp.headers
    assert resp.headers["x-content-type-options"] == "nosniff"


# ----------------------------------------------------------------------
# Stale chunks
# ----------------------------------------------------------------------
class RecordingES:
    def __init__(self):
        self.queries = []

    def delete_by_query(self, index, query, **kwargs):
        self.queries.append(query)
        return {"deleted": 1}


def test_stale_chunks_are_deleted_by_doc_except_current_ids():
    es = RecordingES()
    deleted = delete_stale_chunks(es, {"a": ["a#0", "a#1"], "b": ["b#0"]}, index="idx")
    assert deleted == 1
    (q,) = es.queries
    assert q["bool"]["filter"] == [{"terms": {"doc_id": ["a", "b"]}}]
    assert q["bool"]["must_not"] == [{"terms": {"chunk_id": ["a#0", "a#1", "b#0"]}}]


def test_stale_chunk_queries_stay_under_the_terms_limit():
    es = RecordingES()
    docs = {f"d{i}": [f"d{i}#0", f"d{i}#1"] for i in range(10)}
    delete_stale_chunks(es, docs, index="idx", max_terms=5)
    assert all(len(q["bool"]["must_not"][0]["terms"]["chunk_id"]) <= 5 for q in es.queries)
    covered = [d for q in es.queries for d in q["bool"]["filter"][0]["terms"]["doc_id"]]
    assert covered == list(docs)


# ----------------------------------------------------------------------
# Reddit links
# ----------------------------------------------------------------------
@pytest.mark.parametrize("permalink,expected", [
    ("/r/Columbus/comments/abc123/new_bike_lanes/",
     "https://www.reddit.com/r/Columbus/comments/abc123/new_bike_lanes/"),
    ("@evil.example/r/Columbus/comments/abc123/", "https://www.reddit.com/comments/abc123/"),
    ("", "https://www.reddit.com/comments/abc123/"),
    ("https://evil.example/x", "https://www.reddit.com/comments/abc123/"),
])
def test_post_url_only_trusts_well_formed_permalinks(permalink, expected):
    assert post_url({"id": "abc123", "permalink": permalink}) == expected


def test_untitled_post_names_its_own_subreddit():
    post = {"id": "xyz", "subreddit": "OSU", "title": "", "selftext": "word " * 40}
    doc = post_to_document(post, [])
    assert doc.title == "r/OSU post xyz"
    assert doc.body_name == "r/OSU"
