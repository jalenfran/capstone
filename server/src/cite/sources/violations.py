"""Columbus Public Health: inspection history and violations, per food facility.

The `inspections` source is one row per facility with a status that reads
"Standards Met" for 5,175 of 5,181 rows -- it cannot answer "has Thurman Cafe
had violations?". The history lives on the city's inspection portal
(col-eco-prod.envisionconnect.com, Accela DECADE), which columbus.gov links to
as "Search Inspection Results". The portal is a JavaScript app over a JSON API;
this module reads that API the way the app does.

    GET /api/pressAgentClient/inspections?PressAgentOid=<program area>&ProgramId=<PR...>

returns every inspection for one facility license, each with its violations
(description, the inspector's notes, and degree C = critical / N = non-critical).

HOW IT IS FETCHED
-----------------
There is no bulk download, so this is one request per facility (~3,700), made
slowly: one at a time, REQUEST_DELAY_S apart, backing off on errors and
stopping outright if the server says 429/403. Each response is cached as raw
JSON under data/cache/violations/, so an interrupted pull resumes where it
stopped and the rendering can change without refetching.

The facility list and each facility's portal link come from the `inspections`
source's ArcGIS layer: its WEB_LINK is ".../#/pa2/detail/FA0001406/PR0000014",
which names the program area (pa1, pa2) and the license (ProgramId).

PRIVACY
-------
Inspector notes describe the premises, but occasionally name a person-in-charge
or an employee. Names are not needed to answer anything, so `_scrub_memo`
removes the obvious patterns, and the text then goes through the same
sanitizer as every other source.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import requests

from ..security import sanitize_document_text
from .base import SourceDocument
from .inspections import TYPE_PHRASES, fetch_facilities

log = logging.getLogger(__name__)

# A business type as a short noun for the title ("... at a food truck: ...").
TITLE_TYPES = {"MOBILE": "food truck", "VENDING/RESTAURANT": "restaurant", "CATERING": "caterer"}

BASE_URL = "https://col-eco-prod.envisionconnect.com"
INSPECTIONS_PATH = "/api/pressAgentClient/inspections"

# The portal's program areas ("pa1", "pa2" in its routes) and their ids, from
# the route table the portal embeds in its home page. Only the two food areas
# are needed; pools, body art and campgrounds are out of scope.
PRESS_AGENTS = {
    "pa1": "ba852aaa-ce50-4bb1-93fb-b505012bbe47",  # Food Service
    "pa2": "ef9ff3cc-bb31-4aaa-9ebd-b505013d879b",  # Retail Food
}

REQUEST_DELAY_S = 2.0
TIMEOUT_S = 30
MAX_RETRIES = 4
USER_AGENT = "CSE5914-cite-columbus/0.1 (student project; one request every 2s)"

DEFAULT_CACHE_DIR = Path("data/cache/violations")

_WEB_LINK_RE = re.compile(r"#/(pa\d+)/detail/(FA\d+)/(PR\d+)", re.I)


class PortalRefused(RuntimeError):
    """The portal answered 403/429: stop rather than keep asking."""


def portal_ids(web_link: str) -> tuple[str, str, str] | None:
    """(PressAgentOid, FacilityId, ProgramId) from an ArcGIS WEB_LINK, or None."""
    m = _WEB_LINK_RE.search(web_link or "")
    if not m or m.group(1).lower() not in PRESS_AGENTS:
        return None
    return PRESS_AGENTS[m.group(1).lower()], m.group(2).upper(), m.group(3).upper()


class PortalClient:
    def __init__(self, cache_dir: Path = DEFAULT_CACHE_DIR, delay: float = REQUEST_DELAY_S):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.delay = delay
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})

    def cache_path(self, program_id: str) -> Path:
        return self.cache_dir / f"{program_id}.json"

    def inspections(self, press_agent: str, program_id: str) -> list[dict[str, Any]] | None:
        """Cached inspection list for one license. None if it could not be fetched."""
        path = self.cache_path(program_id)
        if path.exists():
            return json.loads(path.read_text())
        params = {"PressAgentOid": press_agent, "ProgramId": program_id}
        for attempt in range(MAX_RETRIES):
            time.sleep(self.delay)
            try:
                resp = self.session.get(BASE_URL + INSPECTIONS_PATH, params=params, timeout=TIMEOUT_S)
            except requests.RequestException as exc:
                log.warning("portal %s failed: %s (attempt %d)", program_id, exc, attempt + 1)
            else:
                if resp.status_code == 200:
                    data = resp.json()
                    path.write_text(json.dumps(data))
                    return data
                if resp.status_code in (403, 429):
                    raise PortalRefused(f"portal answered HTTP {resp.status_code} for {program_id}")
                if resp.status_code == 404:
                    return None
                log.warning("portal %s -> HTTP %s (attempt %d)", program_id, resp.status_code, attempt + 1)
            time.sleep(min(60, 5 * 2**attempt))
        return None


# ----------------------------------------------------------------------
# Rendering
# ----------------------------------------------------------------------

DEGREES = {"C": "critical", "N": "non-critical"}

# Inspectors write "PIC" (person in charge), and a sample of 1,260 notes named
# no one. These catch the shapes a name would take if one did appear: "PIC John
# stated", "Ms. Smith", "an employee named Maria". A bare capital after "PIC" is
# NOT a name -- "PIC Corrected on site" is common -- so the role form needs a
# speech verb after it.
_SPEECH = r"(?:stated|said|advised|informed|explained|indicated|reported|told)"
_NAME_PATTERNS = (
    (re.compile(rf"\b(PIC|person in charge|manager|owner|employee|cook|chef),?\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?(?=\s+{_SPEECH}\b)"), r"\1"),
    (re.compile(r"\b(?:Mr|Ms|Mrs|Miss)\.?\s+[A-Z][a-z]+"), "a staff member"),
    (re.compile(r"\bnamed\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?"), ""),
)


def _scrub_memo(memo: str) -> str:
    memo = " ".join((memo or "").split())
    for pattern, replacement in _NAME_PATTERNS:
        memo = pattern.sub(replacement, memo)
    return " ".join(memo.split())


def _iso_day(value: str | None) -> str | None:
    return (value or "")[:10] or None


def inspection_to_document(
    facility: dict[str, Any], inspection: dict[str, Any], program_id: str, facility_id: str, url: str,
) -> SourceDocument | None:
    """One inspection that found violations, as a dated, citable paragraph."""
    violations = inspection.get("violations") or []
    day = _iso_day(inspection.get("activity_date"))
    if not violations or not day:
        return None

    name = " ".join((facility.get("FACILITY_NAME") or "").split())
    address = " ".join((facility.get("SITE_ADDRESS") or "").split())
    zip_code = (facility.get("ZIP") or "").strip()[:5]
    business_type = (facility.get("BUS_TYPE_DESCR") or "").strip()
    type_phrase = TYPE_PHRASES.get(business_type, business_type.lower() or "food facility")
    service = " ".join((inspection.get("service") or "inspection").split()).lower()

    critical = [v for v in violations if (v.get("violation_degree") or "").upper() == "C"]
    counts = f"{len(violations)} violation{'s' if len(violations) != 1 else ''}"
    if critical:
        counts += f", {len(critical)} critical"

    sentences = [
        f"On {day}, Columbus Public Health's {service} of {name}, a {type_phrase} at {address}, "
        f"Columbus, Ohio{' ' + zip_code if zip_code else ''}, recorded {counts}."
    ]
    # Critical first: they are what a resident is asking about.
    for v in sorted(violations, key=lambda v: (v.get("violation_degree") or "") != "C"):
        degree = DEGREES.get((v.get("violation_degree") or "").upper(), "")
        what = " ".join((v.get("violation_description") or v.get("violation_text") or "").split())
        memo = _scrub_memo(v.get("v_memo") or "")
        line = f"{degree.capitalize() + ' violation' if degree else 'Violation'}: {what}."
        if memo:
            line += f" Inspector's notes: {memo[:600]}"
        sentences.append(line)

    label = "Critical health violations" if critical else "Health violations"
    # The kind of place goes in the title, which every chunk carries: in the
    # body "food truck" was one phrase in ~800 characters, and "have any food
    # trucks been cited?" found food marts instead.
    kind = TITLE_TYPES.get(business_type.upper(), business_type.lower() or "food facility")
    title = f"{label} at a {kind}: {name}, {address} ({day})"
    attributes = {"business_type": business_type.lower(), "critical": "yes" if critical else "no"}
    if zip_code:
        attributes["zip"] = zip_code

    return SourceDocument(
        doc_id=f"violations:{program_id}:{inspection.get('Oid') or day}",
        tier="official",
        source="violations",
        title=title[:200],
        text=sanitize_document_text(" ".join(sentences)),
        url=url,
        date=day,
        body_name="Columbus Public Health",
        status=f"{len(critical)} critical" if critical else "non-critical only",
        file_number=program_id,
        attributes=attributes,
        extra={
            "facility_id": facility_id,
            "address": address,
            "violation_count": len(violations),
            "critical_count": len(critical),
        },
    )


def ingest(
    limit: int = 5000,
    years: int = 3,
    cache_dir: Path = DEFAULT_CACHE_DIR,
    progress: bool = True,
    cached_only: bool = False,
) -> Iterator[SourceDocument]:
    """Inspections with violations in the last `years` years, newest facilities
    first in ArcGIS order. Facilities already cached cost no request.

    `cached_only` skips every facility not in the cache, so rebuilding the
    documents after a format change makes no portal request at all (the
    facility list is still one ArcGIS query)."""
    facilities = fetch_facilities(limit=limit)
    client = PortalClient(cache_dir)
    since = (date.today() - timedelta(days=365 * years)).isoformat()
    fetched = cached = failed = 0
    for i, facility in enumerate(facilities, 1):
        web_link = (facility.get("WEB_LINK") or "").strip()
        ids = portal_ids(web_link)
        if ids is None:
            continue
        press_agent, facility_id, program_id = ids
        was_cached = client.cache_path(program_id).exists()
        if cached_only and not was_cached:
            continue
        inspections = client.inspections(press_agent, program_id)
        if inspections is None:
            failed += 1
            continue
        cached += was_cached
        fetched += not was_cached
        if progress and i % 100 == 0:
            print(f"  [violations] {i}/{len(facilities)} facilities "
                  f"({fetched} fetched, {cached} cached, {failed} failed)", flush=True)
        for inspection in inspections:
            if (_iso_day(inspection.get("activity_date")) or "") < since:
                continue
            doc = inspection_to_document(facility, inspection, program_id, facility_id, web_link)
            if doc is not None:
                yield doc
    if progress:
        print(f"  [violations] done: {fetched} fetched, {cached} cached, {failed} failed")
