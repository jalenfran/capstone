"""Source normalization tests. These run offline against captured API shapes."""

from __future__ import annotations

from cite.sources.coldata import case_to_document
from cite.sources.legistar import matter_to_document
from cite.sources.reddit import post_to_document

# A real (trimmed) response shape from webapi.legistar.com/v1/columbus/matters
MATTER = {
    "MatterId": 133987,
    "MatterFile": "1601-2025",
    "MatterName": "Rezoning #Z24-070, 2618 BETHESDA AVE. (43219)",
    "MatterTitle": "To rezone 2618 BETHESDA AVE. (43219), being 2.1± acres, From: R-2 To: CPD.",
    "MatterBodyName": "Zoning Committee",
    "MatterStatusName": "Passed",
    "MatterIntroDate": "2025-06-03T00:00:00",
    "MatterPassedDate": "2025-06-09T00:00:00",
    "MatterTypeName": "Ordinance",
}


def test_legistar_matter_becomes_official_document():
    doc = matter_to_document(MATTER, "..Explanation\n\nAPPLICANT: Someone. " + "detail. " * 40)
    assert doc is not None
    assert doc.tier == "official"
    assert doc.source == "legistar"
    assert doc.doc_id == "legistar:matter:133987"
    assert doc.date == "2025-06-03"          # T00:00:00 stripped
    assert doc.status == "Passed"
    assert "133987" in doc.url               # citation must be verifiable


def test_legistar_long_title_is_kept_even_without_full_text():
    """Fallback path: the long title alone is a dense, answerable summary."""
    doc = matter_to_document(MATTER, "")
    assert doc is not None
    assert "From: R-2 To: CPD" in doc.text


def test_legistar_skips_documents_with_no_prose():
    """Procedural stubs would be citation-less noise in the index."""
    assert matter_to_document({"MatterId": 1, "MatterName": "x"}, "") is None
    assert matter_to_document({}, "long text " * 50) is None


CASE = {
    "B1_ALT_ID": "24440-00002",
    "SITE_ADDRESS": "2548 INDIANOLA AVE",
    "B1_PER_TYPE": "Housing Code Inspection",
    "B1_PER_SUB_TYPE": "Structure",
    "B1_APPL_STATUS": "Closed",
    "B1_FILE_DD": 1704067200000,  # epoch MILLISECONDS, per ArcGIS
    "INSP_1ST_RESULT": "Issue Notice",
    "INSP_LAST_RESULT": "In Compliance",
    "INSP_LAST_DATE": 1710000000000,
}


def test_coldata_case_renders_as_prose():
    doc = case_to_document(CASE)
    assert doc is not None
    assert doc.tier == "official"
    assert "2548 INDIANOLA AVE" in doc.text
    assert "In Compliance" in doc.text
    assert doc.date == "2024-01-01"  # ms -> ISO date


def test_coldata_skips_rows_without_an_address():
    assert case_to_document({"B1_ALT_ID": "x"}) is None


POST = {
    "id": "abc123",
    "title": "What is going on with the giant dirt lot on Lane Avenue?",
    "selftext": "Drove past today and it is still just mud. Anyone know the plan?",
    "permalink": "/r/Columbus/comments/abc123/",
    "created_utc": 1717372800,
    "subreddit": "Columbus",
    "score": 42,
}


def test_reddit_post_is_community_tier():
    doc = post_to_document(POST, [{"body": "It is going to be student housing, six floors.", "score": 12}])
    assert doc is not None
    assert doc.tier == "community"      # the whole point of this source
    assert doc.source == "reddit"
    assert "student housing" in doc.text
    assert "12 upvotes" in doc.text


def test_reddit_drops_deleted_and_trivial_comments():
    doc = post_to_document(POST, [{"body": "[deleted]"}, {"body": "lol"}, {"body": "this"}])
    assert doc is not None
    assert "[deleted]" not in doc.text
    assert "lol" not in doc.text


def test_reddit_skips_empty_posts():
    assert post_to_document({"id": "x", "title": "hi"}, []) is None


