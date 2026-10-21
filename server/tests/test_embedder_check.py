"""Embedder/index consistency tests.

An index's vectors can only be searched with the model that produced them. The
bug these pin: with CITE_EMBEDDER=auto, an API started while Ollama was down
silently switched to model2vec (256d) against a nomic-embed-text index (768d),
every kNN query failed inside a try/except, and the app quietly ran on BM25
alone. The contract now is: use the recorded model, or fail loudly.

No Elasticsearch needed -- a fake client stands in for the mapping API.
"""

from __future__ import annotations

import json

import pytest

from cite import api, esindex
from cite.esindex import EmbedderError, index_mapping, resolve_embedder


class FakeEmbedder:
    def __init__(self, model_name: str, dimensions: int):
        self.model_name = model_name
        self.dimensions = dimensions


OLLAMA = "ollama:nomic-embed-text"
M2V = "minishlab/potion-base-8M"


class FakeIndices:
    def __init__(self, mapping: dict | None, reachable: bool = True):
        self.mapping = mapping
        self.reachable = reachable
        self.put_meta = None

    def exists(self, index):
        if not self.reachable:
            raise ConnectionError("connection refused")
        return self.mapping is not None

    def get_mapping(self, index):
        return {index: {"mappings": self.mapping}}

    def put_mapping(self, index, meta):
        self.put_meta = meta


class FakeES:
    def __init__(self, mapping: dict | None = None, reachable: bool = True):
        self.indices = FakeIndices(mapping, reachable)


def _mapping(dims: int, embedder: str | None) -> dict:
    return index_mapping(dims, embedder)["mappings"]


@pytest.fixture
def factories(monkeypatch):
    """Record which embedders get built, and let a test make one unavailable."""
    calls: dict[str, list] = {"configured": [], "recorded": []}
    available = {OLLAMA: 768, M2V: 256}
    auto_pick = {"value": M2V}  # what `auto` falls back to (Ollama "down")

    def fake_get_embedder(name="auto"):
        calls["configured"].append(name)
        model = {"ollama": OLLAMA, "model2vec": M2V}.get(name, auto_pick["value"])
        if model not in available:
            raise ConnectionError(f"{model} unreachable")
        return FakeEmbedder(model, available[model])

    def fake_from_name(model_name):
        calls["recorded"].append(model_name)
        if model_name not in available:
            raise ConnectionError(f"{model_name} unreachable")
        return FakeEmbedder(model_name, available[model_name])

    monkeypatch.setattr(esindex, "get_embedder", fake_get_embedder)
    monkeypatch.setattr(esindex, "embedder_from_model_name", fake_from_name)
    return calls, available, auto_pick


# ----------------------------------------------------------------------
# resolve_embedder
# ----------------------------------------------------------------------

def test_mapping_records_the_embedder():
    mapping = _mapping(768, OLLAMA)
    assert mapping["_meta"] == {"embedder": OLLAMA, "dims": 768}


def test_no_index_yet_uses_the_configured_embedder(factories):
    calls, *_ = factories
    embedder = resolve_embedder(FakeES(mapping=None), "idx", "auto")
    assert embedder.model_name == M2V
    assert calls["configured"] == ["auto"]


def test_auto_uses_the_model_the_index_recorded(factories):
    calls, *_ = factories
    embedder = resolve_embedder(FakeES(_mapping(768, OLLAMA)), "idx", "auto")
    assert embedder.model_name == OLLAMA
    # It must not have consulted auto-detection, which would pick model2vec.
    assert calls["configured"] == []


def test_recorded_model_unavailable_fails_instead_of_falling_back(factories):
    calls, available, _ = factories
    del available[OLLAMA]  # Ollama is down
    with pytest.raises(EmbedderError, match="nomic-embed-text"):
        resolve_embedder(FakeES(_mapping(768, OLLAMA)), "idx", "auto")
    assert calls["configured"] == []


def test_legacy_index_with_mismatched_dimensions_fails(factories):
    # The exact production incident: an unrecorded 768d index, Ollama down,
    # auto-detection hands back 256d model2vec.
    with pytest.raises(EmbedderError, match=r"768-dimension.*256d"):
        resolve_embedder(FakeES(_mapping(768, None)), "idx", "auto")


