"""Common document shape shared by every data source.

The whole point of this dataclass is that the RAG layer never needs to know
whether a passage came from a city ordinance or a Reddit thread -- it only
looks at `tier`. See docs/DESIGN.md, "Context weighting".
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

# The single most important field in this project.
#   official  = the legally binding record (Legistar ordinances, votes, minutes)
#   community = what people say about it (Reddit, blogs, forums)
# The retriever, the prompt, and the UI all branch on this.
Tier = Literal["official", "community"]


@dataclass
class SourceDocument:
    """One retrievable unit *before* chunking."""

    doc_id: str
    """Stable, source-prefixed id, e.g. 'legistar:matter:133987'."""

    tier: Tier
    source: str            # 'legistar' | 'reddit' | ...
    title: str
    text: str
    url: str = ""
    date: str | None = None       # ISO-8601; used for recency filters/boosts
    body_name: str = ""           # e.g. 'Zoning Committee'
    status: str = ""              # e.g. 'Passed'
    file_number: str = ""         # e.g. '1601-2025'

    attributes: dict[str, str] = field(default_factory=dict)
    """Structured, INDEXED, filterable key/values, e.g. {"to_district": "R-4"}.

    Deliberately generic rather than a set of Legistar-specific columns: a
    source declares whatever facts it can extract, and the index maps the whole
    bag as an Elasticsearch `flattened` field. Adding a filterable attribute to
    a new source needs no mapping change and no migration.

    Distinct from `extra` below, which is NOT indexed -- that is for provenance
    and debugging, and may hold non-string values.
    """

    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
