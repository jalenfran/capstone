"""The zoning code (local PDF text) and inspection-violation sources.

No network, no PDF: both are exercised on text and JSON shaped like the real
inputs.
"""

from __future__ import annotations

import re

from cite.query import identifier_candidates
from cite.sources import violations, zoning_code


def _unmarked(text: str) -> str:
    """Text without the `..Section` marker lines (and the gaps they leave)."""
    lines = [line for line in text.split("\n") if not line.startswith("..")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()

PAGE_BREAK = (
    "\n\nhttps://library.municode.com/oh/columbus/codes/code_of_ordinances?nodeId=TIT33ZOCO"
    "                                     Page 86 of 632\n\f"
    "Columbus, OH Code of Ordinances                                       12/3/26, 11:15 PM\n\n\n\n"
)

TITLE_33 = (
    "Columbus, OH Code of Ordinances                                       12/3/26, 11:15 PM\n\n"
    "Title 33 - ZONING CODE\n"
    "                                 Article I. Administration\n\n"
    "Chapter 3312 - OFF-STREET PARKING AND LOADING*\n\n"
    "3312.49 - Required parking.\n"
    "   The number of off-street parking spaces required for various uses shall be no less than\n"
    "as set forth in the parking requirements tables.\n\n"
    "              A. Bicycle parking design standards. The Department of Public Service shall review and approve required bicycle"
    + PAGE_BREAK +
    "                parking as part of overall site plan review.\n\n"
    " 1-20                                                                  1\n\n"
    "(Ord. No. 1537-2009, § 8, 5-3-2010; Ord. No. 2526-2025, § 1, 11-24-2025)\n\n"
    "3312.50 - Reserved.\n\n"
    "Title 34 - ZONING CODE\n"
    "E.20.040 Urban General 1 (UGN-1) run-together text\n"
)


def _documents():
    return [d for s in zoning_code.parse_title_33(TITLE_33) if (d := zoning_code.section_to_document(s))]


def test_each_title_33_section_is_a_document_and_reserved_ones_are_dropped():
    docs = _documents()
    assert [d.file_number for d in docs] == ["3312.49"]
    doc = docs[0]
    assert doc.doc_id == "zoning_code:3312.49"
    assert doc.title == "Zoning Code (Title 33) 3312.49 - Required parking"
    assert doc.tier == "official"
    assert "Chapter 3312 (Off-Street Parking And Loading)" in doc.text
    assert doc.extra["amended_by"] == ["1537-2009", "2526-2025"]


def test_a_paragraph_running_across_a_page_break_stays_whole():
    text = _documents()[0].text
    assert "approve required bicycle parking as part of overall site plan review" in text
    assert "Page 86" not in text and "Code of Ordinances" not in text


def test_table_columns_are_kept_apart():
    assert "1-20 | 1" in _documents()[0].text


def test_title_34_is_not_parsed_as_title_33():
    assert all(not d.file_number.startswith("E.") for d in _documents())
    assert "UGN-1" not in _documents()[0].text


def test_a_code_section_named_in_a_question_is_an_identifier():
    assert identifier_candidates("What does section 3312.49 require?") == ["3312.49"]
    assert identifier_candidates("variance from C.C. 3372.692") == ["3372.692"]
    assert identifier_candidates("It costs 3.50") == []


# ----------------------------------------------------------------------
# Violations
# ----------------------------------------------------------------------

def test_portal_ids_come_from_the_arcgis_web_link():
    link = "https://col-eco-prod.envisionconnect.com/#/pa2/detail/FA0001406/PR0000014"
    assert violations.portal_ids(link) == (violations.PRESS_AGENTS["pa2"], "FA0001406", "PR0000014")
    assert violations.portal_ids("https://example.com/#/pa9/detail/FA1/PR1") is None
    assert violations.portal_ids("") is None


FACILITY = {"FACILITY_NAME": "THURMAN CAFE", "SITE_ADDRESS": "183 THURMAN AVE ", "ZIP": "43206",
            "BUS_TYPE_DESCR": "RESTAURANT"}


def _inspection(*violations_):
    return {"activity_date": "2026-03-09T00:00:00", "service": "INSPECTION - STANDARD / CCP",
            "Oid": "abc", "violations": list(violations_)}


def _violation(degree, description, memo=""):
    return {"violation_degree": degree, "violation_description": description, "v_memo": memo}


def test_an_inspection_with_violations_is_a_dated_document_critical_first():
    doc = violations.inspection_to_document(
        FACILITY,
        _inspection(_violation("N", "Food Storage"), _violation("C", "Prevent cross-contamination", "Raw turkey above pepperoni.")),
        "PR0002800", "FA0000820", "https://col-eco-prod.envisionconnect.com/#/pa1/detail/FA0000820/PR0002800",
    )
    assert doc.doc_id == "violations:PR0002800:abc"
    assert doc.date == "2026-03-09"
    assert doc.title == "Critical health violations at a restaurant: THURMAN CAFE, 183 THURMAN AVE (2026-03-09)"
    assert "recorded 2 violations, 1 critical" in doc.text
    assert doc.text.index("Critical violation: Prevent cross-contamination") < doc.text.index("Food Storage")
    assert doc.attributes == {"business_type": "restaurant", "critical": "yes", "zip": "43206"}


def test_a_clean_inspection_is_not_a_document():
    assert violations.inspection_to_document(FACILITY, _inspection(), "PR1", "FA1", "u") is None


def test_memo_scrubbing_removes_names_but_not_ordinary_capitals():
    assert violations._scrub_memo("PIC Corrected on site.") == "PIC Corrected on site."
    assert violations._scrub_memo("PIC John Smith stated it was new.") == "PIC stated it was new."
    assert violations._scrub_memo("Ms. Lee was present.") == "a staff member was present."


# ----------------------------------------------------------------------
# Title 34 (the city's own PDF)
# ----------------------------------------------------------------------

TITLE_34 = (
    "Article A: General Provisions\n"
    "Chapter A.10: General Provisions                                         A.10-1\n\n"
    "A.10.070         Severability                                            A.10-3\n\n"
    "Chapter B.30: Measurements\n"
    "Sections:\n"
    "B.30.010             Purpose and Applicability\n"
    "B.30.020             Facade Zone Defined by Principal Building/Frontage\n\n\n"
    "B.30.010             Purpose and Applicability\n\n"
    "                     This Chapter explains how the various measurements referred to in this Title are calculated.\n\n"
    "B.30.020             Facade Zone Defined by Principal Building/Frontage\n\n"
    "                     A.   Applicability. The facade zone standards apply to new principal buildings.\n\n"
    "City of Columbus Title 34: 2024 Zoning Code | Article B: Definitions and Rules of Measurement      July 2025 | B.30-1\n\f"
    "B.30.020: Facade Zone Defined by Principal Building/Frontage                          Measurements\n\n"
    "                                  A\n"
    "                                 max.\n"
    "                     B.   Methodology. The required facade length is expressed as a percentage.\n"
)


def _documents_34():
    sections = list(zoning_code.parse_title_34(TITLE_34))
    zoning_code._fill_articles(sections)
    return [d for s in sections if (d := zoning_code.section_to_document(s, "34"))]


def test_title_34_sections_skip_the_contents_lists_and_page_furniture():
    docs = _documents_34()
    assert [d.file_number for d in docs] == ["B.30.010", "B.30.020"]
    facade = docs[1]
    assert facade.title == "2024 Zoning Code (Title 34) B.30.020 - Facade Zone Defined by Principal Building/Frontage"
    assert "Title 34, 2024 Zoning Code, Chapter B.30 (Measurements)" in facade.text
    assert "Methodology" in facade.text
    assert "July 2025" not in facade.text and "max." not in facade.text
    assert facade.attributes["code_title"] == "34"
    assert facade.extra["article"] == "Article B: Definitions and Rules of Measurement"


def test_title_34_drops_even_page_banners_and_blank_page_filler():
    text = (
        "B.30.010             Purpose and Applicability\n\n"
        "                     This Chapter explains how measurements are calculated.\n\n"
        "Measurements                                              B.30.010: Purpose and Applicability\n\n"
        "                     This page intentionally left blank\n"
        "                     Measurements are taken from the parcel line.\n"
    )
    [section] = zoning_code.parse_title_34(text)
    assert "B.30.010:" not in section["body"]
    assert "intentionally left blank" not in section["body"]
    assert "parcel line" in section["body"]


def _box(top, left, text, width=40, height=18, bold=False):
    inner = f"<b>{text}</b>" if bold else text
    return f'<text top="{top}" left="{left}" width="{width}" height="{height}" font="1">{inner}</text>'


# The shape of the real Table E.20.100.A: an allowed cell is EMPTY (the PDF's
# dot has no text), names wrap with or without an indent, a superscript 1
# points at a footnote whose marker sits 2pt below its text.
USE_TABLE_XML = "\n".join([
    '<page number="88">',
    _box(138, 71, "Table E.20.100.A Use Table", width=173, bold=True),
    _box(161, 390, "UGN-1", width=43, bold=True),
    _box(161, 458, "UGN-2", width=43, bold=True),
    _box(161, 533, "CAC", width=27, bold=True),
    _box(184, 71, "Food and Beverage Establishments", width=220, bold=True),
    _box(207, 71, "Eating and Drinking Establishment (&gt; 2,500 sf)", width=290),
    _box(207, 475, "--", width=9),
    _box(231, 71, "Eating and Drinking Establishment with ", width=255),
    _box(251, 77, "Pickup Unit/Drive-Thru", width=147),
    _box(231, 407, "--", width=9),
    _box(231, 475, "--", width=9),
    _box(275, 71, "General Commercial Services with Outside Sales ", width=295),
    _box(294, 71, "and Display", width=70),
    _box(275, 542, "  *", width=18),
    _box(318, 71, "Live/Work", width=65),
    _box(319, 136, "1", width=5, height=10),
    _box(1019, 71, "1 ", width=7, height=10),
    _box(1017, 77, "Maximum five nonresidential workers at any one time.", width=700),
    _box(1087, 70, "Key", width=24, bold=True),
    _box(1087, 185, " = Allowed", width=66),
    "</page>",
])


def test_use_table_names_which_districts_allow_each_use():
    tables = zoning_code.parse_use_tables(USE_TABLE_XML)
    table = tables["E.20.100"]
    assert table.districts == ["UGN-1", "UGN-2", "CAC"]
    uses = [row[1] for row in table.rows]
    assert uses == [
        "Eating and Drinking Establishment (> 2,500 sf)",
        "Eating and Drinking Establishment with Pickup Unit/Drive-Thru",
        "General Commercial Services with Outside Sales and Display",
        "Live/Work",
    ]
    text = zoning_code.render_use_table(table, "Mixed-Use Zoning Districts")
    assert "Eating and Drinking Establishment (> 2,500 sf) (Food and Beverage Establishments): " \
           "allowed in UGN-1, CAC; not allowed in UGN-2." in text
    assert "Pickup Unit/Drive-Thru (Food and Beverage Establishments): allowed in CAC; " \
           "not allowed in UGN-1, UGN-2." in text
    assert "and Display (Food and Beverage Establishments): allowed in UGN-1, UGN-2; " \
           "special permit required in CAC." in text
    assert "Live/Work (Food and Beverage Establishments): allowed in all districts (UGN-1, UGN-2, CAC). " \
           "Note: Maximum five nonresidential workers at any one time." in text


def test_use_table_replaces_the_garbled_text_in_its_section():
    sections = [{"section": "E.20.100", "chapter_title": "Mixed-Use Zoning Districts",
                 "body": "Table E.20.100.A Use Table Food ... | -- | --"}]
    zoning_code._insert_use_tables(sections, zoning_code.parse_use_tables(USE_TABLE_XML))
    body = sections[0]["body"]
    assert body.startswith("Table E.20.100.A, Use Table: which uses are allowed in each of the "
                           "Mixed-Use Zoning Districts (UGN-1, UGN-2, CAC).")
    assert "| --" not in body


def _fbox(top, left, text, font="2", width=40, height=18):
    inner = f"<b>{text}</b>" if font in {"9", "2"} else text
    return f'<text top="{top}" left="{left}" width="{width}" height="{height}" font="{font}">{inner}</text>'


# One district standards page in the shape of E.20.080: font 9 is the white
# title bar, 2 bold, 1 regular. Two panels side by side; a callout letter (D)
# and a rotated diagram caption sit among the rows.
DISTRICT_XML = "\n".join([
    '<fontspec id="9" size="14" family="X+OpenSans-Semibold" color="#ffffff"/>',
    '<fontspec id="2" size="14" family="X+OpenSans-Semibold" color="#121212"/>',
    '<fontspec id="1" size="14" family="X+OpenSans" color="#121212"/>',
    '<page number="82">',
    _fbox(44, 657, "<i>E.20.080: Community Activity Center (CAC)</i>", font="1"),
    _fbox(300, 90, "CAC (10’ - 25’) front setback", font="1", height=23),
    _fbox(489, 71, "C. Building Placement", font="9"),
    _fbox(512, 71, "Setback"),
    _fbox(535, 71, "Front (Facade Zone)", font="1"),
    _fbox(536, 197, "1", font="1", height=10),
    _fbox(535, 302, "10' min.; 25' max.", font="1"),
    _fbox(558, 70, "Side", font="1"),
    _fbox(581, 84, "Abutting Residential Districts", font="1"),
    _fbox(581, 302, "25' min.", font="1"),
    _fbox(604, 84, "Abutting All Other Districts", font="1"),
    _fbox(604, 302, "5' min.", font="1"),
    _fbox(627, 70, "Rear (Abutting an Alley)", font="1"),
    _fbox(630, 432, "D", height=17),
    _fbox(627, 302, "5' min.", font="1"),
    _fbox(661, 71, "1", font="1", height=10),
    _fbox(660, 75, " Front setbacks may be adjusted to match the average ", font="1"),
    _fbox(683, 77, "building setback on a block-face.", font="1"),
    _fbox(489, 476, "E. Encroachments", font="9"),
    _fbox(512, 476, "Encroachment Type"),
    _fbox(512, 631, "Front"),
    _fbox(512, 680, "Side St. Side"),
    _fbox(512, 790, "Rear"),
    _fbox(535, 476, "Uncovered Patio/", font="1"),
    _fbox(555, 476, "Outdoor Dining", font="1"),
    _fbox(535, 628, "10' max.10' max.", font="1"),
    _fbox(535, 750, "X", font="1"),
    _fbox(535, 800, "5' max.", font="1"),
    _fbox(578, 476, "Facade Design "),
    _fbox(601, 476, "1 See Section F.20 (Massing and ", font="1"),
    _fbox(624, 483, "Articulation).", font="1"),
    "</page>",
])


def test_district_standards_keep_each_value_on_its_row():
    text = _unmarked(zoning_code.parse_district_tables(DISTRICT_XML)["E.20.080"])
    placement, encroachments = text.split("\n\n")
    assert placement.splitlines() == [
        "CAC C. Building Placement:",
        "Setback, Front (Facade Zone) (see note 1): 10' min.; 25' max.",
        "Setback, Side, Abutting Residential Districts: 25' min.",
        "Setback, Side, Abutting All Other Districts: 5' min.",
        "Setback, Rear (Abutting an Alley): 5' min.",
        "Note 1: Front setbacks may be adjusted to match the average building setback on a block-face.",
    ]
    # "Side St. Side" is two header cells; "10' max.10' max." two values; X is spelled out.
    assert "Encroachment Type, Uncovered Patio/Outdoor Dining: Front 10' max.; Side St. 10' max.; " \
           "Side not allowed; Rear 5' max." in encroachments
    # A footnote printed full-size, inline with its text.
    assert "Note 1: See Section F.20 (Massing and Articulation)." in encroachments
    assert "front setback" not in text  # the diagram caption


def test_district_tables_replace_only_district_sections():
    sections = [
        {"section": "E.20.080", "chapter_title": "Mixed-Use Zoning Districts", "body": "jumbled | 10' min."},
        {"section": "E.20.110", "chapter_title": "Mixed-Use Zoning Districts", "body": "Pre-existing use text."},
    ]
    zoning_code._insert_district_tables(sections, zoning_code.parse_district_tables(DISTRICT_XML))
    assert _unmarked(sections[0]["body"]).startswith("CAC C. Building Placement:")
    assert sections[1]["body"] == "Pre-existing use text."


def test_a_title_34_section_named_in_a_question_is_an_identifier():
    assert identifier_candidates("What are the CAC standards in E.20.080?") == ["E.20.080"]


def test_a_food_truck_says_so_in_its_title():
    facility = {"FACILITY_NAME": "BLACKWELL", "SITE_ADDRESS": "2110 TUTTLE PARK PL", "ZIP": "43210",
                "BUS_TYPE_DESCR": "MOBILE"}
    inspection = {"activity_date": "2026-10-27T00:00:00", "service": "Inspection - Standard", "Oid": "x",
                  "violations": [{"violation_degree": "N", "violation_description": "Cleaning frequency"}]}
    doc = violations.inspection_to_document(facility, inspection, "PR0008702", "FA1", "https://example")
    assert doc.title == "Health violations at a food truck: BLACKWELL, 2110 TUTTLE PARK PL (2026-10-27)"
    assert "mobile food vendor (food truck or cart)" in doc.text


def _t33(top, left, text, bold=False):
    inner = f"<b>{text}</b>" if bold else text
    return f'<text top="{top}" left="{left}" width="40" height="19" font="2">{inner}</text>'


# 3312.49 as the Municode PDF lays it out: a two-line header, a bold category,
# a land use that wraps, a cell whose further lines sit a full row lower, the
# "ffi" ligature as its own quote-mark box, and an ordinance history that wraps.
PARKING_XML = "\n".join([
    '<page number="87">',
    _t33(100, 27, "3312.49 - Required parking.", bold=True),
    _t33(371, 223, "Table 3. Parking requirements for retail and other commercial uses", bold=True),
    _t33(422, 36, "LAND USE"), _t33(422, 449, "SPACES MINIMUM"), _t33(422, 693, "SPACES"),
    _t33(449, 693, "MAXIMUM"), _t33(422, 805, "BICYCLE"), _t33(449, 805, "PARKING"),
    _t33(497, 36, "EATING and/or DRINKING ESTABLISHMENTS", bold=True),
    _t33(545, 36, "Eating and Drinking Establishment with at least one pickup"),
    _t33(571, 36, "unit and having less than 5000 Sq. Ft. gross floor area"),
    _t33(545, 449, "1:175 sf"), _t33(545, 693, "NA"), _t33(545, 805, "Yes"),
    _t33(620, 36, "General o"), _t33(620, 101, '"'), _t33(620, 115, "ce"),
    _t33(620, 449, "1:450 sf"), _t33(620, 693, "1:250 sf"), _t33(620, 805, "Yes"),
    _t33(700, 36, "Warehousing"), _t33(700, 449, "For the first 20,000 sf, 1:1000 sf PLUS"),
    _t33(700, 693, "NA"), _t33(700, 805, "NA"),
    _t33(750, 449, "For any amount above 20,000 sf, 1:5000 sf"),
    _t33(800, 27, "(Ord. No. 1537-2009, § 8, 5-3-2010; Ord. No. 2526-2025,"),
    _t33(826, 27, "§ 1, 11-24-2025)"),
    _t33(880, 27, "3312.51 - Loading space.", bold=True),
    _t33(920, 36, "Loading text that is not part of the table"),
    "</page>",
])


def test_parking_table_rows_keep_their_columns():
    text = _unmarked(zoning_code.parse_parking_tables(PARKING_XML)["3312.49"])
    assert text.splitlines() == [
        "Table 3, Parking requirements for retail and other commercial uses "
        "(off-street spaces; sf = square feet of gross floor area):",
        "Eating and Drinking Establishment with at least one pickup unit and having less than 5000 Sq. Ft. "
        "gross floor area (Eating And/Or Drinking Establishments): minimum 1 space per 175 sq ft; "
        "maximum no maximum; bicycle parking required.",
        "General office (Eating And/Or Drinking Establishments): minimum 1 space per 450 sq ft; "
        "maximum 1 space per 250 sq ft; bicycle parking required.",
        "Warehousing (Eating And/Or Drinking Establishments): minimum For the first 20,000 sf, "
        "1 space per 1000 sq ft PLUS For any amount above 20,000 sf, 1 space per 5000 sq ft; "
        "maximum no maximum; bicycle parking not required.",
    ]


def test_parking_tables_replace_only_the_garbled_tables():
    sections = [{"section": "3312.49", "chapter_title": "Off-Street Parking And Loading", "body": (
        "The number of spaces required ...\n\nTable 1. Bicycle parking\n\n1-20 | 1\n\n"
        "Table 2. Parking requirements for residential uses\n\nLAND USE | SPACES | SPACES | BICYCLE MINIMUM\n\n"
        "(Ord. No. 1537-2009, § 8, 5-3-2010; Ord. No. 2526-2025, § 1, 11-24-2025)")}]
    zoning_code._insert_parking_tables(sections, zoning_code.parse_parking_tables(PARKING_XML))
    body = _unmarked(sections[0]["body"])
    assert body.startswith("The number of spaces required ...\n\nTable 1. Bicycle parking\n\n1-20 | 1\n\nTable 3, ")
    assert "SPACES | SPACES" not in body
    assert body.endswith("(Ord. No. 1537-2009, § 8, 5-3-2010; Ord. No. 2526-2025, § 1, 11-24-2025)")


def test_a_parking_cell_continued_on_the_next_page_stays_in_order():
    xml = PARKING_XML.replace(
        _t33(750, 449, "For any amount above 20,000 sf, 1:5000 sf"), "</page>\n<page number=\"88\">"
        + _t33(68, 449, "For any amount above 20,000 sf, 1:5000 sf"))
    text = zoning_code.parse_parking_tables(xml)["3312.49"]
    assert ("minimum For the first 20,000 sf, 1 space per 1000 sq ft PLUS "
            "For any amount above 20,000 sf, 1 space per 5000 sq ft;") in text


def test_use_table_rows_carry_their_b40_definition():
    sections = [
        {"section": "B.40.020", "chapter_title": "Land Use Definitions", "body": (
            "Eating and Drinking Establishment. Means a restaurant, bar, tavern, and similar uses.\n\n"
            "Personal Services. An establishment that provides non-medical personal services. Examples "
            "include salon services (e.g. tanning, nail salons) and many more uses that run on well past "
            "the length a single row should carry into the use table, " + "and so on " * 40 + "until the end.")},
        {"section": "E.20.100", "chapter_title": "Mixed-Use Zoning Districts", "body": "Table E.20.100.A Use Table ..."},
    ]
    zoning_code._insert_use_tables(sections, zoning_code.parse_use_tables(USE_TABLE_XML))
    body = sections[1]["body"]
    # Size qualifiers do not stop the match.
    assert "Eating and Drinking Establishment (> 2,500 sf) (Food and Beverage Establishments): " \
           "allowed in UGN-1, CAC; not allowed in UGN-2. (B.40.020: Means a restaurant, bar, tavern, " \
           "and similar uses.)" in body
    defs = zoning_code.parse_definitions(sections[0]["body"])
    # Cut on a word, not at the first sentence: the examples are what residents search for.
    assert "nail salons" in defs["personalservices"]
    assert defs["personalservices"].endswith(" ...") and len(defs["personalservices"]) <= 370


def test_a_definition_ending_in_a_colon_keeps_its_list():
    defs = zoning_code.parse_definitions(
        "Adult Entertainment Establishment/Store. An auditorium, bar, restaurant, or similar establishment "
        "that recurrently features one or more of the following:\n\n1. | Persons who appear in the nude;\n\n"
        "2. | A live performance of specified sexual activities.\n\nBar. Means a bar.")
    assert defs["adultentertainmentestablishmentstore"].endswith(
        "one or more of the following: (1) Persons who appear in the nude; (2) A live performance of "
        "specified sexual activities.")


def test_tables_are_chunked_by_category_panel_and_table():
    """Each use-table category, district panel and parking table is its own
    chunking section, so no chunk mixes two of them."""
    from cite.chunking import _split_sections

    use = zoning_code.render_use_table(zoning_code.parse_use_tables(USE_TABLE_XML)["E.20.100"], "Mixed-Use")
    names = [name for name, _ in _split_sections(use)]
    assert names == ["Title", "Food and Beverage Establishments"]
    district = zoning_code.parse_district_tables(DISTRICT_XML)["E.20.080"]
    assert [name for name, _ in _split_sections(district)] == ["CAC C Building Placement", "CAC E Encroachments"]
    parking = zoning_code.parse_parking_tables(PARKING_XML)["3312.49"]
    assert [name for name, _ in _split_sections(parking)] == ["Table 3 Parking requirements for retail and other commercial uses"]
