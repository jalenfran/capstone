"""Columbus City Council / Zoning Committee ingestion via the Legistar Web API.

WHY THIS INSTEAD OF PDF SCRAPING
--------------------------------
The original project plan assumed we would download meeting PDFs and pull text
out with pdfplumber. While validating the idea we found that Columbus runs on
Granicus Legistar, which exposes a *public, unauthenticated, JSON* Web API at
https://webapi.legistar.com/v1/columbus/. It returns:

  - the full plain-text body of every ordinance  (MatterTextPlain)
  - structured metadata: status, sponsoring body, intro/passed dates, file no.
  - vote histories and meeting events

That deletes the entire PDF pipeline -- no OCR, no column-detection, no
table-mangling -- and gives us clean fields to filter and cite on. This is the
single biggest engineering decision in the project; see docs/DESIGN.md.

API shape notes (learned by probing, the docs are thin):
  * OData-ish filters: ?$filter=... &$top=N &$select=A,B
  * Dates in filters use the `datetime'YYYY-MM-DD'` literal form.
  * Full text is a TWO-step fetch:
        GET /matters/{id}/versions  -> [{"Key": "1317", "Value": "2"}, ...]
        GET /matters/{id}/texts/{Key}
    Calling /matters/{id}/texts with no key returns HTTP 405. `Value` is the
    version label; the highest one is the current text.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Iterator
from typing import Any

import requests

from ..security import sanitize_document_text
from .base import SourceDocument

log = logging.getLogger(__name__)

# Legistar's own "..Title" section marker inside an ordinance body.
_SECTION_TITLE_RE = re.compile(r"^\.\.Title\s*$", re.MULTILINE)

# "From: SR, Suburban Residential District, To: AR-1, Apartment Residential District."
# The district CODE is the token before the first comma on each side: SR, AR-1,
# CPD, L-C-4, PUD-4, R-2F. Extracting it as a structured field is what lets a
# question like "which property was rezoned to R-4?" become a filter instead of
# a bag of very common words ("Residential", "District") that match everything.
_FROM_TO_RE = re.compile(r"From:\s*(.+?)\s*,?\s*To:\s*(.+?)(?:\s*\(|\.\s|$)", re.I | re.S)

# Guards against picking up prose when the clause is malformed.
_DISTRICT_CODE_RE = re.compile(r"^[A-Z]{1,5}(?:-[A-Z0-9]{1,5}){0,3}$")


def parse_districts(text: str) -> dict[str, str]:
    """Extract {'from_district': 'SR', 'to_district': 'AR-1'} where present."""
    match = _FROM_TO_RE.search(" ".join(text.split()))
    if not match:
        return {}

    out: dict[str, str] = {}
    for key, side in (("from_district", match.group(1)), ("to_district", match.group(2))):
        code = side.split(",")[0].strip().upper()
        if code and _DISTRICT_CODE_RE.match(code):
            out[key] = code
    return out

BASE_URL = "https://webapi.legistar.com/v1/columbus"

# Be a polite API citizen: the endpoint is free and unauthenticated, and we do
# not want a student project to get the city's client blocked.
REQUEST_DELAY_S = 0.25
TIMEOUT_S = 30
MAX_RETRIES = 3


class LegistarClient:
    """Thin, cached, retrying client for the Legistar Web API."""

    def __init__(self, delay: float = REQUEST_DELAY_S):
        self.delay = delay
        self.session = requests.Session()
        self.session.headers.update(
            {"User-Agent": "CSE5914-cite-columbus/0.1 (student project)"}
        )

    # ------------------------------------------------------------------
    # HTTP
    # ------------------------------------------------------------------
    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        """GET with retry/backoff. Returns parsed JSON, or None on hard failure."""
        url = f"{BASE_URL}/{path.lstrip('/')}"
        for attempt in range(MAX_RETRIES):
            try:
                time.sleep(self.delay)
                resp = self.session.get(url, params=params, timeout=TIMEOUT_S)
                if resp.status_code == 200:
                    return resp.json()
                # 405 is expected for /texts with no id; do not retry it.
                if resp.status_code in (400, 404, 405):
                    log.debug("legistar %s -> %s", url, resp.status_code)
                    return None
                log.warning("legistar %s -> HTTP %s (attempt %d)", url, resp.status_code, attempt + 1)
            except (requests.RequestException, json.JSONDecodeError) as exc:
                log.warning("legistar %s failed: %s (attempt %d)", url, exc, attempt + 1)
            time.sleep(2**attempt)
        return None

    # ------------------------------------------------------------------
    # Matters (ordinances / resolutions)
    # ------------------------------------------------------------------
    def fetch_matters(
        self,
        since: str = "2024-01-01",
        body_name: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """List matters introduced on/after `since`, newest-relevant first.

        `body_name` filters to a committee, e.g. 'Zoning Committee'.
        """
        filters = [f"MatterIntroDate gt datetime'{since}'"]
        if body_name:
            # Escape single quotes per OData rules ('' is a literal quote).
            safe = body_name.replace("'", "''")
            filters.append(f"MatterBodyName eq '{safe}'")
        params = {"$filter": " and ".join(filters), "$top": limit}
        data = self._get("matters", params)
        return data if isinstance(data, list) else []

    def fetch_matter_text(self, matter_id: int) -> str:
        """Full plain-text body of a matter's latest version.

        Two-step: list versions, pick the highest `Value`, fetch that text id.
        """
        versions = self._get(f"matters/{matter_id}/versions")
        if not isinstance(versions, list) or not versions:
            return ""

        def _version_sort_key(v: dict[str, Any]) -> float:
            try:
                return float(v.get("Value") or 0)
            except (TypeError, ValueError):
                return 0.0

        latest = max(versions, key=_version_sort_key)
        text_id = latest.get("Key")
        if not text_id:
            return ""
        payload = self._get(f"matters/{matter_id}/texts/{text_id}")
        if not isinstance(payload, dict):
            return ""
        return payload.get("MatterTextPlain") or ""

    def fetch_matter_history(self, matter_id: int) -> list[dict[str, Any]]:
        """Action/vote history -- how the matter actually moved through council."""
        data = self._get(f"matters/{matter_id}/histories")
        return data if isinstance(data, list) else []


# ----------------------------------------------------------------------
# Normalization: Legistar JSON -> SourceDocument
# ----------------------------------------------------------------------

def public_url(matter_id: int | str) -> str:
    """Public, human-viewable URL for a matter.

    Use `Gateway.aspx?M=L&ID=`, NOT `LegislationDetail.aspx?ID=`.

    This is a genuine trap. The obvious-looking

        https://columbus.legistar.com/LegislationDetail.aspx?ID=132622

    renders "Invalid parameters!" for every single matter, because the ID that
    page expects is Legistar's *InSite* id, which is a different number from the
    `MatterId` the Web API returns -- and it additionally requires a matching
    `GUID` that is also not the API's `MatterGuid`. Supplying the API's own
    MatterGuid still fails.

    `Gateway.aspx` is the documented public entry point: it accepts the API's
    MatterId and 302-redirects to the correct InSite page with the right id and
    GUID filled in. Verified against matter 132622, which resolves to ordinance
    0263-2025 (Rezoning #Z24-050, 106 W. Castle Road).
    """
    return f"https://columbus.legistar.com/Gateway.aspx?M=L&ID={matter_id}"


def _clean_date(raw: str | None) -> str | None:
    """Legistar returns '2025-06-03T00:00:00'; keep it ISO but drop the noise."""
    if not raw:
        return None
    return str(raw).split("T")[0]


def matter_to_document(matter: dict[str, Any], full_text: str) -> SourceDocument | None:
    """Convert one Legistar matter into our common document shape.

    Returns None for matters with no usable prose (procedural stubs, empty
    bulletin notices) so we do not pollute the index with citation-less noise.
    """
    matter_id = matter.get("MatterId")
    if matter_id is None:
        return None

    title = (matter.get("MatterName") or matter.get("MatterTitle") or "").strip()
    long_title = (matter.get("MatterTitle") or "").strip()
    body = sanitize_document_text(full_text)

    # Prefer the full ordinance text; fall back to the long title, which is
    # itself a dense one-paragraph summary ("To rezone 547 RATHMELL ROAD...").
    #
    # Do NOT prepend the long title when the body already carries its own
    # `..Title` section -- it is the same paragraph, and prepending it produced
    # two byte-identical "Title" chunks for every single ordinance in the index.
    # That is ~14% index bloat, and worse, it let the most retrievable text in
    # the document compete against a copy of itself during rank fusion.
    if body and _SECTION_TITLE_RE.search(body):
        text = body
    else:
        text = "\n\n".join(p for p in (long_title, body) if p)
    # Drop procedural stubs (bulletin notices, placeholder rows) that carry no
    # prose. The floor is deliberately low: a rezoning's long title alone --
    # "To rezone 2618 BETHESDA AVE, being 2.1 acres, From: R-2 To: CPD" -- is
    # only ~70 characters but is the single most answerable line in the corpus,
    # so an 80-char floor silently discarded real content.
    if len(text) < 40:
        return None

    if not title:
        title = long_title[:120] or f"Matter {matter.get('MatterFile', matter_id)}"

    file_number = (matter.get("MatterFile") or "").strip()
    return SourceDocument(
        doc_id=f"legistar:matter:{matter_id}",
        tier="official",
        source="legistar",
        title=title,
        text=text,
        # Deep link to the public record so every citation is verifiable.
        url=public_url(matter_id),
        date=_clean_date(matter.get("MatterIntroDate")),
        body_name=(matter.get("MatterBodyName") or "").strip(),
        status=(matter.get("MatterStatusName") or "").strip(),
        file_number=file_number,
        attributes=parse_districts(text),
        extra={
            "matter_type": matter.get("MatterTypeName") or "",
            "passed_date": _clean_date(matter.get("MatterPassedDate")),
            "agenda_date": _clean_date(matter.get("MatterAgendaDate")),
        },
    )


def ingest(
    since: str = "2024-01-01",
    limit: int = 100,
    bodies: list[str] | None = None,
    progress: bool = True,
) -> Iterator[SourceDocument]:
    """Yield SourceDocuments for Columbus legislation introduced since `since`.

    `bodies` defaults to the two that matter most for the "what is happening on
    my street" use case. Pass None-equivalent [] to fetch across all bodies.
    """
    if bodies is None:
        bodies = ["Zoning Committee", "Columbus City Council"]

    client = LegistarClient()
    seen: set[int] = set()
    emitted = 0

    targets: list[str | None] = list(bodies) if bodies else [None]
    per_body = max(1, limit // max(1, len(targets)))

    for body_name in targets:
        matters = client.fetch_matters(since=since, body_name=body_name, limit=per_body * 3)
        if progress:
            print(f"  [legistar] {body_name or 'all bodies'}: {len(matters)} matters listed")

        for matter in matters:
            if emitted >= limit:
                return
            matter_id = matter.get("MatterId")
            if matter_id in seen:
                continue
            seen.add(matter_id)

            text = client.fetch_matter_text(matter_id)
            doc = matter_to_document(matter, text)
            if doc is None:
                continue
            emitted += 1
            if progress and emitted % 10 == 0:
                print(f"  [legistar] {emitted} documents ready")
            yield doc
