import json
from datetime import datetime, timezone

from src.dashboard import build_demo, export_static, state
from src.proof_harness.store import Store
from src.config import Settings

NOW = datetime(2026, 12, 5, 20, 0, tzinfo=timezone.utc)


def test_demo_replays_a_run_with_verified_and_proxy_hits():
    store, settings, comps = build_demo(now=NOW)
    d = state(store, settings, "demo", comps, now=NOW)
    assert d["summary"]["screened"] == 14 and d["summary"]["hits"] == 5
    assert {h["basis"] for h in d["hits"]} == {"seeded", "ask_proxy"}
    assert [h["verified"] for h in d["hits"]].count(None) == 3
    assert d["hits"][0]["detected_at"] > d["hits"][-1]["detected_at"]  # newest first
    assert {r["status"] for r in d["skus"]} == {"ready", "proxy", "needs_comps"}
    assert sum(f["count"] for f in d["funnel"]) == 14


def test_verdict_can_be_cleared():
    store, settings, comps = build_demo(now=NOW)
    hit = store.hits()[0]["item_id"]
    store.set_verified(hit, None)
    assert store.hits()[0]["verified"] is None


def test_empty_ledger_state(tmp_path):
    d = state(Store(":memory:"), Settings(), "live", [], now=NOW)
    assert d["hits"] == [] and d["summary"]["screened"] == 0 and len(d["skus"]) == 20


def test_static_export(tmp_path):
    export_static(tmp_path)
    assert (tmp_path / "index.html").exists()
    assert json.loads((tmp_path / "api" / "state").read_text())["readonly"] is True
