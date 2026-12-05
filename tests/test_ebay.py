import json
from decimal import Decimal

import httpx

from src.ingestors.ebay import EbayBrowseIngestor, parse_summary, strip_html
from tests.conftest import make_listing

ITEM = {
    "itemId": "v1|111|0", "title": "Cisco C9300-48P-A", "price": {"value": "450.00", "currency": "USD"},
    "shippingOptions": [{"shippingCost": {"value": "35.00", "currency": "USD"}}], "condition": "Used",
    "itemWebUrl": "https://www.ebay.com/itm/111", "image": {"imageUrl": "https://i.ebayimg.com/a.jpg"},
    "itemCreationDate": "2026-12-05T11:52:00.000Z", "seller": {"username": "bob"}, "shortDescription": "works",
}


def make(handler, **kw):
    async def no_sleep(_):
        return None
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return EbayBrowseIngestor("id", "secret", http, sleep=no_sleep, **kw)


def token_or(handler):
    def wrapped(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/oauth2/token"):
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 7200})
        return handler(request)
    return wrapped


def test_parse_summary_fields():
    listing = parse_summary(ITEM, "cisco-c9300-48p")
    assert listing.price == Decimal("450.00") and listing.shipping_cost == Decimal("35.00")
    assert listing.listed_at.isoformat() == "2026-12-05T11:52:00+00:00"
    assert listing.image_urls == ("https://i.ebayimg.com/a.jpg",) and listing.query_sku == "cisco-c9300-48p"


def test_parse_summary_no_shipping_quote_is_none_and_bad_items_skipped():
    assert parse_summary({**ITEM, "shippingOptions": []}, "x").shipping_cost is None
    assert parse_summary({"itemId": "1"}, "x") is None


def test_strip_html():
    assert strip_html("<p>Works&nbsp;great</p><script>x()</script><b>!</b>") == "Works great !"


async def test_search_new_sends_filters(skus):
    seen = {}

    def handler(request):
        seen.update(dict(request.url.params), auth=request.headers["authorization"])
        return httpx.Response(200, json={"itemSummaries": [ITEM]})

    listings = await make(token_or(handler)).search_new(skus["sw-48"], 50)
    assert len(listings) == 1 and seen["sort"] == "newlyListed" and seen["auth"] == "Bearer tok"
    assert "buyingOptions:{FIXED_PRICE}" in seen["filter"] and "7000" not in seen["filter"]


async def test_429_backs_off_then_succeeds(skus):
    replies = iter([httpx.Response(429), httpx.Response(503), httpx.Response(200, json={"itemSummaries": []})])
    ebay = make(token_or(lambda r: next(replies)))
    assert await ebay.search_new(skus["sw-48"], 50) == []
    assert ebay.calls == 3


async def test_expired_token_is_refreshed(skus):
    tokens = []

    def handler(request):
        if request.url.path.endswith("/oauth2/token"):
            tokens.append(1)
            return httpx.Response(200, json={"access_token": f"tok{len(tokens)}", "expires_in": 7200})
        if request.headers["authorization"] == "Bearer tok1":
            return httpx.Response(401)
        return httpx.Response(200, json={"itemSummaries": [ITEM]})

    assert len(await make(handler).search_new(skus["sw-48"], 50)) == 1 and len(tokens) == 2


async def test_is_gone():
    assert await make(token_or(lambda r: httpx.Response(404))).is_gone("v1|1|0") is True
    live = {"estimatedAvailabilities": [{"estimatedAvailabilityStatus": "IN_STOCK"}]}
    assert await make(token_or(lambda r: httpx.Response(200, json=live))).is_gone("v1|1|0") is False
    out = {"estimatedAvailabilities": [{"estimatedAvailabilityStatus": "OUT_OF_STOCK"}]}
    assert await make(token_or(lambda r: httpx.Response(200, json=out))).is_gone("v1|1|0") is True
    ended = {"itemEndDate": "2020-01-01T00:00:00.000Z"}
    assert await make(token_or(lambda r: httpx.Response(200, json=ended))).is_gone("v1|1|0") is True


async def test_ask_p25_ignores_traps_and_accessories(skus):
    def item(i, price, title="Switch 48"):
        return {**ITEM, "itemId": f"v1|{i}|0", "title": title, "price": {"value": str(price), "currency": "USD"}}
    items = [item(i, p) for i, p in enumerate([1000, 1100, 1200, 1300, 1400])] + [item(9, 20), item(10, 300, "Switch 48 for parts")]
    ebay = make(token_or(lambda r: httpx.Response(200, json={"itemSummaries": items})))
    assert await ebay.ask_p25(skus["sw-48"]) == Decimal("1100.00")


async def test_fetch_details_falls_back_on_error():
    listing = make_listing(description="short")
    assert await make(token_or(lambda r: httpx.Response(404))).fetch_details(listing) == listing
    full = await make(token_or(lambda r: httpx.Response(200, json={"description": "<p>Full text</p>"}))).fetch_details(listing)
    assert full.description == "Full text"
