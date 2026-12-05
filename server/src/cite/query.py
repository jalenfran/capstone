"""Query understanding: turning phrases in a question into structured filters.

Some questions are not really about *text* at all. "Which property was rezoned
to R-4?" names an attribute, and answering it by matching words is hopeless --
"Residential" and "District" appear in almost every ordinance in the corpus, so
BM25 returns noise and the embedding returns generically similar rezonings.
Measured Recall@5 for that question type was 0.333.

The fix is to recognise the attribute and filter on it. The risk is false
positives: reading "to A" in "rezoned to a new use" as a district code would
silently filter the corpus down to nothing.

So detection is **validated against the vocabulary actually present in the
index**, never against a guessed pattern. A code that no document declares
cannot be extracted, which makes an over-eager match impossible by construction.
"""

from __future__ import annotations

import logging
import re
import time
from calendar import monthrange
from typing import Any

log = logging.getLogger(__name__)

# Record identifiers: ordinance file numbers (3400-2024), code enforcement case
# ids (24440-00184), permit ids (NEWM2406308), zoning case numbers (CV24-122).
# Anything with a digit, 6+ characters, made of the characters identifiers use.
# Like districts, a candidate only counts once the index confirms it exists.
_IDENTIFIER_RE = re.compile(r"\b(?=[A-Za-z0-9-]*\d)[A-Za-z0-9][A-Za-z0-9-]{4,18}[A-Za-z0-9]\b")
# Zoning code sections, Title 33 (3312.49) and Title 34 (E.20.080): the dots
# keep them out of the pattern above, and their shapes are narrow enough to
# need no 6-char floor.
_CODE_SECTION_RE = re.compile(r"\b(?:33\d\d\.\d{2,4}[A-Za-z]?|[A-Ha-h]\.\d{2}\.\d{3})\b")

# A street address as a resident types it: "2405 mccutcheon road",
# "106 W. Castle Rd". The street type is required -- it is what separates an
# address from "40 apartments" or "2025 rezonings".
#
# _NOT_STREET_NAME excludes filler that otherwise gets swallowed into the street
# name: "the 1000 block of Parsons Avenue" -- ordinary civic phrasing -- parsed
# as the address "1000 block of parsons". That mattered for more than the junk
# pin, which matches nothing and is harmless: the premises exclusion in
# esindex.hybrid_search keys off address_candidates() being non-empty, so a
# question about a block dropped every liquor permit, food facility and area
# commission from the results -- the records most likely to answer it.
_NOT_STREET_NAME = r"(?:block|of|the|a|an|and|near|between|at|on|in)"
# Street names that start with a digit are ordinary here -- "E 5th Ave",
# "898 3rd Street" -- so a name token may begin with one. The street type stays
# required, which is what keeps "40 apartments" and "2025 rezonings" out.
_STREET_NAME_TOKEN = r"(?:(?!" + _NOT_STREET_NAME + r"\s)[A-Za-z0-9][A-Za-z0-9'-]*\s+)"
_STREET_TYPES = (
    r"st|street|ave|avenue|rd|road|blvd|boulevard|dr|drive|ct|court|ln|lane|"
    r"pl|place|pkwy|parkway|way|pike|hwy|highway"
)
# Broadway is its own street type: "201 N Broadway" carries no Ave/St/Rd for
# the main pattern to anchor on. It is a separate alternative rather than an
# entry in _STREET_TYPES so that the "name required" rule still holds there.
_ADDRESS_RE = re.compile(
    r"\b(\d{1,6})\s+(?:(?:[NSEW]|north|south|east|west)\.?\s+)?"
    r"(?:(" + _STREET_NAME_TOKEN + r"{1,3}?)(?:" + _STREET_TYPES + r")\b\.?"
    r"|(broadway)\b)",
    re.I,
)

_MONTHS = {
    name: number
    for number, names in enumerate(
        [("january", "jan"), ("february", "feb"), ("march", "mar"), ("april", "apr"),
         ("may",), ("june", "jun"), ("july", "jul"), ("august", "aug"),
         ("september", "sep", "sept"), ("october", "oct"), ("november", "nov"),
         ("december", "dec")],
        start=1,
    )
    for name in names
}
_MONTH_YEAR_RE = re.compile(
    r"\b(?:in|during|from|since)\s+(" + "|".join(sorted(_MONTHS, key=len, reverse=True))
    + r")\.?,?\s+(20\d{2})\b",
    re.I,
)
_YEAR_RE = re.compile(r"\b(?:in|during)\s+(20\d{2})\b", re.I)
_RECENT_RE = re.compile(r"\b(?:most recent(?:ly)?|recent(?:ly)?|latest|lately)\b", re.I)

