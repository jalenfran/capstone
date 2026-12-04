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


# A real (trimmed) clerk Communication: one matter, several permit notices.
COMMUNICATION = {
    "MatterId": 128866,
    "MatterFile": "C0001-2024",
    "MatterTypeName": "Communication",
    "MatterIntroDate": "2024-01-03T00:00:00",
    "MatterTitle": (
        "THE FOLLOWING COMMUNICATIONS WERE RECEIVED BY THE CITY CLERK'S OFFICE AS OF "
        "WEDNESDAY JANUARY 3, 2024 \r\n\r\n"
        "New Type: D5\r\nTo: Andon Enterprises LLC\r\nDBA Andons Pub\r\n"
        "5815 Karric Square Dr & Patio\r\nColumbus, OH 43016\r\nPermit #: 0197974\r\n\r\n"
        "New Type: D-3A, D-3\r\nTo: INTERNATIONAL DELICIOUS KITCHEN LLC\r\n"
        "International Delicious Kitchen LLC\r\n5763 Karl Rd\r\nColumbus, OH 43229\r\n"
        "Permit: 04147913-2\r\n\r\n"
        "Transfer Type: C2 C1\r\nTo: Akram Express Inc\r\n436 North Champion Ave\r\n"
        "Columbus, OH 43203\r\nFrom: Wahbi Express Inc\r\n436 N Champion Ave\r\n"
        "Columbus, OH 43203\r\nPermit: 100077761\r\n\r\n"
        "New Type: D3\r\nTo: Justins Cajun Creole LLC\r\nDBA Da Levee\r\nUnit C & Patio Only\r\n"
        "765 N High St\r\nColumbus, OH 43215\r\nPermit #: 4416950\r\n\r\n\r\n"
        "Advertise Date: 1/13/2024\r\nAgenda Date:  1/08/2024\r\nReturn Date: 1/18/2024"
    ),
}


def test_communication_splits_into_one_document_per_notice():
    from cite.sources.liquor import communication_to_documents

    docs = communication_to_documents(COMMUNICATION)
    assert [d.file_number for d in docs] == ["0197974", "04147913-2", "100077761", "4416950"]
    assert len({d.doc_id for d in docs}) == 4
    assert all(d.tier == "official" and d.source == "liquor" for d in docs)
    # The batch trailer is not part of the last notice.
    assert "Advertise" not in docs[-1].text


def test_liquor_notice_renders_holder_dba_and_classes():
    from cite.sources.liquor import communication_to_documents

    pub = communication_to_documents(COMMUNICATION)[0]
    assert pub.title == "Liquor permit application (new D-5): Andons Pub, 5815 Karric Square Dr & Patio (43016)"
    assert "Andon Enterprises LLC, doing business as Andons Pub," in pub.text
    assert "D-5 (spirits, beer and wine" in pub.text
    assert "January 3, 2024" in pub.text and "C0001-2024" in pub.text
    assert pub.attributes == {"liquor_action": "application", "application_type": "new", "zip": "43016"}
    assert "128866" in pub.url


def test_liquor_notice_never_reads_as_a_granted_permit():
    """An application is not a decision; the text must not let the model say otherwise."""
    from cite.sources.liquor import communication_to_documents

    for doc in communication_to_documents(COMMUNICATION):
        assert "not a record that the permit was granted" in doc.text


def test_liquor_notice_edge_formats():
    from cite.sources.liquor import communication_to_documents

    _, kitchen, transfer, levee = communication_to_documents(COMMUNICATION)
    # "D-3A, D-3" normalizes; a repeated name line in another case is dropped.
    assert "(new D-3A D-3)" in kitchen.title
    assert "INTERNATIONAL DELICIOUS KITCHEN LLC at 5763 Karl Rd" in kitchen.text
    # "From:" becomes the previous holder, not part of the new one's address.
    assert "Transferred from Wahbi Express Inc at 436 N Champion Ave." in transfer.text
    assert transfer.extra["address"] == "436 North Champion Ave"
    # A unit line belongs to the premises, not the business name.
    assert levee.extra["address"] == "Unit C & Patio Only, 765 N High St"


def test_permit_classes_normalize():
    from cite.sources.liquor import normalize_classes

    assert normalize_classes("D1 D2 D3 D3A D6") == ["D-1", "D-2", "D-3", "D-3A", "D-6"]
    assert normalize_classes("D-2, D-2X, D-3") == ["D-2", "D-2X", "D-3"]
    assert normalize_classes("C2 C1 C2") == ["C-2", "C-1"]


