from datetime import date
from decimal import Decimal

import pytest

from src.config import Settings
from src.schemas import CatalogSku, CompStats, Evaluation, Listing

TODAY = date(2026, 12, 5)


@pytest.fixture
def settings():
    return Settings(platform_fee_rate=Decimal("0.136"), tax_rate=Decimal("0.08"))


@pytest.fixture
def skus():
    rows = [
        CatalogSku(key="sw-48", family="sw", name="Switch 48", query="sw 48", outbound_shipping=Decimal("45"), inbound_shipping_default=Decimal("40")),
        CatalogSku(key="sw-24", family="sw", name="Switch 24", query="sw 24"),
        CatalogSku(key="meter", family="meter", name="Meter", query="meter"),
    ]
    return {s.key: s for s in rows}


@pytest.fixture
def stats():
    return {"sw-48": CompStats(sku="sw-48", count=6, p25=Decimal("1100"), median=Decimal("1200"), newest=date(2026, 12, 1))}


def make_listing(**over) -> Listing:
    base = dict(item_id="v1|1|0", title="Switch 48 tested working", price=Decimal("450"), shipping_cost=Decimal("35"),
                url="https://www.ebay.com/itm/1", query_sku="sw-48")
    return Listing(**{**base, **over})


def make_eval(**over) -> Evaluation:
    base = dict(matches_known_sku=0.98, identified_sku="sw-48", identified_sku_confidence=0.96, is_working_condition=0.97,
                lot_kind="single_unit", lot_confidence=0.95, seller_urgency=1.5)
    return Evaluation(**{**base, **over})
