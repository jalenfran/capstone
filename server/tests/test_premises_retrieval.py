"""Retrieval rules for premises records (one record per facility, permit, or
inspection) and for exact vector search. No Elasticsearch: the retrievers and
the client are stubbed.

The health violations source added 16k inspection records, ~4 per facility.
Three things went wrong on the eval set until these rules were in place:
three inspections of one deli filled a top 3; an address with a restaurant
could pin five inspections and no rezoning; and inspections at other "3RD"
addresses filled kNN's candidate list on "anything happening at 898 3rd
street", pushing out BM25's correct #1 before they were filtered away.
"""

from __future__ import annotations

from cite import esindex, query
from cite.query import cap_per_premises


def _hit(doc_id, source, file_number="", title=""):
    return {"_id": f"{doc_id}#0", "_score": 1.0, "_source": {
        "doc_id": doc_id, "source": source, "file_number": file_number, "title": title, "date": None,
    }}


def test_at_most_two_inspections_per_facility_in_order():
    hits = [
        _hit("violations:A:1", "violations", "A"),
        _hit("violations:A:2", "violations", "A"),
        _hit("legistar:1", "legistar", "0001-2025"),
        _hit("violations:A:3", "violations", "A"),
        _hit("violations:B:1", "violations", "B"),
        _hit("legistar:2", "legistar", "0001-2025"),  # other sources are never capped
    ]
    kept = [h["_source"]["doc_id"] for h in cap_per_premises(hits)]
    assert kept == ["violations:A:1", "violations:A:2", "legistar:1", "violations:B:1", "legistar:2"]


class _PinES:
    """Answers the address pin's one search with a restaurant's inspections
    ahead of the rezoning at the same address."""

    def __init__(self, hits):
        self.hits = hits
        self.size = None

    def search(self, **kwargs):
        self.size = kwargs["size"]
        return {"hits": {"hits": self.hits[: kwargs["size"]]}}


def test_address_pin_does_not_fill_with_one_restaurants_inspections():
    hits = [_hit(f"violations:R:{i}", "violations", "R") for i in range(8)]
    hits.append(_hit("legistar:rezoning", "legistar", "1234-2025"))
    es = _PinES(hits)
    pinned = query.exact_address_matches(es, "idx", "anything happening at 1126 n high st", size=5)
    assert es.size > 5  # over-fetched, so the rezoning is still in reach
    assert [h["_source"]["doc_id"] for h in pinned] == ["violations:R:0", "violations:R:1", "legistar:rezoning"]


def _capture_retrieval_filters(monkeypatch):
    seen = {}
    monkeypatch.setattr(esindex, "_bm25_search", lambda es, q, ix, n, filters: seen.setdefault("bm25", filters) and [])
    monkeypatch.setattr(esindex, "_knn_search", lambda es, v, ix, n, filters: seen.setdefault("knn", filters) and [])
    monkeypatch.setattr(esindex, "exact_identifier_matches", lambda *a, **k: [])
    monkeypatch.setattr(esindex, "exact_address_matches",
                        lambda es, ix, q, filters: seen.setdefault("pin", filters) and [])
    return seen


def _premises_excluded(filters):
    return any(
        f.get("bool", {}).get("must_not") == [{"terms": {"source": sorted(esindex.PREMISES_SOURCES)}}]
        for f in filters
    )


def test_address_questions_keep_premises_out_of_retrieval_but_not_the_pin(monkeypatch):
    seen = _capture_retrieval_filters(monkeypatch)
    base = [{"term": {"tier": "official"}}]
    esindex._fused_ranking(None, "anything happening at 898 3rd street", [0.1], "idx", 30, base,
                           ("bm25", "knn"), 365.0)
    assert "violations" in esindex.PREMISES_SOURCES
    assert _premises_excluded(seen["bm25"]) and _premises_excluded(seen["knn"])
    assert seen["pin"] == base  # the pin is how a premises record at THAT address gets in


def test_other_questions_search_premises_records_normally(monkeypatch):
    seen = _capture_retrieval_filters(monkeypatch)
    base = [{"term": {"tier": "official"}}]
    esindex._fused_ranking(None, "Which restaurants were cited for pests?", [0.1], "idx", 30, base,
                           ("bm25", "knn"), 365.0)
    assert not _premises_excluded(seen["bm25"]) and not _premises_excluded(seen["knn"])


class _VectorES:
    def __init__(self, count, hits):
        self._count, self._hits, self.body = count, hits, None

    def count(self, index):
        return {"count": self._count}

    def search(self, **kwargs):
        self.body = kwargs
        return {"hits": {"hits": [dict(h) for h in self._hits]}}


