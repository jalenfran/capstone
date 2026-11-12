"""Query-understanding tests.

The whole safety argument for turning phrases into filters is that detection is
validated against the vocabulary actually present in the index. These tests pin
that: an unknown code must never become a filter, because a filter for a code no
document declares silently reduces the result set to nothing.
"""

from __future__ import annotations

import pytest

from cite.query import parse_district_filters
from cite.sources.legistar import parse_districts

VOCAB = frozenset({"R", "R-1", "R-2", "R-4", "R-2F", "AR-1", "AR-O", "CPD", "PUD-6",
                   "L-C-4", "C-4", "SR", "M", "L-M", "ARLD"})


# ----------------------------------------------------------------------
# Extraction at ingest
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    "text,expected",
    [
        (
            "To rezone 106 W. CASTLE ROAD. (43207), being 5.64 acres, From: SR, "
            "Suburban Residential District, To: AR-1, Apartment Residential District.",
            {"from_district": "SR", "to_district": "AR-1"},
        ),
        (
            "From: C-4, Commercial District and C-5, Commercial District, "
            "To: CPD, Commercial Planned Development District.",
            {"from_district": "C-4", "to_district": "CPD"},
        ),
        (
            "From: R, Rural District, To: PUD-6, Planned Unit Development District.",
            {"from_district": "R", "to_district": "PUD-6"},
        ),
        (
            "From: L-C-4, Limited Commercial District, To: L-AR-1, Limited Apartment.",
            {"from_district": "L-C-4", "to_district": "L-AR-1"},
        ),
    ],
)
def test_parse_districts_extracts_codes(text, expected):
    assert parse_districts(text) == expected


def test_parse_districts_ignores_non_rezonings():
    """Council variances have no From:/To: clause and must yield nothing."""
    assert parse_districts(
        "To grant a Variance from the provisions of Section 3312.49, Required parking."
    ) == {}


def test_parse_districts_handles_line_wrapped_text():
    assert parse_districts(
        "From:\n  R-2,\n  Residential District,\n  To:\n  AR-1, Apartment Residential District."
    ) == {"from_district": "R-2", "to_district": "AR-1"}


def test_parse_districts_survives_junk():
    for junk in ("", "From: To:", "no clause here at all"):
        assert isinstance(parse_districts(junk), dict)


# ----------------------------------------------------------------------
# Detection at query time
# ----------------------------------------------------------------------

def test_detects_target_district():
    assert parse_district_filters(
        "Which property was rezoned to R-4, Residential District?", VOCAB
    ) == {"to_district": "R-4"}


def test_detects_both_sides():
    found = parse_district_filters("what went from R-2 to AR-1 last year", VOCAB)
    assert found == {"from_district": "R-2", "to_district": "AR-1"}


def test_detection_is_case_insensitive():
    assert parse_district_filters("anything rezoned to cpd?", VOCAB) == {"to_district": "CPD"}


def test_unknown_code_is_never_filtered_on():
    """The safety property. A filter for a code no document declares would
    silently return zero results, so an unrecognised token must be ignored."""
    assert parse_district_filters("was anything rezoned to Z-99?", VOCAB) == {}


@pytest.mark.parametrize(
    "query",
    [
        "was anything rezoned to allow apartments",
        "what did they change it to",
        "rezoned to a new use",
        "what happened to my street",
        "from the city council",
    ],
)
def test_ordinary_prose_produces_no_filter(query):
    """False positives are the real danger: reading 'to a' as a district code
    would filter the corpus down to nothing on a perfectly normal question."""
    assert parse_district_filters(query, VOCAB) == {}


def test_empty_vocabulary_disables_filtering():
    """Before any attributes are indexed, filtering must be a no-op."""
    assert parse_district_filters("rezoned to R-4", frozenset()) == {}


def test_no_query_is_safe():
    assert parse_district_filters("", VOCAB) == {}


# ----------------------------------------------------------------------
# Recency weighting
# ----------------------------------------------------------------------

def test_recency_weight_decays_with_age_but_never_below_the_floor():
    from datetime import date

    from cite.esindex import RECENCY_FLOOR, recency_weight

    today = date(2026, 9, 29)
    fresh = recency_weight("2026-09-29", 540, today)
    middling = recency_weight("2025-04-01", 540, today)
    ancient = recency_weight("1970-01-01", 540, today)

    assert fresh == 1.0
    assert RECENCY_FLOOR < middling < fresh
    assert ancient >= RECENCY_FLOOR

    # No date, unparseable date, or the feature switched off: no penalty.
    assert recency_weight(None, 540, today) == 1.0
    assert recency_weight("not a date", 540, today) == 1.0
    assert recency_weight("2019-01-01", 0, today) == 1.0


