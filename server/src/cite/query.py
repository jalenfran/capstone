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
from calendar import monthrange
from typing import Any

log = logging.getLogger(__name__)

# Record identifiers: ordinance file numbers (3400-2024), code enforcement case
# ids (24440-00184), permit ids (NEWM2406308), zoning case numbers (CV24-122).
# Anything with a digit, 6+ characters, made of the characters identifiers use.
# Like districts, a candidate only counts once the index confirms it exists.
_IDENTIFIER_RE = re.compile(r"\b(?=[A-Za-z0-9-]*\d)[A-Za-z0-9][A-Za-z0-9-]{4,18}[A-Za-z0-9]\b")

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
# Phrasings that mean "age is the relevance signal here". Residents rarely say
# "most recent" -- they say "newest", "what's happening right now", "current".
#
# Bare "new" is deliberately absent, and that is the whole subtlety of this
# regex: the corpus contains streets named NEW ALBANY RD and permits classified
# as "new structure", so "what is being built at 123 New Albany Rd?" would start
# decaying an address lookup by age. That is exactly the failure that made global
# recency lose MRR in Sprint 1. "newest" is safe; "new" is not.
_RECENT_RE = re.compile(
    r"\b(?:most recent(?:ly)?|recent(?:ly)?|latest|lately|newest"
    r"|right now|these days|nowadays|up[- ]to[- ]date)\b",
    re.I,
)

# Words that follow "to"/"from" and are emphatically not district codes.
_STOPWORDS = {"A", "AN", "THE", "BE", "ALLOW", "IT", "US", "ME", "MY", "NEW"}

# "rezoned to X", "changed from X", "To: X". The code itself is validated
# against the index vocabulary afterwards, so this only has to be roughly right.
_TO_RE = re.compile(r"\b(?:to|into)\b[:\s]+([A-Za-z0-9][A-Za-z0-9-]{0,12})", re.I)
_FROM_RE = re.compile(r"\bfrom\b[:\s]+([A-Za-z0-9][A-Za-z0-9-]{0,12})", re.I)


def district_vocabulary(es, index: str) -> frozenset[str]:
    """Every district code that appears in the index, as uppercase strings.

    Cheap (one terms aggregation) and cached per client+index, because it
    changes only when the corpus is re-ingested.
    """
    cache: dict[tuple[int, str], frozenset[str]] = getattr(
        district_vocabulary, "_cache", {}
    )
    key = (id(es), index)
    if key in cache:
        return cache[key]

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
        # rather than failing the search.
        log.debug("district vocabulary unavailable: %s", exc)

    result = frozenset(codes)
    cache[key] = result
    district_vocabulary._cache = cache  # type: ignore[attr-defined]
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


def wants_recency(query: str) -> bool:
    """True for "what are the most recent rezonings?" and the like.

    Recency decay stays off globally (config.py explains why); a question that
    asks for the latest records is the one case where age IS relevance.
    """
    return bool(_RECENT_RE.search(query or ""))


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
    return list(dict.fromkeys(m.group(0).upper() for m in _IDENTIFIER_RE.finditer(query or "")))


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


def understand(es, index: str, query: str) -> dict[str, Any]:
    """All structured signals we can pull out of a question.

    Currently districts. Date ranges are understood separately
    (`parse_date_range`) because they become a range filter, not a term filter;
    zip codes and committees would belong here.
    """
    return parse_district_filters(query, district_vocabulary(es, index))
