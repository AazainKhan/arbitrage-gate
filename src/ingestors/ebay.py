"""eBay Browse API adapter (official public API, application token). No scraping."""

from __future__ import annotations

import asyncio
import html
import re
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Awaitable, Callable

import httpx

from src.catalog import percentile
from src.prefilter import _TRAP_RE
from src.schemas import CatalogSku, Listing

API = "https://api.ebay.com"
TOKEN_URL = f"{API}/identity/v1/oauth2/token"
SEARCH_URL = f"{API}/buy/browse/v1/item_summary/search"
ITEM_URL = f"{API}/buy/browse/v1/item/"
SCOPE = "https://api.ebay.com/oauth/api_scope"
WORKING_CONDITION_IDS = "1000|1500|1750|2000|2010|2020|2030|2500|2750|3000"  # everything except 7000 (for parts)
_TAG_RE = re.compile(r"<(script|style)\b.*?</\1>|<[^>]+>", re.IGNORECASE | re.DOTALL)


class EbayError(RuntimeError):
    pass


def _money(node: dict[str, Any] | None) -> tuple[Decimal | None, str]:
    if not node or node.get("value") is None:
        return None, ""
    try:
        return Decimal(str(node["value"])), node.get("currency", "")
    except InvalidOperation:
        return None, ""


def _when(text: str | None) -> datetime | None:
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def strip_html(text: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(_TAG_RE.sub(" ", text or ""))).strip()


def parse_summary(item: dict[str, Any], query_sku: str) -> Listing | None:
    price, currency = _money(item.get("price"))
    if price is None or not item.get("itemId") or not item.get("itemWebUrl"):
        return None
    shipping = None
    for option in item.get("shippingOptions") or []:
        cost, _ = _money(option.get("shippingCost"))
        if cost is not None:
            shipping = cost
            break
    images = [i.get("imageUrl") for i in [item.get("image") or {}, *(item.get("additionalImages") or [])] if i.get("imageUrl")]
    return Listing(
        item_id=item["itemId"], title=item.get("title", ""), description=item.get("shortDescription", "") or "",
        condition=item.get("condition", "") or "", price=price, currency=currency or "USD", shipping_cost=shipping,
        url=item["itemWebUrl"], image_urls=tuple(images), seller=(item.get("seller") or {}).get("username", ""),
        listed_at=_when(item.get("itemCreationDate")), query_sku=query_sku,
    )


class EbayBrowseIngestor:
    def __init__(self, client_id: str, client_secret: str, http: httpx.AsyncClient, *, marketplace: str = "EBAY_US",
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep, max_retries: int = 3) -> None:
        self._id, self._secret, self._http = client_id, client_secret, http
        self._marketplace = marketplace
        self._sleep, self._max_retries = sleep, max_retries
        self._token: str | None = None
        self._token_expiry = 0.0
        self.calls = 0

    async def _get_token(self) -> str:
        if self._token and time.monotonic() < self._token_expiry - 60:
            return self._token
        reply = await self._http.post(TOKEN_URL, auth=(self._id, self._secret),
                                      data={"grant_type": "client_credentials", "scope": SCOPE})
        if reply.status_code != 200:
            raise EbayError(f"eBay token request failed: HTTP {reply.status_code}. Check EBAY_CLIENT_ID and EBAY_CLIENT_SECRET (production keys).")
        body = reply.json()
        self._token = body["access_token"]
        self._token_expiry = time.monotonic() + float(body.get("expires_in", 7200))
        return self._token

    async def _get(self, url: str, params: dict[str, str] | None = None) -> httpx.Response:
        for attempt in range(self._max_retries + 1):
            token = await self._get_token()
            self.calls += 1
            reply = await self._http.get(url, params=params, headers={
                "Authorization": f"Bearer {token}", "X-EBAY-C-MARKETPLACE-ID": self._marketplace})
            if reply.status_code == 401:
                self._token = None  # expired mid-run: fetch a fresh one and retry
                continue
            if reply.status_code == 429 or reply.status_code >= 500:
                await self._sleep(min(60.0, 2.0 ** attempt * 2))
                continue
            return reply
        raise EbayError(f"eBay API kept failing for {url} (last HTTP {reply.status_code})")

    async def _search(self, sku: CatalogSku, limit: int, sort: str | None) -> list[Listing]:
        params = {
            "q": sku.query, "limit": str(limit), "fieldgroups": "EXTENDED,MATCHING_ITEMS",
            "filter": f"buyingOptions:{{FIXED_PRICE}},priceCurrency:USD,conditionIds:{{{WORKING_CONDITION_IDS}}}",
        }
        if sort:
            params["sort"] = sort
        reply = await self._get(SEARCH_URL, params)
        if reply.status_code != 200:
            raise EbayError(f"eBay search failed: HTTP {reply.status_code} {reply.text[:200]}")
        parsed = (parse_summary(item, sku.key) for item in reply.json().get("itemSummaries") or [])
        return [listing for listing in parsed if listing is not None]

    async def search_new(self, sku: CatalogSku, limit: int) -> list[Listing]:
        return await self._search(sku, limit, "newlyListed")

    async def fetch_details(self, listing: Listing) -> Listing:
        """Add the full description. Falls back to the summary when the item call fails."""
        reply = await self._get(ITEM_URL + listing.item_id)
        if reply.status_code != 200:
            return listing
        text = strip_html(reply.json().get("description", ""))
        return listing.model_copy(update={"description": text}) if text else listing

    async def ask_p25(self, sku: CatalogSku) -> Decimal | None:
        """p25 of current fixed-price asks. A sanity check on seeded comps, never a sold price."""
        listings = await self._search(sku, 100, None)
        prices = sorted(l.price for l in listings if not _TRAP_RE.search(l.title))
        if len(prices) < 5:
            return None
        median = prices[len(prices) // 2]
        core = [p for p in prices if p >= median * Decimal("0.3")]  # drop accessories that slipped through
        return percentile(core, Decimal("0.25"))

    async def is_gone(self, item_id: str) -> bool:
        """True when the listing ended or is out of stock. The API cannot say whether it sold."""
        reply = await self._get(ITEM_URL + item_id)
        if reply.status_code == 404:
            return True
        if reply.status_code != 200:
            return False
        body = reply.json()
        end = _when(body.get("itemEndDate"))
        if end and end <= datetime.now(timezone.utc):
            return True
        return any(a.get("estimatedAvailabilityStatus") == "OUT_OF_STOCK" for a in body.get("estimatedAvailabilities") or [])
