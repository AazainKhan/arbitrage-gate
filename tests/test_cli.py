import pytest

from src import cli


def test_demo_prints_report(capsys):
    cli.main(["demo"])
    out = capsys.readouterr().out
    assert "PAPER HIT  cisco-c9300-48p" in out and "# Arbitrage-Gate proof report" in out


def test_live_prove_without_keys_exits_with_clear_message(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for name in ("TYPESAFE_API_KEY", "EBAY_CLIENT_ID", "EBAY_CLIENT_SECRET"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(SystemExit) as error:
        cli.main(["live-prove", "--hours", "0.01"])
    assert "TYPESAFE_API_KEY" in str(error.value)