# ----------------------------------------------------------------------
# Record identifiers
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    "query,expected",
    [
        ("What is ordinance 3400-2024 about?", ["3400-2024"]),
        ("code case 24440-00184", ["24440-00184"]),
        ("permit newm2618927 status", ["NEWM2618927"]),
        ("CV24-122 and Z24-013", ["CV24-122", "Z24-013"]),
        ("what are people saying about apartments", []),
        ("in 2025", []),  # too short to be an identifier
    ],
)
def test_identifier_candidates(query, expected):
    from cite.query import identifier_candidates

    assert identifier_candidates(query) == expected


@pytest.mark.parametrize(
    "query,expected",
    [
        ("did the city approve something at 2405 mccutcheon road?", ["2405 mccutcheon"]),
        ("What is being built at 135 cleveland ave?", ["135 cleveland"]),
        ("106 W. Castle Rd", ["106 castle"]),               # directional dropped
        ("1479 N High St and 66 thurman ave", ["1479 high", "66 thurman"]),
        ("What happened to the 40 apartments on Main?", []),  # no street type
        ("What was rezoned in March 2025?", []),
    ],
)
def test_address_candidates(query, expected):
    from cite.query import address_candidates

    assert address_candidates(query) == expected


# ----------------------------------------------------------------------
# Dates
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    "query,expected",
    [
        ("What was rezoned in March 2025?", ("2025-03-01", "2025-03-31")),
        ("demolition permits issued in Feb 2024", ("2024-02-01", "2024-02-29")),  # leap year
        ("anything approved during sept. 2025?", ("2025-09-01", "2025-09-30")),
        ("what did council pass in 2025?", ("2025-01-01", "2025-12-31")),
        ("what is happening on March Ave?", None),      # a street, not a month
        ("rezoned to AR-1 in may", None),               # no year, no range
        ("ordinance 2025-0263", None),
    ],
)
def test_parse_date_range(query, expected):
    from cite.query import parse_date_range

    assert parse_date_range(query) == expected


@pytest.mark.parametrize(
    "query,expected",
    [
        ("What are the most recent rezonings?", True),
        ("latest demolition permits", True),
        ("what's been happening lately on High St", True),
        ("What new apartment buildings got permits?", False),  # "new" is not "recent"
        ("What was rezoned in March 2025?", False),
    ],
)
def test_wants_recency(query, expected):
    from cite.query import wants_recency

    assert wants_recency(query) is expected


# ----------------------------------------------------------------------
# Addresses: filler words are not street names
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    "query,expected",
    [
        # "the 1000 block of Parsons Avenue" is how residents talk about a
        # stretch of street. Parsed as an address it became "1000 block of
        # parsons", and -- because hybrid_search drops premises sources
        # whenever a question names an address -- it took every liquor permit,
        # food facility and area commission out of the results with it.
        ("What happened to the 1000 block of Parsons Avenue?", []),
        ("Any code violations in the 800 block of mohawk st?", []),
        # Real addresses are unaffected, including the awkward shapes.
        ("did the city approve something at 2405 mccutcheon road?", ["2405 mccutcheon"]),
        ("1479 N High St and 66 thurman ave", ["1479 high", "66 thurman"]),
        ("permits at 1234 e main street", ["1234 main"]),
    ],
)
def test_address_candidates_ignores_filler_words(query, expected):
    from cite.query import address_candidates

    assert address_candidates(query) == expected


@pytest.mark.parametrize(
    "query,expected",
    [
        # Numbered streets are ordinary in Columbus, and the street name group
        # required a letter first, so none of these produced a candidate at
        # all -- no address pin, on four questions of the committed eval set.
        ("anything happening at 898 3rd street", ["898 3rd"]),
        ("What did Columbus City Council decide about 2700 E. 6Th Ave?", ["2700 6th"]),
        # Broadway carries no Ave/St/Rd for the pattern to anchor on.
        ("did the city approve something at 201 north broadway?", ["201 broadway"]),
        # ...without letting a bare number plus a street type through.
        ("what was rezoned on the street?", []),
        ("2025 rezonings", []),
        ("What happened to the 40 apartments on Main?", []),
    ],
)
def test_address_candidates_handles_numbered_streets_and_broadway(query, expected):
    from cite.query import address_candidates

    assert address_candidates(query) == expected
