"""Place names from the official records, used to steer the Reddit fetch.

WHY
---
A generic civic vocabulary ("zoning", "development") finds threads about
Columbus in general. It does not find threads about the places the ordinances
and permits actually describe, so a question like "what do people think about
the Parsons Avenue rezoning?" had official records to cite and no community
voice to set beside them. The fix is to search Reddit for the places the
official tier already covers.

Two kinds of name come out of the records:

  neighborhoods   from Legistar's "<NAME> AREA COMMISSION RECOMMENDATION"
                  lines -- the city's own list of who weighed in on a case.
  streets         from permit / code-enforcement addresses and Legistar titles.

Streets need a filter. Most of the frequent ones in the permit data are new
subdivision cul-de-sacs (one plat, forty house permits) that nobody on Reddit
has ever named. Requiring a street to appear in at least two DIFFERENT sources
-- council records AND permits or code enforcement -- keeps the arterials
people talk about (Parsons, Cleveland, Sullivant) and drops the subdivisions,
without a hand-maintained list.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable

from .base import SourceDocument

_COMMISSION_RE = re.compile(
    r"([A-Z][A-Za-z '-]{2,40}?)\s+(?:AREA\s+)?COMMISSION\s+RECOMMENDATION", re.I
)

# Commissions that are not places.
_NOT_PLACES = {"development", "historic resources", "historic resource", "university"}

# Words that only locate a name on a compass. "Northeast" or "Far South" alone
# match every post about northeast Ohio or the far south of anything.
_COMPASS = {
    "north", "south", "east", "west", "northeast", "northwest", "southeast",
    "southwest", "far", "near", "mid", "mideast", "central", "the",
}

# Prefixes Reddit drops: residents say "Hilltop", not "Greater Hilltop".
_DROP_PREFIXES = ("the ", "greater ")

# Reddit writes "Parsons Ave" far more than "Parsons Avenue"; the archive's
# full-text search stems neither, so we search the short form people type.
_STREET_TYPES = {
    "AVE": "Ave", "AVENUE": "Ave", "ST": "St", "STREET": "St", "RD": "Rd",
    "ROAD": "Rd", "BLVD": "Blvd", "BOULEVARD": "Blvd", "PKWY": "Pkwy",
}
# Both spellings, or the same corridor splits into two entities: 19 of the
# liquor premises and 7 of the permit addresses write it out, which gave us
# "North High St" and "High St" as separate streets -- the long-form records
# siphoned off below min_records and subtracted from the arterial's count.
_DIRECTIONALS = {"N", "S", "E", "W", "NORTH", "SOUTH", "EAST", "WEST"}

# "1505 E MAIN ST", "533 S. 3RD ST.", "66 THURMAN AVE."
_ADDRESS_RE = re.compile(
    r"\b\d+[A-Z]?\s+((?:[NSEW]\.?\s+)?(?:[A-Z0-9][A-Z0-9'.-]*\s+){1,3}?)"
    r"(AVE|AVENUE|ST|STREET|RD|ROAD|BLVD|BOULEVARD|PKWY)\b\.?"
)


def _title(word: str) -> str:
    """Title-case each part of a hyphenated word: "milo-grogan" -> "Milo-Grogan"."""
    return "-".join(part.capitalize() for part in word.split("-"))


def _normalize_neighborhood(raw: str) -> str | None:
    # "Columbus South Side" / "Far South Columbus": the city name adds nothing
    # inside r/Columbus.
    name = " ".join(w for w in raw.lower().split() if w != "columbus")
    for prefix in _DROP_PREFIXES:
        if name.startswith(prefix):
            name = name[len(prefix):]
    if not name or name in _NOT_PLACES:
        return None
    words = name.replace("-", " ").split()
    # A compass-only name survives only as "<x> side", which is how residents
    # actually say it ("South Side").
    if all(w in _COMPASS for w in words):
        return None
    return " ".join(w if w == "by" else _title(w) for w in name.split())


def _normalize_street(name_part: str, street_type: str) -> str | None:
    words = [w.strip(".") for w in name_part.split()]
    if words and words[0] in _DIRECTIONALS:
        words = words[1:]
    if not words:
        return None
    # Numbered streets ("3RD ST") are too generic to search on their own.
    if any(w[:1].isdigit() for w in words):
        return None
    name = " ".join(_title(w) for w in words)
    return f"{name} {_STREET_TYPES[street_type]}"


def neighborhoods(documents: Iterable[SourceDocument], min_mentions: int = 2) -> list[str]:
    """Area-commission names that weighed in on council cases, most active first."""
    # Keyed without spaces so "South Side" and "Southside" -- both appear in
    # the records -- count as one place.
    counts: Counter[str] = Counter()
    spelling: dict[str, str] = {}
    for doc in documents:
        if doc.source != "legistar":
            continue
        for raw in _COMMISSION_RE.findall(doc.text):
            name = _normalize_neighborhood(raw)
            if name:
                key = name.replace(" ", "").lower()
                counts[key] += 1
                # Prefer the spaced spelling, which is what residents type.
                if len(name) > len(spelling.get(key, "")):
                    spelling[key] = name
    return [spelling[key] for key, n in counts.most_common() if n >= min_mentions]


def streets(
    documents: Iterable[SourceDocument], min_records: int = 5, min_sources: int = 2
) -> list[str]:
    """Streets named in at least `min_sources` different official sources.

    Ranked by how many records name them, so the corridors the city is busiest
    on come first when the fetch budget runs short.
    """
    records: Counter[str] = Counter()
    sources: defaultdict[str, set[str]] = defaultdict(set)
    for doc in documents:
        if doc.tier != "official":
            continue
        text = " ".join(
            filter(None, [doc.title.upper(), str(doc.extra.get("address", "")).upper()])
        )
        found = set()
        for name_part, street_type in _ADDRESS_RE.findall(text):
            street = _normalize_street(name_part, street_type)
            if street:
                found.add(street)
        for street in found:
            records[street] += 1
            sources[street].add(doc.source)
    return [
        street
        for street, n in records.most_common()
        if n >= min_records and len(sources[street]) >= min_sources
    ]


def place_searches(
    documents: Iterable[SourceDocument], max_neighborhoods: int = 20, max_streets: int = 25
) -> list[str]:
    """Reddit search terms for the places the official records cover."""
    documents = list(documents)
    terms = neighborhoods(documents)[:max_neighborhoods] + streets(documents)[:max_streets]
    # "Livingston Avenue" is both an area commission and a street.
    seen: set[str] = set()
    unique = []
    for term in terms:
        key = term.lower().replace("avenue", "ave")
        if key not in seen:
            seen.add(key)
            unique.append(term)
    return unique
