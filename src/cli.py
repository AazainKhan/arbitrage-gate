"""Command line entry point: python -m src.cli <command>."""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import os
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import httpx

from src.arbitrage_math.gate import resolve_fmv
from src.catalog import append_comp, comp_stats, load_comps, load_skus
from src.config import Settings
from src.notify import notify
from src.proof_harness.pipeline import Context, run_cycle
from src.proof_harness.report import build_report
from src.proof_harness.store import Store, utcnow
from src.schemas import Comp


def load_dotenv(path: Path = Path(".env")) -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def _require_env(*names: str) -> None:
    missing = [n for n in names if not os.environ.get(n)]
    if missing:
        sys.exit(f"Missing {', '.join(missing)}. Put them in .env (see .env.example) or export them.")


def _stats(settings: Settings, skus, today: date):
    comps = load_comps(settings.comps_path)
    return {key: comp_stats(key, comps, today, settings.max_comp_age_days) for key in skus}


def _write_report(store: Store, settings: Settings) -> None:
    settings.report_path.write_text(build_report(store, utcnow()))


async def _refresh_asks(ingestor, skus, errors: list[str]) -> dict[str, Decimal | None]:
    asks: dict[str, Decimal | None] = {}
    for sku in skus.values():
        try:
            asks[sku.key] = await ingestor.ask_p25(sku)
        except Exception as error:
            asks[sku.key] = None
            errors.append(f"ask p25 {sku.key}: {error}")
    return asks


def _active_skus(ctx: Context, today: date) -> list[str]:
    from src.proof_harness.pipeline import EMPTY
    return [k for k in ctx.skus if resolve_fmv(ctx.stats.get(k, EMPTY), ctx.ask_p25.get(k), today, ctx.settings)[0] is not None]


async def live_prove(args: argparse.Namespace) -> None:
    from typesafe_sdk import AsyncTypeSafeClient

    from src.evaluator.jev_client import JevEvaluator
    from src.ingestors.ebay import EbayBrowseIngestor

    _require_env("TYPESAFE_API_KEY", "EBAY_CLIENT_ID", "EBAY_CLIENT_SECRET")
    settings = dataclasses.replace(Settings(), allow_ask_proxy=args.allow_ask_proxy, photo_checks=args.photo_checks, cycle_seconds=args.cycle)
    skus = load_skus(settings.skus_path)
    store = Store(settings.db_path)
    deadline = utcnow() + timedelta(hours=args.hours)
    async with httpx.AsyncClient(timeout=30) as http, AsyncTypeSafeClient() as client:
        ingestor = EbayBrowseIngestor(os.environ["EBAY_CLIENT_ID"], os.environ["EBAY_CLIENT_SECRET"], http)
        evaluator = JevEvaluator(client, model=settings.model, photo_checks=settings.photo_checks,
                                 record_dir=Path(args.record) if args.record else None, http=http)
        ctx = Context(settings=settings, skus=skus, stats=_stats(settings, skus, utcnow().date()), ask_p25={},
                      store=store, ingestor=ingestor, evaluator=evaluator, notify=notify)
        asks_at = None
        print(f"Paper trading {len(skus)} SKUs until {deadline.strftime('%H:%M UTC')}. Nothing will be bought. Ctrl-C stops and writes the report.")
        try:
            while utcnow() < deadline:
                now = utcnow()
                if asks_at is None or (now - asks_at).total_seconds() > 3600:
                    ctx.stats = _stats(settings, skus, now.date())
                    ctx.ask_p25 = await _refresh_asks(ingestor, skus, ctx.errors)
                    asks_at = now
                    active = _active_skus(ctx, now.date())
                    print(f"{len(active)}/{len(skus)} SKUs have a usable fair market value: {', '.join(active) or 'none'}")
                    if not active:
                        print("No SKU can fire. Seed comps with `comps add`, or rerun with --allow-ask-proxy.")
                hits = await run_cycle(ctx, now)
                funnel = store.funnel()
                print(f"[{now.strftime('%H:%M:%S')}] screened {sum(funnel.values())}  hits {funnel.get('hit', 0)} (+{hits})  eBay calls {ingestor.calls}", flush=True)
                for error in ctx.errors[-3:]:
                    print(f"  warning: {error}")
                ctx.errors.clear()
                _write_report(store, settings)
                await asyncio.sleep(max(0, min(settings.cycle_seconds, (deadline - utcnow()).total_seconds())))
        except (KeyboardInterrupt, asyncio.CancelledError):
            print("\nStopped.")
    _write_report(store, settings)
    print(f"Report written to {settings.report_path}. Run `python -m src.cli verify-hits` to measure precision.")


async def demo(args: argparse.Namespace) -> None:
    """Offline run on bundled sample listings with hand-written model answers. No keys needed."""
    from src.evaluator.fixture import FixtureEvaluator
    from src.ingestors.fixture import FixtureIngestor

    directory = Path(args.fixtures)
    settings = dataclasses.replace(Settings(), db_path=Path(":memory:"), skus_path=directory / "skus.yaml", comps_path=directory / "comps.csv")
    skus = load_skus(settings.skus_path)
    today = date.fromisoformat(args.today) if args.today else date(2026, 12, 5)
    now = datetime.fromisoformat(f"{today.isoformat()}T12:00:00+00:00")
    store = Store(":memory:")
    ctx = Context(settings=settings, skus=skus, stats=_stats(settings, skus, today), ask_p25={}, store=store,
                  ingestor=FixtureIngestor.from_dir(directory / "listings"), evaluator=FixtureEvaluator.from_dir(directory / "listings"), notify=notify)
    await run_cycle(ctx, now)
    await run_cycle(ctx, now + timedelta(minutes=10))
    print(build_report(store, now + timedelta(minutes=10)))


