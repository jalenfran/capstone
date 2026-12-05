"""Build a labelled retrieval question set from the live index.

METHODOLOGY, AND ITS LIMITS
---------------------------
Two kinds of question end up in the set:

  GENERATED   sampled from real indexed ordinances, with ground truth derived
              mechanically from structured fields (street address, file number,
              From:/To: districts). The label is exact by construction: we know
              which document holds the answer because we built the question out
              of that document.

  HANDWRITTEN fixed questions phrased the way a resident would, including
              cross-tier ones, labelled by hand.

Be honest about the weakness when presenting this: **generated questions reuse
the document's own vocabulary, so they are easier than real user questions.** A
high Recall@5 on the generated slice mostly proves that exact-match retrieval
works. The handwritten `semantic` and `community` rows are the harder and more
meaningful signal.

THE HARDER TIER
---------------
By Sprint 2 every original category sat at 1.000 recall, so the set could no
longer tell retrieval modes apart. These categories were added to fix that:

  address_variant  the address as a resident types it: "106 castle rd", not
                   "106 W. CASTLE ROAD." -- no directional, abbreviations
                   swapped, lowercase.
  permit_lookup    "What is being built at 135 cleveland ave?" against the
                   building permits source, again with a resident-style address.
  paraphrase       a local LLM reads one record and writes the question a
                   resident would ask about it, FORBIDDEN from using its file
                   number, street number, or any 4-word run from its title.
                   Rejections are checked mechanically, not trusted to the LLM.
                   Only built when `--paraphrase-model` is given; the committed
                   eval/questions.json is the artifact.
  temporal         "What are the most recent rezonings?" / "What was rezoned in
                   March 2025?" -- ground truth is a date range, which is what
                   recency weighting needs before it can be tuned honestly.

Regenerating is deterministic given the same index and seed.
"""

from __future__ import annotations

import json
import random
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any

DEFAULT_QUESTIONS_PATH = Path("eval/questions.json")

# "To rezone 106 W. CASTLE ROAD. (43207), being 5.64± acres ...
#  From: SR, Suburban Residential District, To: AR-1, Apartment Residential District."
_ADDRESS_RE = re.compile(r"To rezone\s+([A-Z0-9][^,(]{4,60}?)\.?\s*\(\d{5}\)", re.I)
_VARIANCE_ADDR_RE = re.compile(r"property located at\s+([A-Z0-9][^,(]{4,60}?)\.?\s*\(\d{5}\)", re.I)
_FROM_TO_RE = re.compile(
    r"From:\s*([^,;]+?,\s*[^,;]+?District)\s*,?\s*To:\s*([^,;]+?,\s*[^,;.]+?District)",
    re.I | re.S,
)

# Ground truth for a broad question must be the FULL set of documents that would
# satisfy it, not an arbitrary top-n. Our first version capped this at 8, which
# made the metric lie: "what parking variances has council granted?" has
# hundreds of correct answers, so retrieval returned a perfectly good parking
# variance and scored it as a miss.
#
# 500 was itself too low once the liquor source landed: "liquor permit" matches
# 584 documents, and the cap kept 500 liquor notices and dropped every Reddit
# thread, so Voice@5 fell for a reason that had nothing to do with retrieval.
BROAD_GROUND_TRUTH_CAP = 1000

