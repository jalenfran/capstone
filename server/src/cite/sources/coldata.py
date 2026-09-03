"""Columbus Open Data: code enforcement cases (ArcGIS GeoServices REST).

This is our "what is actually happening on this block" source. Legistar tells
you what the city *legislated*; code enforcement tells you what got reported,
inspected, and cited at a specific street address.

Tier is `official` -- these are city inspection records, not opinion -- but it
is a genuinely different *source*, which is what lets us demo multi-source
retrieval in Sprint 2 even before Reddit credentials are set up.

Endpoint discovered from the portal's DCAT catalog:
    https://opendata.columbus.gov/api/feed/dcat-us/1.1.json
No API key, no rate limit documented. Dates come back as epoch milliseconds.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import requests

from ..security import sanitize_document_text
from .base import SourceDocument

log = logging.getLogger(__name__)

ENDPOINT = (
    "https://maps2.columbus.gov/arcgis/rest/services/Schemas/"
    "BuildingZoning/MapServer/23/query"
)
PAGE_SIZE = 500


def _iso(epoch_ms: Any) -> str | None:
    """ArcGIS returns epoch milliseconds; some rows are null."""
    if not epoch_ms:
        return None
    try:
        return datetime.fromtimestamp(float(epoch_ms) / 1000, tz=UTC).date().isoformat()
    except (TypeError, ValueError, OSError):
        return None


def fetch_cases(since_year: int = 2024, limit: int = 500) -> list[dict[str, Any]]:
    """Fetch code enforcement cases filed on/after Jan 1 of `since_year`."""
    results: list[dict[str, Any]] = []
    offset = 0

    while len(results) < limit:
        params = {
            # ArcGIS SQL-ish where clause. We pass a fixed, non-user-controlled
            # string -- user input never reaches this query.
            "where": f"B1_FILE_DD >= DATE '{since_year}-01-01'",
            "outFields": "*",
            "returnGeometry": "false",
            "resultOffset": offset,
            "resultRecordCount": min(PAGE_SIZE, limit - len(results)),
            "f": "json",
        }
        try:
            resp = requests.get(ENDPOINT, params=params, timeout=60)
            resp.raise_for_status()
            payload = resp.json()
        except (requests.RequestException, ValueError) as exc:
            log.warning("code enforcement fetch failed: %s", exc)
            break

        if "error" in payload:
            log.warning("arcgis error: %s", payload["error"])
            break

        features = payload.get("features", [])
        if not features:
            break
        results.extend(f.get("attributes", {}) for f in features)

        if not payload.get("exceededTransferLimit"):
            break
        offset += len(features)

    return results[:limit]


def case_to_document(case: dict[str, Any]) -> SourceDocument | None:
    """Turn one enforcement case into a readable, retrievable paragraph.

    The raw row is a bag of coded columns. We render it as prose because that
    is what both BM25 and the embedding model can actually work with -- and
    what the LLM can quote back to a resident.
    """
    case_id = case.get("B1_ALT_ID")
    address = (case.get("SITE_ADDRESS") or "").strip()
    if not case_id or not address:
        return None

    case_type = (case.get("B1_PER_TYPE") or "").strip()
    subtype = (case.get("B1_PER_SUB_TYPE") or "").strip()
    status = (case.get("B1_APPL_STATUS") or "").strip()
    filed = _iso(case.get("B1_FILE_DD"))
    first_result = (case.get("INSP_1ST_RESULT") or "").strip()
    last_result = (case.get("INSP_LAST_RESULT") or "").strip()
    last_date = _iso(case.get("INSP_LAST_DATE"))

    sentences = [f"Code enforcement case {case_id} at {address}, Columbus, Ohio."]
    if case_type:
        detail = f"{case_type}" + (f" regarding {subtype}" if subtype and subtype != "NA" else "")
        sentences.append(f"Case type: {detail}.")
    if filed:
        sentences.append(f"Filed {filed}.")
    if first_result:
        sentences.append(f"First inspection result: {first_result}.")
    if last_result:
        sentences.append(
            f"Most recent inspection result: {last_result}" + (f" on {last_date}." if last_date else ".")
        )
    if status:
        sentences.append(f"Current case status: {status}.")

    text = sanitize_document_text(" ".join(sentences))

    title = f"Code enforcement: {address}"
    if subtype and subtype != "NA":
        title += f" ({subtype})"

    return SourceDocument(
        doc_id=f"coldata:enforcement:{case_id}",
        tier="official",
        source="coldata",
        title=title,
        text=text,
        url=case.get("ACA_URL") or "https://opendata.columbus.gov/datasets/columbus::code-enforcement-cases",
        date=filed,
        body_name="Department of Building and Zoning Services",
        status=status,
        file_number=str(case_id),
        extra={"address": address, "parcel": case.get("B1_PARCEL_NBR") or ""},
    )


def ingest(since_year: int = 2024, limit: int = 300, progress: bool = True) -> Iterator[SourceDocument]:
    cases = fetch_cases(since_year=since_year, limit=limit)
    if progress:
        print(f"  [coldata] {len(cases)} code enforcement cases fetched")
    for case in cases:
        doc = case_to_document(case)
        if doc is not None:
            yield doc