def test_objection_resolution_is_titled_by_business_and_tagged():
    from cite.sources.liquor import objection_to_document

    matter = {
        "MatterId": 132274,
        "MatterFile": "0277X-2024",
        "MatterName": "Liquor Objection",
        "MatterTitle": (
            "To object to the renewal of liquor permit number 1551069 held by Club Priority "
            "Group LLC, doing business as Avalon, located at 205 N. Fifth St, Columbus, Ohio "
            "43215 and to declare an emergency."
        ),
        "MatterBodyName": "Public Safety & Criminal Justice Committee",
        "MatterIntroDate": "2024-12-02T00:00:00",
    }
    doc = objection_to_document(matter, "", [])
    assert doc is not None
    assert doc.source == "liquor"
    assert doc.title == "Liquor permit objection: Avalon, 205 N. Fifth St"
    assert doc.attributes["liquor_action"] == "objection"
    assert doc.attributes["zip"] == "43215"

    withdrawn = objection_to_document(
        dict(matter, MatterTitle="To withdraw the objection " + matter["MatterTitle"][3:]), "", []
    )
    assert withdrawn.attributes["liquor_action"] == "objection_withdrawn"
    assert withdrawn.title.startswith("Liquor permit objection withdrawn: Avalon")


FACILITY = {
    "RECORD_ID": "PR0000014",
    "PERMIT_ID": "PT0000014",
    "FACILITY_NAME": "MAMA MIMI'S TAKE-N-BAKE PIZZA",
    "SITE_ADDRESS": "2092 W HENDERSON RD ",
    "ZIP": "43220",
    "BUS_TYPE_DESCR": "RESTAURANT",
    "RISK_LEVEL": "COMMERCIAL RISK LEVEL 3 < 25,000 SQ. FT.",
    "PERMIT_TO_DATE": 1803877200000,
    "STATUS_DESCRIP": "Standards Met",
    "WEB_LINK": "http://www.decadeonline.com/insp.phtml?agency=COL&record_id=PR0000014",
}


def test_food_facility_renders_status_as_of_the_fetch():
    from cite.sources.inspections import facility_to_document

    doc = facility_to_document(FACILITY, as_of="2026-11-08")
    assert doc is not None
    assert doc.tier == "official" and doc.source == "inspections"
    assert doc.title == "Food facility: MAMA MIMI'S TAKE-N-BAKE PIZZA, 2092 W HENDERSON RD (43220)"
    assert "Inspection status as of 2026-11-08: Standards Met" in doc.text
    assert "risk level 3" in doc.text
    assert "valid through 2027-03-01" in doc.text
    assert doc.attributes == {"business_type": "restaurant", "zip": "43220"}
    # A standing license, not an event: it must not match "what happened in March?".
    assert doc.date is None


def test_food_facility_links_to_the_current_report_host():
    from cite.sources.inspections import facility_to_document

    doc = facility_to_document(FACILITY, as_of="2026-11-08")
    assert doc.url == "https://pressagent.envisionconnect.com/insp.phtml?agency=COL&record_id=PR0000014"


def test_food_facility_never_requests_licensee_or_phone():
    from cite.sources.inspections import OUT_FIELDS

    assert "BUSINESS_NAME" not in OUT_FIELDS and "PHONE" not in OUT_FIELDS


def test_food_truck_is_based_at_not_located_at():
    from cite.sources.inspections import facility_to_document

    doc = facility_to_document(dict(FACILITY, BUS_TYPE_DESCR="MOBILE"), as_of="2026-11-08")
    assert "mobile food vendor (food truck or cart) based at 2092 W HENDERSON RD" in doc.text


def test_unknown_status_is_stated_without_a_made_up_meaning():
    from cite.sources.inspections import facility_to_document

    doc = facility_to_document(dict(FACILITY, STATUS_DESCRIP="Under Enforcement"), as_of="2026-11-08")
    assert "Inspection status as of 2026-11-08: Under Enforcement." in doc.text
    assert "green sign" not in doc.text


COMMISSION = {
    "OBJECTID": 11,
    "AREA_NAME": "University Area Commission",
    "MTG_TIME": "6:30 pm, 3rd Wednesday of each month",
    "MTG_PLACE": "Northwood & High Building",
    "MTG_LSN": "2231 N High St",
    "MTG_CSZ": "Columbus, OH 43201",
    "LIAISON_NAME": "A City Employee",
    "LIAISON_EMAIL": "liaison@columbus.gov",
    "LIAISON_PHONE": "614-555-0100",
    "ACC_NAME": "A Volunteer Chair",
    "ACC_EMAIL": "volunteer@gmail.com",
    "ACC_PHONE": "614-555-0199",
    "ACZC_NAME": "A Zoning Chair",
    "LAST_EDIT_DATE": 1715212800000,
}


def test_area_commission_renders_meeting_and_officers():
    from cite.sources.commissions import commission_to_document

    doc = commission_to_document(COMMISSION)
    assert doc is not None
    assert doc.title == "Area commission: University Area Commission"
    assert "meets 6:30 pm, 3rd Wednesday of each month at Northwood & High Building, 2231 N High St" in doc.text
    assert "Zoning committee chair: A Zoning Chair." in doc.text
    assert "liaison@columbus.gov" in doc.text
    assert doc.date is None


