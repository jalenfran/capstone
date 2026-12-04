"""Columbus City Code, Titles 33 and 34 (Zoning Codes): one document per section.

Ordinances and variances cite the code by section -- "a variance from C.C.
3312.49, Required parking" -- and until now the app could name the section but
not say what it requires. This source supplies the text.

WHERE THE TEXT COMES FROM
-------------------------
The code is only published through Municode, whose robots.txt disallows AI
crawlers. So this source never touches the network: it reads a PDF that a
person saved from the Municode library in a browser (Title 33's page, printed
to PDF) and placed at data/zoning/. `cite fetch --sources zoning_code
--zoning-pdf PATH` points it elsewhere.

Text is extracted with poppler's `pdftotext -layout` (brew install poppler).

TITLE 34
--------
The 2024 Zoning Code (Title 34) is being phased in alongside Title 33, for
parcels rezoned into it. The copy embedded in the Municode page extracts as
run-together table cells, so Title 34 is read from the city's own PDF instead,
saved to data/zoning/columbus-title-34.pdf (`--zoning34-pdf`). Its sections are
numbered by article letter: B.30.020, E.20.080. District standards are laid out
as side-by-side tables, so the text layer keeps the values ("10' min.; 25'
max.") but not the row they sat in. So the tables are read separately from
`pdftohtml -xml`, which keeps every box's position and font: the use table
(parse_use_tables) and each district's standards pages (parse_district_tables).
Title 33's parking tables (3312.49) get the same treatment (parse_parking_tables).
"""

from __future__ import annotations

import html
import logging
import re
import shutil
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from ..security import sanitize_document_text
from .base import SourceDocument

log = logging.getLogger(__name__)

DEFAULT_PDF = Path("data/zoning/columbus-title-33-34.pdf")
DEFAULT_PDF_34 = Path("data/zoning/columbus-title-34.pdf")
TITLE_33_URL = "https://library.municode.com/oh/columbus/codes/code_of_ordinances?nodeId=TIT33ZOCO"
# The city's own Title 34 document (July 2025, with update ordinance 1579-2025).
TITLE_34_URL = (
    "https://mcclibrary.blob.core.usgovcloudapi.net/codecontent/16219/477434/Title%2034%202024%20Zoning%20Code.pdf"
)
TITLE_URLS = {"33": TITLE_33_URL, "34": TITLE_34_URL}
TITLE_NAMES = {"33": "Zoning Code", "34": "2024 Zoning Code"}
TITLE_LABELS = {"33": "Zoning Code (Title 33)", "34": "2024 Zoning Code (Title 34)"}

# Page furniture the browser adds to every printed page.
_HEADER_RE = re.compile(r"^Columbus, OH Code of Ordinances\s+\d+/\d+/\d+, .*$")
_FOOTER_RE = re.compile(r"^https://library\.municode\.com/\S+\s+Page \d+ of \d+\s*$")

_TITLE_RE = re.compile(r"^Title (3[34]) - ")
_ARTICLE_RE = re.compile(r"^\s*(Article [IVXLC]+\.\s+.+?)\s*$")
_CHAPTER_RE = re.compile(r"^Chapter (33\d\d) - (.+?)\*?\s*$")
_SECTION_RE = re.compile(r"^(33\d\d\.\d{2,4}[A-Z]?) - (.+?)\s*$")

# A run of 3+ spaces inside a line is a column gap in a table.
_COLUMN_GAP_RE = re.compile(r"(?<=\S) {3,}(?=\S)")
_AMENDMENT_RE = re.compile(r"Ord(?:inance)?\.?\s*(?:No\.\s*)?(\d{3,4}-(?:\d{4}|\d{2}))")


