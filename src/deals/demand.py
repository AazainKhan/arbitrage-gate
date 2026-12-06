"""Is there real resale demand, and what is the most we can pay and still clear the profit floor?"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_DOWN, Decimal

CENT = Decimal("0.01")
KM_RATE = Decimal("0.42")      # CAD per km driven (equals $0.67/mi)
HOUR_RATE = Decimal("25")      # CAD per hour of driving
MIN_SOLD_30D = 5
MIN_SELL_THROUGH = Decimal("0.5")


@dataclass(frozen=True)
class Floors:
    min_profit: Decimal
    min_roi: Decimal


LOCAL_FLOORS = Floors(Decimal("250"), Decimal("0.60"))
EBAY_FLOORS = Floors(Decimal("150"), Decimal("0.35"))


@dataclass(frozen=True)
class DemandVerdict:
    ok: bool
    sold_30d: int
    sell_through: Decimal | None
    reasons: tuple[str, ...] = field(default=())


def check_demand(sold_30d: int, active: int | None = None) -> DemandVerdict:
    """Real demand = at least 5 sales in 30 days, and (when known) sold/active >= 0.5."""
    reasons = []
    if sold_30d < MIN_SOLD_30D:
        reasons.append(f"only {sold_30d} sold in 30 days, need {MIN_SOLD_30D}")
    sell_through = None
    if active:
        sell_through = (Decimal(sold_30d) / Decimal(active)).quantize(CENT)
        if sell_through < MIN_SELL_THROUGH:
            reasons.append(f"sell-through {sell_through} < {MIN_SELL_THROUGH} ({sold_30d} sold vs {active} for sale)")
    return DemandVerdict(not reasons, sold_30d, sell_through, tuple(reasons))


def pickup_cost(round_trip_km: Decimal | float | int, drive_hours: Decimal | float | int) -> Decimal:
    return (Decimal(str(round_trip_km)) * KM_RATE + Decimal(str(drive_hours)) * HOUR_RATE).quantize(CENT)


def resale_net(p25_sold: Decimal, fee_rate: Decimal, outbound_shipping: Decimal) -> Decimal:
    return (p25_sold * (1 - fee_rate) - outbound_shipping).quantize(CENT)


def max_buy_price(p25_sold: Decimal, fee_rate: Decimal, outbound_shipping: Decimal, pickup: Decimal, floors: Floors) -> Decimal:
    """Largest price that still clears both the profit floor and the ROI floor (cost = price + pickup)."""
    net = resale_net(p25_sold, fee_rate, outbound_shipping)
    by_profit = net - pickup - floors.min_profit
    by_roi = (net - pickup * (1 + floors.min_roi)) / (1 + floors.min_roi)
    return max(Decimal("0"), min(by_profit, by_roi)).quantize(CENT, ROUND_DOWN)


def profit_at(price: Decimal, p25_sold: Decimal, fee_rate: Decimal, outbound_shipping: Decimal, pickup: Decimal) -> tuple[Decimal, Decimal]:
    """(net profit, ROI) if we pay `price`."""
    cost = price + pickup
    profit = (resale_net(p25_sold, fee_rate, outbound_shipping) - cost).quantize(CENT)
    return profit, (profit / cost).quantize(Decimal("0.0001")) if cost > 0 else Decimal("0")