# A question that asks what residents think. Kept to phrasings that name the
# people or the opinion outright: on the 137-question eval set this matches 16
# of the 23 community questions and none of the 114 official-record ones.
_WHO = r"(?:residents?|people|neighbors?|students?|locals?|columbusites?|folks|commenters?|redditors?)"
# Every branch that names the people also needs an opinion word after them:
# "what do residents need for a permit?", "are people allowed to park...?" and
# "has anyone been cited...?" are factual questions that merely mention people.
_FEEL = (
    r"(?:think|thinking|thought|say|saying|said|feel|feeling|felt|complain|complaining|complained"
    r"|want|like|hate|dislike|love|make\s+of|talk|talking|discuss|discussing|react|reacting|post|posting)"
)
_MOOD = (
    r"(?:upset|angry|mad|happy|excited|worried|concerned|frustrated|annoyed|unhappy|pleased|opposed"
    r"|supportive|for|against|okay|ok|fine|complaining|saying|talking|having\s+(?:problems|trouble|issues))"
)
_OPINION_RE = re.compile(
    rf"""\b(?:
        what\s+(?:do|did|are|were)\s+{_WHO}\s+(?:really\s+)?{_FEEL}\b
      | {_WHO}\s+(?:{_FEEL}|(?:are|were|seem|seemed|get|got)\s+{_MOOD})\b
      | how\s+(?:do|did)\s+{_WHO}\s+(?:feel|react)\b
      | what(?:['’]s|\s+is)\s+the\s+(?:sentiment|reaction|opinion|vibe|consensus)\b
      | opinions?\s+(?:on|about|of)\b
      | thoughts\s+on\b
      | (?:is|has|does|did)\s+anyone\s+(?:else\s+)?(?:{_FEEL}|been\s+(?:talking|complaining|saying|posting))\b
      | are\s+{_WHO}\s+{_MOOD}\b
    )""",
    re.I | re.X,
)

# Words that follow "to"/"from" and are emphatically not district codes.
_STOPWORDS = {"A", "AN", "THE", "BE", "ALLOW", "IT", "US", "ME", "MY", "NEW"}

# "rezoned to X", "changed from X", "To: X". The code itself is validated
# against the index vocabulary afterwards, so this only has to be roughly right.
_TO_RE = re.compile(r"\b(?:to|into)\b[:\s]+([A-Za-z0-9][A-Za-z0-9-]{0,12})", re.I)
_FROM_RE = re.compile(r"\bfrom\b[:\s]+([A-Za-z0-9][A-Za-z0-9-]{0,12})", re.I)


# How long a district vocabulary is trusted. Indexing runs in a separate CLI
# process that cannot clear the API's cache, so an expiry is what lets a
# running API pick up codes from a re-index.
VOCABULARY_TTL_SECONDS = 300.0

_vocabulary_cache: dict[tuple[int, str], tuple[float, frozenset[str]]] = {}


def district_vocabulary(es, index: str) -> frozenset[str]:
    """Every district code that appears in the index, as uppercase strings.

    Cheap (one terms aggregation) and cached per client+index for
    VOCABULARY_TTL_SECONDS. A failed lookup is NOT cached: before, a first
    lookup made while Elasticsearch was still starting stored an empty set for
    the life of the API process, silently disabling "rezoned to X" filtering.
    """
    key = (id(es), index)
    cached = _vocabulary_cache.get(key)
    if cached and cached[0] > time.monotonic():
        return cached[1]

    codes: set[str] = set()
    try:
        resp = es.search(
            index=index,
            size=0,
            aggs={
                field: {"terms": {"field": f"attributes.{field}", "size": 200}}
                for field in ("to_district", "from_district")
            },
        )
        for field in ("to_district", "from_district"):
            for bucket in resp["aggregations"][field]["buckets"]:
                codes.add(str(bucket["key"]).upper())
    except Exception as exc:
        # No attributes indexed yet, or ES unhappy. Degrade to "no filtering"
        # for this question, and ask again next time.
        log.debug("district vocabulary unavailable: %s", exc)
        return frozenset()

    result = frozenset(codes)
    _vocabulary_cache[key] = (time.monotonic() + VOCABULARY_TTL_SECONDS, result)
    return result


