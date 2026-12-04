"""Data sources. Each module normalizes one upstream API into `SourceDocument`.

    legistar  official   council committee ordinances + action history (no auth)
    coldata   official   code enforcement cases from the open data portal
    permits   official   building permits: new structures and demolitions
    liquor    official   liquor permit applications and council objections (Legistar)
    inspections official licensed food facilities and their health inspection status
    violations official dated inspections that found violations (city inspection portal)
    zoning_code official Title 33 zoning code, one document per section (local PDF)
    commissions official area commissions: meeting times and zoning chairs
    reddit    community  r/Columbus + r/OSU via a public research archive

Adding a source means writing one module that yields `SourceDocument`s. Nothing
downstream — chunking, indexing, retrieval, prompting — needs to change.
"""

from . import (
    coldata,
    commissions,
    inspections,
    legistar,
    liquor,
    permits,
    reddit,
    violations,
    zoning_code,
)
from .base import SourceDocument, Tier

__all__ = [
    "SourceDocument", "Tier",
    "legistar", "coldata", "permits", "liquor", "inspections", "violations", "zoning_code", "commissions", "reddit",
]
