from datetime import date
from decimal import Decimal
from pathlib import Path

from src.catalog import append_comp, comp_stats, load_comps, load_skus, percentile
from src.schemas import Comp

D = Decimal


def test_percentile_interpolates():
    assert percentile([D(100), D(200), D(300), D(400), D(500)], D("0.25")) == D("200.00")
    assert percentile([D(100), D(200)], D("0.25")) == D("125.00")
    assert percentile([], D("0.25")) is None


def test_comp_stats_ignores_old_and_other_skus():
    today = date(2026, 12, 5)
    comps = [Comp(sku="a", sold_price=D(p), sold_date=d, source="t") for p, d in
             [(100, date(2026, 12, 1)), (200, date(2026, 11, 20)), (999, date(2026, 10, 1))]]
    comps.append(Comp(sku="b", sold_price=D(5), sold_date=today, source="t"))
    s = comp_stats("a", comps, today, 30)
    assert (s.count, s.p25, s.newest) == (2, D("125.00"), date(2026, 12, 1))
    assert comp_stats("zzz", comps, today, 30).p25 is None


def test_append_and_load_roundtrip(tmp_path):
    path = tmp_path / "c.csv"
    append_comp(path, Comp(sku="a", sold_price=D("12.50"), sold_date=date(2026, 12, 1), source="x, y"))
    append_comp(path, Comp(sku="a", sold_price=D("13"), sold_date=date(2026, 12, 2), source="z"))
    assert [c.sold_price for c in load_comps(path)] == [D("12.50"), D("13")]


def test_shipped_sku_list_has_20_unique_skus():
    assert len(load_skus(Path("data/skus.yaml"))) == 20