def test_area_commission_never_indexes_volunteer_contacts():
    from cite.sources.commissions import OUT_FIELDS, commission_to_document

    assert not {"ACC_EMAIL", "ACC_PHONE", "ACZC_EMAIL", "ACZC_PHONE"} & set(OUT_FIELDS)
    # Even if a row carried them, they would not be rendered.
    text = str(commission_to_document(COMMISSION).to_dict())
    assert "gmail" not in text and "555-0199" not in text


def test_food_facility_not_meeting_standards_says_so_in_the_title():
    from cite.sources.inspections import facility_to_document

    doc = facility_to_document(dict(FACILITY, STATUS_DESCRIP="Under Enforcement"), as_of="2026-11-08")
    assert doc.title.startswith("Food facility under enforcement: MAMA MIMI'S")


def test_liquor_notice_with_the_address_on_the_dba_line():
    """Three real 2025 notices write the address as "DBA 2049 Morse Rd".

    _PREMISES_RE is tested against the raw line, which still carries the "DBA"
    prefix, so the address was filed as the business name, the notice ended up
    with no premises, and notice_to_document dropped it with no log line.
    """
    from cite.sources.liquor import communication_to_documents

    matter = dict(COMMUNICATION, MatterTitle=(
        "THE FOLLOWING COMMUNICATIONS WERE RECEIVED BY THE CITY CLERK'S OFFICE AS OF "
        "WEDNESDAY JANUARY 3, 2024 \r\n\r\n"
        "New Type: C1, C2\r\nTo: AAALE Grocery LLC\r\nDBA 2049 Morse Rd\r\n"
        "Columbus, OH 43229\r\nPermit #: 10005574-1\r\n\r\n"
        "Agenda Date:  1/08/2024"
    ))
    docs = communication_to_documents(matter)

    assert [d.file_number for d in docs] == ["10005574-1"]
    assert docs[0].extra["address"] == "2049 Morse Rd"


def test_permit_with_one_unit_is_not_pluralized():
    """161 of the 1,710 stored permits are single-unit, and this text is prose
    the model quotes back into answers."""
    from cite.sources.permits import permit_to_document

    assert "1 dwelling unit;" in permit_to_document(dict(PERMIT, UNITS=1)).text
    assert "2 dwelling units" in permit_to_document(dict(PERMIT, UNITS=2)).text


def test_objection_without_a_dba_clause_still_carries_its_address():
    """Two of the real objections are written "held by Speedway LLC, located
    at ...", with no "doing business as". The clause was mandatory in the
    regex, so those records kept a generic title and -- the part that matters
    -- never got extra["address"] at all, which is how a premises record is
    found."""
    from cite.sources.liquor import objection_to_document

    matter = {
        "MatterId": 140001,
        "MatterFile": "0179X-2026",
        "MatterName": "Liquor Objection Withdrawal",
        "MatterTitle": (
            "To withdraw the objection to the renewal of liquor permit number 08418994-88 "
            "held by Speedway LLC, located at 2875 Stelzer Rd., Columbus, OH 43219, and to "
            "declare an emergency."
        ),
        "MatterBodyName": "Public Safety & Criminal Justice Committee",
        "MatterIntroDate": "2026-02-02T00:00:00",
    }
    doc = objection_to_document(matter, "", [])

    assert doc.extra["address"] == "2875 Stelzer Rd"
    assert doc.title == "Liquor permit objection withdrawn: Speedway LLC, 2875 Stelzer Rd"
    assert doc.attributes["zip"] == "43219"


class FakeLiquorClient:
    """Enough of LegistarClient for ingest(): notices first, objections second."""

    def __init__(self, communications, objections):
        self.communications = communications
        self.objections = objections

    def fetch_matters(self, since, limit, extra_filter=None, body_name=None):
        return (self.objections if body_name else self.communications)[:limit]

    def fetch_matter_text(self, matter_id):
        return ""

    def fetch_matter_history(self, matter_id):
        return []


def test_regression_liquor_limit_is_shared_between_notices_and_objections(monkeypatch):
    """REGRESSION: one counter for both record kinds. ~540 notices are listed
    first, so any limit below that returned before the objections were ever
    fetched -- and the CLI defaults to --limit 400. Objections are the half
    carrying the police reason and the council vote."""
    from cite.sources import liquor

    objection = dict(
        MatterId=99001, MatterFile="0277X-2024", MatterName="Liquor Objection",
        MatterTitle=(
            "To object to the renewal of liquor permit number 1551069 held by Club Priority "
            "Group LLC, doing business as Avalon, located at 205 N. Fifth St, Columbus, Ohio "
            "43215 and to declare an emergency."
        ),
        MatterBodyName="Public Safety & Criminal Justice Committee",
        MatterIntroDate="2024-12-02T00:00:00",
    )
    fake = FakeLiquorClient([COMMUNICATION] * 30, [objection] * 5)
    monkeypatch.setattr(liquor, "LegistarClient", lambda: fake)

    docs = list(liquor.ingest(limit=20, progress=False))

    actions = [d.attributes.get("liquor_action") for d in docs]
    assert "objection" in actions, "objections never reached: notices ate the whole budget"
    assert actions.count("application") >= 1
    assert len(docs) <= 20
