"""SQLite store: seen listings and the paper-trade ledger."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from src.schemas import Evaluation, Listing, TradeDecision

SCHEMA = """
CREATE TABLE IF NOT EXISTS seen_listings (
  item_id TEXT PRIMARY KEY, first_seen TEXT NOT NULL, query_sku TEXT, title TEXT, price TEXT,
  stage TEXT NOT NULL, reason TEXT
);
CREATE TABLE IF NOT EXISTS paper_trade_ledger (
  id INTEGER PRIMARY KEY AUTOINCREMENT, item_id TEXT UNIQUE NOT NULL, detected_at TEXT NOT NULL,
  listed_at TEXT, url TEXT NOT NULL, title TEXT NOT NULL, sku TEXT NOT NULL, ask_price TEXT NOT NULL,
  shipping_cost TEXT, net_cost TEXT NOT NULL, fmv_p25 TEXT NOT NULL, fmv_source TEXT NOT NULL,
  conservative_resale TEXT NOT NULL, net_profit_usd TEXT NOT NULL, roi_pct TEXT NOT NULL,
  probabilities TEXT NOT NULL, last_checked TEXT, gone_at TEXT, verified INTEGER
);
"""


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Store:
    def __init__(self, path: Path | str) -> None:
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        if str(path) != ":memory:":
            self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)

    def is_seen(self, item_id: str) -> bool:
        return self.db.execute("SELECT 1 FROM seen_listings WHERE item_id=?", (item_id,)).fetchone() is not None

    def mark_seen(self, listing: Listing, stage: str, reason: str | None, now: datetime | None = None) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO seen_listings VALUES (?,?,?,?,?,?,?)",
            (listing.item_id, (now or utcnow()).isoformat(), listing.query_sku, listing.title, str(listing.price), stage, reason),
        )
        self.db.commit()

    def record_hit(self, listing: Listing, evaluation: Evaluation, decision: TradeDecision, now: datetime | None = None) -> None:
        self.db.execute(
            """INSERT OR IGNORE INTO paper_trade_ledger
               (item_id, detected_at, listed_at, url, title, sku, ask_price, shipping_cost, net_cost, fmv_p25, fmv_source,
                conservative_resale, net_profit_usd, roi_pct, probabilities)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (listing.item_id, (now or utcnow()).isoformat(), listing.listed_at.isoformat() if listing.listed_at else None,
             listing.url, listing.title, decision.sku, str(listing.price),
             str(listing.shipping_cost) if listing.shipping_cost is not None else None, str(decision.net_cost),
             str(decision.fmv_p25), decision.fmv_source, str(decision.conservative_resale), str(decision.net_profit_usd),
             str(decision.roi_pct), json.dumps(evaluation.model_dump())),
        )
        self.db.commit()

    def open_hits_due(self, now: datetime, recheck_seconds: int, recheck_hours: int) -> list[sqlite3.Row]:
        rows = self.db.execute("SELECT * FROM paper_trade_ledger WHERE gone_at IS NULL").fetchall()
        due = []
        for row in rows:
            detected = datetime.fromisoformat(row["detected_at"])
            if (now - detected).total_seconds() > recheck_hours * 3600:
                continue
            last = datetime.fromisoformat(row["last_checked"]) if row["last_checked"] else detected
            if (now - last).total_seconds() >= recheck_seconds:
                due.append(row)
        return due

    def mark_checked(self, item_id: str, now: datetime, gone: bool) -> None:
        self.db.execute("UPDATE paper_trade_ledger SET last_checked=?, gone_at=COALESCE(gone_at, ?) WHERE item_id=?",
                        (now.isoformat(), now.isoformat() if gone else None, item_id))
        self.db.commit()

    def hits(self) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM paper_trade_ledger ORDER BY detected_at").fetchall()

    def unverified(self, limit: int) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM paper_trade_ledger WHERE verified IS NULL ORDER BY detected_at LIMIT ?", (limit,)).fetchall()

    def set_verified(self, item_id: str, ok: bool | None) -> None:
        """Record a spot-check: True real deal, False not, None clears it."""
        self.db.execute("UPDATE paper_trade_ledger SET verified=? WHERE item_id=?", (None if ok is None else int(ok), item_id))
        self.db.commit()

    def funnel(self) -> dict[str, int]:
        return {row["stage"]: row["n"] for row in self.db.execute("SELECT stage, COUNT(*) n FROM seen_listings GROUP BY stage")}
