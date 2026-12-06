"""SQLite deal ledger with a strict state machine. `approved` only ever comes from Aazain."""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

from pydantic import BaseModel, ConfigDict

STATES = ["found", "messaged", "negotiating", "agreed", "approved", "bought", "listed", "sold", "passed", "rejected"]
ALLOWED = {
    "found": {"messaged", "passed"},
    "messaged": {"negotiating", "agreed", "passed"},
    "negotiating": {"negotiating", "agreed", "passed"},
    "agreed": {"approved", "rejected", "negotiating", "passed"},
    "approved": {"bought", "passed"},
    "bought": {"listed"},
    "listed": {"listed", "sold"},
    "sold": set(), "passed": set(), "rejected": set(),
}
BLACKOUT = (date(2026, 12, 11), date(2027, 1, 4))  # Aazain in Dubai: no buys
MONEY = ["ask", "p25_sold", "max_buy", "our_offer", "seller_counter", "agreed_price", "pickup_cost", "list_price", "sold_price"]


class TransitionError(ValueError):
    pass


class BlackoutError(TransitionError):
    pass


def in_blackout(day: date) -> bool:
    return BLACKOUT[0] <= day <= BLACKOUT[1]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Deal(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: int | None = None
    state: str = "found"
    source: str                       # facebook | kijiji | craigslist | ebay
    item: str
    url: str = ""
    sku: str | None = None
    ask: Decimal
    p25_sold: Decimal
    fee_rate: Decimal = Decimal("0.136")
    outbound_shipping: Decimal = Decimal("0")
    pickup_cost: Decimal = Decimal("0")
    max_buy: Decimal
    sold_30d: int = 0
    our_offer: Decimal | None = None
    seller_counter: Decimal | None = None
    concessions: int = 0
    agreed_price: Decimal | None = None
    pickup_at: str | None = None      # ISO local time, America/Toronto
    pickup_where: str | None = None
    list_price: Decimal | None = None
    listings: dict[str, str] = {}     # platform -> listing id/url
    sold_price: Decimal | None = None
    calendar_event_id: str | None = None
    notes: list[str] = []
    updated_at: str | None = None


SCHEMA = "CREATE TABLE IF NOT EXISTS deals (id INTEGER PRIMARY KEY AUTOINCREMENT, state TEXT NOT NULL, data TEXT NOT NULL, updated_at TEXT NOT NULL)"


class DealStore:
    def __init__(self, path: Path | str) -> None:
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.execute(SCHEMA)

    def _save(self, deal: Deal) -> Deal:
        deal.updated_at = utcnow().isoformat()
        data = deal.model_dump_json(exclude={"id"})
        if deal.id is None:
            cur = self.db.execute("INSERT INTO deals (state, data, updated_at) VALUES (?,?,?)", (deal.state, data, deal.updated_at))
            deal.id = cur.lastrowid
        else:
            self.db.execute("UPDATE deals SET state=?, data=?, updated_at=? WHERE id=?", (deal.state, data, deal.updated_at, deal.id))
        self.db.commit()
        return deal

    def add(self, deal: Deal) -> Deal:
        if deal.state != "found":
            raise TransitionError("new deals start as found")
        return self._save(deal)

    def get(self, deal_id: int) -> Deal:
        row = self.db.execute("SELECT * FROM deals WHERE id=?", (deal_id,)).fetchone()
        if row is None:
            raise KeyError(f"no deal #{deal_id}")
        return Deal(id=row["id"], **json.loads(row["data"]))

    def list(self, states: list[str] | None = None) -> list[Deal]:
        rows = self.db.execute("SELECT * FROM deals ORDER BY id").fetchall()
        deals = [Deal(id=r["id"], **json.loads(r["data"])) for r in rows]
        return [d for d in deals if not states or d.state in states]

    def update(self, deal: Deal) -> Deal:
        """Save non-state fields (calendar id, notes)."""
        return self._save(deal)

    def transition(self, deal_id: int, to: str, today: date | None = None, **fields) -> Deal:
        deal = self.get(deal_id)
        if to not in ALLOWED[deal.state]:
            raise TransitionError(f"deal #{deal_id} is {deal.state}; cannot move to {to}")
        if to == "approved" and in_blackout(today or utcnow().date()):
            raise BlackoutError("Buys are paused Dec 11 to Jan 4 (Aazain is in Dubai). Pass, or ask the seller to hold until Jan 5.")
        for key, value in fields.items():
            setattr(deal, key, value)
        deal.state = to
        return self._save(deal)
