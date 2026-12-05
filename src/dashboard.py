"""Local dashboard: `python -m src.cli dashboard`. Standard library only, bound to 127.0.0.1."""

from __future__ import annotations

import asyncio
import dataclasses
import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from src.arbitrage_math.gate import resolve_fmv
from src.catalog import comp_stats, load_comps, load_skus
from src.config import Settings
from src.evaluator.fixture import FixtureEvaluator
from src.ingestors.fixture import FixtureIngestor
from src.proof_harness.pipeline import EMPTY, Context, run_cycle
from src.proof_harness.report import _minutes, summarize
from src.proof_harness.store import Store, utcnow
from src.schemas import Listing

PAGE = Path(__file__).with_name("dashboard.html")
DEMO_DIR = Path("data/demo")
DEMO_ASK_P25 = {"arista-7050sx3-48yc8": Decimal("4400")}  # live asking p25 stand-in for the SKU with no comps
STAGES = [("prefilter", "Dropped by pre-filter"), ("coarse", "Dropped by coarse screen"), ("gate", "Rejected at profit gate"), ("hit", "Passed the trigger")]


def _num(value) -> float | None:
    return None if value is None else float(value)


class _DemoIngestor(FixtureIngestor):
    """Releases each sample listing a few minutes after it was posted, like eBay's search index."""

    def __init__(self, listings: list[Listing], visible_at: dict[str, datetime], gone_at: dict[str, datetime], clock: list[datetime]) -> None:
        super().__init__(listings, ask=DEMO_ASK_P25)
        self._visible_at, self._gone_at, self._clock = visible_at, gone_at, clock

    async def search_new(self, sku, limit):
        return [l for l in await super().search_new(sku, limit) if self._visible_at[l.item_id] <= self._clock[0]]

    async def is_gone(self, item_id: str) -> bool:
        return item_id in self._gone_at and self._gone_at[item_id] <= self._clock[0]


def build_demo(directory: Path = DEMO_DIR, now: datetime | None = None) -> tuple[Store, Settings, list]:
    """Replay a six-hour paper-trading run over the sample listings, ending now."""
    now = now or utcnow()
    settings = dataclasses.replace(Settings(), allow_ask_proxy=True, skus_path=directory / "skus.yaml", comps_path=directory / "comps.csv")
    skus = load_skus(settings.skus_path)
    comps = load_comps(settings.comps_path)
    shift = now.date() - timedelta(days=2) - max(c.sold_date for c in comps)  # keep sample comps fresh
    comps = [c.model_copy(update={"sold_date": c.sold_date + shift}) for c in comps]
    raw = json.loads((directory / "listings.json").read_text())["listings"]
    listings, visible, gone, answers = [], {}, {}, {}
    for row in raw:
        listed = now - timedelta(minutes=row["listed_minutes_ago"])
        listing = Listing(**row["listing"], listed_at=listed)
        listings.append(listing)
        visible[listing.item_id] = listed + timedelta(minutes=row.get("seen_after_minutes", 5))
        if "gone_after_minutes" in row:
            gone[listing.item_id] = visible[listing.item_id] + timedelta(minutes=row["gone_after_minutes"])
        answers[listing.item_id] = row
    clock = [now - timedelta(hours=6)]
    store = Store(":memory:")
    ctx = Context(settings=settings, skus=skus, stats={k: comp_stats(k, comps, now.date(), settings.max_comp_age_days) for k in skus},
                  ask_p25=dict(DEMO_ASK_P25), store=store, ingestor=_DemoIngestor(listings, visible, gone, clock), evaluator=FixtureEvaluator(answers))

    async def replay() -> None:
        while clock[0] <= now:
            await run_cycle(ctx, clock[0])
            clock[0] += timedelta(seconds=settings.cycle_seconds)

    asyncio.run(replay())
    store.db.execute("UPDATE seen_listings SET first_seen=? WHERE first_seen=(SELECT MIN(first_seen) FROM seen_listings)",
                     ((now - timedelta(hours=6)).isoformat(),))  # the run started six hours ago, not at the first listing
    for row in raw:
        if "verified" in row:
            store.set_verified(row["listing"]["item_id"], row["verified"])
    return store, settings, comps


def _sku_rows(settings: Settings, comps, asks: dict, today: date) -> list[dict]:
    rows = []
    for key, sku in load_skus(settings.skus_path).items():
        stats = comp_stats(key, comps, today, settings.max_comp_age_days) if comps else EMPTY
        fmv, source, reason = resolve_fmv(stats, asks.get(key), today, settings)
        if source == "seeded":
            status = "ready"
        elif source == "ask_proxy":
            status = "proxy"
        elif reason and reason.startswith("suspect"):
            status = "suspect"
        else:
            status = "needs_comps"
        rows.append({"key": key, "name": sku.name, "comps": stats.count, "needed": settings.min_comps,
                     "p25": _num(stats.p25), "fmv": _num(fmv), "status": status})
    order = {"ready": 0, "proxy": 1, "suspect": 2, "needs_comps": 3}
    return sorted(rows, key=lambda r: (order[r["status"]], -r["comps"], r["key"]))


