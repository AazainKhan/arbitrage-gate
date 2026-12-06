"""Offer ladder and message drafts. Hard, fast, confident and honest.

Leverage we really have: cash, pickup today, no haggling at the door, bundles, walking away.
Never: fake competing buyers, fake deadlines, lies about the item or about comps.
"""

from __future__ import annotations

import re
from decimal import ROUND_DOWN, Decimal

MAX_CONCESSIONS = 2

BANNED = [
    r"another buyer", r"other buyers?", r"someone else (offered|is offering)", r"i have an offer",
    r"offer (expires|ends)", r"last chance", r"only (today|tonight)", r"act now", r"(it'?s|this is) a scam",
    r"(it'?s|this is) (broken|stolen|fake)", r"guaranteed", r"i'?m (a|the) (dealer|police|cop)",
]


def round_clean(value: Decimal) -> Decimal:
    """Round down to a number that sounds decided: $5 steps under $100, $10 under $1000, else $25."""
    step = Decimal("5") if value < 100 else Decimal("10") if value < 1000 else Decimal("25")
    return max(step, (value / step).to_integral_value(ROUND_DOWN) * step)


def opening_offer(ask: Decimal, max_buy: Decimal) -> Decimal:
    """Anchor low: the lower of 70% of ask and 85% of our ceiling. Never above the ask."""
    return min(ask, round_clean(min(ask * Decimal("0.70"), max_buy * Decimal("0.85"))))


def next_offer(ask: Decimal, max_buy: Decimal, our_last: Decimal, seller_counter: Decimal, concessions_made: int) -> Decimal | None:
    """Our next number after a seller counter. Returns the counter itself to accept, None to walk away."""
    if seller_counter <= max_buy and (seller_counter <= our_last or concessions_made >= MAX_CONCESSIONS or seller_counter - our_last <= Decimal("0.05") * seller_counter):
        return min(seller_counter, ask)
    if concessions_made >= MAX_CONCESSIONS:
        return None
    target = min(max_buy, seller_counter)
    step = (target - our_last) / 2 if concessions_made == 0 else target - our_last
    offer = round_clean(our_last + step)
    return max(our_last, min(offer, max_buy))


def check_honest(text: str) -> list[str]:
    """Phrases that are pressure tricks or lies. Empty list = safe to send."""
    low = text.lower()
    return [p for p in BANNED if re.search(p, low)]


def _money(v: Decimal) -> str:
    return f"${v:,.0f}" if v == v.to_integral_value() else f"${v:,.2f}"


def draft_opener(item: str, ask: Decimal, offer: Decimal) -> str:
    if offer >= ask:
        return f"Hi! Is the {item} still available? I can do the full {_money(ask)} in cash and pick up today. What time works?"
    return (f"Hi! Is the {item} still available, and is the price negotiable? "
            f"I can do {_money(offer)} cash and pick it up today, no back and forth at the door. "
            f"If that works, tell me a time and I'll be there.")


def draft_counter(offer: Decimal, final: bool) -> str:
    if final:
        return (f"I hear you. The most I can do is {_money(offer)} cash, and that's my ceiling on this one. "
                f"I can come today and it's quick and easy. Want to lock it in?")
    return (f"Appreciate it. I can meet you at {_money(offer)} cash, picked up today so it's off your hands. "
            f"Does that work?")


def draft_accept(price: Decimal) -> str:
    return f"Deal at {_money(price)} cash. What time and address work for pickup? I'll test it quickly when I get there."


def draft_walk(max_buy: Decimal) -> str:
    return (f"Thanks for the time. {_money(max_buy)} is as high as I can go, so I'll pass for now. "
            f"If it's still around and that works later, message me and I'll come right away.")


def draft_pickup(item: str, when: str, where: str, price: Decimal) -> str:
    return f"Confirmed: {item}, {_money(price)} cash, {when} at {where}. I'll message when I'm on the way."
