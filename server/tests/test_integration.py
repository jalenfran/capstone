"""End-to-end tests against a live Elasticsearch.

These are skipped automatically when ES is not running, so `pytest` stays green
for a teammate who has not started Docker yet. Run the full thing with:

    make up && make ingest && make test
"""

from __future__ import annotations

import pytest

from cite.chunking import chunk_document
from cite.config import settings
from cite.embeddings import get_embedder
from cite.esindex import create_index, hybrid_search, index_chunks, make_client
from cite.llm import ExtractiveLLM
from cite.rag import answer_question, build_prompt
from cite.sources.base import SourceDocument

TEST_INDEX = "columbus_docs_test"


@pytest.fixture(scope="module")
def es():
    client = make_client(settings.es_url)
    try:
        if not client.ping():
            pytest.skip("Elasticsearch not running (make up)")
    except Exception:
        pytest.skip("Elasticsearch not reachable (make up)")
    return client


@pytest.fixture(scope="module")
def embedder():
    return get_embedder(settings.embedder)


@pytest.fixture(scope="module")
def seeded(es, embedder):
    """A tiny two-tier corpus: one ordinance, one (synthetic) Reddit thread.

    The Reddit document is written by hand rather than fetched, because Reddit
    requires credentials (see src/cite/sources/reddit.py). It exists so the
    tier-weighting behaviour is testable by anyone, credentials or not.
    """
    docs = [
        SourceDocument(
            doc_id="legistar:matter:test1",
            tier="official",
            source="legistar",
            title="Rezoning #Z24-070, 2618 BETHESDA AVE. (43219)",
            text=(
                "To rezone 2618 BETHESDA AVE. (43219), being 2.1 acres, From: R-2, "
                "Residential District, To: CPD, Commercial Planned Development District.\n\n"
                "..Explanation\n\nAPPLICANT: Example Development LLC. The applicant "
                "proposes a mixed-use building with ground-floor retail and 40 "
                "apartment units. Staff recommends approval."
            ),
            url="https://columbus.legistar.com/LegislationDetail.aspx?ID=133987",
            date="2025-06-03",
            body_name="Zoning Committee",
            status="Passed",
            file_number="1601-2025",
        ),
        SourceDocument(
            doc_id="reddit:post:test1",
            tier="community",
            source="reddit",
            title="Anyone know what they're building on Bethesda Ave?",
            text=(
                "Anyone know what they're building on Bethesda Ave?\n\n"
                "[comment, 30 upvotes] I heard the whole thing got cancelled and "
                "they're putting in a parking lot instead. Definitely not apartments."
            ),
            url="https://www.reddit.com/r/Columbus/comments/test1/",
            date="2025-06-10",
            body_name="r/Columbus",
        ),
    ]

    chunks = [c for d in docs for c in chunk_document(d)]
    create_index(es, embedder.dimensions, index=TEST_INDEX, recreate=True)
    index_chunks(es, chunks, embedder, index=TEST_INDEX)
    yield
    es.indices.delete(index=TEST_INDEX, ignore_unavailable=True)


# ----------------------------------------------------------------------
# Retrieval
# ----------------------------------------------------------------------

def test_exact_address_is_retrieved(es, embedder, seeded):
    """BM25's job: rare literal tokens like a street address."""
    hits = hybrid_search(es, "2618 BETHESDA AVE", embedder, index=TEST_INDEX, k=5)
    assert hits
    assert any("BETHESDA" in h["_source"]["title"].upper() for h in hits)


def test_file_number_is_retrieved(es, embedder, seeded):
    hits = hybrid_search(es, "1601-2025", embedder, index=TEST_INDEX, k=5)
    assert any(h["_source"].get("file_number") == "1601-2025" for h in hits)


def test_semantic_paraphrase_is_retrieved(es, embedder, seeded):
    """kNN's job: the ordinance says 'apartment units', user says 'housing'."""
    hits = hybrid_search(es, "new housing being built", embedder, index=TEST_INDEX, k=5)
    assert hits


def test_hybrid_fusion_uses_both_retrievers(es, embedder, seeded):
    hits = hybrid_search(es, "apartments on Bethesda", embedder, index=TEST_INDEX, k=5)
    seen = set()
    for hit in hits:
        seen.update(hit.get("_ranks", {}).keys())
    assert seen == {"bm25", "knn"}, f"expected both retrievers to contribute, got {seen}"


def test_results_are_deduplicated_by_document(es, embedder, seeded):
    hits = hybrid_search(es, "rezoning apartments retail", embedder, index=TEST_INDEX, k=6)
    doc_ids = [h["_source"]["doc_id"] for h in hits]
    assert len(doc_ids) == len(set(doc_ids))


