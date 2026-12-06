# Deal agent design (2026-12-06)

Approved by Aazain in the project thread on 2026-12-06 ("as long as you see a real market demand on the sites we're going to sell on and the calculating if it's worth doing let's do it. ebay should be easy").

## Why
Turn flagged deals into money with as little of Aazain's time as possible: ask sellers if the price is negotiable, haggle hard, book the pickup, buy, relist, and keep his Google Calendar current. Money loves speed: fewer taps beats polish.

## Goals
- Only chase items with **real resale demand** (recent sold listings) where the **profit math clears** after fees, tax, shipping and pickup cost.
- Haggle like a top closer: confident, anchored, firm, fast. Honest.
- One tap from Aazain per purchase, showing price, profit and pickup time.
- Relist on eBay automatically (official API). Ready-to-post packs for Facebook Marketplace, Kijiji, Craigslist.
- Every pickup and listing is a Google Calendar event that updates with the deal.

## Non-goals / anti-goals
- No payment or purchase without Aazain's explicit yes. Ever.
- No bots on Facebook, Kijiji or Craigslist (terms ban them; Craigslist sets $500 liquidated damages per unsolicited message). Drafts only; Aazain sends and posts.
- No lies, fake competing buyers, fake deadlines or pressure tricks.
- No local buys while Aazain is in Dubai (Dec 12 2026 to Jan 4 2027).

## Approaches considered
1. **Full browser automation of every site** (send, post, buy). Fastest on paper; gets the accounts banned and breaks site terms. Rejected.
2. **Drafts plus official APIs where they exist** (picked). Claude writes every message and listing; eBay relists via the Sell Inventory API; Aazain taps send/post/approve. Safe and still ~2 taps per step.
3. **Hand everything to Muse on Facebook.** Only covers one site and gives us no math or ledger. Kept as the deal *source* only.

## Design
- `src/deals/demand.py` – demand gate: at least 5 sold comps in the last 30 days on the resale channel, plus sell-through (sold ÷ active) ≥ 0.5 when active count is known. Computes max buy price: `resale_net − min_profit`, where `resale_net = p25_sold × (1 − fee) − outbound_shipping` and pickup cost = round-trip km × $0.42 + drive hours × $25. Local deal floor: $250 net profit and 60% ROI (from project notes); eBay-sourced floor: existing $150 / 35%.
- `src/deals/negotiate.py` – offer ladder and message drafts. Opening offer = min(ask × 0.70, max_buy × 0.85), rounded to a clean number; up to 2 concessions toward max_buy; walk away above max_buy. Leverage lines: cash, pickup today, no haggling at the door, bundle. A guard rejects any draft with banned pressure/deception phrases.
- `src/deals/ledger.py` – SQLite `deals` table and strict state machine: `found → messaged → negotiating → agreed → approved → bought → listed → sold` (+ `passed`, `rejected`). `approved` only via Aazain's yes; blocked inside the blackout window for local pickups.
- `src/deals/approvals.py` – Telegram message with ✅/❌ buttons; a poll loop turns the tap into approve/reject. CLI `deals approve ID` works too.
- `src/deals/relist.py` – listing pack per platform (title cut to each site's limit, price, description, condition line). eBay: create inventory item → offer → publish on EBAY_CA through the Sell Inventory API with Aazain's user token and business policy ids from `.env`.
- `src/deals/gcal.py` – Google Calendar REST with an OAuth refresh token. One event per deal, found by a private extended property `deal_id`, upserted on every state change (pickup time, address, price; listing check-ins). `.ics` export as a fallback.
- CLI `python -m src.cli deals …`: `add`, `next` (next message to send), `reply` (log seller counter), `agree`, `approve`, `reject`, `bought`, `relist`, `sold`, `list`, `telegram-poll`.

## Calls made by Claude (Aazain can override)
- Pickup cost in km at $0.42/km (Canada; equals the $0.67/mi in the notes).
- Sell-through threshold 0.5; ignored when active count unknown.
- Dubai blackout blocks approvals Dec 11 to Jan 4 for local pickups; eBay buys shipped to Toronto are also blocked, since nobody can relist them.
- Telegram for one-tap approvals (already used for alerts).
