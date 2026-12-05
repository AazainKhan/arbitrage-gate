"""PROOF_REPORT.md writer. Unverified hits are never counted as correct."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from statistics import median

from src.proof_harness.store import Store


def _minutes(a: str | None, b: str | None) -> float | None:
    if not a or not b:
        return None
    return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() / 60


def _fmt(value: float | None, unit: str = " min") -> str:
    return "n/a" if value is None else f"{value:.0f}{unit}"


def build_report(store: Store, now: datetime) -> str:
    hits = store.hits()
    funnel = store.funnel()
    seen = sum(funnel.values())
    checked = [h for h in hits if h["verified"] is not None]
    correct = [h for h in checked if h["verified"] == 1]
    lines = ["# Arbitrage-Gate proof report", "", f"Generated {now.strftime('%Y-%m-%d %H:%M UTC')}. Paper trades only: nothing was bought.", ""]
    if not hits:
        lines += [f"No listing has passed the trigger yet. {seen} listings were screened.", ""]
    else:
        started = store.db.execute("SELECT MIN(first_seen) FROM seen_listings").fetchone()[0] or hits[0]["detected_at"]
        hours = (now - datetime.fromisoformat(started)).total_seconds() / 3600
        days = Decimal(str(hours / 24)) if hours >= 1 else None  # under an hour a daily rate is noise
        profits = [Decimal(h["net_profit_usd"]) for h in hits]
        confirmed = sum((Decimal(h["net_profit_usd"]) for h in correct), Decimal(0))
        detect = [m for m in (_minutes(h["listed_at"], h["detected_at"]) for h in hits) if m is not None]
        gone = [m for m in (_minutes(h["detected_at"], h["gone_at"]) for h in hits) if m is not None]
        precision = f"{len(correct)}/{len(checked)} = {100 * len(correct) / len(checked):.0f}%" if checked else "not measured yet (run verify-hits)"
        lines += [
            "## Summary", "",
            "| Measure | Value |", "| --- | --- |",
            f"| Listings screened | {seen} |",
            f"| Run length so far | {hours:.1f} hours |",
            f"| Hits | {len(hits)}" + (f" ({Decimal(len(hits)) / days:.1f} per day) |" if days else " |"),
            f"| Precision (human spot-check) | {precision} |",
            f"| Hits not yet spot-checked | {len(hits) - len(checked)} |",
            f"| Net margin surfaced, all hits | ${sum(profits):,.2f}" + (f" (${sum(profits) / days:,.2f} per day) |" if days else " |"),
            f"| Net margin, spot-check confirmed only | ${confirmed:,.2f} |",
            f"| Median net margin per hit | ${median(profits):,.2f} |",
            f"| Median listing-to-detection | {_fmt(median(detect) if detect else None)} |",
            f"| Hits gone within 24h | {len(gone)} of {len(hits)} |",
            f"| Median time until gone | {_fmt(median(gone) if gone else None)} |",
            "",
            "\"Gone\" means the listing ended or went out of stock. eBay's public API does not say whether it sold.",
            "",
        ]
        proxy = [h for h in hits if h["fmv_source"] != "seeded"]
        if proxy:
            lines += [f"**{len(proxy)} of {len(hits)} hits used the asking-price proxy, not sold comps. Treat their margins as unverified.**", ""]
        lines += ["## Hits", "", "| Detected (UTC) | SKU | Ask | Net cost | p25 comp | Source | Net profit | ROI | Checked | Gone after | Listing |",
                  "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        for h in hits:
            mark = {None: "pending", 1: "yes", 0: "NO"}[h["verified"]]
            lines.append(
                f"| {h['detected_at'][:16].replace('T', ' ')} | {h['sku']} | ${h['ask_price']} | ${h['net_cost']} | ${h['fmv_p25']} | {h['fmv_source']} "
                f"| ${h['net_profit_usd']} | {Decimal(h['roi_pct']) * 100:.0f}% | {mark} | {_fmt(_minutes(h['detected_at'], h['gone_at']))} | [{h['title'][:50]}]({h['url']}) |")
        lines.append("")
    lines += ["## Funnel", "", "| Stage where the listing stopped | Count |", "| --- | --- |"]
    labels = {"prefilter": "Dropped by code pre-filter", "coarse": "Dropped by coarse Jev screen", "gate": "Rejected at profit gate", "hit": "Passed the trigger"}
    lines += [f"| {labels.get(stage, stage)} | {funnel.get(stage, 0)} |" for stage in labels]
    return "\n".join(lines) + "\n"