def test_vector_search_is_exact_below_the_size_threshold(monkeypatch):
    monkeypatch.setattr(esindex, "_CHUNK_COUNTS", {})
    es = _VectorES(63_194, [{"_id": "a", "_score": 1.75, "_source": {}}])
    [hit] = esindex._knn_search(es, [0.1, 0.2], "idx", 30, [{"term": {"tier": "official"}}])
    assert "script_score" in es.body["query"] and "knn" not in es.body
    assert es.body["query"]["script_score"]["query"] == {"bool": {"filter": [{"term": {"tier": "official"}}]}}
    assert abs(hit["_similarity"] - 0.75) < 1e-9  # score is cosine + 1


def test_vector_search_is_approximate_above_it_with_the_same_similarity_scale(monkeypatch):
    monkeypatch.setattr(esindex, "_CHUNK_COUNTS", {})
    es = _VectorES(esindex.EXACT_KNN_MAX_CHUNKS + 1, [{"_id": "a", "_score": 0.875, "_source": {}}])
    [hit] = esindex._knn_search(es, [0.1, 0.2], "idx", 30, [])
    assert "knn" in es.body
    assert abs(hit["_similarity"] - 0.75) < 1e-9  # kNN reports (1 + cosine) / 2


def test_health_intent_is_read_from_the_question():
    from cite.query import wants_health_records

    assert wants_health_records("Which restaurants were cited for mouse droppings?")
    assert wants_health_records("Did the health department find problems at 1126 N High St?")
    assert wants_health_records("Is that taco truck clean?")
    assert not wants_health_records("How far does a bar have to be from a school?")
    assert not wants_health_records("Can a coffee shop open in a UGN-2 district?")


def test_inspections_get_two_slots_when_the_question_is_not_about_health(monkeypatch):
    import numpy as np

    class _Emb:
        model_name, dimensions = "ollama:nomic-embed-text", 2

        def encode_query(self, texts):
            return np.ones((len(texts), 2), dtype=np.float32)

    ranked = [_hit(f"violations:F{i}:1", "violations", f"F{i}") for i in range(4)]
    ranked.append(_hit("zoning_code:3356.07", "zoning_code", "3356.07"))
    for h in ranked:
        h["_source"]["tier"], h["_similarity"] = "official", 0.8

    monkeypatch.setattr(esindex, "understand", lambda *a, **k: {})
    monkeypatch.setattr(esindex, "_fused_ranking", lambda *a, **k: [dict(h) for h in ranked])
    unasked = esindex.hybrid_search(None, "How far does a bar have to be from a school?", _Emb(),
                                    k=5, tiers=["official"])
    asked = esindex.hybrid_search(None, "Which bars had health violations?", _Emb(), k=5, tiers=["official"])
    assert [h["_source"]["source"] for h in unasked].count("violations") == 2
    assert unasked[-1]["_source"]["doc_id"] == "zoning_code:3356.07"
    assert [h["_source"]["source"] for h in asked].count("violations") == 4


def test_a_code_sections_second_chunk_is_folded_into_its_first(monkeypatch):
    def chunk(doc_id, source, index, body):
        title = f"Title of {doc_id}"
        h = _hit(doc_id, source, title=title)
        h["_id"] = f"{doc_id}#{index}"
        h["_source"].update(chunk_index=index, text=f"{title}\n\n{body}")
        return h

    lexical = [
        chunk("zoning_code:E.20.100", "zoning_code", 14, "Adult Entertainment row."),
        chunk("zoning_code:E.20.100", "zoning_code", 12, "Eating and Drinking row."),
        chunk("legistar:1", "legistar", 0, "An ordinance."),
        chunk("legistar:1", "legistar", 1, "More of the ordinance."),
    ]
    monkeypatch.setattr(esindex, "_bm25_search", lambda *a: [dict(h, _source=dict(h["_source"])) for h in lexical])
    monkeypatch.setattr(esindex, "_knn_search", lambda *a: [])
    monkeypatch.setattr(esindex, "exact_identifier_matches", lambda *a, **k: [])
    monkeypatch.setattr(esindex, "exact_address_matches", lambda *a, **k: [])
    hits = esindex._fused_ranking(None, "Can I open a bar?", None, "idx", 30, [], ("bm25",), 0.0)
    assert [h["_source"]["doc_id"] for h in hits] == ["zoning_code:E.20.100", "legistar:1"]
    # One citation, both passages, in document order, the title once.
    assert hits[0]["_source"]["text"] == (
        "Title of zoning_code:E.20.100\n\nEating and Drinking row.\n\n[...]\n\nAdult Entertainment row.")
    # Ordinances are still one chunk each.
    assert hits[1]["_source"]["text"] == "Title of legistar:1\n\nAn ordinance."