def test_tier_filter_excludes_the_other_tier(es, embedder, seeded):
    official = hybrid_search(es, "Bethesda", embedder, index=TEST_INDEX, k=5, tiers=["official"])
    assert official and all(h["_source"]["tier"] == "official" for h in official)

    # Floor disabled: this pins tier filtering, not the similarity floor, and a
    # one-word query sits below nomic's calibrated floor.
    community = hybrid_search(es, "Bethesda", embedder, index=TEST_INDEX, k=5, tiers=["community"],
                              min_community_similarity=-1.0)
    assert community and all(h["_source"]["tier"] == "community" for h in community)


def test_official_outranks_community_by_default(es, embedder, seeded):
    """The core context-weighting guarantee.

    Both documents are about Bethesda Ave and they disagree. The legal record
    must come first, or the bot would tell a resident their block is becoming a
    parking lot because a Redditor said so.
    """
    hits = hybrid_search(es, "what is happening on Bethesda Ave", embedder, index=TEST_INDEX, k=5)
    assert hits[0]["_source"]["tier"] == "official"


def test_zero_community_share_returns_no_community(es, embedder, seeded):
    """REGRESSION: with a score multiplier, weight 0 only sorted Reddit to the
    bottom, and it still filled every slot the official record could not."""
    hits = hybrid_search(
        es, "what is happening on Bethesda Ave", embedder, index=TEST_INDEX, k=5,
        community_share=0.0,
    )
    assert hits and all(h["_source"]["tier"] == "official" for h in hits)


def test_full_community_share_returns_only_community(es, embedder, seeded):
    hits = hybrid_search(
        es, "what is happening on Bethesda Ave", embedder, index=TEST_INDEX, k=5,
        community_share=1.0, min_community_similarity=-1.0,
    )
    assert hits and all(h["_source"]["tier"] == "community" for h in hits)


def test_off_topic_community_is_not_forced_in(es, embedder, seeded):
    """An impossible floor must empty the community tier rather than letting
    the thread in to fill its slots."""
    hits = hybrid_search(
        es, "what is happening on Bethesda Ave", embedder, index=TEST_INDEX, k=5,
        community_share=0.5, min_community_similarity=1.01,
    )
    assert hits and all(h["_source"]["tier"] == "official" for h in hits)


def test_naughty_query_does_not_break_search(es, embedder, seeded):
    """Hostile input must return cleanly, not 500."""
    for query in ["'; DROP TABLE users;--", "<script>alert(1)</script>", "�", "🏛️" * 50]:
        hits = hybrid_search(es, query, embedder, index=TEST_INDEX, k=3)
        assert isinstance(hits, list)


# ----------------------------------------------------------------------
# Prompt construction
# ----------------------------------------------------------------------

def test_prompt_separates_the_two_tiers(es, embedder, seeded):
    hits = hybrid_search(es, "Bethesda Ave", embedder, index=TEST_INDEX, k=6)
    prompt, citations = build_prompt("what is happening on Bethesda?", hits)

    assert "OFFICIAL RECORD" in prompt
    assert "COMMUNITY VOICES" in prompt
    # Official block must come first so the model reads it as the baseline.
    assert prompt.index("OFFICIAL RECORD") < prompt.index("COMMUNITY VOICES")
    # The question goes last, after the untrusted passages.
    assert prompt.rindex("USER QUESTION") > prompt.rindex("</passage>")
    assert all(c.url for c in citations)


def test_passages_are_fenced_as_data(es, embedder, seeded):
    hits = hybrid_search(es, "Bethesda", embedder, index=TEST_INDEX, k=3)
    prompt, _ = build_prompt("test", hits)
    assert prompt.count("<passage") == prompt.count("</passage>") == len(hits)


# ----------------------------------------------------------------------
# Full pipeline
# ----------------------------------------------------------------------

def test_answer_question_returns_cited_sources(es, embedder, seeded):
    answer = answer_question(
        "what was rezoned on Bethesda Ave?", es, embedder, ExtractiveLLM(), index=TEST_INDEX
    )
    assert answer.has_sources
    assert answer.official_count >= 1
    assert all(c.number > 0 for c in answer.citations)


@pytest.mark.parametrize("bad", [None, "", "   ", 12345, "<script>alert(1)</script>", "\x00\x00"])
def test_answer_question_never_raises_on_bad_input(es, embedder, seeded, bad):
    answer = answer_question(bad, es, embedder, ExtractiveLLM(), index=TEST_INDEX)
    assert isinstance(answer.text, str) and answer.text


def test_answer_question_survives_a_broken_llm(es, embedder, seeded):
    class ExplodingLLM:
        name = "exploding"

        def generate(self, system, user):
            raise RuntimeError("provider is down")

    answer = answer_question("Bethesda Ave", es, embedder, ExplodingLLM(), index=TEST_INDEX)
    assert answer.has_sources                      # sources still shown
    assert "failed" in answer.text.lower()
    assert any("generation error" in w for w in answer.warnings)


# ----------------------------------------------------------------------
# Mapping regressions
# ----------------------------------------------------------------------