# (question, type, phrases -- a document matching any of them is relevant).
# A phrase may itself be a list, meaning ALL of those phrases must match.
HANDWRITTEN: list[tuple[str, str, list[str | list[str]]]] = [
    ("What parking variances has council granted?", "semantic", ["3312.49", "Required parking"]),
    ("Has anything been rezoned to allow apartments?", "semantic", ["To: AR", "Apartment Residential"]),
    ("Were any properties rezoned from commercial to residential?", "semantic", ["From: C-", "To: R"]),
    ("What is the Columbus Growth Strategy and what do people think of it?", "community", ["Growth Strategy"]),
    ("What do residents say about the ZoneIn rezoning plan?", "community", ["ZoneIN"]),
    ("Are students having problems with off-campus landlords?", "community", ["landlord"]),
    ("What complaints have been filed about building structures?", "semantic", ["Housing Code Inspection", "Structure"]),
    ("Which properties have open code enforcement cases?", "semantic", ["Code enforcement case"]),
    # --- added with the building permit source and Legistar action history ---
    ("Which buildings are being torn down?", "semantic", ["demolition of a"]),
    ("What new apartment buildings got building permits?", "semantic",
     [["construction of a new multi-family building", "dwelling units"]]),
    ("Who made the motions to approve rezonings in the Zoning Committee?", "semantic",
     [["Moved by", "Zoning Committee: Approved"]]),
    # --- community: enough of them to tune the community similarity floor ---
    ("What do people think about data centers coming to Columbus?", "community", ["data center"]),
    ("What are students saying about Taylor Tower?", "community", ["Taylor Tower"]),
    ("Do people get towed for street sweeping near campus?", "community", ["street sweeping"]),
    ("What do residents think of Zone In Phase 2?", "community", ["Zone In Phase 2"]),
    ("Are people complaining about slumlords on the west side?", "community", ["slumlord"]),
    ("Why is there so much development on the southeast side?", "community", ["development boom"]),
    ("What do students think about luxury apartments near campus?", "community", ["luxury housing"]),
    ("Is anyone talking about Vision Zero and traffic deaths?", "community", ["Vision Zero"]),
    # --- added with the place-driven Reddit expansion: one per new topic search
    # and a few of the places, so the expansion is measured where it was aimed ---
    ("What do people think about the Flock license plate cameras?", "community", ["Flock"]),
    ("How do residents feel about tax abatements for developers?", "community", ["tax abatement"]),
    ("Are the new bike lanes popular?", "community", ["bike lane"]),
    ("Do people complain about snow removal on city streets?", "community", ["snow removal"]),
    ("Which bars are in trouble over their liquor permits?", "community", ["liquor permit"]),
    ("What do people think about food trucks in Columbus?", "community", ["food truck"]),
    ("Are evictions getting worse in Columbus?", "community", ["eviction"]),
    ("What is it like living in Italian Village?", "community", ["Italian Village"]),
    ("What are people saying about Parsons Avenue?", "community", ["Parsons Ave", "Parsons Avenue"]),
    ("Is Milo-Grogan changing?", "community", ["Milo-Grogan"]),
    # --- added with the liquor, food facility, and area commission sources.
    # Some are worded the way residents talk, not the way the records do:
    # "until 2:30 in the morning" for D-3A, "liquor license" for permit. ---
    ("Which liquor permits has City Council objected to?", "liquor",
     ["object to the renewal of liquor permit", "objection to the renewal of liquor permit"]),
    ("Who applied for a liquor permit on North High Street?", "liquor",
     [["Liquor permit application", "N High St"]]),
    ("Which places applied to serve alcohol until 2:30 in the morning?", "liquor", ["D-3A"]),
    ("Did Icon Jazz Lounge apply for a liquor license?", "liquor", ["Icon Jazz Lounge"]),
    ("Where are the licensed food trucks based?", "food_facility", ["mobile food vendor"]),
    ("Are any restaurants under enforcement by the health department?", "food_facility",
     ["Under Enforcement"]),
    ("Is Mama Mimi's on Henderson Road licensed by the health department?", "food_facility",
     ["MAMA MIMI'S"]),
    ("When does the University Area Commission meet?", "commission",
     [["University Area Commission", "It meets"]]),
    ("Who is the zoning chair for the Near East Area Commission?", "commission",
     [["Near East Area Commission", "Zoning committee chair"]]),
    # --- broad opinion questions: no named topic or place, the way most residents
    # ask. Every row above names one, so none of them caught that the 0.71 floor
    # left these with zero community posts (best matches at 0.700-0.701) ---
    ("What do residents think about the new apartments being built?", "community",
     ["development boom", "luxury housing"]),
    ("How do people feel about traffic on High Street?", "community",
     [["High St", "traffic"], ["High Street", "traffic"]]),
    # --- added with the health violations source. "Columbus Public Health's
    # inspection" appears only in violation records, so pairing a name or an
    # address with it labels the inspections and not the facility listing.
    # Narrowed by business type where a violation alone matches 1,000+ records
    # (BROAD_GROUND_TRUTH_CAP), which would truncate the labels. ---
    ("Which restaurants have been cited for pest problems?", "violations", ["Facilities: Pest control"]),
    ("Has Mama Mimi's had any health code violations?", "violations",
     [["MAMA MIMI'S", "Columbus Public Health's inspection"]]),
    ("Which restaurants on North High Street had critical violations?", "violations",
     [["Critical health violations", "N HIGH ST"]]),
    ("Were any bakeries cited for not keeping cold food cold enough?", "violations",
     [["a bakery at", "TCS, 41°F cold holding"]]),
    ("Did the health department find problems at 1126 N High St?", "violations",
     [["1126 N HIGH ST", "Columbus Public Health's inspection"]]),
    ("Which grocery stores had critical health violations?", "violations",
     [["Critical health violations", "a grocery store at"]]),
    ("Have any bars been cited over handwashing?", "violations", [["a bar at", "handwashing"]]),
    ("Which coffee shops don't have a certified food safety manager?", "violations",
     [["a coffee shop at", "Manager Level Food Safety Certification"]]),
    # --- added with the zoning code source: Title 34's use table and district
    # standards (parsed from the PDF's layout), and Title 33 by section. ---
    ("Can a restaurant with a drive-thru open in a CAC district?", "zoning_code",
     ["Eating and Drinking Establishment with Pickup Unit/Drive-Thru"]),
    ("How tall can buildings be in the Urban Core district?", "zoning_code", ["UCR D. Building Form"]),
    ("What is the front setback in the UGN-2 district?", "zoning_code", ["UGN-2 C. Building Placement"]),
    ("How many parking spaces does a restaurant need?", "zoning_code", ["Columbus City Code Section 3312.49"]),
    ("What does section 3312.49 of the zoning code require?", "zoning_code",
     ["Columbus City Code Section 3312.49"]),
    ("Where can a microbrewery open under the new zoning code?", "zoning_code",
     ["Micro-Brewery/Micro-Distillery"]),
    ("How much of a storefront has to be windows in the RAC district?", "zoning_code", ["RAC F. Facade"]),
    ("Do adult entertainment businesses need a special permit?", "zoning_code",
     [["adult entertainment establishment", "special permit"]]),
    # Uses named the way residents name them, not the way the use table does:
    # a bar is an "Eating and Drinking Establishment", a nail salon "Personal
    # Services". Only the B.40.020 definitions join the two.
    ("Can I open a bar in a UGN-2 district?", "zoning_code", ["Eating and Drinking Establishment (≤ 2,500 sf)"]),
    ("Can I open a nail salon in a CAC district?", "zoning_code", ["Personal Services (Office and Service Uses)"]),
]


