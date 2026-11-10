"""Columbus Public Health: licensed food facilities and their inspection status.

Answers "is that taqueria on Parsons licensed?", "what bars are in 43201?", and
"is anywhere on Bethel Road under health enforcement?". Same ArcGIS server
family as code enforcement and permits (`coldata.py`, `permits.py`):

    Health/MapServer/3   "Inspected Restaurants & Markets"   ~5,200 rows, nightly

WHAT THIS IS NOT
----------------
It is one row per FACILITY, not per inspection. There are no inspection dates
and no violations here, and the status is nearly uniform: 5,175 of 5,181 rows
read "Standards Met". The history lives on the inspection vendor's site
(pressagent.envisionconnect.com, formerly decadeonline.com), one page per
facility; it was unreachable (Cloudflare 522) when this was written, and
scraping 5,000 vendor pages is a separate decision. So the rendered text states
the status AS OF the fetch date, and never implies an inspection history.

WHAT WE KEEP
------------
Places the public buys food: restaurants, bars, groceries, carryouts, gas
stations, food trucks (~3,700). School and day-care kitchens, hospitals,
nursing homes and office micromarkets (~1,100) are real inspections, but no
one asks this app about them, and at this volume they would crowd BM25.

PRIVACY
-------
`BUSINESS_NAME` is the licensee and is sometimes a person; `PHONE` is not
needed. Neither is requested. The public-facing `FACILITY_NAME` is enough.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator
from datetime import date
from typing import Any

import requests

from ..security import sanitize_document_text
from .base import SourceDocument
from .coldata import _iso

log = logging.getLogger(__name__)

ENDPOINT = "https://maps2.columbus.gov/arcgis/rest/services/Schemas/Health/MapServer/3/query"
PAGE_SIZE = 1000

BUSINESS_TYPES = (
    "RESTAURANT",
    "BAR",
    "GROCERY STORE",
    "CARRYOUT",
    "GAS STATION",
    "CONCESSION STAND",
    "RETAIL SHOP",
    "PIZZA SHOP",
    "HOTEL",
    "BAKERY",
    "COFFEE SHOP",
    "CATERING",
    "MOBILE",
    "PRIVATE CLUB",
    "KIOSK",
    "VENDING/RESTAURANT",
)

# Listing fields (rather than "*") keeps BUSINESS_NAME and PHONE out of the raw store.
OUT_FIELDS = (
    "RECORD_ID",
    "PERMIT_ID",
    "FACILITY_NAME",
    "SITE_ADDRESS",
    "ZIP",
    "BUS_TYPE_DESCR",
    "RISK_LEVEL",
    "PERMIT_TO_DATE",
    "STATUS_DESCRIP",
    "WEB_LINK",
)

# How a resident would say each type. Unlisted types are lowercased as-is.
TYPE_PHRASES = {
    "MOBILE": "mobile food vendor (food truck or cart)",
    "CARRYOUT": "carryout",
    "CONCESSION STAND": "concession stand",
    "VENDING/RESTAURANT": "restaurant with vending",
}

# The only status Columbus Public Health defines publicly (the green sign).
STATUS_MEANINGS = {
    "Standards Met": "all required inspections have been conducted and the facility met Columbus Public Health standards (a green sign)",
}

_RISK_RE = re.compile(r"RISK LEVEL\s*(\d)|RL\s*(\d)", re.I)


def fetch_facilities(limit: int = 5000) -> list[dict[str, Any]]:
    """Fetch qualifying facilities, ordered by record id so paging is stable."""
    types = ", ".join(f"'{t}'" for t in BUSINESS_TYPES)
    # Fixed, non-user-controlled where clause -- user input never reaches it.
    where = f"BUS_TYPE_DESCR IN ({types})"

    results: list[dict[str, Any]] = []
    while len(results) < limit:
        params = {
            "where": where,
            "outFields": ",".join(OUT_FIELDS),
            "orderByFields": "RECORD_ID ASC",
            "returnGeometry": "false",
            "resultOffset": len(results),
            "resultRecordCount": min(PAGE_SIZE, limit - len(results)),
            "f": "json",
        }
        try:
            resp = requests.get(ENDPOINT, params=params, timeout=60)
            resp.raise_for_status()
            payload = resp.json()
        except (requests.RequestException, ValueError) as exc:
            log.warning("food facility fetch failed: %s", exc)
            break

        if "error" in payload:
            log.warning("arcgis error: %s", payload["error"])
            break

        features = payload.get("features", [])
        if not features:
            break
        results.extend(f.get("attributes", {}) for f in features)
        if len(features) < params["resultRecordCount"]:
            break

    return results[:limit]


def _report_url(web_link: str) -> str:
    """The city's links still name decadeonline.com; the vendor now serves the
    same paths from pressagent.envisionconnect.com, which is what columbus.gov
    links to."""
    if not web_link:
        return "https://www.columbus.gov/Services/Public-Health/Health-Inspection-Results"
    return re.sub(r"^https?://(?:www\.)?decadeonline\.com", "https://pressagent.envisionconnect.com", web_link)


def facility_to_document(row: dict[str, Any], as_of: str | None = None) -> SourceDocument | None:
    """Render one facility as a citable paragraph. `as_of` is the fetch date."""
    record_id = (row.get("RECORD_ID") or "").strip()
    name = " ".join((row.get("FACILITY_NAME") or "").split())
    address = " ".join((row.get("SITE_ADDRESS") or "").split())
    if not record_id or not name or not address:
        return None

    as_of = as_of or date.today().isoformat()
    business_type = (row.get("BUS_TYPE_DESCR") or "").strip()
    type_phrase = TYPE_PHRASES.get(business_type, business_type.lower() or "food facility")
    zip_code = (row.get("ZIP") or "").strip()[:5]
    where = f"{address}, Columbus, Ohio" + (f" {zip_code}" if zip_code else "")

    # A food truck's address is where it is based, not where it parks.
    preposition = "based at" if business_type == "MOBILE" else "at"
    sentences = [
        f"{name} is a {type_phrase} {preposition} {where}, licensed and inspected by Columbus Public Health "
        f"(facility record {record_id})."
    ]
    risk = _RISK_RE.search(row.get("RISK_LEVEL") or "")
    if risk:
        level = risk.group(1) or risk.group(2)
        sentences.append(
            f"Food-safety risk level {level} on Ohio's 1-4 scale, where a higher level means more complex food handling."
        )
    status = (row.get("STATUS_DESCRIP") or "").strip()
    if status:
        meaning = STATUS_MEANINGS.get(status)
        sentences.append(
            f"Inspection status as of {as_of}: {status}" + (f", meaning {meaning}." if meaning else ".")
        )
    license_end = _iso(row.get("PERMIT_TO_DATE"))
    if license_end:
        sentences.append(f"Food license valid through {license_end}.")

    # The handful of facilities NOT meeting standards carry their status in the
    # title, which prefixes every chunk: it is the one fact that sets them apart
    # from 3,900 near-identical records, and "enforcement" alone is swamped by
    # the code enforcement source.
    label = "Food facility" if status in ("", "Standards Met") else f"Food facility {status.lower()}"
    title = f"{label}: {name}, {address}" + (f" ({zip_code})" if zip_code else "")
    attributes = {"business_type": business_type.lower()}
    if zip_code:
        attributes["zip"] = zip_code

    return SourceDocument(
        doc_id=f"inspections:facility:{record_id}",
        tier="official",
        source="inspections",
        title=title[:200],
        text=sanitize_document_text(" ".join(sentences)),
        url=_report_url((row.get("WEB_LINK") or "").strip()),
        # No event date: a facility row is a standing license, not something
        # that happened in a month a resident might ask about.
        date=None,
        body_name="Columbus Public Health",
        status=status,
        file_number=record_id,
        attributes=attributes,
        extra={"address": address, "as_of": as_of},
    )


def ingest(limit: int = 5000, progress: bool = True) -> Iterator[SourceDocument]:
    rows = fetch_facilities(limit=limit)
    if progress:
        print(f"  [inspections] {len(rows)} food facilities fetched")
    as_of = date.today().isoformat()
    for row in rows:
        doc = facility_to_document(row, as_of=as_of)
        if doc is not None:
            yield doc
