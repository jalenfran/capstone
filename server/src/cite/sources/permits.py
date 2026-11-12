"""Columbus building permits: what is actually being built or torn down.

Legistar says what council *allowed*; code enforcement says what got
*reported*. Neither says whether a shovel ever went in the ground. A rezoning
"to allow 128 apartments" and a permit for a 128-unit, $10.6M building at the
same parcel are two halves of one story, and only the second proves it is
happening.

Same ArcGIS server and layer family as code enforcement (`coldata.py`):
    BuildingZoning/MapServer/5   "Building Permits"   ~690k rows

WHAT WE KEEP
------------
Only permits that change what a block looks like: new multi-family and
commercial structures, and demolitions of any kind. That is ~1,700 permits
since 2024. Deliberately excluded:

  * "Other" permits (~110k since 2024) -- electrical, HVAC, re-roofs. Real
    records, but at this volume they would drown every other source in BM25
    and no resident asks "who rewired 5279 Pegasus Way?".
  * New single-family houses (~2,500) -- a cap, not a judgement; easy to add
    via GENERAL_TYPES if the eval says they are missed.

PRIVACY
-------
The layer carries the applicant's personal name (`APPLICANT_FULL_NAME`) for
many permits. We index only the applicant *business* name. A resident asking
about a building gets the contractor; nobody gets a searchable index of
private individuals' names.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from typing import Any

import requests

from ..security import sanitize_document_text
from .base import SourceDocument
from .coldata import _iso

log = logging.getLogger(__name__)

ENDPOINT = (
    "https://maps2.columbus.gov/arcgis/rest/services/Schemas/"
    "BuildingZoning/MapServer/5/query"
)
PAGE_SIZE = 500

GENERAL_TYPES = (
    "Multi Family - New Structure",
    "Commercial - New Structure",
    "Multi Family - Demolition",
    "Commercial - Demolition",
    "1,2,3 Family - Demolition",
)

# Fields we read. Listing them (rather than "*") is what keeps
# APPLICANT_FULL_NAME out of the raw store entirely, not just out of the text.
OUT_FIELDS = (
    "B1_ALT_ID",
    "GENERAL_TYPE",
    "B1_PER_TYPE",
    "SITE_ADDRESS",
    "B1_SITUS_ZIP",
    "PERMIT_STATUS",
    "APPLICANT_BUS_NAME",
    "SQFT",
    "G3_VALUE_TTL",
    "ISSUED_DT",
    "VALUE_DESC",
    "UNITS",
    "ACA_URL",
    "B1_PARCEL_NBR",
)


def fetch_permits(since_year: int = 2024, limit: int = 2000) -> list[dict[str, Any]]:
    """Fetch qualifying permits issued on/after Jan 1 of `since_year`, newest first."""
    types = ", ".join(f"'{t}'" for t in GENERAL_TYPES)
    # Fixed, non-user-controlled where clause -- user input never reaches it.
    where = f"ISSUED_DT >= DATE '{since_year}-01-01' AND GENERAL_TYPE IN ({types})"

    results: list[dict[str, Any]] = []
    while len(results) < limit:
        params = {
            "where": where,
            "outFields": ",".join(OUT_FIELDS),
            "orderByFields": "ISSUED_DT DESC",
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
            log.warning("building permit fetch failed: %s", exc)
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


def _work(general_type: str) -> tuple[str, str]:
    """('new_structure' | 'demolition', human phrase) for a GENERAL_TYPE."""
    kind, _, action = general_type.partition(" - ")
    noun = {"Multi Family": "multi-family", "1,2,3 Family": "1-3 family"}.get(kind, kind.lower())
    if action == "Demolition":
        return "demolition", f"demolition of a {noun} building"
    return "new_structure", f"construction of a new {noun} building"


def permit_to_document(permit: dict[str, Any]) -> SourceDocument | None:
    """Render one permit row as a citable paragraph."""
    permit_id = (permit.get("B1_ALT_ID") or "").strip()
    address = " ".join((permit.get("SITE_ADDRESS") or "").split())
    general_type = (permit.get("GENERAL_TYPE") or "").strip()
    if not permit_id or not address or not general_type:
        return None

    work_kind, work_phrase = _work(general_type)
    zip_code = (permit.get("B1_SITUS_ZIP") or "").strip()
    where = f"{address}, Columbus, Ohio" + (f" {zip_code}" if zip_code else "")
    issued = _iso(permit.get("ISSUED_DT"))

    sentences = [f"Building permit {permit_id} for {work_phrase} at {where}."]
    if issued:
        sentences.append(f"Issued {issued}.")

    details: list[str] = []
    if permit.get("VALUE_DESC"):
        details.append(str(permit["VALUE_DESC"]).strip())
    units = permit.get("UNITS") or 0
    if units:
        # 161 of the 1,710 stored permits are single-unit; the index held
        # "1 dwelling units", and this text is prose the model quotes back.
        details.append(f"{int(units)} dwelling unit" + ("s" if int(units) != 1 else ""))
    if permit.get("SQFT"):
        details.append(f"{int(permit['SQFT']):,} square feet")
    if permit.get("G3_VALUE_TTL"):
        details.append(f"valued at ${int(permit['G3_VALUE_TTL']):,}")
    if details:
        sentences.append("; ".join(details) + ".")

    business = (permit.get("APPLICANT_BUS_NAME") or "").strip()
    if business:
        sentences.append(f"Applicant: {business}.")
    status = (permit.get("PERMIT_STATUS") or "").strip()
    if status:
        sentences.append(f"Permit status: {status}.")

    title = f"Building permit: {work_phrase.removeprefix('construction of a ')}, {address}" + (f" ({zip_code})" if zip_code else "")
    attributes = {"permit_work": work_kind}
    if zip_code:
        attributes["zip"] = zip_code

    return SourceDocument(
        doc_id=f"permits:building:{permit_id}",
        tier="official",
        source="permits",
        title=title[:200],
        text=sanitize_document_text(" ".join(sentences)),
        url=permit.get("ACA_URL")
        or "https://opendata.columbus.gov/datasets/columbus::building-permits",
        date=issued,
        body_name="Department of Building and Zoning Services",
        status=status,
        file_number=permit_id,
        attributes=attributes,
        extra={"address": address, "parcel": permit.get("B1_PARCEL_NBR") or ""},
    )


def ingest(since_year: int = 2024, limit: int = 2000, progress: bool = True) -> Iterator[SourceDocument]:
    permits = fetch_permits(since_year=since_year, limit=limit)
    if progress:
        print(f"  [permits] {len(permits)} building permits fetched")
    for permit in permits:
        doc = permit_to_document(permit)
        if doc is not None:
            yield doc
