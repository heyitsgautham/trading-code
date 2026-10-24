"""Tests for news-alerts/calendar_events.py. NSE and Telegram are faked.

Run from the repo root: `uv run pytest news-alerts`
"""

import json
from datetime import date, timedelta

import pytest

import calendar_events as ce


@pytest.fixture
def base(tmp_path, monkeypatch):
    """A fake repo: news-alerts/ with macro events, backtest/ with a universe."""
    news = tmp_path / "news-alerts"
    news.mkdir()
    today = date.today()
    (news / "macro_events.json").write_text(
        json.dumps(
            {
                "events": [
                    {"date": (today + timedelta(days=1)).isoformat(), "name": "RBI policy"},
                    {"date": (today + timedelta(days=2)).isoformat(), "name": "CPI", "verify": 1},
                    {"date": (today + timedelta(days=90)).isoformat(), "name": "too far"},
                    {"date": (today - timedelta(days=1)).isoformat(), "name": "past"},
                ]
            }
        )
    )
    results = tmp_path / "backtest" / "results"
    results.mkdir(parents=True)
    (results / "liquid_universe.json").write_text(json.dumps(["TCS", "INFY"]))
    monkeypatch.setattr(ce, "BASE", news)
    return tmp_path


def nse_day(days_ahead):
    return (date.today() + timedelta(days=days_ahead)).strftime("%d-%b-%Y")


def test_upcoming_merges_universe_results_and_macro(base, monkeypatch):
    monkeypatch.setattr(
        ce,
        "fetch_corporate",
        lambda: [
            {"symbol": "TCS", "date": nse_day(1), "purpose": "Financial Results", "company": "TCS"},
            {"symbol": "NOTFNO", "date": nse_day(1), "purpose": "Financial Results"},
            {"symbol": "INFY", "date": "garbage"},
            {"symbol": "INFY", "date": nse_day(30)},
        ],
    )
    events = ce.upcoming(days=14)
    assert [(e["kind"], e["symbol"] or e["name"]) for e in events] == [
        ("macro", "RBI policy"),
        ("results", "TCS"),
        ("macro", "CPI [verify]"),
    ]
    tcs = events[1]
    assert tcs["liquid"] is True and tcs["company"] == "TCS"


def test_upcoming_without_any_universe_still_lists_macro(base, monkeypatch):
    (base / "backtest" / "results" / "liquid_universe.json").unlink()

    def must_not_call():
        raise AssertionError("no universe, so NSE must not be queried")

    monkeypatch.setattr(ce, "fetch_corporate", must_not_call)
    assert [e["name"] for e in ce.upcoming(days=14)] == ["RBI policy", "CPI [verify]"]


def test_fmt_groups_by_day():
    events = [
        {"date": "2026-07-09", "symbol": "TCS", "name": "Results"},
        {"date": "2026-07-09", "symbol": None, "name": "CPI"},
        {"date": "2026-07-10", "symbol": "INFY", "name": "Results"},
    ]
    text = ce.fmt(events)
    assert text.splitlines()[0] == "📅 Thu 09 Jul"
    assert "  MACRO          CPI" in text and text.count("📅") == 2


def test_send_telegram_skips_without_config(base, capsys, monkeypatch):
    import requests

    monkeypatch.setattr(requests, "post", lambda *a, **k: pytest.fail("must not post"))
    ce.send_telegram("hi")
    assert "not sent" in capsys.readouterr().out


def test_send_telegram_posts_with_config(base, monkeypatch, capsys):
    import requests

    (ce.BASE / "config.json").write_text(
        json.dumps({"telegram_bot_token": "T", "telegram_chat_id": 5})
    )
    sent = {}

    class Resp:
        status_code = 200

    def fake_post(url, json, timeout):
        sent.update(url=url, body=json)
        return Resp()

    monkeypatch.setattr(requests, "post", fake_post)
    ce.send_telegram("digest")
    assert sent == {
        "url": "https://api.telegram.org/botT/sendMessage",
        "body": {"chat_id": 5, "text": "digest"},
    }
