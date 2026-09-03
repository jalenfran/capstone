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
