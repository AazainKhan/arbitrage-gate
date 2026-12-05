"""Question definitions for Jev. Judgment only: nothing here asks for math, counts or dates."""

from __future__ import annotations

import random
from typing import Any

from typesafe_sdk import Choice, Noul, Score

from src.schemas import CatalogSku, Listing

NONE_KEY = "none_of_these"
MAX_DESCRIPTION_CHARS = 1500  # large irrelevant state distracts the model

URGENCY_RUBRIC = [
    "Standard retail reseller or refurbisher with routine pricing",
    "Individual or small business clearing unused or surplus gear",
    "Urgent office liquidation, estate, closure or moving sale priced to clear immediately",
]

LOT_CRITERIA = {
    "single_unit": "Exactly one complete unit of the main hardware device is for sale",
    "multi_unit_lot": "Two or more units of the hardware are sold together as a lot or bundle",
    "accessory_trap": "The item for sale is only an accessory, part, box, manual, license, cable, bracket or faceplate, not the device itself",
}


def build_state(listing: Listing, candidates: list[CatalogSku], rng: random.Random) -> dict[str, Any]:
    order = list(candidates)
    rng.shuffle(order)
    return {
        "listing": {
            "title": listing.title,
            "description": listing.description[:MAX_DESCRIPTION_CHARS],
            "condition": listing.condition,
        },
        "catalog_candidates": {s.key: f"{s.name}. {s.description}".strip() for s in order},
    }


def coarse_question() -> dict[str, Any]:
    return {
        "coarse_match": Noul(
            instructions=(
                "Does `listing` offer a complete unit of one of the hardware models in `catalog_candidates`, "
                "as opposed to an accessory, spare part, empty box, manual, or a different model?"
            )
        )
    }


def build_questions(candidates: list[CatalogSku], rng: random.Random, with_photo: bool = False) -> dict[str, Any]:
    """The fan-out. `identified_sku` options are shuffled on every call because Jev favors the first option."""
    options = [(s.key, f"{s.name}. {s.description}".strip()) for s in candidates]
    options.append((NONE_KEY, "The listing is not any of the other options, or it cannot be determined"))
    rng.shuffle(options)
    lot = list(LOT_CRITERIA.items())
    rng.shuffle(lot)
    questions: dict[str, Any] = {
        "matches_known_sku": Noul(
            instructions=(
                "Does `listing` clearly offer one of the exact hardware models listed in `catalog_candidates` "
                "(and NOT just an empty box, cable, manual, license or accessory)?"
            )
        ),
        "identified_sku": Choice(
            instructions="Which exact hardware model does `listing.title` and `listing.description` offer for sale?",
            criteria=dict(options),
        ),
        "is_working_condition": Noul(
            instructions=(
                "Based on `listing.title`, `listing.description` and `listing.condition`, is the item sold as "
                "functional and working?"
            ),
            criteria={
                "true": "Sold as tested, working, functional, new or refurbished",
                "false": "Described as for parts, broken, untested, as-is with no returns, locked, damaged, or condition unknown",
            },
        ),
        "is_lot_or_single": Choice(instructions="What is being sold in `listing`?", criteria=dict(lot)),
        "seller_urgency": Score(
            instructions="How urgent is the seller of `listing` to sell, judged from the wording?",
            criteria=URGENCY_RUBRIC,
        ),
    }
    if with_photo:
        questions["photo_matches_claim"] = Noul(
            instructions=(
                "Does the photo at `listing.images[0]` show the actual physical hardware claimed in `listing.title` "
                "(a real photo of that model, not a stock image, a box, or a different or lower-tier model)?"
            )
        )
    return questions
