"""Fixture playback backend: replays recorded or hand-written answers keyed by item id."""

from __future__ import annotations

import json
from pathlib import Path

from src.schemas import CatalogSku, Evaluation, Listing


class FixtureEvaluator:
    def __init__(self, answers: dict[str, dict]) -> None:
        self._answers = answers
        self.coarse_calls: list[str] = []
        self.evaluate_calls: list[str] = []

    @classmethod
    def from_dir(cls, directory: Path) -> "FixtureEvaluator":
        answers = {}
        for path in sorted(directory.glob("*.json")):
            data = json.loads(path.read_text())
            answers[data["listing"]["item_id"]] = data
        return cls(answers)

    async def coarse(self, listing: Listing, candidates: list[CatalogSku]) -> float:
        self.coarse_calls.append(listing.item_id)
        return float(self._answers[listing.item_id].get("coarse") or 0.0)

    async def evaluate(self, listing: Listing, candidates: list[CatalogSku]) -> Evaluation:
        self.evaluate_calls.append(listing.item_id)
        return Evaluation(**self._answers[listing.item_id]["evaluation"])
