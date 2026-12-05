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


def summarize(store: Store, now: datetime) -> dict:
    """Headline numbers shared by the Markdown report and the dashboard."""
    hits = store.hits()
    funnel = store.funnel()
    checked = [h for h in hits if h["verified"] is not None]
    correct = [h for h in checked if h["verified"] == 1]
    started = store.db.execute("SELECT MIN(first_seen) FROM seen_listings").fetchone()[0] or (hits[0]["detected_at"] if hits else None)
    hours = (now - datetime.fromisoformat(started)).total_seconds() / 3600 if started else 0.0
    profits = [Decimal(h["net_profit_usd"]) for h in hits]
    detect = [m for m in (_minutes(h["listed_at"], h["detected_at"]) for h in hits) if m is not None]
    gone = [m for m in (_minutes(h["detected_at"], h["gone_at"]) for h in hits) if m is not None]
    return {
        "screened": sum(funnel.values()),
        "hours": hours,
        "days": Decimal(str(hours / 24)) if hours >= 1 else None,  # under an hour a daily rate is noise
        "hits": len(hits),
        "checked": len(checked),
        "correct": len(correct),
        "margin_all": sum(profits, Decimal(0)),
        "margin_confirmed": sum((Decimal(h["net_profit_usd"]) for h in correct), Decimal(0)),
        "margin_unverified_basis": sum((Decimal(h["net_profit_usd"]) for h in hits if h["fmv_source"] != "seeded"), Decimal(0)),
        "proxy_hits": sum(1 for h in hits if h["fmv_source"] != "seeded"),
        "median_margin": median(profits) if profits else None,
        "median_detect_min": median(detect) if detect else None,
        "gone": len(gone),
        "median_gone_min": median(gone) if gone else None,
    }


def build_report(store: Store, now: datetime) -> str:
    hits = store.hits()
    funnel = store.funnel()
    s = summarize(store, now)
    seen, days = s["screened"], s["days"]
    lines = ["# Arbitrage-Gate proof report", "", f"Generated {now.strftime('%Y-%m-%d %H:%M UTC')}. Paper trades only: nothing was bought.", ""]
    if not hits:
        lines += [f"No listing has passed the trigger yet. {seen} listings were screened.", ""]
    else:
        precision = f"{s['correct']}/{s['checked']} = {100 * s['correct'] / s['checked']:.0f}%" if s["checked"] else "not measured yet (run verify-hits)"
        lines += [
            "## Summary", "",
            "| Measure | Value |", "| --- | --- |",
            f"| Listings screened | {seen} |",
            f"| Run length so far | {s['hours']:.1f} hours |",
            f"| Hits | {len(hits)}" + (f" ({Decimal(len(hits)) / days:.1f} per day) |" if days else " |"),
            f"| Precision (human spot-check) | {precision} |",
            f"| Hits not yet spot-checked | {len(hits) - s['checked']} |",
            f"| Net margin surfaced, all hits | ${s['margin_all']:,.2f}" + (f" (${s['margin_all'] / days:,.2f} per day) |" if days else " |"),
            f"| Net margin, spot-check confirmed only | ${s['margin_confirmed']:,.2f} |",
            f"| Median net margin per hit | ${s['median_margin']:,.2f} |",
            f"| Median listing-to-detection | {_fmt(s['median_detect_min'])} |",
            f"| Hits gone within 24h | {s['gone']} of {len(hits)} |",
            f"| Median time until gone | {_fmt(s['median_gone_min'])} |",
            "",
            "\"Gone\" means the listing ended or went out of stock. eBay's public API does not say whether it sold.",
            "",
        ]
        if s["proxy_hits"]:
            lines += [f"**{s['proxy_hits']} of {len(hits)} hits used the asking-price proxy, not sold comps. Treat their margins as unverified.**", ""]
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