def test_regression_long_title_is_not_duplicated_into_the_body():
    """REGRESSION: every ordinance was indexed with TWO byte-identical 'Title'
    chunks. We prepend `MatterTitle` as a preamble, but the ordinance body
    already contains its own `..Title` section holding the same paragraph. That
    was ~14% index bloat, and it let the single most retrievable line in the
    document compete against a copy of itself during rank fusion.
    """
    body = (
        "..Explanation\n\nAPPLICANT: Someone. " + "detail. " * 30 + "\n\n"
        "..Title\n\n" + MATTER["MatterTitle"] + "\n\n"
        "..Body\n\nWHEREAS the council finds it appropriate."
    )
    doc = matter_to_document(MATTER, body)
    assert doc is not None
    assert doc.text.count(MATTER["MatterTitle"]) == 1

    from cite.chunking import chunk_document

    title_chunks = [c for c in chunk_document(doc) if c.section == "Title"]
    assert len(title_chunks) == 1, f"expected one Title chunk, got {len(title_chunks)}"


def test_long_title_still_prepended_when_body_has_no_title_section():
    """The fallback must survive: some matters have prose with no ..Title."""
    doc = matter_to_document(MATTER, "..Explanation\n\nSome explanation text here. " * 5)
    assert doc is not None
    assert MATTER["MatterTitle"] in doc.text


def test_regression_citation_url_uses_the_gateway_form():
    """REGRESSION: every citation link in the UI rendered "Invalid parameters!".

    `LegislationDetail.aspx?ID=` expects Legistar's *InSite* id, which is a
    different number from the Web API's `MatterId`, plus a matching GUID that is
    also not the API's `MatterGuid`. `Gateway.aspx?M=L&ID=` accepts the API id
    and redirects to the right page.
    """
    doc = matter_to_document(MATTER, "..Explanation\n\n" + "detail. " * 40)
    assert doc is not None
    assert doc.url == "https://columbus.legistar.com/Gateway.aspx?M=L&ID=133987"
    assert "LegislationDetail" not in doc.url


# ----------------------------------------------------------------------
# Legistar action history and ingest quotas
# ----------------------------------------------------------------------

HISTORY = [
    {
        "MatterHistoryActionDate": "2025-06-09T18:30:00",
        "MatterHistoryActionName": "Approved",
        "MatterHistoryActionBodyName": "Zoning Committee",
        "MatterHistoryPassedFlagName": "Pass",
        "MatterHistoryMoverName": "Rob Dorans",
        "MatterHistorySeconderName": "Melissa Green",
    },
    {
        "MatterHistoryActionDate": "2025-06-03T17:00:00",
        "MatterHistoryActionName": "Read for the First Time",
        "MatterHistoryActionBodyName": "Columbus City Council",
    },
    {"MatterHistoryActionDate": "2025-06-12T12:01:00", "MatterHistoryActionName": "Attest",
     "MatterHistoryActionBodyName": "CITY CLERK"},
]


def test_history_renders_oldest_first_with_votes():
    from cite.sources.legistar import render_history

    lines = render_history(HISTORY).splitlines()
    assert lines == [
        "2025-06-03 Columbus City Council: Read for the First Time.",
        "2025-06-09 Zoning Committee: Approved (Pass). Moved by Rob Dorans, seconded by Melissa Green.",
    ]


def test_history_becomes_its_own_chunk():
    from cite.chunking import chunk_document

    doc = matter_to_document(MATTER, "..Explanation\n\n" + "detail. " * 40, HISTORY)
    assert doc is not None
    history_chunks = [c for c in chunk_document(doc) if c.section == "History"]
    assert len(history_chunks) == 1
    assert "Moved by Rob Dorans" in history_chunks[0].text
    # Every chunk carries its title, so "who moved the Bethesda rezoning?" can
    # match the address and the mover in the same chunk.
    assert "BETHESDA" in history_chunks[0].text


class FakeLegistar:
    def __init__(self, matters_by_body):
        self.matters_by_body = matters_by_body
        self.text_fetches: list[int] = []

    def fetch_matters(self, since, body_name, limit):
        return self.matters_by_body[body_name][:limit]

    def fetch_matter_text(self, matter_id):
        self.text_fetches.append(matter_id)
        return "..Explanation\n\n" + "detail. " * 20

    def fetch_matter_history(self, matter_id):
        return []


