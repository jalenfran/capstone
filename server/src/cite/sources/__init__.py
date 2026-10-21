"""Data sources. Each module normalizes one upstream API into `SourceDocument`.

    legistar  official   council committee ordinances + action history (no auth)
    coldata   official   code enforcement cases from the open data portal
    permits   official   building permits: new structures and demolitions
    reddit    community  r/Columbus + r/OSU via a public research archive

Adding a source means writing one module that yields `SourceDocument`s. Nothing
downstream — chunking, indexing, retrieval, prompting — needs to change.
"""

from . import coldata, legistar, permits, reddit
from .base import SourceDocument, Tier

__all__ = ["SourceDocument", "Tier", "legistar", "coldata", "permits", "reddit"]
