"""Tests for buildup-scanner/server.py. Every NSE call is faked.

Run from the repo root: `uv run pytest buildup-scanner`
"""

import json
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest

SERVER = Path(__file__).with_name("server.py")
BHAV_CSV = (
    "SYMBOL, SERIES, CLOSE_PRICE, DELIV_PER\n"
    "RELIANCE, EQ, 2500.00, 40\n"
    "RELIANCE, BE, 1.00, 0\n"
    "TCS, EQ, 4000.50, 55\n"
    "BADROW, EQ, -, 0\n"
) + "x" * 1000  # real bhavcopies are far over the 1000-byte sanity floor


@pytest.fixture
def bus(load_module, tmp_path, monkeypatch):
    mod = load_module(f"buildup_server_{id(tmp_path)}", SERVER)
    monkeypatch.setattr(mod, "HIST_DIR", tmp_path / "history")
    monkeypatch.setattr(mod, "MIN_INTERVAL", 0.0)
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    return mod


@pytest.mark.parametrize(
    "spot,oi,want",
    [
        (1.0, 5.0, "Long Buildup"),
        (-1.0, 5.0, "Short Buildup"),
        (-1.0, -5.0, "Long Unwinding"),
        (1.0, -5.0, "Short Covering"),
        (0.0, 5.0, ""),
        (None, 5.0, ""),
        (1.0, None, ""),
    ],
)
def test_classify_quadrants(bus, spot, oi, want):
    assert bus.classify(spot, oi) == want


def test_build_rows_derives_spot_change_from_prev_close(bus):
    rows = bus.build_rows(
        {"RELIANCE": 2500.0},
        [
            {"symbol": "RELIANCE", "underlyingValue": 2550.0, "changeInOI": 10, "volume": 7},
            {"symbol": "NEWLIST", "underlyingValue": 100.0, "changeInOI": -3},
        ],
    )
    rel, new = rows
    assert rel["spotChg"] == 2.0 and rel["signal"] == "Long Buildup" and rel["volume"] == 7
    assert new["prevClose"] is None and new["spotChg"] is None and new["signal"] == ""


def _series(bus, sym, spots, oi=100, vol_step=10, last_vol_step=40):
    vols, v = [], 0
    for i in range(len(spots)):
        v += last_vol_step if i >= len(spots) - bus.REV_TURN else vol_step
        vols.append(v)
    bus.SERIES[sym] = [{"ts": i, "spot": s, "vol": vols[i], "oi": oi} for i, s in enumerate(spots)]


def test_reversal_buy_after_dip_and_recovery(bus):
    spots = [100, 99, 98, 97, 96, 96.5, 97, 98, 99, 101, 102]
    _series(bus, "X", spots)
    sig, stars = bus.compute_reversal("X")
    assert sig == "BUY"
    assert stars == 3  # closed above open and recovered >= 2x REV_MOVE


def test_reversal_sell_after_pop_and_rollover(bus):
    spots = [100, 101, 102, 103, 104, 103.5, 103, 102, 101, 99, 98]
    _series(bus, "Y", spots)
    assert bus.compute_reversal("Y")[0] == "SELL"


def test_reversal_needs_oi_and_volume_confirmation(bus):
    spots = [100, 99, 98, 97, 96, 96.5, 97, 98, 99, 101, 102]
    _series(bus, "NOOI", spots, oi=-5)
    _series(bus, "NOVOL", spots, last_vol_step=10)
    _series(bus, "SHORT", spots[:5])
    assert bus.compute_reversal("NOOI") == ("", 0)
    assert bus.compute_reversal("NOVOL") == ("", 0)
    assert bus.compute_reversal("SHORT") == ("", 0)


class FakeSession:
    """Answers the cookie-priming pages with 200 and API calls from `statuses`."""

    def __init__(self, statuses, prime_urls):
        self.statuses = list(statuses)
        self.prime_urls = set(prime_urls)
        self.calls = []

    def get(self, url, headers=None, timeout=None):
        self.calls.append(url)
        if url in self.prime_urls:
            return SimpleNamespace(status_code=200)
        code = self.statuses.pop(0)

        def raise_for_status():
            if code >= 400:
                raise RuntimeError(code)

        return SimpleNamespace(
            status_code=code, content=b'{"ok": 1}', raise_for_status=raise_for_status
        )


def test_nse_get_reprimes_on_403_then_succeeds(bus, monkeypatch):
    sess = FakeSession([403, 200], [bus.HOME, bus.OC_REF])
    monkeypatch.setattr(bus, "_session", sess)
    monkeypatch.setattr(bus, "_primed", False)
    assert bus.nse_get("https://www.nseindia.com/api/x") == b'{"ok": 1}'
    # primed, 403, re-primed, 200
    assert sess.calls == [bus.HOME, bus.OC_REF, "https://www.nseindia.com/api/x"] * 2


def test_nse_get_gives_up_after_three_blocks(bus, monkeypatch):
    monkeypatch.setattr(bus, "_session", FakeSession([403, 401, 403], [bus.HOME, bus.OC_REF]))
    with pytest.raises(RuntimeError, match="after retries"):
        bus.nse_get("https://www.nseindia.com/api/x")


