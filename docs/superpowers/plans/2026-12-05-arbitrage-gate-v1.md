# Arbitrage-Gate v1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** A paper-trading CLI that flags underpriced enterprise hardware on eBay and proves its precision and margin on live data.

**Architecture:** Async pollers feed listings through a deterministic pre-filter, a one-question Jev screen, one Jev fan-out call, and a pure-Python profit gate. Hits land in a SQLite ledger that a re-poller and a report writer read. The evaluator sits behind a protocol so tests replay fixtures.

**Tech Stack:** Python 3.12+, asyncio, httpx, pydantic v2, typesafe-sdk 0.7.x, PyYAML, SQLite (WAL), pytest + pytest-asyncio.

**Spec:** https://claude.ai/artifact/N1Kp3LoUEBVdnFXLTx1zsN ("Arbitrage-Gate design", approved 2026-12-05)

## Global Constraints

- Paper trading only. No code path places an order.
- Jev never does arithmetic, counting or date comparison. Money is `Decimal`.
- Trigger: `matches_known_sku >= 0.94`, `identified_sku.confidence >= 0.90`, `is_working_condition >= 0.92`, lot verdict `single_unit`, `net_profit_usd >= 150`, `roi_pct >= 0.35`, and `photo_matches_claim >= 0.90` only when photo checks are on.
- Profit uses the seeded `p25_sold_price`. A SKU needs >= 5 comps no older than 30 days, and seeded p25 must not exceed active-ask p25 by more than 25%.
- eBay Browse API only. No scraping. USD listings only in v1.
- `identified_sku` options are shuffled on every call.
- All tests run offline.

## Review Focus

1. Listing with no shipping quote: cost uses the SKU's default inbound shipping, never zero.
2. Non-USD listing: rejected before any model call.
3. Jev returns a SKU key that is not a candidate, or an answer is missing: no hit, reason recorded.
4. eBay token expiry or a 429 mid-run: the loop backs off and continues, it does not exit.
5. Listing text that tries to steer the model ("ignore previous instructions"): the title pre-filter and the profit gate still apply; text is passed as state, never as instructions.

## Tasks

| # | Deliverable | Files | Test |
|---|---|---|---|
| 1 | Schemas, config, catalog loader with comp statistics (`p25`, count, newest date, staleness) | `src/schemas.py`, `src/config.py`, `src/catalog.py`, `data/skus.yaml`, `data/fmv_catalog.csv` | `tests/test_catalog.py` |
| 2 | Profit math and trigger: `evaluate_trade(listing, evaluation, sku, comps, settings, ask_p25) -> TradeDecision` | `src/arbitrage_math/gate.py` | `tests/test_gate.py` (threshold edges, missing shipping, stale comps, suspect comps) |
| 3 | Pre-filter `prefilter(listing, sku, comps) -> str \| None` (trap phrases, price band, currency, condition) | `src/prefilter.py` | `tests/test_traps.py` |
| 4 | Evaluator: `Evaluator` protocol, `build_questions(candidates, rng, photos)`, `JevEvaluator`, `FixtureEvaluator` | `src/evaluator/*` | `tests/test_evaluator.py` (shuffle invariance, missing answer, unknown SKU) |
| 5 | eBay ingestor: token, `search_new(sku)`, `ask_p25(sku)`, `is_gone(item_id)` | `src/ingestors/ebay.py` | `tests/test_ebay.py` with `httpx.MockTransport` (parse, 429 backoff, 404 = gone) |
| 6 | Store and harness: SQLite tables, pipeline `process_listing`, re-poller, report, `verify-hits` | `src/proof_harness/*` | `tests/test_harness.py` (3-listing simulated run) |
| 7 | CLI and notifications: `live-prove`, `verify-hits`, `report`, `catalog-check`, `comps add` | `src/cli.py`, `src/notify.py`, `README.md` | `tests/test_cli.py` smoke |

Each task follows test first, run red, implement, run green, commit.
