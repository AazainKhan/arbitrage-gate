import json
from datetime import date
from decimal import Decimal as D

import httpx
import pytest

from src.deals import negotiate as n
from src.deals.demand import LOCAL_FLOORS, check_demand, max_buy_price, pickup_cost, profit_at
from src.deals.gcal import GoogleCalendar, to_ics
from src.deals.ledger import BlackoutError, Deal, DealStore, TransitionError
from src.deals.relist import EbayInventory, fit_title, listing_pack
from src.deals.service import DealService

OK_DAY = date(2026, 12, 8)
DUBAI_DAY = date(2026, 12, 20)


# -- demand -------------------------------------------------------------------
def test_demand_needs_five_sales():
    assert not check_demand(4).ok
    assert check_demand(5).ok


def test_demand_sell_through():
    v = check_demand(5, active=20)
    assert not v.ok and v.sell_through == D("0.25")
    assert check_demand(10, active=12).ok


def test_max_buy_meets_both_floors():
    pickup = D("20")
    ceiling = max_buy_price(D("1000"), D("0.136"), D("30"), pickup, LOCAL_FLOORS)
    assert ceiling == D("501.25")  # ROI floor binds: 834/1.6 - 20
    profit, roi = profit_at(ceiling, D("1000"), D("0.136"), D("30"), pickup)
    assert profit >= D("250") and roi >= D("0.60")


def test_pickup_cost():
    assert pickup_cost(40, 1) == D("41.80")


# -- negotiation --------------------------------------------------------------
def test_opening_offer_anchors_low_and_never_above_ask():
    assert n.opening_offer(D("700"), D("500")) == D("420")
    assert n.opening_offer(D("300"), D("500")) == D("210")
    assert n.opening_offer(D("4"), D("500")) <= D("4")


def test_ladder_accepts_counter_within_ceiling_after_concessions():
    assert n.next_offer(D("700"), D("500"), D("420"), D("480"), 2) == D("480")


def test_ladder_steps_then_walks():
    first = n.next_offer(D("700"), D("500"), D("420"), D("650"), 0)
    assert D("420") < first <= D("500")
    second = n.next_offer(D("700"), D("500"), first, D("620"), 1)
    assert second == D("500")
    assert n.next_offer(D("700"), D("500"), second, D("600"), 2) is None


def test_never_offers_above_ceiling():
    for counter in ["510", "800", "5000"]:
        for made in range(3):
            o = n.next_offer(D("900"), D("500"), D("400"), D(counter), made)
            assert o is None or o <= D("500")


def test_all_drafts_are_honest():
    drafts = [n.draft_opener("RTX 4090", D("1800"), D("1200")), n.draft_opener("x", D("100"), D("100")),
              n.draft_counter(D("1300"), False), n.draft_counter(D("1400"), True), n.draft_accept(D("1400")),
              n.draft_walk(D("1400")), n.draft_pickup("x", "6pm", "Yonge & Bloor", D("1400"))]
    for d in drafts:
        assert n.check_honest(d) == []
    assert "negotiable" in drafts[0]


def test_guard_catches_pressure_tricks():
    assert n.check_honest("Another buyer offered me 900, last chance")
    assert n.check_honest("This is broken anyway")


# -- ledger -------------------------------------------------------------------
def _deal(**kw):
    base = dict(source="facebook", item="RTX 4090 Founders Edition", ask=D("1800"), p25_sold=D("2400"), max_buy=D("1500"), sold_30d=12)
    base.update(kw)
    return Deal(**base)


def test_cannot_skip_to_approved():
    s = DealStore(":memory:")
    d = s.add(_deal())
    with pytest.raises(TransitionError):
        s.transition(d.id, "approved", today=OK_DAY)


def test_blackout_blocks_approval():
    s = DealStore(":memory:")
    d = s.add(_deal())
    s.transition(d.id, "messaged")
    s.transition(d.id, "agreed")
    with pytest.raises(BlackoutError):
        s.transition(d.id, "approved", today=DUBAI_DAY)
    assert s.transition(d.id, "approved", today=OK_DAY).state == "approved"


# -- relist -------------------------------------------------------------------
def test_title_cut_on_word_boundary():
    t = fit_title("Apple MacBook Pro 16 inch M3 Max 64GB RAM 2TB SSD Space Black AppleCare included", 64)
    assert len(t) <= 64 and not t.endswith(" ") and "AppleCa" not in t


def test_local_price_undercuts_ebay():
    d = _deal(id=1)
    assert D(listing_pack(d, "kijiji")["price"]) < D(listing_pack(d, "ebay")["price"])


