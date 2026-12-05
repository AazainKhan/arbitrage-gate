"""SKU list and the hand-seeded sold-comp catalog. All statistics are plain code."""

from __future__ import annotations

import csv
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import yaml

from src.schemas import CatalogSku, Comp, CompStats

CENT = Decimal("0.01")
COMP_FIELDS = ["sku", "sold_price", "sold_date", "source"]


def load_skus(path: Path) -> dict[str, CatalogSku]:
    rows = yaml.safe_load(path.read_text()) or []
    skus = [CatalogSku(**row) for row in rows]
    keys = [s.key for s in skus]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate SKU key in " + str(path))
    return {s.key: s for s in skus}


def load_comps(path: Path) -> list[Comp]:
    if not path.exists():
        return []
    with path.open(newline="") as fh:
        return [Comp(**row) for row in csv.DictReader(fh) if row.get("sku")]


def append_comp(path: Path, comp: Comp) -> None:
    new = not path.exists() or path.stat().st_size == 0
    with path.open("a", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=COMP_FIELDS)
        if new:
            writer.writeheader()
        writer.writerow({"sku": comp.sku, "sold_price": str(comp.sold_price), "sold_date": comp.sold_date.isoformat(), "source": comp.source})


def percentile(values: list[Decimal], q: Decimal) -> Decimal | None:
    """Linear-interpolated percentile, q in [0, 1]. None for an empty list."""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0].quantize(CENT, ROUND_HALF_UP)
    pos = q * (len(ordered) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(ordered) - 1)
    value = ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo)
    return value.quantize(CENT, ROUND_HALF_UP)


def comp_stats(sku: str, comps: list[Comp], today: date, max_age_days: int) -> CompStats:
    """Statistics over this SKU's comps that are no older than max_age_days."""
    fresh = [c for c in comps if c.sku == sku and 0 <= (today - c.sold_date).days <= max_age_days]
    prices = [c.sold_price for c in fresh]
    return CompStats(
        sku=sku,
        count=len(prices),
        p25=percentile(prices, Decimal("0.25")),
        median=percentile(prices, Decimal("0.5")),
        newest=max((c.sold_date for c in fresh), default=None),
    )
