"""Place names extracted from the official records to steer the Reddit fetch."""

from __future__ import annotations

from cite.sources.base import SourceDocument
from cite.sources.entities import neighborhoods, place_searches, streets


def legistar(text: str, title: str = "Rezoning", n: int = 0) -> SourceDocument:
    return SourceDocument(
        doc_id=f"legistar:matter:{n}", tier="official", source="legistar",
        title=title, text=text,
    )


def permit(address: str, n: int = 0) -> SourceDocument:
    return SourceDocument(
        doc_id=f"permits:building:{n}", tier="official", source="permits",
        title=f"Building permit: new house, {address} (43207)", text="...",
        extra={"address": address},
    )


def test_neighborhoods_come_from_area_commission_recommendations():
    docs = [
        legistar("GERMAN VILLAGE COMMISSION RECOMMENDATION:  Approval.", n=1),
        legistar("German Village Commission Recommendation: Approval.", n=2),
        legistar("CLINTONVILLE AREA COMMISSION RECOMMENDATION: Approval.", n=3),
        legistar("CLINTONVILLE AREA COMMISSION RECOMMENDATION: Approval.", n=4),
    ]
    assert neighborhoods(docs) == ["German Village", "Clintonville"]


def test_neighborhoods_drop_non_places_and_compass_only_names():
    """'Development Commission' is not a place, and 'Northeast' alone matches
    every post about northeast Ohio."""
    text = (
        "DEVELOPMENT COMMISSION RECOMMENDATION: Approval. "
        "NORTHEAST AREA COMMISSION RECOMMENDATION: Approval. "
        "GREATER HILLTOP AREA COMMISSION RECOMMENDATION: Approval."
    )
    docs = [legistar(text, n=1), legistar(text, n=2)]
    assert neighborhoods(docs) == ["Hilltop"]


def test_neighborhood_spellings_merge_and_keep_the_spaced_form():
    docs = [
        legistar("COLUMBUS SOUTHSIDE AREA COMMISSION RECOMMENDATION: Approval.", n=1),
        legistar("COLUMBUS SOUTH SIDE AREA COMMISSION RECOMMENDATION: Approval.", n=2),
        legistar("MILO-GROGAN AREA COMMISSION RECOMMENDATION: Approval.", n=3),
        legistar("MILO-GROGAN AREA COMMISSION RECOMMENDATION: Approval.", n=4),
    ]
    assert neighborhoods(docs) == ["South Side", "Milo-Grogan"]


def test_streets_need_two_sources_so_subdivisions_drop_out():
    """A subdivision street fills the permit data (one plat, forty houses) but
    never reaches council; an arterial shows up in both."""
    docs = [permit(f"{100 + i} BELLA WOODS AVE", n=i) for i in range(10)]
    docs += [permit(f"{500 + i} PARSONS AVE", n=20 + i) for i in range(5)]
    docs += [legistar("...", title="To rezone 1200 S. PARSONS AVE. (43206)", n=99)]
    assert streets(docs) == ["Parsons Ave"]


def test_streets_normalize_directionals_and_types():
    docs = [permit(f"{i} E LIVINGSTON AVENUE", n=i) for i in range(5)]
    docs += [legistar("...", title="Council Variance, 66 W. LIVINGSTON AVE. (43206)", n=99)]
    assert streets(docs) == ["Livingston Ave"]


def test_numbered_streets_are_too_generic_to_search():
    docs = [permit(f"{i} S 3RD ST", n=i) for i in range(5)]
    docs += [legistar("...", title="Council Variance, 533 S. 3RD ST. (43215)", n=99)]
    assert streets(docs) == []


def test_place_searches_dedupe_a_commission_named_for_a_street():
    text = "LIVINGSTON AVENUE AREA COMMISSION RECOMMENDATION: Approval."
    docs = [legistar(text, title="To rezone 10 LIVINGSTON AVE. (43205)", n=i) for i in range(2)]
    docs += [permit(f"{i} E LIVINGSTON AVE", n=10 + i) for i in range(5)]
    assert place_searches(docs) == ["Livingston Avenue"]


def test_community_documents_are_ignored():
    docs = [
        SourceDocument(
            doc_id=f"reddit:post:{i}", tier="community", source="reddit",
            title="Traffic on 100 PARSONS AVE", text="GERMAN VILLAGE COMMISSION RECOMMENDATION",
        )
        for i in range(10)
    ]
    assert place_searches(docs) == []


def test_streets_normalize_spelled_out_directionals():
    """"North High St" and "N High St" are one corridor, not two.

    _DIRECTIONALS held only the single letters, so the long form kept its
    directional and became a separate street -- siphoning records off the
    arterial's count and usually falling below min_records itself.
    """
    docs = [permit(f"{i} NORTH FOURTH STREET", n=i) for i in range(3)]
    docs += [permit(f"{i} N FOURTH ST", n=100 + i) for i in range(2)]
    docs += [legistar("...", title="Council Variance, 66 SOUTH FOURTH ST. (43215)", n=99)]

    # Six records on one corridor, not four on "Fourth St" and two on a
    # phantom "North Fourth St" that never clears min_records.
    assert streets(docs) == ["Fourth St"]
