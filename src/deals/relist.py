"""Listing packs for each resale site, and eBay's official Sell Inventory API.

eBay: published by code after Aazain's yes (official API, allowed).
Facebook Marketplace, Kijiji, Craigslist: no listing API and bots are banned, so we write a ready-to-post
pack (title, price, text) that Aazain pastes, or that Claude fills in his browser while he watches.
"""

from __future__ import annotations

import os
import re
from decimal import Decimal

import httpx

from src.deals.ledger import Deal
from src.deals.negotiate import round_clean

TITLE_LIMITS = {"ebay": 80, "facebook": 100, "kijiji": 64, "craigslist": 70}
POST_URLS = {
    "facebook": "https://www.facebook.com/marketplace/create/item",
    "kijiji": "https://www.kijiji.ca/p-post-ad.html",
    "craigslist": "https://post.craigslist.org/c/tor",
}
EBAY_API = "https://api.ebay.com"


def fit_title(title: str, limit: int) -> str:
    title = re.sub(r"\s+", " ", title).strip()
    if len(title) <= limit:
        return title
    cut = title[: limit + 1].rsplit(" ", 1)[0]
    return cut[:limit].rstrip(" -,/")


def list_price(deal: Deal, platform: str) -> Decimal:
    """eBay at the sold p25 (buyers there pay fees we priced in). Local sites: 5% under it, no fees, sells faster."""
    base = deal.list_price or deal.p25_sold
    if platform == "ebay":
        return base.quantize(Decimal("1"))
    return round_clean(base * Decimal("0.95")) - Decimal("1") if base >= 100 else base


def listing_pack(deal: Deal, platform: str, condition: str = "Used, tested and working") -> dict:
    title = fit_title(deal.item, TITLE_LIMITS[platform])
    price = list_price(deal, platform)
    pickup = "Pickup in Toronto, cash or e-transfer." if platform != "ebay" else "Ships fast, packed well."
    body = "\n".join([
        deal.item,
        f"Condition: {condition}.",
        "Tested before listing. Original photos of this exact unit.",
        pickup,
        "Price is firm-ish; serious offers only." if platform != "ebay" else "Questions welcome.",
    ])
    return {"platform": platform, "title": title, "price": str(price), "body": body, "post_url": POST_URLS.get(platform, "")}


class EbayInventory:
    """Create inventory item -> create offer -> publish, on EBAY_CA."""

    def __init__(self, token: str, http: httpx.Client, policies: dict[str, str], location_key: str, marketplace: str = "EBAY_CA") -> None:
        self.http, self.policies, self.location_key, self.marketplace = http, policies, location_key, marketplace
        self.headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json", "Content-Language": "en-CA"}

    @classmethod
    def from_env(cls, http: httpx.Client) -> "EbayInventory | None":
        need = ["EBAY_USER_TOKEN", "EBAY_PAYMENT_POLICY_ID", "EBAY_RETURN_POLICY_ID", "EBAY_FULFILLMENT_POLICY_ID", "EBAY_LOCATION_KEY"]
        if not all(os.environ.get(n) for n in need):
            return None
        policies = {"paymentPolicyId": os.environ["EBAY_PAYMENT_POLICY_ID"], "returnPolicyId": os.environ["EBAY_RETURN_POLICY_ID"],
                    "fulfillmentPolicyId": os.environ["EBAY_FULFILLMENT_POLICY_ID"]}
        return cls(os.environ["EBAY_USER_TOKEN"], http, policies, os.environ["EBAY_LOCATION_KEY"])

    def _call(self, method: str, path: str, json: dict | None = None) -> dict:
        r = self.http.request(method, EBAY_API + path, headers=self.headers, json=json)
        if r.status_code >= 400:
            raise RuntimeError(f"eBay {method} {path} -> {r.status_code}: {r.text[:300]}")
        return r.json() if r.content else {}

    def publish(self, deal: Deal, pack: dict, category_id: str, condition: str = "USED_EXCELLENT", image_urls: list[str] | None = None) -> str:
        sku = f"ag-deal-{deal.id}"
        product = {"title": pack["title"], "description": pack["body"]}
        if image_urls:
            product["imageUrls"] = image_urls
        self._call("PUT", f"/sell/inventory/v1/inventory_item/{sku}", {
            "availability": {"shipToLocationAvailability": {"quantity": 1}}, "condition": condition, "product": product})
        offer = self._call("POST", "/sell/inventory/v1/offer", {
            "sku": sku, "marketplaceId": self.marketplace, "format": "FIXED_PRICE", "availableQuantity": 1,
            "categoryId": category_id, "listingDescription": pack["body"], "listingDuration": "GTC",
            "listingPolicies": self.policies, "merchantLocationKey": self.location_key,
            "pricingSummary": {"price": {"value": pack["price"], "currency": "CAD"}}})
        published = self._call("POST", f"/sell/inventory/v1/offer/{offer['offerId']}/publish")
        return published["listingId"]
