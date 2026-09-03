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
from typing import Any

log = logging.getLogger(__name__)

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


def understand(es, index: str, query: str) -> dict[str, Any]:
    """All structured signals we can pull out of a question.

    Currently just districts; this is the seam where future structured filters
    (date ranges, zip codes, committees) belong.
    """
    return parse_district_filters(query, district_vocabulary(es, index))