# The line that answers a question, for questions whose answer is ONE row of a
# long document (a code section, a table). Recall counts the document as found
# whichever of its chunks came back, but the model only reads that chunk: "How
# many parking spaces does a restaurant need?" scored a hit while the chunk
# retrieved held only Retail rows, and the model answered 1 per 250 sq ft
# instead of 1 per 75. Answer@k checks the text the model actually sees.
ANSWER_PHRASES: dict[str, list[str]] = {
    "How many parking spaces does a restaurant need?":
        ["Eating and Drinking Establishment (Eating And/Or Drinking Establishments): minimum 1 space per 75 sq ft"],
    "Can a restaurant with a drive-thru open in a CAC district?":
        ["Pickup Unit/Drive-Thru (Food and Beverage Establishments): allowed in CAC"],
    # The district's Intent panel answers too: "Up to 12 Stories; Up to 16 Stories With Bonus".
    "How tall can buildings be in the Urban Core district?": ["Stories: 12 max.", "Up to 12 Stories"],
    "What is the front setback in the UGN-2 district?": ["Front (Facade Zone) (see note 1): 5' min.; 25' max."],
    "Where can a microbrewery open under the new zoning code?":
        ["Micro-Brewery/Micro-Distillery (Food and Beverage Establishments): allowed in"],
    "How much of a storefront has to be windows in the RAC district?":
        ["Ground Floor Facade, Non-Residential: Front 60% min."],
    "Do adult entertainment businesses need a special permit?": ["requires a special permit"],
    "Can I open a bar in a UGN-2 district?":
        ["Eating and Drinking Establishment (≤ 2,500 sf) (Food and Beverage Establishments): allowed in all districts"],
    "Can I open a nail salon in a CAC district?":
        ["Personal Services (Office and Service Uses): allowed in all districts"],
    "Which restaurants have been cited for pest problems?": ["Pest control"],
    "Were any bakeries cited for not keeping cold food cold enough?": ["41°F cold holding"],
    "Which coffee shops don't have a certified food safety manager?": ["Manager Level Food Safety Certification"],
}


