"""Ties the ledger, drafts, approvals, relisting and calendar together. Every state change syncs the calendar."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Protocol

from src.deals import negotiate as n
from src.deals.approvals import approval_text
from src.deals.demand import EBAY_FLOORS, LOCAL_FLOORS, check_demand, max_buy_price, pickup_cost
from src.deals.ledger import Deal, DealStore, TransitionError
from src.deals.relist import listing_pack

LOCAL = {"facebook", "kijiji", "craigslist"}


def _nice_time(iso: str | None) -> str:
    if not iso:
        return "the agreed time"
    from datetime import datetime
    dt = datetime.fromisoformat(iso)
    return dt.strftime("%a %b %-d, %-I:%M %p")


class Calendar(Protocol):
    def upsert(self, deal: Deal) -> str: ...


class Approver(Protocol):
    def ask_approval(self, deal: Deal) -> None: ...
    def send(self, text: str) -> None: ...


class DealService:
    def __init__(self, store: DealStore, calendar: Calendar | None = None, approver: Approver | None = None, ebay=None) -> None:
        self.store, self.calendar, self.approver, self.ebay = store, calendar, approver, ebay
        self.warnings: list[str] = []

    # -- sync -------------------------------------------------------------
    def _sync(self, deal: Deal) -> Deal:
        if self.calendar is None:
            return deal
        try:
            event_id = self.calendar.upsert(deal)
            if event_id != deal.calendar_event_id:
                deal.calendar_event_id = event_id
                deal = self.store.update(deal)
        except Exception as error:  # a calendar hiccup must never lose a deal
            self.warnings.append(f"calendar sync failed for #{deal.id}: {error}")
        return deal

    def _move(self, deal_id: int, to: str, today: date | None = None, **fields) -> Deal:
        return self._sync(self.store.transition(deal_id, to, today=today, **fields))

    # -- steps ------------------------------------------------------------
    def add(self, *, source: str, item: str, ask: Decimal, p25_sold: Decimal, sold_30d: int, active: int | None = None,
            url: str = "", sku: str | None = None, fee_rate: Decimal = Decimal("0.136"), outbound_shipping: Decimal = Decimal("0"),
            round_trip_km: Decimal = Decimal("0"), drive_hours: Decimal = Decimal("0")) -> tuple[Deal, list[str]]:
        """Gate on demand and profit. Returns (deal, reasons). Deals that fail are stored as passed, with reasons."""
        pickup = pickup_cost(round_trip_km, drive_hours) if source in LOCAL else Decimal("0")
        floors = LOCAL_FLOORS if source in LOCAL else EBAY_FLOORS
        ceiling = max_buy_price(p25_sold, fee_rate, outbound_shipping, pickup, floors)
        demand = check_demand(sold_30d, active)
        reasons = list(demand.reasons)
        if ceiling <= 0:
            reasons.append("no price clears the profit floor")
        deal = self.store.add(Deal(source=source, item=item, url=url, sku=sku, ask=ask, p25_sold=p25_sold, fee_rate=fee_rate,
                                   outbound_shipping=outbound_shipping, pickup_cost=pickup, max_buy=ceiling, sold_30d=sold_30d,
                                   notes=reasons))
        if reasons:
            return self.store.transition(deal.id, "passed"), reasons
        return self._sync(deal), []

    def open_message(self, deal_id: int) -> tuple[Deal, str]:
        deal = self.store.get(deal_id)
        offer = n.opening_offer(deal.ask, deal.max_buy)
        text = n.draft_opener(deal.item, deal.ask, offer)
        deal = self._move(deal_id, "messaged", our_offer=offer)
        return deal, self._guard(text)

    def seller_replied(self, deal_id: int, counter: Decimal) -> tuple[Deal, str]:
        """Seller named a price. Accept, counter (max 2 concessions) or walk away."""
        deal = self.store.get(deal_id)
        nxt = n.next_offer(deal.ask, deal.max_buy, deal.our_offer or deal.ask, counter, deal.concessions)
        if nxt is None:
            return self._move(deal_id, "passed", seller_counter=counter), self._guard(n.draft_walk(deal.max_buy))
        if nxt == counter:
            return self._move(deal_id, "agreed", seller_counter=counter, agreed_price=counter), self._guard(n.draft_accept(counter))
        final = deal.concessions + 1 >= n.MAX_CONCESSIONS or nxt >= deal.max_buy
        deal = self._move(deal_id, "negotiating", seller_counter=counter, our_offer=nxt, concessions=deal.concessions + 1)
        return deal, self._guard(n.draft_counter(nxt, final))

    def agree(self, deal_id: int, price: Decimal, pickup_at: str | None, pickup_where: str | None, today: date | None = None) -> Deal:
        """Seller said yes. Ask Aazain for his one-tap yes. Nothing is bought here."""
        deal = self.store.get(deal_id)
        if price > deal.max_buy:
            raise TransitionError(f"${price} is above the max buy ${deal.max_buy}: profit floor not met")
        fields = {"agreed_price": price, "pickup_at": pickup_at, "pickup_where": pickup_where}
        if deal.state == "agreed":
            deal = self._sync(self.store.update(deal.model_copy(update=fields)))
        else:
            deal = self._move(deal_id, "agreed", **fields)
        if self.approver:
            self.approver.ask_approval(deal)
        return deal

    def approve(self, deal_id: int, today: date | None = None) -> tuple[Deal, str]:
        deal = self._move(deal_id, "approved", today=today)
        msg = n.draft_pickup(deal.item, _nice_time(deal.pickup_at), deal.pickup_where or "your place", deal.agreed_price or deal.ask)
        return deal, self._guard(msg)

    def reject(self, deal_id: int) -> Deal:
        return self._move(deal_id, "rejected")

    def bought(self, deal_id: int) -> Deal:
        return self._move(deal_id, "bought")

    def relist(self, deal_id: int, platforms: list[str], category_id: str | None = None, list_price: Decimal | None = None) -> tuple[Deal, list[dict]]:
        deal = self.store.get(deal_id)
        if list_price is not None:
            deal = self.store.update(deal.model_copy(update={"list_price": list_price}))
        packs, listings = [], dict(deal.listings)
        for platform in platforms:
            pack = listing_pack(deal, platform)
            if platform == "ebay" and self.ebay and category_id:
                pack["listing_id"] = self.ebay.publish(deal, pack, category_id)
                listings["ebay"] = f"https://www.ebay.ca/itm/{pack['listing_id']}"
            else:
                listings.setdefault(platform, "draft ready")
            packs.append(pack)
        return self._move(deal_id, "listed", listings=listings), packs

    def sold(self, deal_id: int, price: Decimal) -> Deal:
        return self._move(deal_id, "sold", sold_price=price)

    def handle_tap(self, action: str, deal_id: int, today: date | None = None) -> str:
        """Telegram button handler."""
        try:
            if action == "approve":
                deal, msg = self.approve(deal_id, today)
                return f"Approved #{deal_id}. Send the seller:\n{msg}"
            self.reject(deal_id)
            return f"Passed on #{deal_id}."
        except (TransitionError, KeyError) as error:
            return f"Not done: {error}"

    @staticmethod
    def _guard(text: str) -> str:
        bad = n.check_honest(text)
        if bad:
            raise ValueError(f"draft failed honesty check: {bad}")
        return text

    def summary(self, deal: Deal) -> str:
        return approval_text(deal)