def verify_hits(args: argparse.Namespace) -> None:
    settings = Settings()
    store = Store(settings.db_path)
    rows = store.unverified(args.limit)
    if not rows:
        print("No unverified hits.")
    for i, row in enumerate(rows, 1):
        print(f"\n[{i}/{len(rows)}] {row['sku']}  ask ${row['ask_price']}  est. profit ${row['net_profit_usd']}\n  {row['title']}\n  {row['url']}")
        answer = ""
        while answer not in {"y", "n", "s", "q"}:
            answer = input("  Real deal on the right working item? [y]es / [n]o / [s]kip / [q]uit: ").strip().lower()[:1]
        if answer == "q":
            break
        if answer in {"y", "n"}:
            store.set_verified(row["item_id"], answer == "y")
    _write_report(store, settings)
    print(f"Report updated: {settings.report_path}")


def report(args: argparse.Namespace) -> None:
    settings = Settings()
    _write_report(Store(settings.db_path), settings)
    print(settings.report_path.read_text())


async def catalog_check(args: argparse.Namespace) -> None:
    settings = dataclasses.replace(Settings(), allow_ask_proxy=args.allow_ask_proxy)
    skus = load_skus(settings.skus_path)
    today = utcnow().date()
    stats = _stats(settings, skus, today)
    asks: dict[str, Decimal | None] = {}
    if os.environ.get("EBAY_CLIENT_ID") and os.environ.get("EBAY_CLIENT_SECRET"):
        from src.ingestors.ebay import EbayBrowseIngestor
        async with httpx.AsyncClient(timeout=30) as http:
            asks = await _refresh_asks(EbayBrowseIngestor(os.environ["EBAY_CLIENT_ID"], os.environ["EBAY_CLIENT_SECRET"], http), skus, [])
    else:
        print("(eBay keys not set: live asking prices skipped)")
    print(f"{'SKU':34} {'comps':>5} {'seeded p25':>11} {'ask p25':>10}  status")
    for key in skus:
        fmv, source, reason = resolve_fmv(stats[key], asks.get(key), today, settings)
        status = f"OK ({source}, ${fmv})" if fmv is not None else reason
        print(f"{key:34} {stats[key].count:>5} {str(stats[key].p25 or '-'):>11} {str(asks.get(key) or '-'):>10}  {status}")


def comps_add(args: argparse.Namespace) -> None:
    settings = Settings()
    if args.sku not in load_skus(settings.skus_path):
        sys.exit(f"Unknown SKU {args.sku!r}. See data/skus.yaml.")
    for price in args.prices:
        append_comp(settings.comps_path, Comp(sku=args.sku, sold_price=Decimal(price), sold_date=date.fromisoformat(args.date) if args.date else utcnow().date(), source=args.source))
    print(f"Added {len(args.prices)} comp(s) for {args.sku}.")


def dashboard(args: argparse.Namespace) -> None:
    from src.dashboard import export_static, serve
    if args.export:
        export_static(Path(args.export))
    else:
        serve(args.port, args.demo)


def main(argv: list[str] | None = None) -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(prog="python -m src.cli", description="Arbitrage-Gate paper-trading engine")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("live-prove", help="watch live listings and log paper trades")
    p.add_argument("--hours", type=float, default=6)
    p.add_argument("--cycle", type=int, default=120, help="seconds between polling cycles")
    p.add_argument("--allow-ask-proxy", action="store_true", help="for SKUs without fresh sold comps, use live asking p25 with a 20%% haircut (labelled as unverified)")
    p.add_argument("--photo-checks", action="store_true", help="also check the first photo (TypeSafe marks image support as not production-ready)")
    p.add_argument("--record", metavar="DIR", help="save Jev answers as fixtures")
    p.set_defaults(func=live_prove)
    p = sub.add_parser("demo", help="offline run on sample listings, no keys needed")
    p.add_argument("--fixtures", default="tests/fixtures/demo")
    p.add_argument("--today")
    p.set_defaults(func=demo)
    p = sub.add_parser("verify-hits", help="press y/n on flagged deals to measure precision")
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=verify_hits)
    p = sub.add_parser("dashboard", help="open the local dashboard (demo data when there is no ledger yet)")
    p.add_argument("--port", type=int, default=8787)
    p.add_argument("--demo", action="store_true", help="show sample data even when a ledger exists")
    p.add_argument("--export", metavar="DIR", help="write a read-only static demo instead of serving")
    p.set_defaults(func=dashboard)
    sub.add_parser("report", help="rewrite and print PROOF_REPORT.md").set_defaults(func=report)
    p = sub.add_parser("catalog-check", help="show comps and live asking prices per SKU")
    p.add_argument("--allow-ask-proxy", action="store_true")
    p.set_defaults(func=catalog_check)
    p = sub.add_parser("comps", help="manage the sold-comp catalog")
    csub = p.add_subparsers(dest="comps_command", required=True)
    a = csub.add_parser("add", help="add sold prices for a SKU")
    a.add_argument("sku")
    a.add_argument("prices", nargs="+")
    a.add_argument("--date", help="sold date YYYY-MM-DD (default today)")
    a.add_argument("--source", default="manual: eBay sold listings")
    a.set_defaults(func=comps_add)
    args = parser.parse_args(argv)
    result = args.func(args)
    if asyncio.iscoroutine(result):
        try:
            asyncio.run(result)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
