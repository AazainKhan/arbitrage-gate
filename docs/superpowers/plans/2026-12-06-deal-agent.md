# Deal Agent Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (native; chosen for speed, Aazain prefers decisions made for him). Steps use checkbox syntax.

**Goal:** Turn flagged deals into money: demand + profit gate, honest hardball negotiation drafts, one-tap buy approval, relisting (eBay API + ready-to-post packs), Google Calendar sync.

**Architecture:** New package `src/deals/` beside the paper-trading engine. Pure functions for math and drafts; one SQLite table for deal state; thin HTTP clients (Telegram, eBay Sell Inventory, Google Calendar) behind small classes injected into a `DealService`, so tests use fakes.

**Tech Stack:** Python 3.12, httpx, pydantic, sqlite3, pytest.

**Spec:** `docs/superpowers/specs/2026-12-06-deal-agent-design.md`

## Global Constraints
- No purchase/payment state (`approved`) without an explicit approve call from Aazain (CLI or Telegram tap).
- Blackout 2026-12-11 to 2027-01-04 inclusive blocks `approve`.
- No draft may contain fake-competition, fake-deadline or deceptive phrases (guard list in `negotiate.py`).
- Facebook/Kijiji/Craigslist: drafts only, never sent by code.
- Money in `Decimal`, CAD for local deals.

## Review Focus
- Seller counter above max buy → walk-away draft, never an offer above max buy (test in Task 2).
- Ask already below opening anchor → offer = ask, no "lowball above ask" (Task 2).
- Approve during blackout → refused with clear message (Task 3).
- Calendar/Telegram/eBay env vars missing → state changes still succeed, sync skipped with a note (Task 5/6).
- Title longer than a site's limit → cut on word boundary (Task 4).

---

### Task 1: Demand and worth-it gate — `src/deals/demand.py`, `tests/test_deals_demand.py`
- Produces: `DemandVerdict` (ok: bool, reasons, sold_30d, sell_through), `check_demand(sold_30d:int, active:int|None, s) -> DemandVerdict`; `pickup_cost(round_trip_km, drive_hours) -> Decimal` (0.42/km + 25/h); `max_buy_price(p25_sold, fee_rate, outbound_shipping, pickup, min_profit, min_roi) -> Decimal` (largest price meeting both profit floor and ROI floor).
- Tests: 4 sold → not ok; 5 sold + active None → ok; 5 sold, 20 active (0.25) → not ok; max_buy for p25 1000, fee .136, ship 30, pickup 20, $250, 0.60 → min(1000*.864-30-20-250=564, (864-30-20)/1.6=508.75) = 508.75.

### Task 2: Negotiation ladder and drafts — `src/deals/negotiate.py`, `tests/test_deals_negotiate.py`
- Produces: `opening_offer(ask, max_buy) -> Decimal` = min(ask, round_clean(min(ask*0.70, max_buy*0.85))); `next_offer(ask, max_buy, our_last, seller_counter, round_no) -> Decimal|None` (accept counter ≤ max_buy... else step 1/2 of gap toward max_buy, max 2 concessions, None = walk); drafts `draft_opener/draft_counter/draft_accept/draft_walk/draft_pickup`; `check_honest(text) -> list[str]`.
- Tests: opener ≤ ask, ≤ max_buy; counter above max_buy after 2 rounds → None and walk draft; every draft passes `check_honest`; guard flags "another buyer offered".

### Task 3: Deal ledger + state machine — `src/deals/ledger.py`, `tests/test_deals_ledger.py`
- Produces: `Deal` model; `DealStore(path)` with `add`, `get`, `list`, `transition(id, to, **fields)`; `ALLOWED` transitions; `BlackoutError`, `in_blackout(dt)`.
- Tests: found→approved rejected; agreed→approved in blackout raises; full happy path to sold.

### Task 4: Relist packs + eBay client — `src/deals/relist.py`, `tests/test_deals_relist.py`
- Produces: `listing_pack(deal, platform) -> dict(title, price, body, url)`, limits ebay 80, facebook 100, kijiji 64, craigslist 70; `EbayInventory(token, http, policies).publish(deal, pack) -> listing_id` (PUT inventory_item, POST offer, POST publish on EBAY_CA).
- Tests: long title cut at word boundary; eBay publish uses fake transport, asserts 3 calls and marketplace EBAY_CA.

### Task 5: Google Calendar sync — `src/deals/gcal.py`, `tests/test_deals_gcal.py`
- Produces: `GoogleCalendar.from_env(http) -> GoogleCalendar|None`; `.upsert(deal) -> event_id` (list by privateExtendedProperty deal_id, then patch or insert); `deal_event(deal) -> dict`; `to_ics(deals) -> str`.
- Tests: fake transport: first upsert inserts, second patches.

### Task 6: Approvals + service + CLI — `src/deals/approvals.py`, `src/deals/service.py`, `src/cli.py`, `tests/test_deals_service.py`
- Produces: `Telegram.from_env(http)`, `.ask_approval(deal)`, `.poll(handler)`; `DealService` wiring store + calendar + notifier; `deals` subcommands.
- Tests: end-to-end with fakes: add → next → reply → agree (approval sent) → approve → bought → relist(ebay) → sold; calendar upserted each step.
