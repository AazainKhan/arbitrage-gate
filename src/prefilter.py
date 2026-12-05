"""Deterministic pre-filter. Drops obvious noise before any model call is paid for."""

from __future__ import annotations

import re
from decimal import Decimal

from src.schemas import CatalogSku, Listing

# Phrases that mean "not a complete working unit". Matched on the title only: descriptions
# often say "not for parts" or quote return policies, so they are left to the model.
TRAP_PATTERNS = [
    r"\bbox only\b", r"\bempty box\b", r"\bbox for\b", r"\bfor parts\b", r"\bparts only\b",
    r"\bparts or repair\b", r"\bnot working\b", r"\bnon[- ]?working\b", r"\bbroken\b", r"\bdefective\b",
    r"\bfaulty\b", r"\buntested\b", r"\bas[- ]is\b", r"\bbios lock(ed)?\b", r"\bicloud lock(ed)?\b",
    r"\bwater damage\b", r"\bcracked\b", r"\bmanual only\b", r"\bfaceplate only\b", r"\brack ears?\b",
    r"\bmount(ing)? kit\b", r"\bpower cord only\b", r"\bno power\b", r"\bdoes not power\b", r"\bread desc",
]
_TRAP_RE = re.compile("|".join(TRAP_PATTERNS), re.IGNORECASE)
PARTS_CONDITIONS = {"for parts or not working"}


def prefilter(listing: Listing, sku: CatalogSku, reference_p25: Decimal | None) -> str | None:
    """Return a rejection reason, or None when the listing should go to the model."""
    if listing.currency != "USD":
        return f"currency {listing.currency} not supported"
    if listing.price <= 0:
        return "no price"
    if listing.condition.strip().lower() in PARTS_CONDITIONS:
        return "condition: for parts"
    hit = _TRAP_RE.search(listing.title)
    if hit:
        return f"trap phrase in title: {hit.group(0).lower()}"
    if reference_p25 is None:
        return "no reference price for SKU"
    if listing.price >= reference_p25:
        return "priced at or above reference p25"
    if listing.price < reference_p25 * sku.min_price_ratio:
        return "priced below junk floor"
    return None
