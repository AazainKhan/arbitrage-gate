from decimal import Decimal

import pytest

from src.prefilter import prefilter
from tests.conftest import make_listing

P25 = Decimal("1100")

TRAPS = [
    "RTX 4090 BOX ONLY READ DESC",
    "Broken for parts MacBook",
    "Switch 48 EMPTY BOX",
    "Switch 48 untested as-is",
    "Switch 48 rack ears mounting kit",
    "Switch 48 - PARTS ONLY no power",
    "switch 48 Not Working",
    "Switch 48 BIOS locked",
    "Switch 48 water damage",
]


@pytest.mark.parametrize("title", TRAPS)
def test_trap_titles_never_reach_the_model(title, skus):
    assert prefilter(make_listing(title=title), skus["sw-48"], P25) is not None


def test_clean_listing_passes(skus):
    assert prefilter(make_listing(), skus["sw-48"], P25) is None


def test_parts_condition_rejected(skus):
    assert prefilter(make_listing(condition="For parts or not working"), skus["sw-48"], P25) == "condition: for parts"


def test_non_usd_rejected(skus):
    assert "currency" in prefilter(make_listing(currency="GBP"), skus["sw-48"], P25)


def test_price_band(skus):
    assert "above" in prefilter(make_listing(price=Decimal("1100")), skus["sw-48"], P25)
    assert "junk floor" in prefilter(make_listing(price=Decimal("50")), skus["sw-48"], P25)
    assert "no reference" in prefilter(make_listing(), skus["sw-48"], None)