_PERMIT_ADDR_RE = re.compile(r"\bat\s+(.+?),\s*Columbus, Ohio")
# Zoning case numbers (Z24-013, CV24-122) -- forbidden in paraphrases, like file numbers.
_CASE_NO_RE = re.compile(r"\b[A-Z]{1,4}\d{2}-\d{2,3}[A-Z]?\b")

_STREET_TYPES = {
    "ROAD": "rd", "RD": "road", "AVENUE": "ave", "AVE": "avenue", "STREET": "st",
    "ST": "street", "DRIVE": "dr", "DR": "drive", "BOULEVARD": "blvd", "BLVD": "boulevard",
    "COURT": "ct", "CT": "court", "LANE": "ln", "LN": "lane", "PLACE": "pl", "PL": "place",
    "PARKWAY": "pkwy", "PKWY": "parkway",
}
_DIRECTIONALS = {"N", "S", "E", "W", "NORTH", "SOUTH", "EAST", "WEST"}

_MONTHS = (
    "January", "February", "March", "April", "May", "June", "July",
    "August", "September", "October", "November", "December",
)


def _clean(text: str) -> str:
    return " ".join(text.split()).strip(" .,")


def resident_address(address: str) -> str:
    """'106 W. CASTLE ROAD.' -> '106 castle rd': how people actually type it.

    Drops a leading directional and periods, keeps only the first number of a
    range ('6955-6999' -> '6955'), and swaps the street type between its long
    and short form. Every one of these is a token BM25 can no longer lean on.
    """
    address = re.split(r"\s+(?:UNIT|APT|STE|SUITE|BLDG)\b", address, maxsplit=1, flags=re.I)[0]
    tokens = address.replace(".", " ").replace(",", " ").split()
    if not tokens:
        return ""
    out = [tokens[0].split("-")[0]]
    for i, token in enumerate(tokens[1:], start=1):
        upper = token.upper()
        if i == 1 and upper in _DIRECTIONALS and len(tokens) > 3:
            continue
        out.append(_STREET_TYPES.get(upper, token) if i == len(tokens) - 1 else token)
    return " ".join(out).lower()


def _fetch_ordinances(es, index: str, limit: int = 5000) -> list[dict[str, Any]]:
    """The Title chunk of every legistar ordinance -- one per document."""
    resp = es.search(
        index=index,
        size=limit,
        query={"bool": {"filter": [
            {"term": {"source": "legistar"}},
            {"term": {"section": "Title"}},
        ]}},
        collapse={"field": "doc_id"},
        _source=["doc_id", "title", "text", "file_number", "status", "date"],
    )
    return [h["_source"] for h in resp["hits"]["hits"]]