def test_legacy_index_with_matching_dimensions_is_accepted(factories):
    _, _, auto_pick = factories
    auto_pick["value"] = OLLAMA  # Ollama is up, so auto picks it
    embedder = resolve_embedder(FakeES(_mapping(768, None)), "idx", "auto")
    assert embedder.model_name == OLLAMA


def test_explicit_embedder_that_differs_from_the_record_fails(factories):
    _, available, _ = factories
    available["other-768d-model"] = 768
    es = FakeES(_mapping(768, "other-768d-model"))
    # Same size, different model: the dimensions alone would not catch this.
    with pytest.raises(EmbedderError, match="not comparable"):
        resolve_embedder(es, "idx", "ollama")


def test_explicit_embedder_that_matches_the_record_is_accepted(factories):
    embedder = resolve_embedder(FakeES(_mapping(768, OLLAMA)), "idx", "ollama")
    assert embedder.model_name == OLLAMA


def test_unreachable_elasticsearch_is_an_explained_error(factories):
    with pytest.raises(EmbedderError, match="Elasticsearch"):
        resolve_embedder(FakeES(reachable=False), "idx", "auto")


def test_stamp_records_the_embedder_on_a_legacy_index():
    es = FakeES(_mapping(768, None))
    esindex.stamp_embedder(es, FakeEmbedder(OLLAMA, 768), index="idx")
    assert es.indices.put_meta == {"embedder": OLLAMA, "dims": 768}


# ----------------------------------------------------------------------
# API
# ----------------------------------------------------------------------

@pytest.fixture
def broken_backends(monkeypatch):
    """The index's embedder cannot be loaded; LLM construction must not run."""
    api._backends.clear()

    def refuse(es, index, configured):
        raise EmbedderError("Index 'idx' needs the ollama:nomic-embed-text embedder")

    monkeypatch.setattr(api, "resolve_embedder", refuse)
    monkeypatch.setattr(api, "get_llm", lambda name=None: pytest.fail("LLM built after failure"))
    yield
    api._backends.clear()


def test_backends_are_not_cached_after_a_failed_start(broken_backends, monkeypatch):
    with pytest.raises(EmbedderError):
        api.backends()
    assert api._backends == {}

    # Ollama comes back: the next request recovers without a restart.
    monkeypatch.setattr(api, "resolve_embedder", lambda es, i, c: FakeEmbedder(OLLAMA, 768))
    monkeypatch.setattr(api, "get_llm", lambda name=None: type("L", (), {"name": "fake"})())
    _, embedder, _ = api.backends()
    assert embedder.model_name == OLLAMA


def test_ask_streams_the_reason_when_backends_are_unavailable(broken_backends):
    testclient = pytest.importorskip("fastapi.testclient")
    client = testclient.TestClient(api.app)

    resp = client.post("/api/ask", json={"question": "what was rezoned?"})

    assert resp.status_code == 200
    frames = [line[6:] for line in resp.text.splitlines() if line.startswith("data: ")]
    event = json.loads(frames[0])
    assert event["type"] == "error"
    assert event["code"] == "backend_unavailable"
    assert "nomic-embed-text" in event["message"]


def test_health_reports_unavailable_backends(broken_backends):
    testclient = pytest.importorskip("fastapi.testclient")
    client = testclient.TestClient(api.app)

    resp = client.get("/api/health")

    assert resp.status_code == 503
    assert "nomic-embed-text" in resp.json()["error"]


@pytest.mark.parametrize(
    "model,expected",
    [
        ("nomic-embed-text", ("search_document: ", "search_query: ")),
        ("nomic-embed-text:latest", ("search_document: ", "search_query: ")),
        ("bge-m3", ("", "")),
        ("some-new-model", ("", "")),
    ],
)
def test_each_ollama_model_gets_its_own_prefixes(model, expected):
    """REGRESSION: nomic's prefixes were applied to every Ollama model."""
    from cite.embeddings import ollama_prefixes

    assert ollama_prefixes(model) == expected
