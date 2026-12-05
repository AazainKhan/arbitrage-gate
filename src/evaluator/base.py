"""Evaluator interface. The model backend is swappable; tests use recorded fixtures."""

from __future__ import annotations

from typing import Protocol

from src.schemas import CatalogSku, Evaluation, Listing


class Evaluator(Protocol):
    async def coarse(self, listing: Listing, candidates: list[CatalogSku]) -> float:
        """Probability that the listing offers a complete unit of any candidate SKU."""
        ...

    async def evaluate(self, listing: Listing, candidates: list[CatalogSku]) -> Evaluation:
        """The full fan-out for a listing that survived the coarse screen."""
        ...
