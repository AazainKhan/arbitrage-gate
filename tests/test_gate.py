import dataclasses
from datetime import date
from decimal import Decimal

from src.arbitrage_math.gate import compute_profit, evaluate_trade, resolve_fmv
from src.schemas import CompStats
from tests.conftest import TODAY, make_eval, make_listing

D = Decimal


def decide(settings, skus, stats, listing=None, evaluation=None, asks=None):
    return evaluate_trade(listing or make_listing(), evaluation or make_eval(), skus, stats, asks or {}, TODAY, settings)


def test_profit_math_exact(settings, skus):
    cost, resale, profit, roi = compute_profit(make_listing(), skus["sw-48"], D("1100"), settings)
    assert cost == D("521.00")            # 450 + 35 + 36.00 tax
    assert resale == D("905.40")          # 1100 * 0.864 - 45
    assert profit == D("384.40")
    assert roi == D("0.7378")


def test_good_deal_fires(settings, skus, stats):
    d = decide(settings, skus, stats)
    assert d.fire and d.reasons == () and d.fmv_source == "seeded" and d.net_profit_usd == D("384.40")


def test_missing_shipping_uses_sku_default_not_zero(settings, skus):
    cost, *_ = compute_profit(make_listing(shipping_cost=None), skus["sw-48"], D("1100"), settings)
    assert cost == D("526.00")            # 450 + 40 default + 36


def test_free_shipping_is_zero(settings, skus):
    cost, *_ = compute_profit(make_listing(shipping_cost=D("0")), skus["sw-48"], D("1100"), settings)
    assert cost == D("486.00")


def test_each_probability_threshold_blocks(settings, skus, stats):
    for field, low in [("matches_known_sku", 0.93), ("identified_sku_confidence", 0.89), ("is_working_condition", 0.91)]:
        d = decide(settings, skus, stats, evaluation=make_eval(**{field: low}))
        assert not d.fire, field
    assert decide(settings, skus, stats, evaluation=make_eval(matches_known_sku=0.94, identified_sku_confidence=0.90, is_working_condition=0.92)).fire


def test_missing_answer_blocks(settings, skus, stats):
    d = decide(settings, skus, stats, evaluation=make_eval(is_working_condition=None))
    assert not d.fire and "is_working_condition: no answer" in d.reasons


def test_lot_and_accessory_block(settings, skus, stats):
    for kind in ("multi_unit_lot", "accessory_trap", None):
        assert not decide(settings, skus, stats, evaluation=make_eval(lot_kind=kind)).fire


def test_unknown_sku_blocks(settings, skus, stats):
    d = decide(settings, skus, stats, evaluation=make_eval(identified_sku="none_of_these"))
    assert not d.fire and d.net_profit_usd is None


def test_profit_and_roi_floors(settings, skus, stats):
    # price 700: cost 700+35+56=791, profit 114.40 -> below $150
    assert not decide(settings, skus, stats, listing=make_listing(price=D("700"))).fire
    # ROI floor: profit ok but ROI under 35%
    big = {"sw-48": CompStats(sku="sw-48", count=6, p25=D("3000"), median=D("3000"), newest=date(2026, 12, 1))}
    d = decide(settings, skus, big, listing=make_listing(price=D("1800")))
    assert d.net_profit_usd >= 150 and d.roi_pct < D("0.35") and not d.fire


def test_photo_check_only_when_enabled(settings, skus, stats):
    assert decide(settings, skus, stats, evaluation=make_eval(photo_matches_claim=None)).fire
    on = dataclasses.replace(settings, photo_checks=True)
    assert not decide(on, skus, stats, evaluation=make_eval(photo_matches_claim=0.5)).fire
    assert decide(on, skus, stats, evaluation=make_eval(photo_matches_claim=0.95)).fire


def test_stale_or_thin_comps_cannot_fire(settings, skus):
    thin = {"sw-48": CompStats(sku="sw-48", count=4, p25=D("1100"), median=D("1100"), newest=date(2026, 12, 1))}
    d = decide(settings, skus, thin)
    assert not d.fire and any("stale comps" in r for r in d.reasons)
    assert not decide(settings, skus, {}).fire


def test_suspect_comps_block(settings, skus, stats):
    d = decide(settings, skus, stats, asks={"sw-48": D("800")})   # 1100 > 800 * 1.25
    assert not d.fire and any("suspect comps" in r for r in d.reasons)
    assert decide(settings, skus, stats, asks={"sw-48": D("900")}).fire


def test_ask_proxy_is_opt_in_and_haircut(settings):
    empty = CompStats(sku="x", count=0, p25=None, median=None, newest=None)
    assert resolve_fmv(empty, D("1000"), TODAY, settings)[0] is None
    on = dataclasses.replace(settings, allow_ask_proxy=True)
    assert resolve_fmv(empty, D("1000"), TODAY, on)[:2] == (D("800.00"), "ask_proxy")
