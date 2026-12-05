"""Hit notifications: terminal always, Discord and Telegram when configured."""

from __future__ import annotations

import os

import httpx

from src.schemas import Evaluation, Listing, TradeDecision


def format_hit(listing: Listing, evaluation: Evaluation, d: TradeDecision) -> str:
    proxy = "  (ASK PROXY: not sold comps)" if d.fmv_source != "seeded" else ""
    return "\n".join([
        f"PAPER HIT  {d.sku}  +${d.net_profit_usd}  ROI {d.roi_pct * 100:.0f}%{proxy}",
        f"  {listing.title}",
        f"  ask ${listing.price} + ship ${listing.shipping_cost if listing.shipping_cost is not None else 'est.'}  net cost ${d.net_cost}",
        f"  p25 comp ${d.fmv_p25} ({d.fmv_source})  conservative resale ${d.conservative_resale}",
        f"  match {evaluation.matches_known_sku:.2f}  sku {evaluation.identified_sku_confidence:.2f}  working {evaluation.is_working_condition:.2f}"
        f"  urgency {evaluation.seller_urgency if evaluation.seller_urgency is not None else 'n/a'}",
        f"  {listing.url}",
    ])


def notify(listing: Listing, evaluation: Evaluation, decision: TradeDecision) -> None:
    text = format_hit(listing, evaluation, decision)
    print("\n" + text + "\n", flush=True)
    try:
        if url := os.environ.get("DISCORD_WEBHOOK_URL"):
            httpx.post(url, json={"content": f"```\n{text}\n```"}, timeout=10)
        token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
        if token and chat:
            httpx.post(f"https://api.telegram.org/bot{token}/sendMessage", json={"chat_id": chat, "text": text}, timeout=10)
    except httpx.HTTPError as error:
        print(f"(notification failed: {error})", flush=True)