def pdf_text(pdf: Path) -> str:
    if shutil.which("pdftotext") is None:
        raise RuntimeError("pdftotext not found: install poppler (brew install poppler)")
    result = subprocess.run(
        ["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True, check=True,
    )
    return result.stdout


# Footer, form feed, next page's header, and the blank lines around them. Cut
# as one unit, so a paragraph that runs across a page break stays one paragraph.
_PAGE_BREAK_RE = re.compile(
    r"(?:[ \t]*\n)*[ \t]*https://library\.municode\.com/\S+[ \t]+Page \d+ of \d+[ \t]*\n\f?"
    r"(?:[ \t]*Columbus, OH Code of Ordinances[^\n]*\n)?(?:[ \t]*\n)*"
)


def _clean_lines(text: str) -> list[str]:
    text = _PAGE_BREAK_RE.sub("\n", text)
    return [line for line in text.splitlines() if not (_HEADER_RE.match(line) or _FOOTER_RE.match(line))]


def _body(lines: list[str]) -> str:
    """Wrapped lines -> paragraphs; table rows keep their cells apart with ' | '."""
    paragraphs: list[str] = []
    current: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            if current:
                paragraphs.append(" ".join(current))
                current = []
            continue
        current.append(_COLUMN_GAP_RE.sub(" | ", stripped))
    if current:
        paragraphs.append(" ".join(current))
    return "\n\n".join(p for p in paragraphs if p)


def parse_title_33(text: str) -> Iterator[dict[str, str]]:
    """Yield {section, heading, chapter, chapter_title, article, body} for each
    Title 33 section, in order."""
    article = chapter = chapter_title = ""
    section = heading = None
    buffer: list[str] = []
    in_title_33 = False

    def flush():
        if section is not None:
            yield {
                "section": section, "heading": heading or "", "chapter": chapter,
                "chapter_title": chapter_title, "article": article, "body": _body(buffer),
            }

    for line in _clean_lines(text):
        title = _TITLE_RE.match(line)
        if title:
            yield from flush()
            section, buffer = None, []
            in_title_33 = title.group(1) == "33"
            continue
        if not in_title_33:
            continue
        if m := _ARTICLE_RE.match(line):
            yield from flush()
            section, buffer = None, []
            article = m.group(1)
        elif m := _CHAPTER_RE.match(line):
            yield from flush()
            section, buffer = None, []
            chapter, chapter_title = m.group(1), m.group(2).strip().title()
        elif m := _SECTION_RE.match(line):
            yield from flush()
            section, heading, buffer = m.group(1), m.group(2).rstrip("."), []
        elif section is not None:
            buffer.append(line)
    yield from flush()


# ----------------------------------------------------------------------
# Title 34: the city's own InDesign PDF, one section heading per line at the
# left margin ("B.30.020             Facade Zone ..."), body indented below.
# ----------------------------------------------------------------------

_T34_SECTION_RE = re.compile(r"^([A-H]\.\d{2}\.\d{3})\s{2,}(\S.*?)\s*$")
_T34_CHAPTER_RE = re.compile(r"^Chapter ([A-H]\.\d{2}): (.+?)(?:\s{2,}\S+)?\s*$")
# Running header/footer ("City of Columbus Title 34: 2024 Zoning Code | Article B: ... July 2025 | B.30-1"),
# the per-page section banner ("B.30.020: Facade Zone ...      Measurements" on
# odd pages, "Measurements      B.30.020: Facade Zone ..." on even ones), and
# the filler on empty facing pages.
_T34_FURNITURE_RE = re.compile(
    r"Title 34: 2024 Zoning Code \||^\s*[A-H]\.\d{2}\.\d{3}: |^\s*[A-H]\.\d{2}-\d+\s*\|"
    r"|^\s*\S.*?\s{3,}[A-H]\.\d{2}\.\d{3}: |This page intentionally left blank"
)
_T34_ARTICLE_RE = re.compile(r"Title 34: 2024 Zoning Code \| (Article [A-H]: [^|]+?)\s{2,}")
# Table-of-contents entries end in a page reference: "A.10.070   Severability   A.10-3".
_T34_TOC_RE = re.compile(r"\s{2,}[A-H]\.\d{2}-\d+\s*$")
# A line with no word of four or more letters is a figure label ("min.", "A", "F").
_WORDY_RE = re.compile(r"[A-Za-z]{4,}")


def parse_title_34(text: str) -> Iterator[dict[str, str]]:
    """Yield Title 34 sections like `parse_title_33`. A section's heading also
    appears in its chapter's "Sections:" list with nothing under it; those
    empty entries are dropped and repeated headings are merged. The PDF gives
    two different sections the number G.30.070, so a section is keyed by number
    AND heading."""
    article = chapter = chapter_title = ""
    order: list[tuple[str, str]] = []
    sections: dict[tuple[str, str], dict[str, str]] = {}
    current: dict[str, str] | None = None
    buffer: list[str] = []

    def flush():
        if current is not None:
            body = _body(buffer)
            if body:
                key = (current["section"], current["heading"])
                existing = sections.setdefault(key, {**current, "body": ""})
                if key not in order:
                    order.append(key)
                existing["body"] = f"{existing['body']}\n\n{body}".strip()

    for line in text.replace("\f", "\n").splitlines():
        if m := _T34_ARTICLE_RE.search(line):
            # The footer follows the text it labels, so it also names the
            # section already open on this page.
            article = m.group(1).strip()
            if current is not None and not current["article"]:
                current["article"] = article
        if _T34_FURNITURE_RE.search(line):
            continue
        if _T34_TOC_RE.search(line) or line.startswith(("Article ", "Chapters:", "Sections:")):
            flush()
            current, buffer = None, []
            continue
        if m := _T34_CHAPTER_RE.match(line):
            flush()
            current, buffer = None, []
            chapter, chapter_title = m.group(1), m.group(2).strip()
        elif m := _T34_SECTION_RE.match(line):
            flush()
            current = {"section": m.group(1), "heading": m.group(2), "chapter": chapter,
                       "chapter_title": chapter_title, "article": article}
            buffer = []
        elif current is not None and (not line.strip() or _WORDY_RE.search(line)):
            buffer.append(line)
    flush()
    for key in order:
        yield sections[key]


# ----------------------------------------------------------------------
# Title 34 use tables. In the text layer an allowed use is a blank cell (the
# PDF draws a dot that has no text) and the columns lose their positions, so
# "-- | --" cannot say WHICH districts disallow the use. pdftohtml's XML keeps
# every cell's position and marks category rows bold, so the table is read
# from there and written out one sentence per use.
# ----------------------------------------------------------------------

_XML_PAGE_RE = re.compile(r"<page\b.*?</page>", re.S)
# Boxes at a negative `left` are diagram labels rotated off the page; the
# pattern skips them by only matching unsigned positions.
_XML_TEXT_RE = re.compile(
    r'<text top="(\d+)" left="(\d+)" width="(\d+)" height="(\d+)" font="(\d+)">(.*?)</text>', re.S
)
_USE_TABLE_RE = re.compile(r"^Table (([A-H]\.\d{2}\.\d{3})\.[A-Z]) Use Table\b")
_CELL_STATUS = {"*": "special", "--": "not"}


def pdf_xml(pdf: Path) -> str:
    if shutil.which("pdftohtml") is None:
        raise RuntimeError("pdftohtml not found: install poppler (brew install poppler)")
    result = subprocess.run(
        ["pdftohtml", "-xml", "-i", "-q", "-stdout", str(pdf)], capture_output=True, text=True, check=True,
    )
    return result.stdout


@dataclass
class _Box:
    top: int
    left: int
    width: int
    height: int
    bold: bool
    text: str
    font: str = ""

    @property
    def center(self) -> float:
        return self.left + self.width / 2


@dataclass
class UseTable:
    table: str                      # "E.20.100.A"
    districts: list[str]
    # (category, use, {district: "allowed" | "special" | "not"}, footnote numbers)
    rows: list[tuple[str, str, dict[str, str], list[str]]] = field(default_factory=list)
    footnotes: dict[str, str] = field(default_factory=dict)


def _boxes(page: str) -> list[_Box]:
    boxes = []
    for top, left, width, height, font, raw in _XML_TEXT_RE.findall(page):
        text = html.unescape(re.sub(r"<[^>]+>", "", raw))
        boxes.append(_Box(int(top), int(left), int(width), int(height), "<b>" in raw, text, font))
    return sorted(boxes, key=lambda b: (b.top, b.left))


def _lines(boxes: list[_Box]) -> list[list[_Box]]:
    """Boxes within a few points of the same baseline (a superscript sits 1pt lower)."""
    lines: list[list[_Box]] = []
    for box in boxes:
        if lines and box.top - lines[-1][0].top <= 4:
            lines[-1].append(box)
        else:
            lines.append([box])
    return lines


def parse_use_tables(xml: str) -> dict[str, UseTable]:
    """Section number ("E.20.100") -> its use table, merged across continued pages."""
    tables: dict[str, UseTable] = {}
    for page in _XML_PAGE_RE.findall(xml):
        boxes = _boxes(page)
        title = next((b for b in boxes if _USE_TABLE_RE.match(b.text.strip())), None)
        if title is None:
            continue
        table_id, section = _USE_TABLE_RE.match(title.text.strip()).groups()
        below = [b for b in boxes if b.top > title.top + 4 and b.text.strip()]
        if not below:
            continue
        header = [b for b in below if b.top - below[0].top <= 4 and b.bold]
        columns = sorted(header, key=lambda b: b.left)
        first_column = columns[0].left
        margin = title.left + 3
        table = tables.setdefault(section, UseTable(table_id, [c.text.strip() for c in columns]))

        # The rows end at the first footnote marker (a small digit at the
        # margin) or the Key line; footnote text runs from there to the Key.
        key = next((b for b in below if b.bold and b.text.strip() == "Key"), None)
        end = key.top if key else max(b.top for b in below) + 1
        markers = [b for b in below if b.height <= 12 and b.left <= margin and b.text.strip().isdigit()]
        # A marker sits ~2pt below the baseline of the text it labels.
        cut = min([m.top - 4 for m in markers] + [end])

        number = None
        for line in _lines([b for b in below if cut <= b.top < end]):
            for b in sorted(line, key=lambda b: b.left):
                if b.height <= 12 and b.text.strip().isdigit():
                    number = b.text.strip()
                    table.footnotes[number] = ""
                elif number:
                    table.footnotes[number] = f"{table.footnotes[number]} {b.text.strip()}".strip()

        category = table.rows[-1][0] if table.rows else ""
        previous_top = None  # baseline of the last row line on this page
        for line in _lines([b for b in below if columns[0].top + 4 < b.top < cut]):
            labels = [b for b in line if b.left < first_column - 10 and b.height > 12 and b.text.strip()]
            refs = [b.text.strip() for b in line if b.height <= 12 and b.text.strip().isdigit()]
            cells = [b for b in line if b.left >= first_column - 10 and b.text.strip()]
            label = " ".join(b.text.strip() for b in labels)
            # A wrapped name sits ~20pt under the line it continues (rows are
            # 23pt+ apart), usually indented; its cells are on the first line.
            wrapped = previous_top is not None and (
                labels[0].left > margin or line[0].top - previous_top <= 21
            ) if labels else False
            if labels and all(b.bold for b in labels) and not cells:
                category = re.sub(r"\s*\(Continued\)$", "", label)
                previous_top = None
                continue
            if labels and not cells and not refs and wrapped and table.rows:
                cat, use, status, row_refs = table.rows[-1]
                table.rows[-1] = (cat, f"{use} {label}", status, row_refs)
            elif labels:
                status = {d: "allowed" for d in table.districts}
                for cell in cells:
                    column = min(columns, key=lambda c: abs(c.center - cell.center))
                    status[column.text.strip()] = _CELL_STATUS.get(cell.text.strip(), "allowed")
                table.rows.append((category, label, status, refs))
            if labels:
                previous_top = line[0].top
    return tables


def _section_marker(name: str) -> str:
    """A `..Name` line: chunking.chunk_document splits a document on these
    before windowing (the Legistar convention), so a chunk never mixes two
    use-table categories, two district panels, or two parking tables. Left to
    1,200-character windows, "Can I open a bar in UGN-2?" retrieved a chunk of
    Trade School and Adult Entertainment rows, and the drive-thru row sat in a
    chunk apart from the restaurant rows it belongs with."""
    return ".." + " ".join(re.sub(r"[^\w ]+", " ", name).split())


_DEFINITIONS_SECTION = "B.40.020"
_DEFINITION_RE = re.compile(r"^([A-Z][^.]{2,80})\.\s+(\S.*)$", re.S)
_DEFINITION_CHARS = 360
_SENTENCE_END_RE = re.compile(r"(?<!e\.g)(?<!i\.e)\.(?=\s)")


def _term_key(term: str) -> str:
    """'Eating and Drinking Establishment (≤ 2,500 sf)' and '... Drive Thru'
    vs '... Drive-Thru' compare equal: size qualifiers, footnote digits and
    punctuation dropped."""
    term = re.sub(r"\([^)]*\b(?:sf|Sq\. ?Ft)\b[^)]*\)?", "", term)
    term = re.sub(r"\d+\s*$", "", term.strip())
    return re.sub(r"[^a-z]+", "", term.lower())


_LIST_ITEM_RE = re.compile(r"^(\d+)\.\s*\|?\s*(\S.*)$", re.S)


def parse_definitions(body: str) -> dict[str, str]:
    """Land use definitions ("Term. Means ...") from B.40.020, by _term_key,
    each cut to its first sentences. A definition that ends in a colon keeps
    the numbered list after it: cut at the colon, Adult Entertainment
    Establishment read "An auditorium, bar, ... restaurant ... that recurrently
    features or provides one or more of the following:", and the model took
    every bar for adult entertainment."""
    definitions: dict[str, str] = {}
    paragraphs = [p.strip() for p in body.split("\n\n")]
    for i, paragraph in enumerate(paragraphs):
        m = _DEFINITION_RE.match(paragraph)
        if not m:
            continue
        text = " ".join(m.group(2).split())
        limit = _DEFINITION_CHARS
        if text.endswith(":"):
            items = []
            for following in paragraphs[i + 1:]:
                item = _LIST_ITEM_RE.match(following)
                if not item:
                    break
                items.append(f"({item.group(1)}) {' '.join(item.group(2).split())}")
            if items:
                text = f"{text} {' '.join(items)}"
                limit = len(" ".join(m.group(2).split())) + 160  # the colon, plus a real look at the list
        if len(text) > limit:
            # The last sentence end inside the limit; "e.g." and "i.e." are not one.
            ends = [e.end() for e in _SENTENCE_END_RE.finditer(text, 0, limit + 1)]
            # A sentence end only if it keeps most of the room: the examples
            # ("barber shops, salon services (e.g. ... nail salons ...)") are
            # the words residents search with, and usually the second sentence.
            cut = ends[-1] if ends and ends[-1] >= limit * 0.6 else None
            text = text[:cut].strip() if cut else text[:limit].rsplit(" ", 1)[0].rstrip(";,") + " ..."
        definitions.setdefault(_term_key(m.group(1)), text)
    return definitions


def render_use_table(
    table: UseTable, districts_name: str = "", definitions: dict[str, str] | None = None,
) -> str:
    """One sentence per use, naming every district, so a single row is
    retrievable and answerable on its own. Where B.40.020 defines the use, the
    start of its definition follows: the table says "Eating and Drinking
    Establishment", residents say "bar", and the definition is what joins them
    ("Can I open a bar in UGN-2?" was answered from Retail rows)."""
    districts = ", ".join(table.districts)
    where = f"each of the {districts_name} ({districts})" if districts_name else f"each district ({districts})"
    parts = [f"Table {table.table}, Use Table: which uses are allowed in {where}."]
    phrases = {"allowed": "allowed in", "special": "special permit required in", "not": "not allowed in"}
    everywhere = {"allowed": "allowed in all districts", "special": "special permit required in all districts",
                  "not": "not allowed in any district"}
    current = None
    for category, use, status, refs in table.rows:
        if category != current:
            parts.append(_section_marker(category or "Uses"))
            current = category
        clauses = []
        for value, phrase in phrases.items():
            names = [d for d in table.districts if status[d] == value]
            if len(names) == len(table.districts):
                clauses.append(f"{everywhere[value]} ({', '.join(names)})")
            elif names:
                clauses.append(f"{phrase} {', '.join(names)}")
        name = f"{use} ({category})" if category else use
        sentence = f"{name}: {'; '.join(clauses)}."
        notes = [table.footnotes[r] for r in refs if table.footnotes.get(r)]
        if notes:
            sentence += " Note: " + " ".join(notes)
        definition = (definitions or {}).get(_term_key(use))
        if definition:
            sentence += f" ({_DEFINITIONS_SECTION}: {definition})"
        parts.append(sentence)
    return "\n\n".join(parts)


def _insert_use_tables(sections: list[dict[str, str]], tables: dict[str, UseTable]) -> None:
    """Swap each use table's garbled text-layer rendering for the parsed one,
    keeping any prose that precedes the table."""
    definitions = next(
        (parse_definitions(s["body"]) for s in sections if s["section"] == _DEFINITIONS_SECTION), {}
    )
    for s in sections:
        table = tables.get(s["section"])
        if table is None:
            continue
        before = s["body"].split(f"Table {table.table}")[0].strip()
        rendered = render_use_table(table, s["chapter_title"], definitions)
        s["body"] = f"{before}\n\n{rendered}".strip()


# ----------------------------------------------------------------------
# Title 34 district standards (E.20.040 - E.20.090). Each district is three
# pages of "panels": a title bar in white bold type ("C. Building Placement"),
# then a label column and one or more value columns. In the text layer the two
# panels on a page interleave with each other and with the diagram labels, so
# "Front (Facade Zone) 10' min.; 25' max." loses its row. The XML keeps each
# box's position and font, which is enough to rebuild every row:
#
#   bold line, label column only    a subheading ("Setback", "Height")
#   bold line over the value column the column headers ("Front | Side St. | ...")
#   label with indented rows below  a parent ("Side" -> "Abutting Residential")
#   small digit at the margin       a footnote; elsewhere, a reference to one
#   single bold capital             a diagram callout letter -- dropped
# ----------------------------------------------------------------------

_FONTSPEC_RE = re.compile(r'<fontspec id="(\d+)"[^>]*color="(#[0-9a-fA-F]{6})"')
_PANEL_TITLE_RE = re.compile(r"^[A-H]\.\s+\S")
_BANNER_RE = re.compile(r"^([A-H]\.\d{2}\.\d{3}): (.+?)\s*$")
_DISTRICT_PANEL = "C. Building Placement"
_PAGE_BOTTOM = 1110       # the running footer starts at 1124
_VALUE_OFFSET = 100       # values start at least this far right of a panel's margin
_WRAP_GAP = 21            # a wrapped line sits 19-20pt down; the next row 23pt+
_VALUE_TOKEN_RE = re.compile(r"\d[\d,./]*\s*(?:'|%|\s?sf)?\s*(?:min|max)\.|\bX\b|N/A|No Minimum|--")
_COLUMN_NAME_RE = re.compile(r"Front St\.|Side St\.|Front|Side|Rear")


@dataclass
class _Panel:
    title: str
    margin: int
    boxes: list[_Box]


def _white_fonts(xml: str) -> set[str]:
    return {fid for fid, color in _FONTSPEC_RE.findall(xml) if color.lower() == "#ffffff"}


def _is_marker(box: _Box) -> bool:
    return box.height <= 12 and box.text.strip().isdigit()


def _page_panels(boxes: list[_Box], white: set[str]) -> list[_Panel]:
    """Each panel runs right to the next panel title beside it and down to
    the next title below it."""
    titles = [b for b in boxes if b.font in white and b.bold and _PANEL_TITLE_RE.match(b.text.strip())]
    panels = []
    for title in titles:
        right = min([t.left for t in titles if t.left > title.left + 50] + [10_000]) - 3
        bottom = min([t.top for t in titles if abs(t.left - title.left) < 50 and t.top > title.top]
                     + [_PAGE_BOTTOM]) - 2
        inside = []
        for b in boxes:
            text = b.text.strip()
            if b is title or not text or not (title.left - 3 <= b.left < right and title.top + 4 < b.top < bottom):
                continue
            if b.bold and re.fullmatch(r"[A-Z]", text):
                continue  # diagram callout letter
            if not (14 <= b.height <= 19 or _is_marker(b)):
                continue  # diagram dimension labels ("min.") and rotated captions
            inside.append(b)
        panels.append(_Panel(title.text.strip(), title.left, inside))
    return panels


def _clusters(boxes: list[_Box]) -> list[list[_Box]]:
    """Lines joined into rows: a wrapped label, or a value centred beside a
    two-line label, sits within _WRAP_GAP of the line before it."""
    clusters: list[list[_Box]] = []
    last_top = None
    for line in _lines(boxes):
        if clusters and line[0].top - last_top <= _WRAP_GAP:
            clusters[-1].extend(line)
        else:
            clusters.append(list(line))
        last_top = line[0].top
    return clusters


def _joined(boxes: list[_Box]) -> str:
    text = " ".join(b.text.strip() for b in sorted(boxes, key=lambda b: (b.top, b.left)))
    text = re.sub(r"\s+", " ", text)
    # Rejoin words the layout broke at a hyphen or slash ("auto- oriented").
    return re.sub(r"(?<=[a-z])- (?=[a-z])|/\s+", lambda m: m.group().strip(), text).strip()


def _prose(boxes: list[_Box]) -> list[str]:
    """A panel of running text, possibly in side-by-side columns."""
    columns: list[list[_Box]] = []
    for b in sorted(boxes, key=lambda b: b.left):
        if columns and b.left - columns[-1][0].left <= 60:
            columns[-1].append(b)
        else:
            columns.append([b])
    out = []
    for column in columns:
        out.extend(_joined(c) for c in _clusters(sorted(column, key=lambda b: (b.top, b.left))))
    return out


_INLINE_NOTE_RE = re.compile(r"^(\d)\s+(?=[A-Z])")


def _footnotes(panel: _Panel) -> tuple[dict[str, str], list[_Box]]:
    """Pull footnotes out of a panel: a digit at the margin -- usually a small
    superscript box, sometimes printed inline ("1 See Section ...") -- then
    text a few points to its right. Returns them and the boxes that remain."""
    boxes = sorted(panel.boxes, key=lambda b: (b.top, b.left))
    markers = [
        b for b in boxes
        if b.left <= panel.margin + 3 and (_is_marker(b) or (not b.bold and _INLINE_NOTE_RE.match(b.text.strip())))
    ]
    notes: dict[str, str] = {}
    used: set[int] = set()
    for marker in markers:
        used.add(id(marker))
        inline = _INLINE_NOTE_RE.match(marker.text.strip())
        number = inline.group(1) if inline else marker.text.strip()
        text = [_Box(marker.top, marker.left + 3, marker.width, marker.height, False,
                     marker.text.strip()[inline.end():])] if inline else []
        for b in boxes:
            if b.top < marker.top - 4 or id(b) in used:
                continue
            if b in markers or any(m.top > marker.top and abs(b.top - m.top) <= 4 for m in markers):
                break  # the next footnote (its marker sits a little below its text)
            if marker.left + 2 < b.left <= marker.left + 14 and not b.bold:
                text.append(b)
                used.add(id(b))
            elif abs(b.top - marker.top) > 4:
                break
        notes[number] = _joined(text)
    return notes, [b for b in boxes if id(b) not in used]


def _split_values(text: str, columns: list[str]) -> str:
    if len(columns) == 1:
        return f"{columns[0]} {text}"
    tokens = _VALUE_TOKEN_RE.findall(text)
    if not tokens:
        return text  # a cross-reference ("See Section F.20.050") spanning the columns
    if len(tokens) != len(columns):
        return f"{', '.join(columns)}: {text}"
    return "; ".join(f"{c} {'not allowed' if t == 'X' else t}" for c, t in zip(columns, tokens, strict=True))


def _column_names(boxes: list[_Box]) -> list[str]:
    """Header cells, splitting ones the PDF merged ("Side St. Side")."""
    stacked: list[list[_Box]] = []  # a header wrapped onto two lines is one column
    for b in sorted(boxes, key=lambda b: (b.left, b.top)):
        if stacked and abs(b.left - stacked[-1][0].left) <= 10:
            stacked[-1].append(b)
        else:
            stacked.append([b])
    names = []
    for group in stacked:
        text = _joined(group)
        parts = _COLUMN_NAME_RE.findall(text)
        names.extend(parts if parts and "".join(parts).replace(" ", "") == text.replace(" ", "") else [text])
    return names


def _render_panel(panel: _Panel) -> list[str]:
    notes, boxes = _footnotes(panel)
    if not any(b.bold for b in boxes) and not any(_is_marker(b) for b in boxes):
        lines = _prose(boxes)
    else:
        lines = _table_rows(panel, boxes)
    lines += [f"Note {n}: {text}" for n, text in notes.items() if text]
    return lines


def _table_rows(panel: _Panel, boxes: list[_Box]) -> list[str]:
    value_x = panel.margin + _VALUE_OFFSET
    clusters = _clusters(boxes)
    lines: list[str] = []
    heading, heading_used, columns = "", True, []
    previous_was_heading = False
    parent, parent_left = "", 0
    for i, cluster in enumerate(clusters):
        refs = [b.text.strip() for b in cluster if _is_marker(b)]
        cells = [b for b in cluster if not _is_marker(b)]
        labels = [b for b in cells if b.left < value_x]
        values = [b for b in cells if b.left >= value_x]
        if not cells or (labels and labels[0].text.strip() == "Key"):
            continue  # the "Key: X = Not Allowed" legend; X is spelled out below
        ref_text = "".join(f" (see note {r})" for r in refs)
        label = _joined(labels)
        if all(b.bold for b in cells):
            text = label + ref_text
            heading = f"{heading}, {text}" if previous_was_heading and heading and text else (text or heading)
            columns = _column_names(values) if values else ([] if label else columns)
            heading_used, previous_was_heading = False, True
            parent = ""
            continue
        previous_was_heading = False
        if parent and labels and labels[0].left <= parent_left + 4:
            parent = ""
        if labels and not values:
            following = clusters[i + 1] if i + 1 < len(clusters) else []
            next_labels = [b for b in following if b.left < value_x and not _is_marker(b) and not b.bold]
            if next_labels and next_labels[0].left > labels[0].left + 8:
                parent, parent_left = label + ref_text, labels[0].left
                continue
            prefix = f"{heading}: " if heading and not heading_used else ""
            lines.append(f"{prefix}{label}{ref_text}")
            heading_used = True
            continue
        name = ", ".join(p for p in (heading, parent, label + ref_text) if p)
        value = _joined(values)
        lines.append(f"{name}: {_split_values(value, columns) if columns else value}")
        heading_used = True
    return lines


def parse_district_tables(xml: str) -> dict[str, str]:
    """Section number -> its district standards as text, one line per row."""
    white = _white_fonts(xml)
    by_section: dict[str, list[tuple[str, list[str]]]] = {}
    names: dict[str, str] = {}
    for page in _XML_PAGE_RE.findall(xml):
        boxes = _boxes(page)
        banner = next((m for b in boxes if b.top < 60 and (m := _BANNER_RE.match(b.text.strip()))), None)
        if banner is None:
            continue
        section, heading = banner.groups()
        names[section] = heading
        for panel in _page_panels(boxes, white):
            by_section.setdefault(section, []).append((panel.title, _render_panel(panel)))
    out = {}
    for section, panels in by_section.items():
        if not any(title == _DISTRICT_PANEL for title, _ in panels):
            continue
        short = m.group(1) if (m := re.search(r"\(([^)]+)\)\s*$", names[section])) else names[section]
        blocks = [f"{_section_marker(f'{short} {title}')}\n\n{short} {title}:\n" + "\n".join(lines)
                  for title, lines in sorted(panels) if lines]
        out[section] = "\n\n".join(blocks)
    return out


def _insert_district_tables(sections: list[dict[str, str]], tables: dict[str, str]) -> None:
    """A district section is nothing but its panels, so the parsed panels
    replace its text-layer body outright."""
    for s in sections:
        if s["section"] in tables:
            s["body"] = tables[s["section"]]


# ----------------------------------------------------------------------
# Title 33's parking tables (3312.49, Tables 2-5). In the text layer the
# two-line header ("SPACES / MINIMUM") interleaves into "SPACES | SPACES |
# BICYCLE MINIMUM | MAXIMUM | PARKING", and a wrapped cell lands after the last
# column ("1:175 sf | NA | Yes unit and having less than 5000 Sq. Ft."), so
# which number is the minimum is lost. The Municode PDF's XML keeps four clean
# columns; each row becomes a sentence.
# ----------------------------------------------------------------------

_PARKING_SECTION = "3312.49"
_PARKING_TABLE_RE = re.compile(r"^Table (\d+)\. (Parking requirements for .+?)\s*$")
_T33_SECTION_HEAD_RE = re.compile(r"^(33\d\d\.\d{2,4}[A-Z]?) - ")
_PARKING_ROW_GAP = 30     # wrapped lines sit ~26pt apart, rows ~48pt
_PARKING_COLUMNS = ("use", "minimum", "maximum", "bicycle")


def _in_order(boxes: list[_Box]) -> str:
    """Join boxes as collected, which is reading order. Not `_joined`: sorting
    by position puts a cell's continuation from the NEXT page (top=68) ahead of
    its start (top=1018), as happened to "Boat and RV sales"."""
    return " ".join(" ".join(b.text.strip() for b in boxes).split())


def _unligature(text: str) -> str:
    """The Municode PDF's "ffi" ligature extracts as its own box holding a
    quote mark: "General o \" ce" for "General office"."""
    return re.sub(r'(?<=[A-Za-z]) " (?=[a-z])', "ffi", text)


def _parking_value(text: str, column: str) -> str:
    text = re.sub(r"\b1:([\d,]+) sf\b", r"1 space per \1 sq ft", text.strip())
    text = re.sub(r"\b1:([\d,]+) (square feet)", r"1 space per \1 \2", text)
    bare = text.rstrip(" .*").upper()
    if bare in {"NA", "N/A"}:
        return {"minimum": "no minimum", "maximum": "no maximum", "bicycle": "not required"}[column]
    if column == "bicycle" and bare == "YES":
        return "required" + (" (see note)" if "*" in text else "")
    return text


def parse_parking_tables(xml: str) -> dict[str, str]:
    """Section number -> 3312.49's Tables 2-5 as one sentence per land use."""
    pages: list[list[_Box]] = []  # the section's boxes, page by page
    state = "before"
    for page in _XML_PAGE_RE.findall(xml):
        kept = []
        for b in _boxes(page):
            if b.top < 45 or b.top > 1100:
                continue  # the browser's running header and footer
            head = _T33_SECTION_HEAD_RE.match(b.text.strip())
            if head:
                if state == "in" and head.group(1) != _PARKING_SECTION:
                    state = "after"
                    break
                if head.group(1) == _PARKING_SECTION:
                    state = "in"
            if state == "in":
                kept.append(b)
        if kept:
            pages.append(kept)
        if state == "after":
            break

    lines_out: list[str] = []
    table_lines: list[str] = []
    columns: list[int] = []
    category = ""
    rows: list[list[_Box]] = []

    def flush_rows():
        grouped: list[dict[str, list[_Box]]] = []
        for row in rows:
            cells: dict[str, list[_Box]] = {c: [] for c in _PARKING_COLUMNS}
            for b in row:
                index = max(i for i, start in enumerate(columns) if b.left >= start - 15)
                cells[_PARKING_COLUMNS[index]].append(b)
            if not cells["use"] and grouped:
                # A cell's further lines set farther down than a wrapped line
                # (Warehousing's "For any amount between 20,000 sf and ...").
                for c in _PARKING_COLUMNS[1:]:
                    grouped[-1][c].extend(cells[c])
            elif cells["use"]:
                grouped.append(cells)
        for cells in grouped:
            use = _unligature(_in_order(cells["use"]))
            if not any(cells[c] for c in _PARKING_COLUMNS[1:]):
                table_lines.append(use)  # a note under the table
                continue
            values = {c: _parking_value(_unligature(_in_order(cells[c])), c) for c in _PARKING_COLUMNS[1:]}
            name = f"{use} ({category.title()})" if category else use
            table_lines.append(
                f"{name}: minimum {values['minimum']}; maximum {values['maximum']}; "
                f"bicycle parking {values['bicycle']}."
            )
        rows.clear()

    finished = False
    for page_boxes in pages:
        last_top = None  # a row never continues across a page break
        for b in page_boxes:
            text = b.text.strip()
            if not text:
                continue
            title = _PARKING_TABLE_RE.match(text)
            if title:
                flush_rows()
                if table_lines:
                    lines_out.append("\n".join(table_lines))
                table_lines = [_section_marker(f"Table {title.group(1)} {title.group(2)}") + "\n",
                               f"Table {title.group(1)}, {title.group(2)} "
                               "(off-street spaces; sf = square feet of gross floor area):"]
                columns, category = [], ""
                continue
            if text.startswith("(Ord"):
                finished = True  # the ordinance history, which may wrap
            if finished or not table_lines:
                continue
            if text == "LAND USE":
                columns = [b.left]
                continue
            if not columns:
                continue
            if text in {"SPACES MINIMUM", "SPACES", "MAXIMUM", "BICYCLE", "PARKING", "MINIMUM"}:
                if b.left - 15 > columns[-1] and len(columns) < len(_PARKING_COLUMNS):
                    columns.append(b.left)
                continue
            if b.bold and b.left <= columns[0] + 5:
                flush_rows()
                category = text.rstrip(":")
                last_top = b.top
                continue
            if last_top is None or b.top - last_top > _PARKING_ROW_GAP or not rows:
                rows.append([b])
            else:
                rows[-1].append(b)
            last_top = b.top
    flush_rows()
    if table_lines:
        lines_out.append("\n".join(table_lines))
    return {_PARKING_SECTION: "\n\n".join(lines_out)} if lines_out else {}


def _insert_parking_tables(sections: list[dict[str, str]], tables: dict[str, str]) -> None:
    """Swap 3312.49's text-layer Tables 2-5 for the parsed ones, keeping the
    prose and Table 1 before them and the ordinance history after."""
    for s in sections:
        rendered = tables.get(s["section"])
        if not rendered or "Table 2." not in s["body"]:
            continue
        before, rest = s["body"].split("Table 2.", 1)
        history = re.search(r"\(Ord\.[^()]*(?:\([^()]*\)[^()]*)*\)\s*$", rest)
        s["body"] = "\n\n".join(p for p in (before.strip(), rendered, history.group(0) if history else "") if p)


def _is_empty(body: str) -> bool:
    """Reserved and repealed sections: a heading with nothing to cite."""
    text = re.sub(r"\(Ord[^)]*\)", "", body).strip()
    return len(text) < 20 or bool(re.match(r"^(?:Editor's note|Reserved|Repealed)", text, re.I)) and len(text) < 300


def section_to_document(section: dict[str, str], code_title: str = "33") -> SourceDocument | None:
    body = section["body"]
    if _is_empty(body):
        return None
    number, heading = section["section"], section["heading"]
    amendments = _AMENDMENT_RE.findall(body)
    chapter_line = f"Chapter {section['chapter']} ({section['chapter_title']})" if section["chapter"] else ""
    name = TITLE_NAMES[code_title]
    lead = (
        f"Columbus City Code Section {number}, {heading}. Title {code_title}, {name}"
        + (f", {chapter_line}" if chapter_line else "") + "."
    )
    return SourceDocument(
        doc_id=f"zoning_code:{number}",
        tier="official",
        source="zoning_code",
        # Which code, in the title every chunk carries: "under Title 34" or
        # "the 2024 zoning code" otherwise reached only a section's first chunk.
        title=f"{TITLE_LABELS[code_title]} {number} - {heading}"[:200],
        text=sanitize_document_text(f"{lead}\n\n{body}"),
        url=TITLE_URLS[code_title],
        # The code is standing law, not an event in a month someone asks about.
        date=None,
        body_name=f"Columbus City Code, Title {code_title}",
        status="In effect",
        file_number=number,
        attributes={"code_title": code_title, "chapter": section["chapter"]},
        extra={"article": section["article"], "amended_by": amendments[-5:]},
    )


def _fill_articles(sections: list[dict[str, str]]) -> None:
    """An article's first pages carry no running header, so its first sections
    take the article name from a later section with the same letter."""
    by_letter = {s["section"][0]: s["article"] for s in sections if s["article"]}
    for s in sections:
        s["article"] = s["article"] or by_letter.get(s["section"][0], "")


def ingest(
    pdf: Path = DEFAULT_PDF, pdf34: Path = DEFAULT_PDF_34, progress: bool = True,
) -> Iterator[SourceDocument]:
    pdf, pdf34 = Path(pdf), Path(pdf34)
    if not pdf.exists():
        raise FileNotFoundError(
            f"{pdf} not found. Save Title 33 from the Municode library as a PDF "
            f"({TITLE_33_URL}) and put it there, or pass --zoning-pdf."
        )
    sections_33 = list(parse_title_33(pdf_text(pdf)))
    _insert_parking_tables(sections_33, parse_parking_tables(pdf_xml(pdf)))
    titles = [("33", sections_33)]
    if pdf34.exists():
        sections_34 = list(parse_title_34(pdf_text(pdf34)))
        _fill_articles(sections_34)
        xml = pdf_xml(pdf34)
        _insert_use_tables(sections_34, parse_use_tables(xml))
        _insert_district_tables(sections_34, parse_district_tables(xml))
        titles.append(("34", sections_34))
    elif progress:
        print(f"  [zoning_code] {pdf34} not found: Title 34 skipped")
    for code_title, sections in titles:
        kept = 0
        for section in sections:
            doc = section_to_document(section, code_title)
            if doc is not None:
                kept += 1
                yield doc
        if progress:
            print(f"  [zoning_code] {kept} of {len(sections)} Title {code_title} sections have text")
