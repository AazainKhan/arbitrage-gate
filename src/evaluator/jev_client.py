"""Live Jev backend (TypeSafe System One) with optional recording of answers to fixtures."""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

import httpx

from src.evaluator.questions import build_questions, build_state, coarse_question
from src.schemas import CatalogSku, Evaluation, Listing

IMAGES_HEADER = {"TypeSafe-Danger-Zone-Images": "true"}
LOT_KINDS = {"single_unit", "multi_unit_lot", "accessory_trap"}


def evaluation_from_answers(answers: dict[str, Any]) -> Evaluation:
    """Map System One answers to an Evaluation. A missing or malformed answer becomes None."""

    def attr(name: str, field: str) -> Any:
        return getattr(answers.get(name), field, None)

    lot = attr("is_lot_or_single", "choice")
    return Evaluation(
        matches_known_sku=attr("matches_known_sku", "noul"),
        identified_sku=attr("identified_sku", "choice"),
        identified_sku_confidence=attr("identified_sku", "confidence"),
        is_working_condition=attr("is_working_condition", "noul"),
        lot_kind=lot if lot in LOT_KINDS else None,
        lot_confidence=attr("is_lot_or_single", "confidence"),
        seller_urgency=attr("seller_urgency", "score"),
        photo_matches_claim=attr("photo_matches_claim", "noul"),
    )


class JevEvaluator:
    def __init__(self, client: Any, *, model: str = "jev-latest", photo_checks: bool = False,
                 record_dir: Path | None = None, rng: random.Random | None = None,
                 http: httpx.AsyncClient | None = None) -> None:
        self._client = client
        self._model = model
        self._photo_checks = photo_checks
        self._record_dir = record_dir
        self._rng = rng or random.Random()
        self._http = http

    async def coarse(self, listing: Listing, candidates: list[CatalogSku]) -> float:
        state = build_state(listing, candidates, self._rng)
        response = await self._client.system_one(state=state, questions=coarse_question(), model=self._model)
        value = getattr(response.answers.get("coarse_match"), "noul", None)
        self._record(listing, "coarse", value)
        return float(value) if value is not None else 0.0

    async def evaluate(self, listing: Listing, candidates: list[CatalogSku]) -> Evaluation:
        state = build_state(listing, candidates, self._rng)
        image = await self._load_image(listing) if self._photo_checks else None
        if image is not None:
            state["listing"]["images"] = [image]
        questions = build_questions(candidates, self._rng, with_photo=image is not None)
        response = await self._client.system_one(
            state=state, questions=questions, model=self._model,
            extra_headers=IMAGES_HEADER if image is not None else None,
        )
        evaluation = evaluation_from_answers(response.answers)
        self._record(listing, "evaluation", evaluation.model_dump())
        return evaluation

    async def _load_image(self, listing: Listing) -> Any:
        if not listing.image_urls or self._http is None:
            return None
        from typesafe_sdk import Image

        try:
            reply = await self._http.get(listing.image_urls[0], timeout=15)
            reply.raise_for_status()
        except httpx.HTTPError:
            return None
        return Image(reply.content)

    def _record(self, listing: Listing, key: str, value: Any) -> None:
        if self._record_dir is None:
            return
        self._record_dir.mkdir(parents=True, exist_ok=True)
        path = self._record_dir / f"{listing.item_id.replace('|', '_')}.json"
        data = json.loads(path.read_text()) if path.exists() else {"listing": listing.model_dump(mode="json")}
        data[key] = value
        path.write_text(json.dumps(data, indent=2, default=str))
