import dataclasses
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from src.catalog import comp_stats, load_comps, load_skus
from src.config import Settings
from src.evaluator.fixture import FixtureEvaluator
from src.ingestors.fixture import FixtureIngestor
from src.proof_harness.pipeline import Context, run_cycle
from src.proof_harness.report import build_report
from src.proof_harness.store import Store

DEMO = Path("tests/fixtures/demo")
NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)


def make_ctx(notified=None, **over):
    settings = dataclasses.replace(Settings(), **over)
    skus = load_skus(DEMO / "skus.yaml")
    comps = load_comps(DEMO / "comps.csv")
    stats = {k: comp_stats(k, comps, date(2026, 12, 5), 30) for k in skus}
    notify = (lambda l, e, d: notified.append(l.item_id)) if notified is not None else (lambda *_: None)
    return Context(settings=settings, skus=skus, stats=stats, ask_p25={}, store=Store(":memory:"),
                   ingestor=FixtureIngestor.from_dir(DEMO / "listings"), evaluator=FixtureEvaluator.from_dir(DEMO / "listings"), notify=notify)


async def test_simulated_run_funnel_and_ledger():
    notified = []
    ctx = make_ctx(notified)
    assert await run_cycle(ctx, NOW) == 1
    assert notified == ["v1|1001|0"]
    assert ctx.store.funnel() == {"prefilter": 2, "coarse": 1, "gate": 3, "hit": 1}
    hit = ctx.store.hits()[0]
    assert (hit["sku"], hit["net_cost"], hit["net_profit_usd"], hit["fmv_source"]) == ("cisco-c9300-48p", "521.00", "438.40", "seeded")
    assert not ctx.errors


async def test_prefiltered_listing_never_reaches_model_and_coarse_reject_skips_fanout():
    ctx = make_ctx()
    await run_cycle(ctx, NOW)
    assert "v1|1002|0" not in ctx.evaluator.coarse_calls and "v1|1007|0" not in ctx.evaluator.coarse_calls
    assert "v1|1003|0" in ctx.evaluator.coarse_calls and "v1|1003|0" not in ctx.evaluator.evaluate_calls


async def test_listing_is_evaluated_once():
    ctx = make_ctx()
    await run_cycle(ctx, NOW)
    calls = len(ctx.evaluator.evaluate_calls)
    assert await run_cycle(ctx, NOW + timedelta(minutes=1)) == 0
    assert len(ctx.evaluator.evaluate_calls) == calls and len(ctx.store.hits()) == 1


async def test_recheck_marks_gone_after_five_minutes():
    ctx = make_ctx()
    await run_cycle(ctx, NOW)
    await run_cycle(ctx, NOW + timedelta(minutes=2))
    assert ctx.store.hits()[0]["gone_at"] is None            # not due yet
    await run_cycle(ctx, NOW + timedelta(minutes=6))
    assert ctx.store.hits()[0]["gone_at"] is not None


async def test_ingestor_error_does_not_stop_the_cycle():
    ctx = make_ctx()

    async def boom(sku, limit):
        if sku.key == "cisco-c9300-24p":
            raise RuntimeError("eBay down")
        return await FixtureIngestor.search_new(ctx.ingestor, sku, limit)

    ctx.ingestor.search_new = boom
    assert await run_cycle(ctx, NOW) == 1 and len(ctx.errors) == 1


async def test_report_numbers_and_unverified_not_counted_correct():
    ctx = make_ctx()
    await run_cycle(ctx, NOW)
    await run_cycle(ctx, NOW + timedelta(minutes=6))
    text = build_report(ctx.store, NOW + timedelta(minutes=6))
    assert "not measured yet" in text and "| Net margin, spot-check confirmed only | $0.00 |" in text
    assert "| Median listing-to-detection | 8 min |" in text and "| Median time until gone | 6 min |" in text
    ctx.store.set_verified("v1|1001|0", True)
    text = build_report(ctx.store, NOW + timedelta(minutes=6))
    assert "1/1 = 100%" in text and "| Net margin, spot-check confirmed only | $438.40 |" in text


async def test_empty_report():
    assert "No listing has passed the trigger yet" in build_report(Store(":memory:"), NOW)
