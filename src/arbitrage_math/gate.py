"""Profit math and the hard execution trigger. Pure Python, no model calls."""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from src.config import Settings
from src.schemas import CatalogSku, CompStats, Evaluation, FmvSource, Listing, TradeDecision

CENT = Decimal("0.01")
ROI_Q = Decimal("0.0001")


def resolve_fmv(stats: CompStats, ask_p25: Decimal | None, today: date, s: Settings) -> tuple[Decimal | None, FmvSource | None, str | None]:
    """Pick the price profit is computed from. Returns (p25, source, rejection reason)."""
    seeded_ok = stats.p25 is not None and stats.count >= s.min_comps and stats.newest is not None and (today - stats.newest).days <= s.max_comp_age_days
    if seeded_ok:
        assert stats.p25 is not None
        if ask_p25 is not None and ask_p25 > 0 and stats.p25 > ask_p25 * (1 + s.max_seeded_over_ask):
            return None, None, "suspect comps: seeded p25 far above live asks"
        return stats.p25, "seeded", None
    if s.allow_ask_proxy and ask_p25 is not None and ask_p25 > 0:
        return (ask_p25 * s.ask_proxy_haircut).quantize(CENT, ROUND_HALF_UP), "ask_proxy", None
    return None, None, f"stale comps: {stats.count} fresh comps, need {s.min_comps}"


def compute_profit(listing: Listing, sku: CatalogSku, fmv_p25: Decimal, s: Settings) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    """Return (net_cost, conservative_resale, net_profit_usd, roi_pct)."""
    shipping = listing.shipping_cost if listing.shipping_cost is not None else sku.inbound_shipping_default
    estimated_tax = (listing.price * s.tax_rate).quantize(CENT, ROUND_HALF_UP)
    net_cost = listing.price + shipping + estimated_tax
    fee = sku.platform_fee_rate if sku.platform_fee_rate is not None else s.platform_fee_rate
    resale = (fmv_p25 * (1 - fee) - sku.outbound_shipping).quantize(CENT, ROUND_HALF_UP)
    profit = (resale - net_cost).quantize(CENT, ROUND_HALF_UP)
    roi = (profit / net_cost).quantize(ROI_Q, ROUND_HALF_UP) if net_cost > 0 else Decimal("0")
    return net_cost, resale, profit, roi


def evaluate_trade(
    listing: Listing,
    evaluation: Evaluation,
    skus: dict[str, CatalogSku],
    stats_by_sku: dict[str, CompStats],
    ask_p25_by_sku: dict[str, Decimal | None],
    today: date,
    s: Settings,
) -> TradeDecision:
    reasons: list[str] = []
    e = evaluation

    def below(value: float | None, floor: float, name: str) -> None:
        if value is None:
            reasons.append(f"{name}: no answer")
        elif value < floor:
            reasons.append(f"{name} {value:.2f} < {floor:.2f}")

    below(e.matches_known_sku, s.min_matches_known_sku, "matches_known_sku")
    below(e.identified_sku_confidence, s.min_sku_confidence, "identified_sku.confidence")
    below(e.is_working_condition, s.min_working, "is_working_condition")
    if s.photo_checks:
        below(e.photo_matches_claim, s.min_photo, "photo_matches_claim")
    if e.lot_kind != "single_unit":
        reasons.append(f"lot verdict: {e.lot_kind or 'no answer'}")

    sku = skus.get(e.identified_sku or "")
    if sku is None:
        reasons.append(f"identified SKU not in catalog: {e.identified_sku!r}")
        return TradeDecision(fire=False, reasons=tuple(reasons), sku=e.identified_sku)

    stats = stats_by_sku.get(sku.key) or CompStats(sku=sku.key, count=0, p25=None, median=None, newest=None)
    fmv, source, fmv_reason = resolve_fmv(stats, ask_p25_by_sku.get(sku.key), today, s)
    if fmv is None:
        reasons.append(fmv_reason or "no fair market value")
        return TradeDecision(fire=False, reasons=tuple(reasons), sku=sku.key)

    net_cost, resale, profit, roi = compute_profit(listing, sku, fmv, s)
    if profit < s.min_net_profit_usd:
        reasons.append(f"net profit ${profit} < ${s.min_net_profit_usd}")
    if roi < s.min_roi_pct:
        reasons.append(f"ROI {roi} < {s.min_roi_pct}")
    return TradeDecision(
        fire=not reasons, reasons=tuple(reasons), sku=sku.key, fmv_source=source, fmv_p25=fmv,
        net_cost=net_cost, conservative_resale=resale, net_profit_usd=profit, roi_pct=roi,
    )