def _transport(log, responses):
    def handler(request: httpx.Request):
        log.append(request)
        for key, payload in responses:
            if key in f"{request.method} {request.url.path}":
                return httpx.Response(200, json=payload)
        return httpx.Response(200, json={})
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_ebay_publish_three_calls_on_ebay_ca():
    log = []
    http = _transport(log, [("POST /sell/inventory/v1/offer/O1/publish", {"listingId": "L9"}), ("POST /sell/inventory/v1/offer", {"offerId": "O1"})])
    ebay = EbayInventory("tok", http, {"paymentPolicyId": "p", "returnPolicyId": "r", "fulfillmentPolicyId": "f"}, "toronto")
    d = _deal(id=7)
    assert ebay.publish(d, listing_pack(d, "ebay"), "27386") == "L9"
    assert [r.method for r in log] == ["PUT", "POST", "POST"]
    offer = json.loads(log[1].content)
    assert offer["marketplaceId"] == "EBAY_CA" and offer["pricingSummary"]["price"]["currency"] == "CAD"


# -- calendar -----------------------------------------------------------------
def test_calendar_inserts_then_patches():
    log = []
    http = _transport(log, [("POST /token", {"access_token": "a"}), ("GET /calendar", {"items": []}),
                            ("POST /calendar", {"id": "E1"}), ("PATCH /calendar", {"id": "E1"})])
    cal = GoogleCalendar(http, "c", "s", "r")
    d = _deal(id=3, pickup_at="2026-12-08T18:00", pickup_where="Yonge & Bloor")
    assert cal.upsert(d) == "E1"
    d.calendar_event_id = "E1"
    assert cal.upsert(d) == "E1"
    assert [r.method for r in log] == ["POST", "GET", "POST", "PATCH"]
    body = json.loads(log[2].content)
    assert body["extendedProperties"]["private"]["deal_id"] == "3" and body["start"]["timeZone"] == "America/Toronto"


def test_ics_export():
    text = to_ics([_deal(id=1, pickup_at="2026-12-08T18:00")])
    assert "DTSTART;TZID=America/Toronto:20261208T180000" in text


# -- service end to end -------------------------------------------------------
class FakeCal:
    def __init__(self):
        self.seen = []

    def upsert(self, deal):
        self.seen.append(deal.state)
        return "E1"


class FakeApprover:
    def __init__(self):
        self.asked, self.sent = [], []

    def ask_approval(self, deal):
        self.asked.append(deal.id)

    def send(self, text):
        self.sent.append(text)


class FakeEbay:
    def publish(self, deal, pack, category_id):
        return "L1"


def test_full_flow():
    cal, appr = FakeCal(), FakeApprover()
    svc = DealService(DealStore(":memory:"), cal, appr, FakeEbay())
    deal, reasons = svc.add(source="facebook", item="RTX 4090 FE", ask=D("1800"), p25_sold=D("2600"), sold_30d=14, active=10,
                            outbound_shipping=D("40"), round_trip_km=D("30"), drive_hours=D("1"))
    assert reasons == [] and deal.max_buy > 0
    deal, msg = svc.open_message(deal.id)
    assert "negotiable" in msg and deal.our_offer <= deal.max_buy
    deal, msg = svc.seller_replied(deal.id, D("1650"))
    assert deal.state in {"negotiating", "agreed", "passed"}
    if deal.state == "negotiating":
        deal, msg = svc.seller_replied(deal.id, deal.our_offer)
    assert deal.state == "agreed"
    svc.agree(deal.id, deal.agreed_price, "2026-12-08T18:00", "Yonge & Bloor")
    assert appr.asked == [deal.id]
    assert svc.handle_tap("approve", deal.id, today=OK_DAY).startswith("Approved")
    svc.bought(deal.id)
    deal, packs = svc.relist(deal.id, ["ebay", "facebook", "kijiji", "craigslist"], category_id="27386")
    assert deal.listings["ebay"].endswith("/L1") and len(packs) == 4
    assert svc.sold(deal.id, D("2550")).state == "sold"
    assert cal.seen[-1] == "sold" and "approved" in cal.seen


def test_weak_demand_is_passed_with_reasons():
    svc = DealService(DealStore(":memory:"))
    deal, reasons = svc.add(source="kijiji", item="Pioneer DDJ-FLX4", ask=D("250"), p25_sold=D("300"), sold_30d=2)
    assert deal.state == "passed" and reasons


def test_tap_in_blackout_is_refused():
    svc = DealService(DealStore(":memory:"))
    deal, _ = svc.add(source="facebook", item="Mac mini M4", ask=D("500"), p25_sold=D("1400"), sold_30d=9)
    svc.open_message(deal.id)
    svc.seller_replied(deal.id, D("400"))
    assert svc.handle_tap("approve", deal.id, today=DUBAI_DAY).startswith("Not done")


def test_agree_above_ceiling_refused():
    svc = DealService(DealStore(":memory:"))
    deal, _ = svc.add(source="facebook", item="Mac mini M4", ask=D("900"), p25_sold=D("1400"), sold_30d=9)
    svc.open_message(deal.id)
    with pytest.raises(TransitionError):
        svc.agree(deal.id, D("899"), None, None)