def state(store: Store, settings: Settings, mode: str, comps: list | None = None, now: datetime | None = None) -> dict:
    now = now or utcnow()
    s = summarize(store, now)
    names = {k: v.name for k, v in load_skus(settings.skus_path).items()}
    hits = []
    for h in reversed(store.hits()):
        hits.append({
            "id": h["item_id"], "title": h["title"], "url": h["url"], "sku": h["sku"], "sku_name": names.get(h["sku"], h["sku"]),
            "detected_at": h["detected_at"], "ask": _num(h["ask_price"]), "shipping": _num(h["shipping_cost"]),
            "net_cost": _num(h["net_cost"]), "fmv": _num(h["fmv_p25"]), "basis": h["fmv_source"],
            "resale": _num(h["conservative_resale"]), "profit": _num(h["net_profit_usd"]), "roi": _num(h["roi_pct"]),
            "verified": None if h["verified"] is None else bool(h["verified"]),
            "gone_after_min": _minutes(h["detected_at"], h["gone_at"]),
            "tracking": h["gone_at"] is None and (now - datetime.fromisoformat(h["detected_at"])).total_seconds() < settings.recheck_hours * 3600,
        })
    funnel = store.funnel()
    if comps is None:
        comps = load_comps(settings.comps_path)
    asks = DEMO_ASK_P25 if mode != "live" else {}  # live asking prices need eBay calls; catalog-check shows them
    return {
        "mode": mode,
        "source": str(settings.db_path) if mode == "live" else "sample data",
        "readonly": mode == "static",
        "now": now.isoformat(),
        "thresholds": {"profit": float(settings.min_net_profit_usd), "roi": float(settings.min_roi_pct)},
        "summary": {
            "screened": s["screened"], "hours": s["hours"], "hits": s["hits"], "checked": s["checked"], "correct": s["correct"],
            "margin_all": float(s["margin_all"]), "margin_confirmed": float(s["margin_confirmed"]),
            "margin_proxy": float(s["margin_unverified_basis"]), "proxy_hits": s["proxy_hits"],
            "median_detect_min": s["median_detect_min"], "gone": s["gone"], "median_gone_min": s["median_gone_min"],
        },
        "hits": hits,
        "funnel": [{"stage": k, "label": label, "count": funnel.get(k, 0)} for k, label in STAGES],
        "skus": _sku_rows(settings, comps, asks, now.date()),
    }


def serve(port: int, demo: bool, settings: Settings | None = None) -> None:
    settings = settings or Settings()
    live = not demo and Path(settings.db_path).exists()
    comps = None
    if live:
        mode, open_store = "live", lambda: Store(settings.db_path)
    else:
        if not demo:
            print(f"No ledger at {settings.db_path} yet, so showing demo data. Run live-prove to fill it.")
        demo_store, settings, comps = build_demo()
        mode, open_store = "demo", lambda: demo_store

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: bytes, kind: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            if self.path in ("/", "/index.html"):
                self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/api/state":
                self._send(200, json.dumps(state(open_store(), settings, mode, comps)).encode(), "application/json")
            else:
                self._send(404, b"not found", "text/plain")

        def do_POST(self) -> None:
            if self.path != "/api/verify":
                return self._send(404, b"not found", "text/plain")
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                verdict = body["verdict"]
                if verdict not in (True, False, None):
                    raise ValueError
                open_store().set_verified(str(body["id"]), verdict)
            except (ValueError, KeyError, TypeError):
                return self._send(400, b'{"error":"send {id, verdict: true|false|null}"}', "application/json")
            self._send(200, b'{"ok":true}', "application/json")

        def log_message(self, *args) -> None:  # keep the terminal quiet
            pass

    server = HTTPServer(("127.0.0.1", port), Handler)
    print(f"Dashboard ({mode} data) at http://127.0.0.1:{port}  Ctrl-C stops it.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def export_static(out: Path) -> None:
    """Write a read-only demo (index.html + api/state) that any static host can serve."""
    store, settings, comps = build_demo()
    (out / "api").mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_bytes(PAGE.read_bytes())
    (out / "api" / "state").write_text(json.dumps(state(store, settings, "static", comps)))
    print(f"Static demo written to {out}/")
