"""Google Calendar: one event per deal, updated on every state change.

Auth: OAuth refresh token for Aazain's Google account (GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET,
GOOGLE_REFRESH_TOKEN, optional GOOGLE_CALENDAR_ID). Without them, sync is skipped and `deals ics` exports a file.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta

import httpx

from src.deals.ledger import Deal

API = "https://www.googleapis.com/calendar/v3"
TZ = "America/Toronto"
# Google Calendar event colors: 5 banana (waiting on you), 10 basil (pickup), 9 blueberry (listed), 2 sage (sold), 8 graphite (closed)
COLOR = {"agreed": "5", "approved": "10", "bought": "10", "listed": "9", "sold": "2", "passed": "8", "rejected": "8"}
LABEL = {"found": "👀 Found", "messaged": "💬 Messaged", "negotiating": "🤝 Negotiating", "agreed": "⏳ Needs your yes",
         "approved": "🚗 Pickup", "bought": "📦 Bought", "listed": "🏷️ Listed", "sold": "💰 Sold", "passed": "✖ Passed", "rejected": "✖ Rejected"}


def _when(deal: Deal) -> tuple[datetime, int]:
    """Pickup time if set; otherwise a 15-minute check-in an hour from the last update."""
    if deal.pickup_at:
        return datetime.fromisoformat(deal.pickup_at).replace(tzinfo=None), 45
    base = datetime.fromisoformat(deal.updated_at).replace(tzinfo=None) if deal.updated_at else datetime.now()
    return base + timedelta(hours=1), 15


def deal_event(deal: Deal) -> dict:
    start, minutes = _when(deal)
    price = deal.agreed_price or deal.our_offer or deal.ask
    lines = [f"Status: {deal.state}", f"Price: ${price} (ask ${deal.ask}, max ${deal.max_buy})",
             f"Resale p25: ${deal.p25_sold}, {deal.sold_30d} sold in 30 days", deal.url]
    lines += [f"Listed on {p}: {v}" for p, v in deal.listings.items()]
    return {
        "summary": f"{LABEL.get(deal.state, deal.state)}: {deal.item}",
        "location": deal.pickup_where or "",
        "description": "\n".join(l for l in lines if l),
        "start": {"dateTime": start.isoformat(timespec="minutes"), "timeZone": TZ},
        "end": {"dateTime": (start + timedelta(minutes=minutes)).isoformat(timespec="minutes"), "timeZone": TZ},
        "colorId": COLOR.get(deal.state, "7"),
        "extendedProperties": {"private": {"deal_id": str(deal.id)}},
        "reminders": {"useDefault": False, "overrides": [{"method": "popup", "minutes": 30}]} if deal.pickup_at else {"useDefault": True},
    }


class GoogleCalendar:
    def __init__(self, http: httpx.Client, client_id: str, client_secret: str, refresh_token: str, calendar_id: str = "primary") -> None:
        self.http, self.calendar_id = http, calendar_id
        self._creds = (client_id, client_secret, refresh_token)
        self._token: str | None = None

    @classmethod
    def from_env(cls, http: httpx.Client) -> "GoogleCalendar | None":
        names = ["GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REFRESH_TOKEN"]
        if not all(os.environ.get(n) for n in names):
            return None
        return cls(http, *(os.environ[n] for n in names), os.environ.get("GOOGLE_CALENDAR_ID", "primary"))

    def _auth(self) -> dict:
        if self._token is None:
            cid, secret, refresh = self._creds
            r = self.http.post("https://oauth2.googleapis.com/token", data={"client_id": cid, "client_secret": secret, "refresh_token": refresh, "grant_type": "refresh_token"})
            r.raise_for_status()
            self._token = r.json()["access_token"]
        return {"Authorization": f"Bearer {self._token}"}

    def upsert(self, deal: Deal) -> str:
        base = f"{API}/calendars/{self.calendar_id}/events"
        body = deal_event(deal)
        if deal.calendar_event_id:
            event_id = deal.calendar_event_id
        else:
            r = self.http.get(base, headers=self._auth(), params={"privateExtendedProperty": f"deal_id={deal.id}", "maxResults": 1})
            r.raise_for_status()
            items = r.json().get("items", [])
            event_id = items[0]["id"] if items else None
        if event_id:
            r = self.http.patch(f"{base}/{event_id}", headers=self._auth(), json=body)
        else:
            r = self.http.post(base, headers=self._auth(), json=body)
        r.raise_for_status()
        return r.json()["id"]


def to_ics(deals: list[Deal]) -> str:
    def stamp(dt: datetime) -> str:
        return dt.strftime("%Y%m%dT%H%M%S")
    out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//arbitrage-gate//deals//EN"]
    for deal in deals:
        ev = deal_event(deal)
        start, minutes = _when(deal)
        desc = ev["description"].replace("\n", "\\n")
        out += ["BEGIN:VEVENT", f"UID:deal-{deal.id}@arbitrage-gate", f"DTSTART;TZID={TZ}:{stamp(start)}",
                f"DTEND;TZID={TZ}:{stamp(start + timedelta(minutes=minutes))}", f"SUMMARY:{ev['summary']}",
                f"LOCATION:{ev['location']}", f"DESCRIPTION:{desc}", "END:VEVENT"]
    out.append("END:VCALENDAR")
    return "\r\n".join(out) + "\r\n"
