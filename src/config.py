"""Settings. Every threshold lives here so a run can be tuned without code changes."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path


def _dec(name: str, default: str) -> Decimal:
    return Decimal(os.environ.get(name, default))


@dataclass(frozen=True)
class Settings:
    # Hard execution trigger
    min_matches_known_sku: float = 0.94
    min_sku_confidence: float = 0.90
    min_working: float = 0.92
    min_photo: float = 0.90
    min_net_profit_usd: Decimal = Decimal("150")
    min_roi_pct: Decimal = Decimal("0.35")
    # Coarse screen
    min_coarse_noul: float = 0.50
    # Money
    platform_fee_rate: Decimal = field(default_factory=lambda: _dec("AG_PLATFORM_FEE_RATE", "0.136"))
    tax_rate: Decimal = field(default_factory=lambda: _dec("AG_TAX_RATE", "0.08"))
    # Fair market value rules
    min_comps: int = 5
    max_comp_age_days: int = 30
    max_seeded_over_ask: Decimal = Decimal("0.25")
    allow_ask_proxy: bool = False
    ask_proxy_haircut: Decimal = Decimal("0.80")  # asks are not sales
    # Features
    photo_checks: bool = False
    model: str = field(default_factory=lambda: os.environ.get("AG_JEV_MODEL", "jev-latest"))
    # Loop
    cycle_seconds: int = 120
    recheck_seconds: int = 300
    recheck_hours: int = 24
    search_limit: int = 50
    # Paths
    db_path: Path = field(default_factory=lambda: Path(os.environ.get("AG_DB", "arbitrage_gate.sqlite3")))
    skus_path: Path = Path("data/skus.yaml")
    comps_path: Path = Path("data/fmv_catalog.csv")
    report_path: Path = Path("PROOF_REPORT.md")
