"""Strict data models shared by every module."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Listing(_Strict):
    item_id: str
    title: str
    description: str = ""
    condition: str = ""
    price: Decimal
    currency: str = "USD"
    shipping_cost: Decimal | None = None  # None = seller gave no quote
    url: str
    image_urls: tuple[str, ...] = ()
    seller: str = ""
    listed_at: datetime | None = None
    query_sku: str = ""  # the SKU whose search surfaced this listing


class CatalogSku(_Strict):
    key: str
    name: str
    family: str
    query: str
    description: str = ""
    outbound_shipping: Decimal = Decimal("25")
    inbound_shipping_default: Decimal = Decimal("25")
    platform_fee_rate: Decimal | None = None  # None = use the global setting
    min_price_ratio: Decimal = Decimal("0.10")  # below this share of p25 it is junk or an accessory


class Comp(_Strict):
    sku: str
    sold_price: Decimal
    sold_date: date
    source: str


class CompStats(_Strict):
    sku: str
    count: int
    p25: Decimal | None
    median: Decimal | None
    newest: date | None


class Evaluation(_Strict):
    """Jev's answers for one listing. Probabilities only, never money."""

    matches_known_sku: float | None = None
    identified_sku: str | None = None
    identified_sku_confidence: float | None = None
    is_working_condition: float | None = None
    lot_kind: Literal["single_unit", "multi_unit_lot", "accessory_trap"] | None = None
    lot_confidence: float | None = None
    seller_urgency: float | None = None
    photo_matches_claim: float | None = None


FmvSource = Literal["seeded", "ask_proxy"]


class TradeDecision(_Strict):
    fire: bool
    reasons: tuple[str, ...] = Field(default=())  # why it did not fire; empty when it fired
    sku: str | None = None
    fmv_source: FmvSource | None = None
    fmv_p25: Decimal | None = None
    net_cost: Decimal | None = None
    conservative_resale: Decimal | None = None
    net_profit_usd: Decimal | None = None
    roi_pct: Decimal | None = None
