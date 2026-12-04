"""Chunking tests. The regression at the bottom is the important one."""

from __future__ import annotations

from cite.chunking import MIN_CHARS, TARGET_CHARS, chunk_document
from cite.sources.base import SourceDocument


def make_doc(text: str, title: str = "Rezoning Z24-070, 2618 BETHESDA AVE") -> SourceDocument:
    return SourceDocument(
        doc_id="legistar:matter:1",
        tier="official",
        source="legistar",
        title=title,
        text=text,
        url="https://example.test/1",
        date="2025-06-03",
        body_name="Zoning Committee",
        status="Passed",
        file_number="1601-2025",
    )


def test_short_document_makes_one_chunk():
    chunks = chunk_document(make_doc("A short ordinance about a fence variance on Main Street."))
    assert len(chunks) == 1
    assert chunks[0].chunk_id == "legistar:matter:1#0"


def test_chunks_carry_parent_metadata_for_citation():
    chunk = chunk_document(make_doc("Some ordinance text about zoning on Bethesda."))[0]
    assert chunk.file_number == "1601-2025"
    assert chunk.status == "Passed"
    assert chunk.url == "https://example.test/1"
    assert chunk.tier == "official"


def test_every_chunk_is_prefixed_with_the_title():
    """A mid-ordinance chunk otherwise never names the street it is about."""
    doc = make_doc("..Body\n\n" + ("WHEREAS the applicant requests relief. " * 200))
    for chunk in chunk_document(doc):
        assert chunk.text.startswith(doc.title)


def test_legistar_sections_are_split_apart():
    doc = make_doc(
        "To rezone 2618 BETHESDA AVE From: R-2 To: CPD.\n\n"
        "..Explanation\n\nAPPLICANT: Foo LLC. Staff recommends approval.\n\n"
        "..Body\n\nWHEREAS the council finds it appropriate."
    )
    sections = {c.section for c in chunk_document(doc)}
    assert {"Title", "Explanation", "Body"} <= sections


def test_long_section_is_windowed_with_overlap():
    doc = make_doc("..Body\n\n" + ("sentence about parking requirements. " * 300))
    chunks = chunk_document(doc)
    assert len(chunks) > 1
    # Windows should be near the target, never wildly over it.
    for chunk in chunks:
        assert len(chunk.text) <= TARGET_CHARS + len(doc.title) + 200


def test_chunk_ids_are_unique_and_deterministic():
    doc = make_doc("..Body\n\n" + ("legal text. " * 400))
    first = [c.chunk_id for c in chunk_document(doc)]
    second = [c.chunk_id for c in chunk_document(doc)]
    assert first == second               # deterministic -> re-ingest updates in place
    assert len(set(first)) == len(first)  # unique


def test_regression_short_title_preamble_is_not_dropped():
    """REGRESSION: the ..Title preamble is the most answerable text in a
    rezoning ordinance -- it holds the address AND the From:/To: districts.
    An earlier version dropped it when it fell under MIN_CHARS, and the bot
    could not answer 'what was 2618 Bethesda rezoned to?'.
    """
    short_title = "To rezone 2618 BETHESDA AVE From: R-2 To: CPD."
    assert len(short_title) < MIN_CHARS  # the condition that caused the bug
    doc = make_doc(f"{short_title}\n\n..Explanation\n\n" + ("detail. " * 100))
    chunks = chunk_document(doc)
    assert any("From: R-2 To: CPD" in c.text for c in chunks)
    assert any(c.section == "Title" for c in chunks)


def test_empty_document_produces_no_chunks():
    assert chunk_document(make_doc("")) == []


def test_windows_start_at_a_line_or_sentence_break():
    """REGRESSION: the next window began a fixed 200 characters back from the
    previous end, mid-word. 3312.49's restaurant row ended up split, and the
    chunk retrieval picked held only "q ft; bicycle parking required." of it."""
    rows = "\n".join(
        f"Use number {i} (Retail): minimum 1 space per {i * 25} sq ft; maximum no maximum; bicycle parking required."
        for i in range(60)
    )
    doc = make_doc("..Body\n\n" + rows)
    chunks = chunk_document(doc)
    assert len(chunks) > 2
    for chunk in chunks:
        body = chunk.text.split("\n\n", 1)[1]  # drop the title prefix
        assert body.startswith("Use number "), body[:40]
