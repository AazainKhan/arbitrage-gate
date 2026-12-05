"""Ingestor interface. Every source must be a public, documented API."""

from __future__ import annotations

from decimal import Decimal
from typing import Protocol

from src.schemas import CatalogSku, Listing


class Ingestor(Protocol):
    async def search_new(self, sku: CatalogSku, limit: int) -> list[Listing]: ...
    async def fetch_details(self, listing: Listing) -> Listing: ...
    async def ask_p25(self, sku: CatalogSku) -> Decimal | None: ...
    async def is_gone(self, item_id: str) -> bool: ...