def parse_district_filters(query: str, vocabulary: frozenset[str]) -> dict[str, str]:
    """Extract {'to_district': 'R-4'} from a natural-language question.

    Returns {} unless a candidate matches a code that genuinely exists in the
    index, so a filter can never reduce the corpus to zero by accident.
    """
    if not vocabulary or not query:
        return {}

    found: dict[str, str] = {}
    for key, pattern in (("to_district", _TO_RE), ("from_district", _FROM_RE)):
        for match in pattern.finditer(query):
            candidate = match.group(1).strip(" ,.;:").upper()
            if candidate in _STOPWORDS:
                continue
            if candidate in vocabulary:
                found[key] = candidate
                break
    return found


def parse_date_range(query: str) -> tuple[str, str] | None:
    """('2025-03-01', '2025-03-31') for "...in March 2025?", or a whole year for
    "...in 2025?". None when the question names no period.

    "March 2025" is two tokens that appear in thousands of documents, so BM25
    and the embedding both treat it as noise; measured Recall@5 on month
    questions was 0.250 before this existed.
    """
    match = _MONTH_YEAR_RE.search(query or "")
    if match:
        month = _MONTHS[match.group(1).lower()]
        year = int(match.group(2))
        return f"{year}-{month:02d}-01", f"{year}-{month:02d}-{monthrange(year, month)[1]:02d}"
    match = _YEAR_RE.search(query or "")
    if match:
        return f"{match.group(1)}-01-01", f"{match.group(1)}-12-31"
    return None


# A question about health records says so. Without this, inspection records
# answered any question naming a kind of place: "How far does a bar have to be
# from a school?" (a zoning separation rule) got four "Health violations at a
# bar" records after the one section that answers it.
_HEALTH_RE = re.compile(
    r"\b(?:health|inspect\w*|violat\w*|cited|citations?|critical|sanitar\w*|sanitation|clean\w*|dirty"
    r"|filthy|gross|pests?|roach\w*|cockroach\w*|rodents?|rats?|mice|mouse|droppings|flies|food[- ]safety"
    r"|food\s+poisoning|sick|temperatures?|hygien\w*|hand\s*wash\w*|hairnets?|gloves?|unsafe|unsanitary"
    r"|shut\s+down|closed\s+down|enforcement)\b",
    re.I,
)
# Inspection records allowed in a result list when the question is not about them.
UNASKED_HEALTH_RECORDS = 2


def wants_health_records(query: str) -> bool:
    """Does the question ask about inspections, violations, or cleanliness?"""
    return bool(_HEALTH_RE.search(query or ""))


def wants_recency(query: str) -> bool:
    """True for "what are the most recent rezonings?" and the like.

    Recency decay stays off globally (config.py explains why); a question that
    asks for the latest records is the one case where age IS relevance.
    """
    return bool(_RECENT_RE.search(query or ""))


def wants_community(query: str) -> bool:
    """True for "what do residents think about...?" and the like.

    Used to pick the community similarity floor (esindex.community_floor): a
    question that asks for residents' opinions should not have its borderline
    but relevant threads cut by a floor raised to keep Reddit out of factual
    answers.
    """
    return bool(_OPINION_RE.search(query or ""))


def date_range_has_documents(es, index: str, date_range: tuple[str, str]) -> bool:
    """Validate a date filter the way districts are validated: never apply one
    that would reduce the corpus to nothing."""
    try:
        resp = es.count(
            index=index, query={"range": {"date": {"gte": date_range[0], "lte": date_range[1]}}}
        )
        return resp["count"] > 0
    except Exception as exc:
        log.debug("date range check failed: %s", exc)
        return False


def identifier_candidates(query: str) -> list[str]:
    """Tokens in `query` shaped like a record identifier, uppercased, deduplicated."""
    found = [m.group(0).upper() for m in _CODE_SECTION_RE.finditer(query or "")]
    found += [m.group(0).upper() for m in _IDENTIFIER_RE.finditer(query or "")]
    return list(dict.fromkeys(found))


