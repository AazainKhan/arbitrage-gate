# Arbitrage-Gate

Paper-trading engine that watches new eBay listings for underpriced enterprise networking and test gear. It never buys anything. It logs the deals it would have taken and measures how right it was.

How a listing is judged:

1. Code pre-filter drops trap titles ("box only", "for parts"), wrong currency and prices outside the useful band.
2. One cheap Jev yes/no question drops accessories and wrong models.
3. One Jev fan-out call answers: exact SKU, working condition, single unit vs lot, seller urgency.
4. Pure Python computes cost, resale, profit and ROI from your sold comps and applies the trigger.
5. Hits go to a SQLite ledger and are re-checked every 5 minutes for 24 hours.

## Start

You need Python 3.12+, a [TypeSafe API key](https://docs.typesafe.ai) and a free eBay production keyset from [developer.ebay.com/my/keys](https://developer.ebay.com/my/keys).

```bash
python -m venv .venv && .venv/bin/pip install -e ".[dev]"
cp .env.example .env    # then paste TYPESAFE_API_KEY, EBAY_CLIENT_ID, EBAY_CLIENT_SECRET into it
.venv/bin/python -m src.cli live-prove --hours 6 --allow-ask-proxy
```

Try it with no keys first: `.venv/bin/python -m src.cli demo` runs sample listings through the whole funnel.

## Fair market value

Profit is computed from **sold** prices you seed, not from asking prices.

```bash
# five or more recent sold prices per SKU, from eBay's "Sold items" filter
.venv/bin/python -m src.cli comps add cisco-c9300-48p 1100 1150 1200 1250 1300 --date 2026-12-01
.venv/bin/python -m src.cli catalog-check     # comps, live asking p25 and status per SKU
```

A SKU can fire only with at least 5 comps from the last 30 days. If seeded p25 sits more than 25% above the live asking p25, the SKU is blocked as suspect until you refresh it.

`--allow-ask-proxy` lets SKUs without comps run on the live asking p25 with a 20% haircut. Those hits are labelled `ask_proxy` and the report calls their margins unverified. Use it to get the loop running tonight, then seed comps.

## Proof

```bash
.venv/bin/python -m src.cli verify-hits    # press y/n on up to 20 flagged deals
.venv/bin/python -m src.cli report         # rewrites and prints PROOF_REPORT.md
```

Precision counts only hits you checked by hand. "Gone" means the listing ended or went out of stock: eBay's public API does not say whether it sold.

## Trigger

`matches_known_sku >= 0.94`, `identified_sku.confidence >= 0.90`, `is_working_condition >= 0.92`, single unit, net profit >= $150 and ROI >= 35%. Thresholds, tax rate and fee rate are in `src/config.py`.

```
net_cost            = price + shipping + estimated_tax
conservative_resale = p25_sold * (1 - platform_fee_rate) - outbound_shipping
net_profit_usd      = conservative_resale - net_cost
```

## Deal agent: negotiate, buy, relist

Turns a find into money. It writes every message, but **you hit send**, and **nothing gets bought without your yes**.

```bash
# 1. A find. Checks demand (5+ sold in 30 days, sell-through >= 0.5) and profit ($250 / 60% ROI local, $150 / 35% eBay)
python -m src.cli deals add facebook "RTX 4090 Founders Edition" 1800 --p25 2600 --sold-30d 14 --active 10 --ship 40 --km 30 --hours 1
# 2. Seller countered? Get the next message (max 2 concessions, then it walks)
python -m src.cli deals reply 1 1650
# 3. Seller agreed: sends you a one-tap BUY? with price, profit and pickup time
python -m src.cli deals agree 1 --pickup 2026-12-08T18:00 --where "Yonge & Bloor"
python -m src.cli deals approve 1        # or tap ✅ in Telegram (run `deals telegram-poll`)
python -m src.cli deals bought 1
# 4. Relist: eBay goes live via the official API; Facebook, Kijiji, Craigslist get ready-to-post packs
python -m src.cli deals relist 1 --category 27386
python -m src.cli deals sold 1 2550
```

- **Negotiation:** opens at the lower of 70% of the asking price and 85% of your max price. Leans on cash, pickup today and walking away. A guard blocks fake competing buyers, fake deadlines and lies.
- **Sites:** Facebook, Kijiji and Craigslist have no API and ban bots (Craigslist's terms charge $500 per unsolicited message). So the agent only writes drafts for them. eBay listings are created through the official Sell Inventory API (`EBAY_USER_TOKEN` + policy ids in `.env`).
- **Calendar:** each deal is one Google Calendar event that changes title and color as the deal moves (yellow = needs your yes, green = pickup, blue = listed). Claude syncs it through the Google Calendar connector (`deals events`), or set `GOOGLE_*` in `.env` to sync straight from here. `deals ics` writes a calendar file.
- **Dubai:** approvals are blocked Dec 11 2026 to Jan 4 2027.

## Limits in this version

- eBay only. Facebook Marketplace has no public API and is not scraped.
- Multi-unit lots are logged, never fired.
- `--photo-checks` is off by default: TypeSafe marks image input as not production-ready.
- Model answers in `tests/fixtures` are hand-written samples. Record real ones with `live-prove --record DIR`.
- Default polling is every 120 seconds, about 600 eBay calls an hour for 20 SKUs. eBay's default Browse limit is 5,000 calls a day, so a 6-hour run fits and a 24-hour run needs `--cycle 400`.

## Tests

```bash
.venv/bin/python -m pytest -q
```

Design: https://claude.ai/artifact/N1Kp3LoUEBVdnFXLTx1zsN. Plan: `docs/superpowers/plans/`.