def _matters(start, n, body):
    return [dict(MATTER, MatterId=i, MatterBodyName=body) for i in range(start, start + n)]


def test_regression_limit_is_shared_across_bodies(monkeypatch):
    """REGRESSION: the per-body share was computed but never enforced, so the
    first body consumed the whole limit -- the shipped 400-document corpus was
    100% Zoning Committee and contained no other body at all."""
    from cite.sources import legistar

    fake = FakeLegistar({"A": _matters(0, 50, "A"), "B": _matters(100, 50, "B")})
    monkeypatch.setattr(legistar, "LegistarClient", lambda: fake)
    docs = list(legistar.ingest(limit=10, bodies=["A", "B"], progress=False))
    assert [d.body_name for d in docs].count("A") == 5
    assert [d.body_name for d in docs].count("B") == 5


def test_unused_quota_rolls_over_to_later_bodies(monkeypatch):
    from cite.sources import legistar

    fake = FakeLegistar({"A": _matters(0, 2, "A"), "B": _matters(100, 50, "B")})
    monkeypatch.setattr(legistar, "LegistarClient", lambda: fake)
    docs = list(legistar.ingest(limit=10, bodies=["A", "B"], progress=False))
    assert len(docs) == 10
    assert [d.body_name for d in docs].count("B") == 8


def test_known_matters_are_not_refetched(monkeypatch):
    from cite.sources import legistar

    fake = FakeLegistar({"A": _matters(0, 5, "A")})
    monkeypatch.setattr(legistar, "LegistarClient", lambda: fake)
    known = {"legistar:matter:0", "legistar:matter:1"}
    docs = list(legistar.ingest(limit=5, bodies=["A"], progress=False, skip_ids=known))
    assert [d.doc_id for d in docs] == [f"legistar:matter:{i}" for i in (2, 3, 4)]
    assert 0 not in fake.text_fetches and 1 not in fake.text_fetches


# ----------------------------------------------------------------------
# Building permits
# ----------------------------------------------------------------------

PERMIT = {
    "B1_ALT_ID": "NEWM2406308",
    "GENERAL_TYPE": "Multi Family - New Structure",
    "SITE_ADDRESS": "5242 HAWES ST",
    "B1_SITUS_ZIP": "43016",
    "PERMIT_STATUS": "Permit Issued",
    "APPLICANT_BUS_NAME": "DC Building Company",
    "APPLICANT_FULL_NAME": "A Private Person",
    "SQFT": 117878.0,
    "G3_VALUE_TTL": 10609020.0,
    "ISSUED_DT": 1737435600000,
    "VALUE_DESC": "Five or More Family Buildings",
    "UNITS": 128,
    "ACA_URL": "https://ca.columbus.gov/permits/x",
}


def test_permit_renders_as_citable_prose():
    from cite.sources.permits import permit_to_document

    doc = permit_to_document(PERMIT)
    assert doc is not None
    assert doc.tier == "official" and doc.source == "permits"
    assert "128 dwelling units" in doc.text
    assert "$10,609,020" in doc.text
    assert doc.attributes == {"permit_work": "new_structure", "zip": "43016"}
    assert doc.title == "Building permit: new multi-family building, 5242 HAWES ST (43016)"


def test_permit_never_indexes_a_private_name():
    from cite.sources.permits import OUT_FIELDS, permit_to_document

    assert "APPLICANT_FULL_NAME" not in OUT_FIELDS
    doc = permit_to_document(PERMIT)
    assert doc is not None
    assert "Private Person" not in doc.text and "Private Person" not in str(doc.to_dict())


def test_demolition_permit_is_tagged():
    from cite.sources.permits import permit_to_document

    doc = permit_to_document(dict(PERMIT, GENERAL_TYPE="Commercial - Demolition", UNITS=0))
    assert doc is not None
    assert doc.attributes["permit_work"] == "demolition"
    assert "demolition of a commercial building" in doc.text


def test_permit_without_an_address_is_skipped():
    from cite.sources.permits import permit_to_document

    assert permit_to_document(dict(PERMIT, SITE_ADDRESS="")) is None