def exact_identifier_matches(
    es, index: str, query: str, filters: list[dict[str, Any]] | None = None, size: int = 5
) -> list[dict[str, Any]]:
    """Chunks whose `file_number` is exactly an identifier named in `query`.

    "What is ordinance 3400-2024 about?" has exactly one right answer, and BM25
    ranks it first -- but RRF then let documents ranked ~15th by BOTH retrievers
    outscore it, because agreement between two noisy lists beats a single
    confident one: 1/75 + 1/71 > 1/61. When the user names a record that
    exists, they get that record. Returns [] when nothing matches, so a
    number-shaped word that is not an identifier changes nothing.
    """
    candidates = identifier_candidates(query)
    if not candidates:
        return []
    try:
        resp = es.search(
            index=index,
            size=size,
            query={"bool": {"filter": [{"terms": {"file_number": candidates}}, *(filters or [])]}},
            # The Title chunk is the one that says what the record IS.
            sort=[{"chunk_index": "asc"}],
            collapse={"field": "doc_id"},
            _source={"excludes": ["embedding"]},
        )
    except Exception as exc:
        log.debug("identifier lookup failed: %s", exc)
        return []
    return list(resp["hits"]["hits"])


def address_candidates(query: str) -> list[str]:
    """"<house number> <street name>" phrases in `query`, lowercased.

    The directional and street type are dropped: titles say "W. CASTLE ROAD"
    where residents type "castle rd", so the match is on number + name, with
    slop for a directional in between (see `exact_address_matches`)."""
    found = []
    for match in _ADDRESS_RE.finditer(query or ""):
        name = match.group(2) or match.group(3) or ""
        found.append(f"{match.group(1)} {' '.join(name.split())}".lower())
    return list(dict.fromkeys(found))


# Sources with many dated records per premises: one health inspection per
# visit, ~4 per facility and up to 30. Without a cap, three inspections of
# MILO'S DELI were the whole top 3 for "Is Milo-Grogan changing?". Two keeps a
# trend (this inspection and the one before) without letting one facility
# crowd out everything else.
PER_PREMISES_SOURCES = frozenset({"violations"})
MAX_PER_PREMISES = 2


def cap_per_premises(hits: list[dict[str, Any]], cap: int = MAX_PER_PREMISES) -> list[dict[str, Any]]:
    """Keep at most `cap` records per premises (source + facility id) from a
    PER_PREMISES_SOURCES source, preserving order. Other hits pass through."""
    seen: dict[tuple[str, str], int] = {}
    kept = []
    for hit in hits:
        src = hit["_source"]
        if src.get("source") in PER_PREMISES_SOURCES:
            key = (src["source"], src.get("file_number") or src.get("doc_id"))
            seen[key] = seen.get(key, 0) + 1
            if seen[key] > cap:
                continue
        kept.append(hit)
    return kept


def exact_address_matches(
    es, index: str, query: str, filters: list[dict[str, Any]] | None = None, size: int = 5
) -> list[dict[str, Any]]:
    """Official records whose title carries an address named in `query`.

    The address counterpart of `exact_identifier_matches`, for the same
    reason. "did the city approve something at 2405 mccutcheon road?" had the
    right council variance at BM25 rank 1, but kNN did not return it, and at
    kNN weight 1.5 any document in kNN's top ~30 outscores a BM25-only #1
    (1.5/(60+30) > 1/61). Two permits for 2235 McCutcheon Rd, ranked well by
    both, pushed it out of the top 10. An address is as exact as a file
    number; when the user names one that a record carries, they get it.

    Titles only, and official only: a Reddit title naming the address is
    commentary, not the record. `slop=1` lets "2405 mccutcheon" match
    "2405 W. MCCUTCHEON" -- the directional residents leave out.
    """
    candidates = address_candidates(query)
    if not candidates:
        return []
    try:
        resp = es.search(
            index=index,
            # Over-fetch: an address with a restaurant has one record per
            # inspection, and those must not fill every slot ahead of the
            # rezoning at the same address. Capped below, newest first.
            size=size * 6,
            query={"bool": {
                "should": [{"match_phrase": {"title": {"query": c, "slop": 1}}} for c in candidates],
                "minimum_should_match": 1,
                "filter": [{"term": {"tier": "official"}}, *(filters or [])],
            }},
            sort=[{"chunk_index": "asc"}, {"date": {"order": "desc", "missing": "_last"}}],
            collapse={"field": "doc_id"},
            _source={"excludes": ["embedding"]},
        )
    except Exception as exc:
        log.debug("address lookup failed: %s", exc)
        return []
    return cap_per_premises(list(resp["hits"]["hits"]))[:size]


def understand(es, index: str, query: str) -> dict[str, Any]:
    """All structured signals we can pull out of a question.

    Currently districts. Date ranges are understood separately
    (`parse_date_range`) because they become a range filter, not a term filter;
    zip codes and committees would belong here.
    """
    return parse_district_filters(query, district_vocabulary(es, index))
