"""Liquor permits: who applied to sell alcohol where, and which permits council fought.

Two kinds of Legistar record, neither of which the main Legistar fetch sees:

  * Clerk COMMUNICATIONS (C0001-2024, ...). The Ohio Division of Liquor Control
    notifies City Council of every new, transferred, or re-owned liquor permit
    in the city, and the clerk logs each batch as one Communication matter:

        New Type: D5
        To: Andon Enterprises LLC
        DBA Andons Pub
        5815 Karric Square Dr & Patio
        Columbus, OH 43016
        Permit #: 0197974

    ~87 communications since 2024 carry ~550 of these notices. We split them
    into ONE document per notice. As a single 3,000-character matter, a
    question about one bar retrieves a wall of fifteen unrelated ones; split,
    "did the bar at 1135 N High apply for a liquor permit?" gets one record.

  * OBJECTION resolutions from the Public Safety & Criminal Justice Committee:
    "To object to the renewal of liquor permit number 1551069 held by ...,
    doing business as Avalon". These carry the reason (police and City Attorney
    evidence) and the vote. Public Safety is excluded from the main fetch
    (legistar.DEFAULT_BODIES) because the rest of its docket is contracts, so
    these are pulled here by title.

A notice is an APPLICATION, not a decision. The rendered text says so, because
"X applied for a D-5" is easy to misread as "X can serve liquor".

The full statewide permit list lives with the Division of Liquor Control
(apps2.com.ohio.gov/liqr), which refused connections when this was written.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

from ..security import sanitize_document_text
from .base import SourceDocument
from .legistar import LegistarClient, _clean_date, matter_to_document, public_url

# Fixed OData clauses -- user input never reaches them.
COMMUNICATION_FILTER = "MatterTypeName eq 'Communication'"
OBJECTION_BODY = "Public Safety & Criminal Justice Committee"
OBJECTION_FILTER = "substringof('liquor permit', MatterTitle)"

# "New Type: D5", "Transfer Type: D-3A, D-3", "Trex Type: D1 D2", "Stock LLC Type: ..."
_NOTICE_START_RE = re.compile(r"^[ \t]*([A-Za-z][A-Za-z/ ]{1,24}?)\s+Type\s*:\s*(.*)$", re.M)
_PERMIT_RE = re.compile(r"^Permit\s*(?:#|No\.?|Number)?\s*:?\s*([0-9][0-9-]*)", re.I)
_CITY_LINE_RE = re.compile(r"^(.*?),?\s+(?:OH|Ohio)\.?\s+(\d{5})(?:-\d{4})?\s*$", re.I)
_CLASS_RE = re.compile(r"\b([A-F])-?(\d{1,2})([A-Z]{0,2})\b", re.I)
# A premises line rather than more of a business name: a street number, or a
# unit / patio / building qualifier.
_PREMISES_RE = re.compile(r"^(?:\d|#|unit\b|ste\b|suite\b|bldg\b|building\b|fl\b|floor\b|rear\b|patio\b)", re.I)
# "...held by Club Priority Group LLC, doing business as Avalon, located at 205 N. Fifth St, Columbus..."
# The "doing business as" clause is optional: "...held by Speedway LLC, located
# at 2875 Stelzer Rd, Columbus..." is how two of the real objections are
# written, and requiring it left those records with no address at all -- which
# is the one thing a premises record is found by.
_HELD_BY_RE = re.compile(
    r"held by\s+(.+?),?\s+(?:(?:doing business as|dba)\s+(.+?),?\s+)?(?:located\s+)?at\s+"
    r"(.+?)(?:,?\s*Columbus\b|,?\s*Franklin County|\s+and to declare|;|$)",
    re.I,
)
_RECEIVED_RE = re.compile(r"AS OF\s+(?:[A-Z]+DAY,?\s+)?([A-Z]+ \d{1,2},? \d{4})", re.I)

# What each application kind means, in a resident's words. Codes the Division
# uses without public definitions (TREX, TRFO) keep their code.
KIND_PHRASES = {
    "new": "new liquor permit",
    "transfer": "transfer of an existing liquor permit",
    "stock": "change in the stock ownership of a liquor permit holder",
    "stock llc": "change in the ownership of a liquor permit holder (LLC)",
    "llc": "change in the ownership of a liquor permit holder (LLC)",
    "temp": "temporary liquor permit",
    "trex": "liquor permit transfer (TREX)",
    "trfo": "liquor permit transfer (TRFO)",
}

# Ohio permit classes (Ohio Revised Code chapter 4303), only those we can
# describe with confidence. Anything else is listed by its code alone.
CLASS_MEANINGS = {
    "C-1": "beer for carryout",
    "C-2": "wine and mixed beverages for carryout",
    "D-1": "beer for on-premises consumption or carryout",
    "D-2": "wine and mixed beverages for on-premises consumption or carryout",
    "D-3": "spirituous liquor for on-premises consumption, until 1 a.m.",
    "D-3A": "extends D-3 liquor sales to 2:30 a.m.",
    "D-4": "a private club",
    "D-5": "spirits, beer and wine on premises, plus beer and wine carryout, for a restaurant or night club",
    "D-6": "Sunday sales",
    "D-8": "tasting samples and growler sales at a carryout store",
}


def normalize_classes(raw: str) -> list[str]:
    """'D1 D2 D3A', 'D-3A, D-3', 'C2 C1' -> ['D-1', 'D-2', 'D-3A'] (order kept, deduped)."""
    out = [f"{m.group(1).upper()}-{m.group(2)}{m.group(3).upper()}" for m in _CLASS_RE.finditer(raw)]
    return list(dict.fromkeys(out))


def _join_unique(lines: list[str]) -> str:
    """Join wrapped lines, dropping a line that repeats the previous one in another case."""
    kept: list[str] = []
    for line in lines:
        if not kept or line.casefold() != kept[-1].casefold():
            kept.append(line)
    return " ".join(kept)


def _party(lines: list[str]) -> dict[str, str]:
    """Parse the lines of a 'To:' or 'From:' section into name / dba / premises / zip."""
    if not lines:
        return {}
    lines = [lines[0].split(":", 1)[1].strip(), *lines[1:]]
    lines = [line for line in lines if line]

    city_at = next((i for i, line in enumerate(lines) if _CITY_LINE_RE.match(line)), None)
    out: dict[str, str] = {}
    if city_at is not None:
        city_match = _CITY_LINE_RE.match(lines[city_at])
        out["city"] = city_match.group(1).strip().title()
        out["zip"] = city_match.group(2)
        lines = lines[:city_at]

    name: list[str] = []
    dba: list[str] = []
    premises: list[str] = []
    for position, line in enumerate(lines):
        # The line after "To:" is always the holder, even "7-Eleven Inc".
        if position == 0:
            name.append(line)
        elif premises or _PREMISES_RE.match(line):
            premises.append(line)
        elif line.upper().startswith("DBA"):
            dba.append(line[3:].strip(" :"))
        elif dba:
            dba.append(line)
        else:
            name.append(line)
    # "DBA 2049 Morse Rd" is the address, written on the DBA line. _PREMISES_RE
    # is tested against the raw line above, which still carries the "DBA"
    # prefix, so it never matches and the address lands in `dba`. The notice
    # then has no premises at all and notice_to_document drops it silently.
    if not premises and dba and _PREMISES_RE.match(dba[0]):
        premises = [dba.pop(0)]

    # A premises with no street number ("Exposition Center N of 17th Av") was
    # read as name continuation; the last name line is usually that location.
    if not premises and len(name) > 1:
        premises = [name.pop()]

    out["name"] = _join_unique(name)
    out["dba"] = _join_unique(dba)
    out["premises"] = ", ".join(premises)
    return out


def parse_notices(text: str) -> list[dict[str, Any]]:
    """Split one clerk Communication into its individual permit notices."""
    text = text.replace("\r", "")
    starts = list(_NOTICE_START_RE.finditer(text))
    notices: list[dict[str, Any]] = []
    for i, start in enumerate(starts):
        end = starts[i + 1].start() if i + 1 < len(starts) else len(text)
        block = [line.strip() for line in text[start.end():end].splitlines()]
        # The batch trailer ("Advertise Date: ...") is not part of any notice.
        block = [line for line in block if not re.match(r"(?:Advertise|Agenda|Return)\b", line, re.I)]

        to_at = next((j for j, line in enumerate(block) if line.lower().startswith("to:")), None)
        if to_at is None:
            continue
        from_at = next((j for j, line in enumerate(block) if line.lower().startswith("from:")), None)
        permit_at = next((j for j, line in enumerate(block) if _PERMIT_RE.match(line)), None)

        to_end = min(j for j in (from_at, permit_at, len(block)) if j is not None and j > to_at)
        notice: dict[str, Any] = {
            "kind": " ".join(start.group(1).split()).lower(),
            "classes": normalize_classes(start.group(2)),
            "to": _party(block[to_at:to_end]),
            "from": {},
            "permit": "",
        }
        if from_at is not None and from_at > to_at:
            from_end = permit_at if permit_at is not None and permit_at > from_at else len(block)
            notice["from"] = _party(block[from_at:from_end])
        if permit_at is not None:
            notice["permit"] = _PERMIT_RE.match(block[permit_at]).group(1).strip("-")
        if notice["to"].get("name") or notice["to"].get("dba"):
            notices.append(notice)
    return notices


def _describe_classes(classes: list[str]) -> str:
    parts = [f"{c} ({CLASS_MEANINGS[c]})" if c in CLASS_MEANINGS else c for c in classes]
    return "; ".join(parts)


def notice_to_document(
    notice: dict[str, Any], matter: dict[str, Any], position: int
) -> SourceDocument | None:
    """Render one permit notice as a citable paragraph."""
    matter_id = matter.get("MatterId")
    to = notice.get("to") or {}
    premises = to.get("premises", "")
    if matter_id is None or not premises:
        return None

    file_number = (matter.get("MatterFile") or "").strip()
    received = _RECEIVED_RE.search(matter.get("MatterTitle") or "")
    holder = to.get("name") or to.get("dba")
    business = to.get("dba") or holder
    where = f"{premises}, {to.get('city') or 'Columbus'}, OH" + (f" {to['zip']}" if to.get("zip") else "")
    kind = notice["kind"]
    kind_phrase = KIND_PHRASES.get(kind, f"liquor permit filing ({kind})")
    classes = notice.get("classes") or []

    applicant = holder + (f", doing business as {to['dba']}," if to.get("dba") and to["dba"] != holder else "")
    sentences = [f"Liquor permit application: {kind_phrase} for {applicant} at {where}."]
    if classes:
        sentences.append(f"Permit classes: {_describe_classes(classes)}.")
    if notice.get("permit"):
        sentences.append(f"Permit number {notice['permit']}.")
    previous = notice.get("from") or {}
    if previous.get("name") or previous.get("dba"):
        prior = previous.get("dba") or previous.get("name")
        prior_where = previous.get("premises")
        sentences.append(f"Transferred from {prior}" + (f" at {prior_where}." if prior_where else "."))
    notified = "The Ohio Division of Liquor Control notified Columbus City Council of this application"
    if received:
        notified += f"; the City Clerk logged it as of {received.group(1).title()}"
    sentences.append(notified + (f" (communication {file_number})." if file_number else "."))
    sentences.append("This is a notice that an application was filed, not a record that the permit was granted.")

    title = f"Liquor permit application ({kind}" + (f" {' '.join(classes)}" if classes else "") + f"): {business}, {premises}"
    if to.get("zip"):
        title += f" ({to['zip']})"

    attributes = {"liquor_action": "application", "application_type": kind}
    if to.get("zip"):
        attributes["zip"] = to["zip"]

    return SourceDocument(
        doc_id=f"liquor:notice:{matter_id}:{position}",
        tier="official",
        source="liquor",
        title=title[:200],
        text=sanitize_document_text(" ".join(sentences)),
        url=public_url(matter_id),
        date=_clean_date(matter.get("MatterIntroDate")),
        body_name="Columbus City Council",
        status="Application filed",
        file_number=notice.get("permit") or file_number,
        attributes=attributes,
        extra={"communication": file_number, "address": premises},
    )


def communication_to_documents(matter: dict[str, Any]) -> list[SourceDocument]:
    """All permit-notice documents in one clerk Communication."""
    docs = []
    for position, notice in enumerate(parse_notices(matter.get("MatterTitle") or "")):
        doc = notice_to_document(notice, matter, position)
        if doc is not None:
            docs.append(doc)
    return docs


def objection_to_document(
    matter: dict[str, Any], full_text: str, history: list[dict[str, Any]]
) -> SourceDocument | None:
    """An objection (or withdrawn objection) resolution, tagged as a liquor record."""
    doc = matter_to_document(matter, full_text, history)
    if doc is None:
        return None
    long_title = " ".join((matter.get("MatterTitle") or "").split())
    withdrawn = "withdraw" in long_title.lower()
    doc.source = "liquor"
    doc.attributes["liquor_action"] = "objection_withdrawn" if withdrawn else "objection"
    zip_match = re.search(r"\bOH(?:io)?\.?\s+(\d{5})\b", long_title, re.I)
    if zip_match:
        doc.attributes["zip"] = zip_match.group(1)
    # MatterName is often just "Liquor Objection Withdrawal"; the business and
    # address are only in the long title, and the title is what gets cited.
    held = _HELD_BY_RE.search(long_title)
    if held:
        # Without a dba clause the holder IS the business name.
        business = (held.group(2) or held.group(1)).strip()
        address = held.group(3).strip(" ,.")
        label = "Liquor permit objection withdrawn" if withdrawn else "Liquor permit objection"
        doc.title = f"{label}: {business}, {address}"[:200]
        doc.extra["address"] = address
    return doc


def ingest(
    since: str = "2024-01-01",
    limit: int = 2000,
    progress: bool = True,
    skip_ids: set[str] | None = None,
) -> Iterator[SourceDocument]:
    """Yield permit-notice and objection documents for matters introduced since `since`."""
    client = LegistarClient()
    skip_ids = skip_ids or set()
    emitted = 0

    # Split the budget before spending any of it. There are ~540 notices and
    # ~37 objections, so a single shared counter spent the whole limit on
    # notices and never listed the objections at all -- at the CLI's default
    # --limit 400, zero objections were ingested. This is the defect
    # legistar.ingest already carries a regression test for, between its two
    # record kinds instead of between committees. Objections are the half that
    # carries the police or City Attorney's reason and the council vote.
    objection_budget = min(limit // 4, 200)
    notice_budget = limit - objection_budget

    communications = client.fetch_matters(since=since, limit=500, extra_filter=COMMUNICATION_FILTER)
    if progress:
        print(f"  [liquor] {len(communications)} clerk communications listed")
    for matter in communications:
        for doc in communication_to_documents(matter):
            if emitted >= notice_budget:
                break
            emitted += 1
            if doc.doc_id not in skip_ids:
                yield doc
        if emitted >= notice_budget:
            break
    if progress:
        print(f"  [liquor] {emitted} permit notices")

    objections = client.fetch_matters(
        since=since, body_name=OBJECTION_BODY, limit=500, extra_filter=OBJECTION_FILTER
    )
    if progress:
        print(f"  [liquor] {len(objections)} objection resolutions listed")
    for matter in objections:
        if emitted >= limit:
            return
        matter_id = matter.get("MatterId")
        emitted += 1
        if f"legistar:matter:{matter_id}" in skip_ids:
            continue
        doc = objection_to_document(
            matter, client.fetch_matter_text(matter_id), client.fetch_matter_history(matter_id)
        )
        if doc is not None:
            yield doc
