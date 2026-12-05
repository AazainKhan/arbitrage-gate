"""Offline ingestor that serves recorded listings. Used by tests and the `demo` command."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

from src.schemas import CatalogSku, Listing


class FixtureIngestor:
    def __init__(self, listings: list[Listing], gone: set[str] | None = None, ask: dict[str, Decimal] | None = None) -> None:
        self._listings, self._gone, self._ask = listings, gone or set(), ask or {}
        self.detail_calls: list[str] = []

    @classmethod
    def from_dir(cls, directory: Path) -> "FixtureIngestor":
        data = [json.loads(p.read_text()) for p in sorted(directory.glob("*.json"))]
        return cls([Listing(**d["listing"]) for d in data], gone={d["listing"]["item_id"] for d in data if d.get("gone")})

    async def search_new(self, sku: CatalogSku, limit: int) -> list[Listing]:
        return [l for l in self._listings if l.query_sku == sku.key][:limit]

    async def fetch_details(self, listing: Listing) -> Listing:
        self.detail_calls.append(listing.item_id)
        return listing

    async def ask_p25(self, sku: CatalogSku) -> Decimal | None:
        return self._ask.get(sku.key)

    async def is_gone(self, item_id: str) -> bool:
        return item_id in self._gone
