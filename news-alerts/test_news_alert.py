"""Tests for news_alert.py. No network, no API key.

Run from the repo root: `uv run pytest news-alerts`
"""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

import news_alert as na

RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
<item><title>RBI hikes repo rate by 50bps</title>
<link>http://x/1</link><guid>g1</guid>
<pubDate>Thu, 09 Jul 2026 10:00:00 +0530</pubDate></item>
<item><title></title><link>http://x/empty</link></item>
</channel></rss>"""

ALERTABLE = {
    "relevant": True,
    "confidence": "high",
    "direction": "down",
    "symbols": ["GOLD"],
    "reason": "hawkish Fed pressures non-yielding assets",
}


class FakeBlock:
    type = "text"

    def __init__(self, text):
        self.text = text


class FakeResp:
    stop_reason = "end_turn"

    def __init__(self, items):
        self.content = [FakeBlock(json.dumps({"items": items}))]


class FakeMessages:
    def __init__(self, relevant=lambda i: i % 2 == 0):
        self.calls = []
        self.relevant = relevant

    def create(self, **kw):
        self.calls.append(kw)
        ids = [x["id"] for x in json.loads(kw["messages"][0]["content"])]
        return FakeResp(
            [
                {
                    "id": i,
                    "relevant": self.relevant(i),
                    "symbols": ["RELIANCE"],
                    "direction": "up",
                    "confidence": "high",
                    "reason": "r",
                }
                for i in ids
            ]
        )


class FakeClient:
    def __init__(self, **kw):
        self.messages = FakeMessages(**kw)


@pytest.fixture
def state_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(na, "SEEN_PATH", tmp_path / "seen_state.json")
    monkeypatch.setattr(na, "HISTORY_PATH", tmp_path / "news_history.jsonl")
    return tmp_path


def test_fetch_entries_drops_empty_titles(monkeypatch):
    calls = []

    def fake_get(url, headers, timeout):
        calls.append(url)
        return SimpleNamespace(content=RSS, raise_for_status=lambda: None)

    monkeypatch.setattr(na.requests, "get", fake_get)
    entries = na.fetch_entries("test", "http://feed")
    assert calls == ["http://feed"]
    assert len(entries) == 1
    e = entries[0]
    assert e["guid"] == "g1" and e["source"] == "test"
    assert e["published"] == datetime(2026, 7, 9, 4, 30, tzinfo=UTC)


def test_classify_batches_and_keeps_global_ids():
    fake = FakeClient()
    many = [{"title": f"h{i}", "source": "s"} for i in range(na.BATCH_SIZE + 5)]
    res = na.classify(fake, "sys", many)
    assert len(fake.messages.calls) == 2, "must chunk into 2 batches"
    assert len(res) == len(many), "every headline must get a result"
    assert res[na.BATCH_SIZE + 1]["id"] == na.BATCH_SIZE + 1, "ids are global, not per batch"


def test_classify_skips_truncated_batches():
    fake = FakeClient()
    fake.messages.create = lambda **kw: SimpleNamespace(stop_reason="max_tokens", content=[])
    assert na.classify(fake, "sys", [{"title": "h", "source": "s"}]) == {}


@pytest.mark.parametrize(
    "override",
    [
        {"confidence": "medium"},
        {"direction": "unclear"},
        {"symbols": []},
        {"relevant": False},
    ],
)
def test_is_alertable_rejects(override):
    assert na.is_alertable(ALERTABLE)
    assert not na.is_alertable({**ALERTABLE, **override})


def test_is_alertable_rejects_missing_result():
    assert not na.is_alertable(None)


def test_format_alert_shape():
    entry = {
        "title": "Fed hawkish, dollar up",
        "link": "http://x",
        "source": "MC-economy",
        "published": datetime(2026, 7, 9, 4, 30, tzinfo=UTC),
    }
    msg = na.format_alert(entry, ALERTABLE)
    assert msg.startswith("📰 News — Fed hawkish")
    assert "Alert — Sell GOLD" in msg
    assert "10:00 IST" in msg  # 04:30 UTC -> 10:00 IST


def test_save_seen_prunes_old_guids(state_dir):
    now = datetime.now(UTC)
    seen = {
        "fresh": now.isoformat(),
        "stale": (now - timedelta(days=na.SEEN_RETENTION_DAYS + 1)).isoformat(),
    }
    kept = na.save_seen(seen)
    assert set(kept) == {"fresh"}
    assert na.load_seen() == kept


def test_fetch_nse_filings_filters_universe_and_noise(monkeypatch):
    rows = [
        {
            "symbol": "TCS",
            "desc": "Outcome of Board Meeting",
            "seq_id": 1,
            "an_dt": "09-Jul-2026 10:00:00",
            "attchmntText": "Q1 results",
            "attchmntFile": "f1",
        },
        {"symbol": "TCS", "desc": "Trading Window", "seq_id": 2, "an_dt": "09-Jul-2026 10:00:00"},
        {"symbol": "NOTINUNI", "desc": "Acquisition", "seq_id": 3, "an_dt": "x"},
        {"symbol": "INFY", "desc": "Acquisition", "seq_id": 4, "an_dt": "bad date"},
    ]

    class FakeSession:
        def __init__(self, impersonate):
            assert impersonate == "chrome"

        def get(self, url, headers=None, timeout=None):
            return SimpleNamespace(raise_for_status=lambda: None, json=lambda: rows)

    import curl_cffi.requests

    monkeypatch.setattr(curl_cffi.requests, "Session", FakeSession)
    monkeypatch.setattr(na, "_nse_session", None)
    out = na.fetch_nse_filings({"TCS", "INFY"})
    assert [e["guid"] for e in out] == ["nse-1", "nse-4"]
    assert out[0]["published"] == datetime(2026, 7, 9, 4, 30, tzinfo=UTC)
    assert out[1]["published"] is None
    assert out[0]["title"].startswith("TCS: Outcome of Board Meeting")


def test_run_cycle_logs_everything_and_alerts_only_high_confidence(state_dir, monkeypatch):
    now = datetime.now(UTC)
    entries = [
        {"guid": f"g{i}", "title": f"headline {i}", "link": "", "published": now, "source": "s"}
        for i in range(4)
    ]
    stale = {
        "guid": "old",
        "title": "old",
        "link": "",
        "source": "s",
        "published": now - timedelta(minutes=na.MAX_AGE_MIN + 5),
    }
    monkeypatch.setattr(na, "FAST_LANE_ENABLED", False)
    monkeypatch.setattr(na, "FEEDS", {"s": "http://feed"})
    monkeypatch.setattr(na, "fetch_entries", lambda name, url: entries + [stale])
    sent = []
    monkeypatch.setattr(na, "send_telegram", lambda cfg, text: sent.append(text) or True)

    na.run_cycle(FakeClient(), "sys", {}, {"RELIANCE"})

    history = [json.loads(x) for x in na.HISTORY_PATH.read_text().splitlines()]
    assert [h["title"] for h in history] == [e["title"] for e in entries]
    assert [h["alerted"] for h in history] == [True, False, True, False]
    assert len(sent) == 2
    # a second cycle sees nothing new: every guid, stale included, is in seen_state
    sent.clear()
    na.run_cycle(FakeClient(), "sys", {}, {"RELIANCE"})
    assert sent == []
    assert len(na.HISTORY_PATH.read_text().splitlines()) == 4


def test_run_cycle_caps_telegram_flood(state_dir, monkeypatch):
    now = datetime.now(UTC)
    n = na.MAX_ALERTS_PER_CYCLE + 3
    entries = [
        {"guid": f"g{i}", "title": f"h{i}", "link": "", "published": now, "source": "s"}
        for i in range(n)
    ]
    monkeypatch.setattr(na, "FAST_LANE_ENABLED", False)
    monkeypatch.setattr(na, "FEEDS", {"s": "http://feed"})
    monkeypatch.setattr(na, "fetch_entries", lambda name, url: entries)
    sent = []
    monkeypatch.setattr(na, "send_telegram", lambda cfg, text: sent.append(text) or True)

    na.run_cycle(FakeClient(relevant=lambda i: True), "sys", {}, set())
    assert len(sent) == na.MAX_ALERTS_PER_CYCLE + 1
    assert sent[-1].startswith("…and 3 more alerts")


def test_send_telegram_posts_to_bot_api(monkeypatch):
    posted = {}

    def fake_post(url, json, timeout):
        posted.update(url=url, body=json)
        return SimpleNamespace(ok=True)

    monkeypatch.setattr(na.requests, "post", fake_post)
    assert na.send_telegram({"telegram_bot_token": "T", "telegram_chat_id": 7}, "hi")
    assert posted["url"] == "https://api.telegram.org/botT/sendMessage"
    assert posted["body"]["chat_id"] == 7 and posted["body"]["text"] == "hi"


class RawResp:
    stop_reason = "end_turn"

    def __init__(self, text):
        self.content = [FakeBlock(text)]


def raw_client(text):
    return SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: RawResp(text)))


def test_classify_drops_malformed_items_and_keeps_the_rest(caplog):
    good = {
        "id": 0,
        "relevant": True,
        "symbols": ["TCS"],
        "direction": "up",
        "confidence": "high",
        "reason": "order win",
    }
    missing = {"id": 1, "relevant": True, "symbols": ["INFY"], "direction": "up"}
    wrong = {**good, "id": 2, "direction": "sideways"}
    res = na.classify(
        raw_client(json.dumps({"items": [good, missing, wrong]})),
        "sys",
        [{"title": f"h{i}", "source": "s"} for i in range(3)],
    )
    assert list(res) == [0] and res[0] == good
    assert caplog.text.count("dropping malformed classification") == 2


def test_classify_skips_an_unparseable_batch(caplog):
    res = na.classify(raw_client("not json"), "sys", [{"title": "h", "source": "s"}])
    assert res == {} and "unparseable classification" in caplog.text


def test_run_cycle_survives_a_malformed_item(state_dir, monkeypatch):
    # Before validation, one item missing "confidence" raised KeyError inside
    # run_cycle after seen_state was saved, so every headline in the cycle was
    # marked seen but never written to history.
    now = datetime.now(UTC)
    entries = [
        {"guid": f"g{i}", "title": f"h{i}", "link": "", "published": now, "source": "s"}
        for i in range(2)
    ]
    good = {
        "id": 0,
        "relevant": True,
        "symbols": ["TCS"],
        "direction": "up",
        "confidence": "high",
        "reason": "r",
    }
    bad = {"id": 1, "relevant": True, "symbols": ["TCS"], "direction": "up", "reason": "r"}
    monkeypatch.setattr(na, "FAST_LANE_ENABLED", False)
    monkeypatch.setattr(na, "FEEDS", {"s": "http://feed"})
    monkeypatch.setattr(na, "fetch_entries", lambda name, url: entries)
    sent = []
    monkeypatch.setattr(na, "send_telegram", lambda cfg, text: sent.append(text) or True)

    na.run_cycle(raw_client(json.dumps({"items": [good, bad]})), "sys", {}, {"TCS"})

    history = [json.loads(x) for x in na.HISTORY_PATH.read_text().splitlines()]
    assert [h["title"] for h in history] == ["h0", "h1"]
    assert [h["alerted"] for h in history] == [True, False]
    assert history[1]["relevant"] is None  # unclassified, recorded as such
    assert len(sent) == 1
