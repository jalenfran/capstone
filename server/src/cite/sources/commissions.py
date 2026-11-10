"""Area commissions: the resident bodies that review rezonings before council does.

A rezoning ordinance's Explanation section routinely says "the University Area
Commission recommends approval", but nothing in the corpus said what that
commission is, when it meets, or who chairs its zoning committee -- which is
the first thing a resident who wants to weigh in needs to know.

    Development/MapServer/12   "Area Commissions"   21 rows

PRIVACY
-------
Commissioners are volunteers, and the layer lists their personal email
addresses and phone numbers. We index their names and roles (public offices
on a public body) but not their personal contacts. The city liaison's
@columbus.gov contact is the official channel and is kept.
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
    "Development/MapServer/12/query"
)
DATASET_URL = "https://opendata.columbus.gov/datasets/columbus::area-commissions"

# ACC_EMAIL / ACC_PHONE / ACZC_EMAIL / ACZC_PHONE are deliberately absent.
OUT_FIELDS = (
    "OBJECTID",
    "AREA_NAME",
    "URL",
    "LAST_EDIT_DATE",
    "MTG_TIME",
    "MTG_PLACE",
    "MTG_LSN",
    "MTG_CSZ",
    "LIAISON_NAME",
    "LIAISON_EMAIL",
    "LIAISON_PHONE",
    "ACC_NAME",
    "ACZC_NAME",
)


def fetch_commissions() -> list[dict[str, Any]]:
    params = {
        "where": "1=1",
        "outFields": ",".join(OUT_FIELDS),
        "returnGeometry": "false",
        "f": "json",
    }
    try:
        resp = requests.get(ENDPOINT, params=params, timeout=60)
        resp.raise_for_status()
        payload = resp.json()
    except (requests.RequestException, ValueError) as exc:
        log.warning("area commission fetch failed: %s", exc)
        return []
    if "error" in payload:
        log.warning("arcgis error: %s", payload["error"])
        return []
    return [f.get("attributes", {}) for f in payload.get("features", [])]


def _clean(value: Any) -> str:
    return " ".join(str(value or "").split())


def commission_to_document(row: dict[str, Any]) -> SourceDocument | None:
    name = _clean(row.get("AREA_NAME"))
    if not name:
        return None

    sentences = [
        f"The {name} is a resident advisory body for its part of Columbus. "
        "Area commissions review zoning, variance, and development applications in their area "
        "and send recommendations to the city before City Council or the zoning boards act."
    ]
    meeting_time = _clean(row.get("MTG_TIME"))
    place = ", ".join(p for p in (_clean(row.get(k)) for k in ("MTG_PLACE", "MTG_LSN", "MTG_CSZ")) if p)
    if meeting_time or place:
        sentences.append(
            "It meets"
            + (f" {meeting_time}" if meeting_time else "")
            + (f" at {place}" if place else "")
            + "."
        )
    chair = _clean(row.get("ACC_NAME"))
    zoning_chair = _clean(row.get("ACZC_NAME"))
    if chair:
        sentences.append(f"Chair: {chair}.")
    if zoning_chair:
        sentences.append(f"Zoning committee chair: {zoning_chair}.")
    liaison = _clean(row.get("LIAISON_NAME"))
    if liaison:
        contact = [liaison]
        email = _clean(row.get("LIAISON_EMAIL"))
        if email.lower().endswith("@columbus.gov"):
            contact.append(email)
            if row.get("LIAISON_PHONE"):
                contact.append(_clean(row["LIAISON_PHONE"]))
        sentences.append("City neighborhood liaison: " + ", ".join(contact) + ".")

    updated = _iso(row.get("LAST_EDIT_DATE"))
    if updated:
        sentences.append(f"City listing last updated {updated}.")
    return SourceDocument(
        doc_id=f"commissions:area:{row.get('OBJECTID') or name}",
        tier="official",
        source="commissions",
        title=f"Area commission: {name}",
        text=sanitize_document_text(" ".join(sentences)),
        url=_clean(row.get("URL")) or DATASET_URL,
        # A standing body, not an event: a dated listing would match "what
        # happened in March 2025?" just because someone edited it that month.
        date=None,
        body_name=name,
        status="",
        file_number="",
        extra={"listing_updated": updated},
    )


def ingest(progress: bool = True) -> Iterator[SourceDocument]:
    rows = fetch_commissions()
    if progress:
        print(f"  [commissions] {len(rows)} area commissions fetched")
    for row in rows:
        doc = commission_to_document(row)
        if doc is not None:
            yield doc