def test_load_prev_close_walks_back_to_latest_bhavcopy(bus, monkeypatch):
    calls = []

    def fake_get(url, referer=None, accept=None):
        calls.append(url)
        if len(calls) == 1:
            raise RuntimeError("holiday, 404")
        if len(calls) == 2:
            return b"tiny"  # truncated download
        return BHAV_CSV.encode()

    monkeypatch.setattr(bus, "nse_get", fake_get)
    prev, asof = bus.load_prev_close()
    assert prev == {"RELIANCE": 2500.0, "TCS": 4000.5}
    assert len(calls) == 3
    # cached for the rest of the day
    assert bus.load_prev_close() == (prev, asof)
    assert len(calls) == 3


def test_fetch_oi_spurts_drops_indices(bus, monkeypatch):
    payload = {"data": [{"symbol": "NIFTY"}, {"symbol": "TCS"}, {"symbol": ""}]}
    monkeypatch.setattr(bus, "nse_get", lambda url, referer=None: json.dumps(payload).encode())
    assert [r["symbol"] for r in bus.fetch_oi_spurts()] == ["TCS"]


def test_history_round_trip_and_replay(bus):
    base = time.mktime(time.strptime("2026-07-03 10:00:00", "%Y-%m-%d %H:%M:%S"))
    row = {"symbol": "TCS", "spotChg": 1.0, "spot": 1, "volume": 2, "oiChg": 3, "signal": "x"}
    bus.record_history(base, [row])
    bus.record_history(base + 1800, [{**row, "spot": 2}])
    bus.load_history("2026-07-03")
    assert len(bus.HISTORY) == 2

    snap, note = bus.history_at("10:15")
    assert snap["rows"][0]["spot"] == 1 and note is None
    snap, _ = bus.history_at("11:00")
    assert snap["rows"][0]["spot"] == 2
    snap, note = bus.history_at("09:00")
    assert snap["rows"][0]["spot"] == 1 and "before first" in note
    assert bus.history_at("nonsense") == (None, "bad time format")


def test_scan_once_publishes_snapshot_and_history(bus, monkeypatch):
    monkeypatch.setattr(bus, "load_prev_close", lambda: ({"TCS": 100.0}, "2026-07-02"))
    monkeypatch.setattr(
        bus,
        "fetch_oi_spurts",
        lambda: [
            {"symbol": "TCS", "underlyingValue": 99.0, "changeInOI": 5, "volume": 1},
            {"symbol": "INFY", "underlyingValue": 10.0, "changeInOI": 1, "volume": 1},
        ],
    )
    rows = bus.scan_once(now=time.time())
    assert [r["symbol"] for r in rows] == ["INFY", "TCS"]
    assert bus.SNAPSHOT[1]["signal"] == "Short Buildup"
    assert bus.STATE["cycle"] == 1 and bus.STATE["prevAsOf"] == "2026-07-02"
    assert len(list(bus.HIST_DIR.glob("history-*.jsonl"))) == 1
    assert bus.health()["status"] == "ok"


@pytest.fixture
def served(bus):
    import socketserver

    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), bus.Handler)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def _get(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_http_scan_health_and_validation(bus, served):
    bus.SNAPSHOT[:] = [{"symbol": "TCS"}]
    code, body = _get(served + "/api/scan")
    assert code == 200 and json.loads(body)["rows"] == [{"symbol": "TCS"}]

    code, body = _get(served + "/api/scan?at=25:99")
    assert code == 400 and "HH:MM" in json.loads(body)["error"]

    code, body = _get(served + "/api/scan?at=10:30")
    assert code == 200 and json.loads(body)["meta"]["error"] == "no history recorded yet today"

    code, body = _get(served + "/healthz")
    h = json.loads(body)
    assert code == 200 and h["service"] == "buildup-scanner" and h["status"] == "degraded"

    code, body = _get(served + "/favicon.ico")
    assert code == 200 and body.startswith(b"<svg")
    code, body = _get(served + "/")
    assert code == 200 and b"<html" in body.lower()


def test_history_write_failure_is_logged(bus, tmp_path, monkeypatch, caplog):
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x")
    monkeypatch.setattr(bus, "HIST_DIR", blocker)
    bus.record_history(time.time(), [])
    rec = [r for r in caplog.records if "history write failed" in r.getMessage()]
    assert rec and rec[0].levelname == "ERROR"
    assert len(bus.HISTORY) == 1  # the in-memory replay still has the snapshot


def test_every_response_carries_a_request_id(served):
    """common.logging_setup binds one id per request and echoes it back."""
    req = urllib.request.Request(served + "/healthz", headers={"X-Request-ID": "probe-7"})
    with urllib.request.urlopen(req, timeout=5) as r:
        assert r.headers["X-Request-ID"] == "probe-7"
    with urllib.request.urlopen(served + "/healthz", timeout=5) as r:
        rid = r.headers["X-Request-ID"]
    assert rid and rid != "probe-7" and len(rid) == 16
