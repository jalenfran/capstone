"""Raw store tests.

The store exists so that fetching (slow, rate-limited, non-reproducible) is
separable from indexing (fast, local, deterministic). These tests pin the
properties that make that separation trustworthy: appends survive, re-fetching
updates rather than duplicates, and a corrupt line costs one document rather
than the corpus.
"""

from __future__ import annotations

import json

import pytest

from cite.sources.base import SourceDocument
from cite.store import RawStore


def make_doc(doc_id: str = "legistar:matter:1", **kwargs) -> SourceDocument:
    defaults = dict(
        doc_id=doc_id,
        tier="official",
        source="legistar",
        title="Rezoning #Z24-070, 2618 BETHESDA AVE",
        text="To rezone 2618 BETHESDA AVE From: R-2 To: CPD. " * 4,
        url="https://columbus.legistar.com/Gateway.aspx?M=L&ID=1",
        date="2025-06-03",
        body_name="Zoning Committee",
        status="Passed",
        file_number="1601-2025",
    )
    defaults.update(kwargs)
    return SourceDocument(**defaults)


@pytest.fixture
def store(tmp_path):
    return RawStore(tmp_path / "raw")


# ----------------------------------------------------------------------
# Round trip
# ----------------------------------------------------------------------

def test_write_then_load_round_trips(store):
    original = make_doc(attributes={"to_district": "CPD"})
    assert store.write([original], "legistar") == 1

    loaded = store.load("legistar")
    assert len(loaded) == 1
    assert loaded[0] == original          # dataclass equality: every field survived
    assert loaded[0].attributes == {"to_district": "CPD"}


def test_load_of_missing_source_is_empty_not_an_error(store):
    assert store.load("nope") == []
    assert store.doc_ids("nope") == set()
    assert store.sources() == []


def test_write_creates_the_directory(store):
    store.write([make_doc()], "legistar")
    assert store.path_for("legistar").is_file()


def test_sources_lists_what_is_stored(store):
    store.write([make_doc()], "legistar")
    store.write([make_doc("reddit:post:a", source="reddit", tier="community")], "reddit")
    assert store.sources() == ["legistar", "reddit"]


# ----------------------------------------------------------------------
# Append semantics
# ----------------------------------------------------------------------

def test_appends_accumulate_across_calls(store):
    store.write([make_doc("a")], "legistar")
    store.write([make_doc("b")], "legistar")
    assert {d.doc_id for d in store.load("legistar")} == {"a", "b"}


def test_refetching_updates_rather_than_duplicating(store):
    """Last write wins: a re-fetch corrects a document instead of doubling it."""
    store.write([make_doc("a", title="old title")], "legistar")
    store.write([make_doc("a", title="new title")], "legistar")

    loaded = store.load("legistar")
    assert len(loaded) == 1
    assert loaded[0].title == "new title"


def test_doc_ids_lets_a_fetch_skip_what_it_has(store):
    store.write([make_doc("a"), make_doc("b")], "legistar")
    assert store.doc_ids("legistar") == {"a", "b"}


# ----------------------------------------------------------------------
# Robustness
# ----------------------------------------------------------------------

def test_a_corrupt_line_costs_one_document_not_the_corpus(store):
    """An interrupted or truncated write must not make the file unreadable."""
    store.write([make_doc("a")], "legistar")
    with store.path_for("legistar").open("a") as handle:
        handle.write("{ this is not json\n")
    store.write([make_doc("b")], "legistar")

    loaded = store.load("legistar")
    assert {d.doc_id for d in loaded} == {"a", "b"}


def test_blank_lines_are_ignored(store):
    store.write([make_doc("a")], "legistar")
    with store.path_for("legistar").open("a") as handle:
        handle.write("\n\n   \n")
    assert len(store.load("legistar")) == 1


def test_line_missing_doc_id_is_skipped(store):
    store.write([make_doc("a")], "legistar")
    with store.path_for("legistar").open("a") as handle:
        handle.write(json.dumps({"title": "no doc_id here"}) + "\n")
    assert len(store.load("legistar")) == 1


def test_unicode_survives_the_round_trip(store):
    doc = make_doc(text="rezoned 10.98± acres — naïve café 🏛️ " * 5)
    store.write([doc], "legistar")
    assert store.load("legistar")[0].text == doc.text


# ----------------------------------------------------------------------
# Compaction
# ----------------------------------------------------------------------

def test_compact_drops_superseded_lines(store):
    for i in range(4):
        store.write([make_doc("a", title=f"v{i}")], "legistar")
    before, after = store.compact("legistar")
    assert (before, after) == (4, 1)

    loaded = store.load("legistar")
    assert len(loaded) == 1 and loaded[0].title == "v3"


def test_compact_of_missing_source_is_a_noop(store):
    assert store.compact("nope") == (0, 0)


# ----------------------------------------------------------------------
# Stats
# ----------------------------------------------------------------------

def test_stats_distinguishes_documents_from_lines(store):
    store.write([make_doc("a"), make_doc("b")], "legistar")
    store.write([make_doc("a", title="updated")], "legistar")

    stats = store.stats()["legistar"]
    assert stats["documents"] == 2   # deduplicated
    assert stats["lines"] == 3       # append-only history
    assert stats["bytes"] > 0


def test_load_all_spans_sources(store):
    store.write([make_doc("a")], "legistar")
    store.write([make_doc("r", source="reddit", tier="community")], "reddit")
    assert {d.doc_id for d in store.load_all()} == {"a", "r"}
    assert {d.doc_id for d in store.load_all(["reddit"])} == {"r"}
