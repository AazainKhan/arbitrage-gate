"""The funnel for one listing, and one polling cycle. Paper trading only: nothing here buys."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Callable

from src.arbitrage_math.gate import evaluate_trade, resolve_fmv
from src.config import Settings
from src.evaluator.base import Evaluator
from src.ingestors.base import Ingestor
from src.prefilter import prefilter
from src.proof_harness.store import Store, utcnow
from src.schemas import CatalogSku, CompStats, Evaluation, Listing, TradeDecision

Notifier = Callable[[Listing, Evaluation, TradeDecision], None]
EMPTY = CompStats(sku="", count=0, p25=None, median=None, newest=None)


@dataclass
class Context:
    settings: Settings
    skus: dict[str, CatalogSku]
    stats: dict[str, CompStats]
    ask_p25: dict[str, Decimal | None]
    store: Store
    ingestor: Ingestor
    evaluator: Evaluator
    notify: Notifier = lambda *_: None
    errors: list[str] = field(default_factory=list)

    def candidates(self, sku: CatalogSku) -> list[CatalogSku]:
        return [s for s in self.skus.values() if s.family == sku.family]

    def reference_p25(self, sku_key: str, now: datetime) -> Decimal | None:
        fmv, _, _ = resolve_fmv(self.stats.get(sku_key, EMPTY), self.ask_p25.get(sku_key), now.date(), self.settings)
        return fmv


async def process_listing(ctx: Context, listing: Listing, now: datetime | None = None) -> TradeDecision | None:
    """Run one new listing through the funnel. Returns the decision when it reached the gate."""
    now = now or utcnow()
    if ctx.store.is_seen(listing.item_id):
        return None
    sku = ctx.skus[listing.query_sku]
    family = ctx.candidates(sku)
    # A listing may be a pricier sibling, so the price ceiling is the best reference in the family.
    refs = [r for r in (ctx.reference_p25(s.key, now) for s in family) if r is not None]
    reason = prefilter(listing, sku, max(refs) if refs else None)
    if reason:
        ctx.store.mark_seen(listing, "prefilter", reason, now)
        return None
    coarse = await ctx.evaluator.coarse(listing, family)
    if coarse < ctx.settings.min_coarse_noul:
        ctx.store.mark_seen(listing, "coarse", f"coarse_match {coarse:.2f}", now)
        return None
    listing = await ctx.ingestor.fetch_details(listing)
    evaluation = await ctx.evaluator.evaluate(listing, family)
    decision = evaluate_trade(listing, evaluation, ctx.skus, ctx.stats, ctx.ask_p25, now.date(), ctx.settings)
    if decision.fire:
        ctx.store.record_hit(listing, evaluation, decision, now)
        ctx.store.mark_seen(listing, "hit", None, now)
        ctx.notify(listing, evaluation, decision)
    else:
        ctx.store.mark_seen(listing, "gate", "; ".join(decision.reasons), now)
    return decision


async def run_cycle(ctx: Context, now: datetime | None = None) -> int:
    """Poll every SKU once and re-check open hits. Returns the number of new hits. Errors never stop the loop."""
    now = now or utcnow()
    hits = 0
    for sku in ctx.skus.values():
        try:
            for listing in await ctx.ingestor.search_new(sku, ctx.settings.search_limit):
                decision = await process_listing(ctx, listing, now)
                hits += bool(decision and decision.fire)
        except Exception as error:  # a bad SKU or a flaky API call must not end a 6-hour run
            ctx.errors.append(f"{sku.key}: {type(error).__name__}: {error}")
    for row in ctx.store.open_hits_due(now, ctx.settings.recheck_seconds, ctx.settings.recheck_hours):
        try:
            ctx.store.mark_checked(row["item_id"], now, await ctx.ingestor.is_gone(row["item_id"]))
        except Exception as error:
            ctx.errors.append(f"recheck {row['item_id']}: {type(error).__name__}: {error}")
    return hits