def _generate(doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Derive questions whose answer is provably this document."""
    out: list[dict[str, Any]] = []
    text = doc.get("text", "")
    doc_id = doc["doc_id"]
    file_number = (doc.get("file_number") or "").strip()

    match = _ADDRESS_RE.search(text) or _VARIANCE_ADDR_RE.search(text)
    address = _clean(match.group(1)) if match else ""

    def entry(question: str, qtype: str) -> dict[str, Any]:
        return {
            "question": question,
            "relevant_doc_ids": [doc_id],
            "type": qtype,
            "scope": "narrow",
            "origin": "generated",
        }

    if address:
        out.append(entry(f"What did Columbus City Council decide about {address.title()}?",
                         "address_lookup"))
        variant = resident_address(address)
        if variant and variant != address.lower():
            templates = (
                "what's going on at {a}?",
                "anything happening at {a}",
                "did the city approve something at {a}?",
            )
            # Template chosen by the record's id number, so it varies across
            # questions but is stable across rebuilds.
            pick = int(re.sub(r"\D", "", doc_id) or 0) % len(templates)
            question = entry(templates[pick].format(a=variant), "address_variant")
            # Every document about this address is a right answer, not just
            # this one (amendments, companion variances).
            question["resolve"] = {"title_phrase": address}
            out.append(question)
    if file_number:
        out.append(entry(f"What is ordinance {file_number} about?", "file_number"))

    from_to = _FROM_TO_RE.search(text)
    if from_to and address:
        # Deliberately does NOT name the address -- the retriever must find the
        # property from the zoning change alone.
        #
        # This is a BROAD question, and labelling it narrow made the metric lie.
        # "Which property was rezoned to CPD?" has 22 correct answers in our
        # corpus; our first version labelled exactly one of them, so retrieval
        # returned five perfectly good CPD rezonings and scored four as misses.
        # Ground truth is resolved at build time to every document carrying that
        # target district, and the question is scored with precision@k.
        target = _clean(from_to.group(2))
        code = target.split(",")[0].strip().upper()
        out.append({
            "question": f"Which property was rezoned to {target}?",
            "relevant_doc_ids": [],           # filled in by _resolve_attribute
            "type": "district_change",
            "scope": "broad",
            "origin": "generated",
            "resolve": {"attribute": "to_district", "value": code},
        })
    return out


def _fetch_permits(es, index: str, limit: int = 5000) -> list[dict[str, Any]]:
    """One chunk per building permit (permits are single-chunk documents)."""
    try:
        resp = es.search(
            index=index,
            size=limit,
            query={"bool": {"filter": [{"term": {"source": "permits"}}]}},
            collapse={"field": "doc_id"},
            _source=["doc_id", "title", "text", "attributes", "date"],
        )
    except Exception:
        return []
    return [h["_source"] for h in resp["hits"]["hits"]]


def _generate_permit(doc: dict[str, Any]) -> list[dict[str, Any]]:
    match = _PERMIT_ADDR_RE.search(doc.get("text", ""))
    if not match:
        return []
    address = _clean(match.group(1))
    variant = resident_address(address)
    demolition = (doc.get("attributes") or {}).get("permit_work") == "demolition"
    template = "is the building at {a} being torn down?" if demolition else "what is being built at {a}?"
    return [{
        "question": template.format(a=variant),
        "relevant_doc_ids": [doc["doc_id"]],
        "type": "permit_lookup",
        "scope": "narrow",
        "origin": "generated",
        "resolve": {"title_phrase": address, "source": "permits"},
    }]


def _resolve_title_phrase(es, index: str, spec: dict[str, Any]) -> list[str]:
    filters: list[dict[str, Any]] = [{"match_phrase": {"title": spec["title_phrase"]}}]
    if spec.get("source"):
        filters.append({"term": {"source": spec["source"]}})
    resp = es.search(
        index=index,
        size=BROAD_GROUND_TRUTH_CAP,
        query={"bool": {"filter": filters}},
        collapse={"field": "doc_id"},
        _source=["doc_id"],
    )
    return [h["_source"]["doc_id"] for h in resp["hits"]["hits"]]


def _date_range_docs(es, index: str, filters: list[dict[str, Any]], gte: str, lte: str) -> list[str]:
    resp = es.search(
        index=index,
        size=BROAD_GROUND_TRUTH_CAP,
        query={"bool": {"filter": [*filters, {"range": {"date": {"gte": gte, "lte": lte}}}]}},
        collapse={"field": "doc_id"},
        _source=["doc_id"],
    )
    return [h["_source"]["doc_id"] for h in resp["hits"]["hits"]]


def _temporal_questions(es, index: str, seed: int, per_kind: int = 3) -> list[dict[str, Any]]:
    """Questions whose ground truth is a date range.

    Recency weighting is off by default because every setting lost MRR on a set
    with no time-sensitive questions -- which proves nothing about time-sensitive
    questions. These are that missing half.
    """
    kinds = [
        ("rezoning", "What was rezoned in {when}?",
         [{"term": {"source": "legistar"}}, {"match_phrase": {"title": "Rezoning"}}]),
        ("demolition", "What demolition permits were issued in {when}?",
         [{"term": {"source": "permits"}}, {"term": {"attributes.permit_work": "demolition"}}]),
    ]
    rng = random.Random(seed)
    out: list[dict[str, Any]] = []
    for kind, template, filters in kinds:
        resp = es.search(
            index=index,
            size=0,
            query={"bool": {"filter": filters}},
            aggs={"months": {"date_histogram": {"field": "date", "calendar_interval": "month",
                                                "min_doc_count": 3}},
                  "latest": {"max": {"field": "date"}}},
        )
        buckets = resp["aggregations"]["months"]["buckets"]
        latest = resp["aggregations"]["latest"].get("value_as_string")
        if latest:
            # "Most recent" = the last 90 days of what the index holds.
            end = latest[:10]
            start = (date.fromisoformat(end) - timedelta(days=90)).isoformat()
            doc_ids = _date_range_docs(es, index, filters, start, end)
            if doc_ids:
                noun = "rezonings" if kind == "rezoning" else "demolition permits"
                out.append({
                    "question": f"What are the most recent {noun}?",
                    "relevant_doc_ids": doc_ids,
                    "type": "temporal",
                    "scope": "broad",
                    "origin": "generated",
                })
        for bucket in rng.sample(buckets, min(per_kind, len(buckets))):
            month = date.fromisoformat(bucket["key_as_string"][:10])
            last = (month.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
            doc_ids = _date_range_docs(es, index, filters, month.isoformat(), last.isoformat())
            if doc_ids:
                out.append({
                    "question": template.format(when=f"{_MONTHS[month.month - 1]} {month.year}"),
                    "relevant_doc_ids": doc_ids,
                    "type": "temporal",
                    "scope": "broad",
                    "origin": "generated",
                })
    return out


PARAPHRASE_SYSTEM = """You write the questions Columbus, Ohio residents type into a city records search box. Residents have NOT read the record. They use everyday words ("apartments", "tear down", "the city's contract with"), not legal or zoning terms."""

PARAPHRASE_USER = """PUBLIC RECORD
Title: {title}
{text}

Write ONE question, under 20 words, that a resident would ask and that this record answers. Rules:
- No file numbers, case numbers, or permit numbers.
- No street NUMBER. You may use the street name or neighborhood.
- Do not copy phrases from the title; say it the way a neighbor would.
Output only the question."""


def paraphrase_problems(question: str, doc: dict[str, Any]) -> list[str]:
    """Mechanical reasons to reject an LLM-written paraphrase question."""
    problems: list[str] = []
    words = question.split()
    if not 4 <= len(words) <= 30:
        problems.append("length")
    file_number = (doc.get("file_number") or "").strip()
    if file_number and file_number.lower() in question.lower():
        problems.append("file number")
    if _CASE_NO_RE.search(question.upper()):
        problems.append("case number")
    street_number = re.match(r"\s*(\d+)", doc.get("address") or "")
    if street_number and re.search(rf"\b{street_number.group(1)}\b", question):
        problems.append("street number")
    title_words = re.findall(r"[a-z0-9]+", (doc.get("title") or "").lower())
    title_grams = {tuple(title_words[i : i + 4]) for i in range(len(title_words) - 3)}
    q_words = re.findall(r"[a-z0-9]+", question.lower())
    if any(tuple(q_words[i : i + 4]) in title_grams for i in range(len(q_words) - 3)):
        problems.append("copies title")
    return problems


def _paraphrase_candidates(es, index: str) -> dict[str, list[dict[str, Any]]]:
    """First chunk of every document, grouped by stratum (body or source)."""
    resp = es.search(
        index=index,
        size=10000,
        query={"bool": {"filter": [
            {"terms": {"source": ["legistar", "permits"]}},
            {"term": {"chunk_index": 0}},
        ]}},
        _source=["doc_id", "title", "text", "file_number", "body_name", "source"],
    )
    strata: dict[str, list[dict[str, Any]]] = {}
    for hit in resp["hits"]["hits"]:
        doc = hit["_source"]
        match = _ADDRESS_RE.search(doc["text"]) or _VARIANCE_ADDR_RE.search(doc["text"]) \
            or _PERMIT_ADDR_RE.search(doc["text"])
        doc["address"] = _clean(match.group(1)) if match else ""
        key = "permits" if doc["source"] == "permits" else doc.get("body_name") or "legistar"
        strata.setdefault(key, []).append(doc)
    return strata


def _paraphrase_questions(
    es, index: str, generate, per_stratum: int, seed: int, log=print
) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    out: list[dict[str, Any]] = []
    for stratum, docs in sorted(_paraphrase_candidates(es, index).items()):
        rng.shuffle(docs)
        kept = 0
        for doc in docs:
            if kept >= per_stratum:
                break
            body = doc["text"].removeprefix(doc["title"]).strip()[:1500]
            try:
                question = generate(
                    PARAPHRASE_SYSTEM, PARAPHRASE_USER.format(title=doc["title"], text=body)
                )
            except Exception as exc:
                log(f"  ! paraphrase generation failed: {exc}")
                return out
            question = " ".join(question.strip().strip('"').split())
            problems = paraphrase_problems(question, doc)
            if problems:
                log(f"  - rejected ({', '.join(problems)}): {question[:70]}")
                continue
            out.append({
                "question": question,
                "relevant_doc_ids": [doc["doc_id"]],
                "type": "paraphrase",
                "scope": "narrow",
                "origin": "llm",
                "stratum": stratum,
            })
            kept += 1
        log(f"  paraphrase {stratum[:40]:<42} {kept}")
    return out


def _resolve_attribute(es, index: str, question: dict[str, Any]) -> list[str]:
    """Ground truth for an attribute question: every document carrying it."""
    spec = question["resolve"]
    if "title_phrase" in spec:
        return _resolve_title_phrase(es, index, spec)
    resp = es.search(
        index=index,
        size=BROAD_GROUND_TRUTH_CAP,
        query={"bool": {"filter": [{"term": {f"attributes.{spec['attribute']}": spec["value"]}}]}},
        collapse={"field": "doc_id"},
        _source=["doc_id"],
    )
    return [h["_source"]["doc_id"] for h in resp["hits"]["hits"]]


def _resolve_handwritten(
    es, index: str, log=print, skip: set[str] | frozenset[str] = frozenset()
) -> list[dict[str, Any]]:
    """Attach ground truth to the handwritten questions by searching the index."""
    resolved: list[dict[str, Any]] = []
    for question, qtype, phrases in HANDWRITTEN:
        if question in skip:
            continue
        should = [
            {"bool": {"filter": [{"match_phrase": {"text": q}} for q in p]}}
            if isinstance(p, list)
            else {"match_phrase": {"text": p}}
            for p in phrases
        ]
        resp = es.search(
            index=index,
            size=BROAD_GROUND_TRUTH_CAP,
            query={"bool": {"should": should, "minimum_should_match": 1}},
            collapse={"field": "doc_id"},
            _source=["doc_id"],
        )
        doc_ids = [h["_source"]["doc_id"] for h in resp["hits"]["hits"]]
        if not doc_ids:
            log(f"  ! no ground truth for {question!r} -- skipping")
            continue
        resolved.append({
            "question": question,
            "relevant_doc_ids": doc_ids,
            "type": qtype,
            "scope": "broad",
            "origin": "handwritten",
            "match_phrases": phrases,
        })
        log(f"  {question[:52]:<54} {len(doc_ids):>4} relevant docs")
    return resolved


def build_question_set(
    es,
    index: str,
    n: int = 30,
    seed: int = 5914,
    path: Path = DEFAULT_QUESTIONS_PATH,
    log=print,
    paraphrase=None,
    paraphrase_per_stratum: int = 4,
) -> dict[str, Any]:
    """Generate the question set and write it to `path`.

    `paraphrase` is an optional `generate(system, user) -> str` callable (an
    LLM). Without it the paraphrase category is skipped.
    """
    ordinances = _fetch_ordinances(es, index)
    permit_docs = _fetch_permits(es, index)
    log(f"Found {len(ordinances)} legistar ordinances and {len(permit_docs)} permits in the index")

    by_type: dict[str, list[dict[str, Any]]] = {}
    for doc in ordinances:
        for question in _generate(doc):
            by_type.setdefault(question["type"], []).append(question)
    for doc in permit_docs:
        for question in _generate_permit(doc):
            by_type.setdefault(question["type"], []).append(question)

    # Sample EVENLY across question types rather than taking a flat random
    # slice. A flat sample follows the natural distribution of the corpus, and
    # `district_change` questions are rare (they need both an address and a
    # parseable From:/To: clause) -- our first eval set ended up with exactly
    # ONE of them out of 38. A category with n=1 cannot distinguish a fix from
    # noise, which is precisely the category we most needed to measure.
    random.seed(seed)
    per_type = max(1, n // max(1, len(by_type)))
    generated: list[dict[str, Any]] = []
    for qtype in sorted(by_type):
        pool = by_type[qtype]
        random.shuffle(pool)
        generated.extend(pool[:per_type])
        log(f"  {qtype:<18} {min(per_type, len(pool)):>3} of {len(pool)} available")

    # Resolve full ground truth for attribute-based questions, and drop any
    # whose target district no longer exists in the index.
    resolved_generated: list[dict[str, Any]] = []
    for question in generated:
        if "resolve" in question:
            doc_ids = _resolve_attribute(es, index, question)
            if not doc_ids:
                continue
            question["relevant_doc_ids"] = doc_ids
            question.pop("resolve")
        resolved_generated.append(question)
    generated = resolved_generated

    generated.extend(_temporal_questions(es, index, seed))
    if paraphrase is not None:
        generated.extend(
            _paraphrase_questions(es, index, paraphrase, paraphrase_per_stratum, seed, log=log)
        )
    else:
        log("  (no --paraphrase-model: skipping the paraphrase category)")

    log(f"Generated {len(generated)} questions")

    handwritten = _resolve_handwritten(es, index, log=log)
    log(f"Resolved {len(handwritten)} handwritten questions")

    payload = {
        "_note": (
            "address_lookup/file_number/district_change reuse each document's own "
            "vocabulary and are easy by construction. address_variant, "
            "permit_lookup, paraphrase, temporal, and the handwritten rows are "
            "the meaningful signal; see cite/eval/questions.py."
        ),
        "seed": seed,
        "index": index,
        "questions": generated + handwritten,
    }

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n")
    return payload


def refresh_handwritten(
    es, index: str, path: Path = DEFAULT_QUESTIONS_PATH, log=print, new_only: bool = False
) -> dict[str, Any]:
    """Re-resolve the handwritten rows' ground truth, keeping every generated row.

    Handwritten ground truth is "every document matching these phrases", so it
    goes stale when a source grows: after a Reddit expansion, new threads about
    data centers are correct answers that the stored labels would score as
    misses. A full `build_question_set` would fix that but also regenerate the
    paraphrase rows -- LLM output, not reproducible -- so a before/after
    comparison would no longer be on the same questions. This changes only
    what the corpus change invalidated.

    `new_only` keeps every stored row as it is and resolves only handwritten
    questions the file does not have yet. Use it when a NEW source lands:
    re-resolving the old rows by phrase would label the new source's records
    as answers to them ("Parsons Avenue" matches 184 restaurant inspections),
    hiding exactly the crowding the comparison is meant to catch.
    """
    payload = json.loads(path.read_text())
    if new_only:
        stored = {q["question"] for q in payload["questions"] if q.get("origin") == "handwritten"}
        payload["questions"] += _resolve_handwritten(es, index, log=log, skip=stored)
        path.write_text(json.dumps(payload, indent=2) + "\n")
        return payload
    generated = [q for q in payload["questions"] if q.get("origin") != "handwritten"]
    handwritten = _resolve_handwritten(es, index, log=log)
    payload["questions"] = generated + handwritten
    path.write_text(json.dumps(payload, indent=2) + "\n")
    return payload


def load_questions(path: Path = DEFAULT_QUESTIONS_PATH) -> list[dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(
            f"No question set at {path}. Build one with: cite eval-set"
        )
    return json.loads(path.read_text())["questions"]
