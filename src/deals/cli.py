"""`python -m src.cli deals ...` commands."""

from __future__ import annotations

import argparse
import os
import sys
from decimal import Decimal as D
from pathlib import Path

import httpx

from src.deals.approvals import Telegram, approval_text
from src.deals.gcal import GoogleCalendar, deal_event, to_ics
from src.deals.ledger import DealStore, TransitionError
from src.deals.relist import EbayInventory
from src.deals.service import DealService


def _service(http: httpx.Client) -> DealService:
    store = DealStore(os.environ.get("AG_DEALS_DB", "deals.sqlite3"))
    cal, tg, ebay = GoogleCalendar.from_env(http), Telegram.from_env(http), EbayInventory.from_env(http)
    return DealService(store, cal, tg, ebay)


def _show(deal) -> None:
    price = deal.agreed_price or deal.our_offer or deal.ask
    print(f"#{deal.id:<4} {deal.state:<12} {deal.source:<10} ${price:<8} max ${deal.max_buy:<8} {deal.item}")


def run(args: argparse.Namespace) -> None:
    with httpx.Client(timeout=30) as http:
        svc = _service(http)
        try:
            _dispatch(svc, args)
        except (TransitionError, KeyError, ValueError) as error:
            sys.exit(f"Not done: {error}")
        for w in svc.warnings:
            print(f"warning: {w}")
        if svc.calendar is None and args.deals_command not in {"list", "ics", "events", "set-event"}:
            print("(calendar: Claude syncs via the Google Calendar connector; set GOOGLE_* in .env to sync from here)")


def _dispatch(svc: DealService, a: argparse.Namespace) -> None:
    c = a.deals_command
    if c == "add":
        deal, reasons = svc.add(source=a.source, item=a.item, ask=D(a.ask), p25_sold=D(a.p25), sold_30d=a.sold_30d, active=a.active,
                                url=a.url or "", outbound_shipping=D(a.ship), round_trip_km=D(a.km), drive_hours=D(a.hours))
        if reasons:
            _show(deal)
            print("Passed: " + "; ".join(reasons))
        else:
            deal, msg = svc.open_message(deal.id)
            _show(deal)
            print(f"\nSend this to the seller (you hit send):\n\n{msg}\n")
    elif c == "reply":
        deal, msg = svc.seller_replied(a.id, D(a.price))
        _show(deal)
        print(f"\nSend this:\n\n{msg}\n")
        if deal.state == "agreed":
            print(f"Then: deals agree {deal.id} --pickup 2026-12-08T18:00 --where 'address'")
    elif c == "agree":
        current = svc.store.get(a.id)
        price = D(a.price) if a.price else (current.agreed_price or current.our_offer)  # default: seller took our last number
        deal = svc.agree(a.id, price, a.pickup, a.where)
        print(approval_text(deal))
        print("\nWaiting for your yes: tap ✅ in Telegram, or run `deals approve %d`." % deal.id)
    elif c == "approve":
        deal, msg = svc.approve(a.id)
        print(f"Approved #{deal.id}. Send the seller:\n\n{msg}\n")
    elif c == "reject":
        _show(svc.reject(a.id))
    elif c == "bought":
        _show(svc.bought(a.id))
    elif c == "relist":
        deal, packs = svc.relist(a.id, a.platforms, a.category, D(a.price) if a.price else None)
        for p in packs:
            where = p.get("listing_id") and f"LIVE on eBay: {deal.listings['ebay']}" or f"post here: {p['post_url'] or 'eBay (set EBAY_* and --category to auto-post)'}"
            print(f"\n== {p['platform']} ({where})\nTitle: {p['title']}\nPrice: ${p['price']}\n{p['body']}")
    elif c == "sold":
        _show(svc.sold(a.id, D(a.price)))
    elif c == "list":
        for deal in svc.store.list(a.state or None):
            _show(deal)
    elif c == "ics":
        Path(a.out).write_text(to_ics([d for d in svc.store.list() if d.state not in {"passed", "rejected"}]))
        print(f"Wrote {a.out}. Import it into Google Calendar.")
    elif c == "events":
        import json
        print(json.dumps([{"deal_id": d.id, "event_id": d.calendar_event_id, **deal_event(d)} for d in svc.store.list() if d.state not in {"passed", "rejected"} or a.all], indent=2, ensure_ascii=False))
    elif c == "set-event":
        deal = svc.store.get(a.id)
        deal.calendar_event_id = a.event_id
        svc.store.update(deal)
        print(f"#{deal.id} linked to calendar event {a.event_id}")
    elif c == "telegram-poll":
        if svc.approver is None:
            sys.exit("Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env first.")
        print("Listening for ✅/❌ taps. Ctrl-C stops.")
        while True:
            svc.approver.poll(svc.handle_tap)


def add_parser(sub) -> None:
    p = sub.add_parser("deals", help="negotiate, approve, relist and track deals")
    d = p.add_subparsers(dest="deals_command", required=True)
    a = d.add_parser("add", help="add a find; checks demand and profit, then drafts the opener")
    a.add_argument("source", choices=["facebook", "kijiji", "craigslist", "ebay"])
    a.add_argument("item")
    a.add_argument("ask")
    a.add_argument("--p25", required=True, help="25th percentile of recent SOLD prices where you'll resell")
    a.add_argument("--sold-30d", type=int, required=True, help="how many sold in the last 30 days")
    a.add_argument("--active", type=int, help="how many are for sale now (for sell-through)")
    a.add_argument("--url")
    a.add_argument("--ship", default="0", help="outbound shipping if resold on eBay")
    a.add_argument("--km", default="0", help="round-trip km for pickup")
    a.add_argument("--hours", default="0", help="round-trip drive hours")
    r = d.add_parser("reply", help="seller countered with a price; get the next message")
    r.add_argument("id", type=int)
    r.add_argument("price")
    g = d.add_parser("agree", help="seller agreed; sends you the one-tap buy approval")
    g.add_argument("id", type=int)
    g.add_argument("--price")
    g.add_argument("--pickup", help="ISO local time, e.g. 2026-12-08T18:00")
    g.add_argument("--where")
    for name, text in [("approve", "your yes: buy it"), ("reject", "pass on it"), ("bought", "picked up and paid")]:
        d.add_parser(name, help=text).add_argument("id", type=int)
    rl = d.add_parser("relist", help="eBay auto-listing plus ready-to-post packs")
    rl.add_argument("id", type=int)
    rl.add_argument("--platforms", nargs="+", default=["ebay", "facebook", "kijiji", "craigslist"])
    rl.add_argument("--category", help="eBay category id (needed to auto-post on eBay)")
    rl.add_argument("--price", help="override list price (default: sold p25)")
    s = d.add_parser("sold", help="mark sold")
    s.add_argument("id", type=int)
    s.add_argument("price")
    ls = d.add_parser("list", help="show deals")
    ls.add_argument("--state", nargs="*")
    i = d.add_parser("ics", help="write a calendar file of open deals")
    i.add_argument("--out", default="deals.ics")
    e = d.add_parser("events", help="calendar events as JSON (Claude syncs them through the Google Calendar connector)")
    e.add_argument("--all", action="store_true")
    se = d.add_parser("set-event", help="remember which calendar event belongs to a deal")
    se.add_argument("id", type=int)
    se.add_argument("event_id")
    d.add_parser("telegram-poll", help="listen for ✅/❌ approval taps")
    p.set_defaults(func=run)
