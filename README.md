# Arbitrage-Gate

[![tests](https://github.com/AazainKhan/arbitrage-gate/actions/workflows/ci.yml/badge.svg)](https://github.com/AazainKhan/arbitrage-gate/actions/workflows/ci.yml)
[![demo](https://img.shields.io/badge/demo-live-175c3f)](https://aazainkhan.github.io/arbitrage-gate/)
![python](https://img.shields.io/badge/python-3.12%2B-3776ab)
![mode](https://img.shields.io/badge/mode-paper%20trading-555)

Watches new eBay listings for underpriced enterprise networking and test gear, prices each one against real sold comps, and logs the deals it would have taken. It never buys anything.

**[Open the demo](https://aazainkhan.github.io/arbitrage-gate/)**

## Get started

```bash
python -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/python -m src.cli dashboard        # http://127.0.0.1:8787, demo data until you run it live
```

To run it live, add keys to `.env` (copy `.env.example`): a [TypeSafe API key](https://docs.typesafe.ai) and an [eBay production keyset](https://developer.ebay.com/my/keys).

```bash
.venv/bin/python -m src.cli comps add cisco-c9300-48p 1100 1150 1200 1250 1300   # 5+ recent sold prices per SKU
.venv/bin/python -m src.cli live-prove --hours 6                                  # keep the dashboard open beside it
```

## How a listing is judged

1. A code pre-filter drops traps ("box only", "for parts") and prices outside the useful band.
2. One cheap model question drops accessories and wrong models.
3. One fan-out call answers: exact SKU, working condition, single unit or lot, seller urgency.
4. Plain Python prices it. A deal fires at **$150+ net profit and 35%+ ROI** after fees, tax and shipping.
5. Hits are re-checked every 5 minutes for 24 hours. You mark each one real or not in the dashboard to measure precision.

```
net_cost            = price + shipping + estimated_tax
conservative_resale = p25_sold * (1 - platform_fee_rate) - outbound_shipping
net_profit          = conservative_resale - net_cost
```

Thresholds live in `src/config.py`.

## Commands

| Command | What it does |
| --- | --- |
| `dashboard` | Local dashboard. `--demo` forces sample data. |
| `live-prove` | Watch live listings and log paper trades. `--allow-ask-proxy` prices SKUs without comps from asking prices (marked unverified). |
| `comps add SKU PRICES…` | Seed sold prices for a SKU. |
| `catalog-check` | Comps, live asking p25 and status per SKU. |
| `verify-hits` / `report` | Spot-check in the terminal, write `PROOF_REPORT.md`. |
| `demo` | Run the sample listings through the funnel in the terminal. |

## Limits

- eBay only. Facebook Marketplace has no public API.
- Lots are logged, never fired. "Gone" means ended or out of stock: eBay doesn't say if it sold.
- Default polling is about 600 eBay calls an hour for 20 SKUs. A 24-hour run needs `--cycle 400` to stay under eBay's 5,000 a day.

```bash
.venv/bin/python -m pytest -q
```