def test_regression_file_number_is_findable_inside_a_natural_question(es, embedder, seeded):
    """REGRESSION: `file_number` was mapped as a bare `keyword`, so multi_match
    compared the WHOLE query string against the keyword value. A bare
    "1601-2025" matched, but "What is ordinance 1601-2025 about?" matched
    nothing, and the file_number^3 boost was silently dead weight. Measured
    Recall@5 for file-number lookups was 0.062 -- the worst category in the
    eval -- and rose to 1.000 once an analyzed `.text` sub-field was added.
    """
    hits = hybrid_search(
        es, "What is ordinance 1601-2025 about?", embedder, index=TEST_INDEX, k=5
    )
    assert hits, "a natural question containing a file number must return results"
    assert any(h["_source"].get("file_number") == "1601-2025" for h in hits)


def test_file_number_keyword_subfield_still_supports_exact_filtering(es, embedder, seeded):
    """The `.text` sub-field must not cost us exact term filtering."""
    resp = es.search(
        index=TEST_INDEX,
        size=5,
        query={"term": {"file_number": "1601-2025"}},
        _source=["file_number"],
    )
    assert resp["hits"]["total"]["value"] > 0


# ----------------------------------------------------------------------
# Exact identifiers and fusion weights
# ----------------------------------------------------------------------

def test_named_file_number_is_pinned_first(es, embedder, seeded):
    """REGRESSION: BM25 ranked the named ordinance #1, but unweighted RRF let
    documents ranked ~15th by BOTH retrievers outscore it (1/75 + 1/71 > 1/61).
    Hybrid Recall@5 on file-number questions was 0.867 against BM25's 1.000.
    """
    hits = hybrid_search(
        es, "What is ordinance 1601-2025 about?", embedder, index=TEST_INDEX, k=5
    )
    assert hits[0]["_source"]["file_number"] == "1601-2025"
    assert hits[0]["_ranks"] == {"exact": 1}


def test_pinning_rescues_knn_only_retrieval(es, embedder, seeded):
    """Vector search alone cannot match a literal number; the lookup can."""
    hits = hybrid_search(
        es, "What is ordinance 1601-2025 about?", embedder, index=TEST_INDEX, k=5,
        retrievers=("knn",),
    )
    assert hits[0]["_source"]["file_number"] == "1601-2025"


def test_number_shaped_words_that_match_nothing_pin_nothing(es, embedder, seeded):
    hits = hybrid_search(
        es, "what happened on Bethesda in 2025-2026?", embedder, index=TEST_INDEX, k=5
    )
    assert all("exact" not in h["_ranks"] for h in hits)


def test_pinning_can_be_disabled_for_ablation(es, embedder, seeded):
    hits = hybrid_search(
        es, "What is ordinance 1601-2025 about?", embedder, index=TEST_INDEX, k=5,
        pin_identifiers=False,
    )
    assert all("exact" not in h["_ranks"] for h in hits)


def test_named_address_is_pinned_even_for_knn_only(es, embedder, seeded):
    """An address typed the way residents type it -- lowercase, no
    directional, street type spelled out -- pins the record that carries it."""
    hits = hybrid_search(
        es, "did the city approve something at 2618 bethesda avenue?", embedder,
        index=TEST_INDEX, k=5, retrievers=("knn",),
    )
    assert hits[0]["_source"]["doc_id"] == "legistar:matter:test1"
    assert hits[0]["_ranks"] == {"exact": 1}


def test_address_without_a_matching_record_pins_nothing(es, embedder, seeded):
    hits = hybrid_search(es, "what is at 9999 bethesda ave?", embedder, index=TEST_INDEX, k=5)
    assert all("exact" not in h["_ranks"] for h in hits)


def test_rrf_weights_are_applied(es, embedder, seeded):
    """The module docstring promised weight_L / (RRF_K + rank); before the
    weights were wired in, every list implicitly counted 1.0."""
    hits = hybrid_search(
        es, "apartments on Bethesda", embedder, index=TEST_INDEX, k=5,
        rrf_weights={"bm25": 1.0, "knn": 0.0},
    )
    for hit in hits:
        rank = hit["_ranks"].get("bm25")
        expected = 1.0 / (60 + rank) if rank else 0.0
        assert hit["_rrf_score"] == pytest.approx(expected)


def test_month_in_question_becomes_a_date_filter(es, embedder, seeded):
    """The seeded ordinance is dated 2025-06-03, so a June 2025 filter keeps it."""
    june = hybrid_search(es, "What was rezoned in June 2025?", embedder, index=TEST_INDEX, k=5,
                         tiers=["official"])
    assert any(h["_source"]["doc_id"] == "legistar:matter:test1" for h in june)


def test_date_filter_that_matches_nothing_is_ignored(es, embedder, seeded):
    """Validated like districts: a range with no documents must not empty the results."""
    hits = hybrid_search(es, "What was rezoned on Bethesda in March 2019?", embedder,
                         index=TEST_INDEX, k=5, tiers=["official"])
    assert hits
