"""Tests for alert-system/server.py: signal feed, scan step, health and HTTP.

The Alice Blue client is replaced by fakes, so nothing reaches the broker and
nothing can place an order (the client only reads candles in the first place).

Run from the repo root: `uv run pytest alert-system`
"""

import json
import socketserver
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import aliceblue

SERVER = Path(__file__).with_name("server.py")


@pytest.fixture
def srv(load_module, tmp_path, monkeypatch):
    mod = load_module(f"alert_server_{id(tmp_path)}", SERVER)
    monkeypatch.setattr(mod, "HISTORY_FILE", tmp_path / "signals_history.jsonl")
    monkeypatch.setattr(aliceblue, "HERE", tmp_path)
    monkeypatch.setattr(aliceblue, "SESSION_FILE", tmp_path / "session.json")
    for var in ("ALICE_USER_ID", "ALICE_APP_CODE", "ALICE_API_SECRET"):
        monkeypatch.delenv(var, raising=False)
    return mod


def flip(epoch, t, pending=False):
    return {"epoch": epoch, "time": t, "side": "BUY", "pending": pending}


def test_merge_signals_logs_each_settled_flip_once(srv):
    now = time.time()
    srv._merge_signals("TCS", 15, [flip(now, "a"), flip(now, "b", pending=True)])
    srv._merge_signals("TCS", 15, [flip(now, "a"), flip(now, "b")])
    lines = [json.loads(x) for x in srv.HISTORY_FILE.read_text().splitlines()]
    assert [(e["symbol"], e["tf"], e["time"]) for e in lines] == [
        ("TCS", 15, "a"),
        ("TCS", 15, "b"),
    ]
    assert set(srv.SIGNALS) == {"TCS|15|a", "TCS|15|b"}


def test_merge_signals_drops_flips_older_than_retention(srv):
    old = time.time() - (srv.SIGNAL_DAYS + 1) * 86400
    srv._merge_signals("TCS", 15, [flip(old, "old")])
    assert srv.SIGNALS == {}
    assert not srv.HISTORY_FILE.exists()


def test_logged_keys_survive_restart(srv):
    srv.HISTORY_FILE.write_text(
        json.dumps({"symbol": "TCS", "tf": 15, "time": "a"}) + "\nnot json\n"
    )
    srv._load_logged_keys()
    srv._merge_signals("TCS", 15, [flip(time.time(), "a")])
    assert len(srv.HISTORY_FILE.read_text().splitlines()) == 2  # nothing re-appended


def trending_1m(n=900):
    idx = pd.date_range("2026-07-01 09:15", periods=n, freq="1min", tz="Asia/Kolkata")
    close = 100 + np.cumsum(np.full(n, 0.05))
    return pd.DataFrame(
        {
            "datetime": idx,
            "open": close - 0.02,
            "high": close + 0.05,
            "low": close - 0.05,
            "close": close,
            "volume": np.full(n, 1000.0),
        }
    )


def test_scan_symbol_scores_every_timeframe(srv, monkeypatch):
    monkeypatch.setattr(srv, "fetch_1m", lambda token, exch: trending_1m())
    res = srv.scan_symbol("TCS", 11536, "NSE")
    assert res["symbol"] == "TCS"
    assert set(res["tf"]) == {str(m) for m in srv.TIMEFRAMES}
    for result in res["tf"].values():
        assert result["signal"] in {"BUY", "SELL", "NEUTRAL", "NODATA"}


def test_scan_symbol_propagates_auth_error(srv, monkeypatch):
    def expired(token, exch):
        raise srv.AuthError("session expired (401)")

    monkeypatch.setattr(srv, "fetch_1m", expired)
    with pytest.raises(srv.AuthError):
        srv.scan_symbol("TCS", 1, "NSE")


def test_health_reflects_login_and_errors(srv):
    assert srv.health()["status"] == "needs_login"
    srv._set_state(needsLogin=False, connected=True, updated=time.time())
    assert srv.health()["status"] == "ok"
    srv._set_state(error="universe: boom")
    h = srv.health()
    assert h["status"] == "degraded" and h["error"] == "universe: boom"


def test_scan_loop_stops_without_credentials(srv):
    srv.scan_loop()  # returns immediately instead of polling the broker
    assert "missing app_code" in srv.STATE["error"]


@pytest.fixture
def served(srv):
    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _get(url):
    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(url, timeout=5) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def test_http_json_feeds_and_health(srv, served):
    srv.SNAPSHOT["TCS"] = {"symbol": "TCS", "tf": {}}
    srv._merge_signals("TCS", 15, [flip(time.time(), "a")])
    code, _, body = _get(served + "/api/alerts")
    assert code == 200 and json.loads(body)["rows"] == [{"symbol": "TCS", "tf": {}}]
    code, _, body = _get(served + "/api/supertrend")
    assert code == 200 and json.loads(body)["signals"][0]["symbol"] == "TCS"
    code, _, body = _get(served + "/healthz")
    assert code == 200 and json.loads(body)["service"] == "alert-system"


def test_http_login_redirects_to_broker(srv, served):
    (aliceblue.HERE / "config.json").write_text(json.dumps({"app_code": "APPX"}))
    code, headers, _ = _get(served + "/login")
    assert code == 302 and headers["Location"] == aliceblue.LOGIN_BASE + "APPX"


def test_http_oauth_rejects_malformed_params(srv, served, monkeypatch):
    def must_not_run(*a):
        raise AssertionError("exchange_authcode called with a malformed code")

    monkeypatch.setattr(srv, "exchange_authcode", must_not_run)
    code, _, body = _get(served + "/?authCode=%3Cscript%3E&userId=U1")
    assert code == 400 and b"malformed" in body


def test_http_oauth_escapes_broker_errors(srv, served, monkeypatch):
    def fail(uid, code):
        raise RuntimeError("<img src=x onerror=alert(1)>")

    monkeypatch.setattr(srv, "exchange_authcode", fail)
    code, _, body = _get(served + "/?authCode=ABC123&userId=U1")
    assert code == 400
    assert b"<img" not in body and b"&lt;img" in body


def test_http_oauth_success_saves_session(srv, served, monkeypatch):
    saved = []
    monkeypatch.setattr(srv, "exchange_authcode", lambda uid, code: f"TOKEN-{uid}-{code}")
    monkeypatch.setattr(srv, "save_session", lambda token, uid: saved.append((token, uid)))
    code, _, body = _get(served + "/?authCode=ABC123&userId=U1")
    assert code == 200 and b"Logged in" in body
    assert saved == [("TOKEN-U1-ABC123", "U1")]


def test_http_serves_dashboard_pages(srv, served):
    for path in ("/", "/supertrend", "/supertrend/clean", "/calendar"):
        code, headers, body = _get(served + path)
        assert code == 200 and b"<html" in body.lower(), path


def test_history_write_failure_is_logged_as_an_error(srv, tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(srv, "HISTORY_FILE", tmp_path)  # a directory: open("a") fails
    srv._append_history([{"symbol": "TCS"}])
    rec = [r for r in caplog.records if "history write failed" in r.getMessage()]
    assert rec and rec[0].levelname == "ERROR" and rec[0].exc_info


def test_scan_loop_keeps_last_good_row_when_one_symbol_fails(srv, monkeypatch):
    monkeypatch.setattr(srv, "load_credentials", lambda: ("U", "APP", "SECRET"))
    monkeypatch.setattr(srv, "load_cached_session", lambda: True)
    monkeypatch.setattr(srv, "login_url", lambda: "")
    srv._have_session.set()
    monkeypatch.setattr(srv, "build_universe", lambda: [("TCS", 1, "NSE"), ("INFY", 2, "NSE")])
    srv.SNAPSHOT["INFY"] = {"symbol": "INFY", "tf": {"15": {"signal": "BUY"}}}

    def scan(sym, token, exch):
        if sym == "INFY":
            raise ValueError("bad candle payload")
        return {"symbol": sym, "ts": 1.0, "tf": {}}

    class Done(Exception):
        pass

    def stop(_):
        raise Done

    monkeypatch.setattr(srv, "scan_symbol", scan)
    monkeypatch.setattr(srv.time, "sleep", stop)  # end after the first full cycle
    with pytest.raises(Done):
        srv.scan_loop()
    srv._have_session.clear()
    assert srv.SNAPSHOT["TCS"]["tf"] == {}
    assert srv.SNAPSHOT["INFY"]["tf"] == {"15": {"signal": "BUY"}}
    assert srv.SNAPSHOT["INFY"]["err"] == "bad candle payload"
    assert srv.STATE["scanned"] == 2


def test_scan_loop_drops_to_login_on_expired_session(srv, monkeypatch):
    monkeypatch.setattr(srv, "load_credentials", lambda: ("U", "APP", "SECRET"))
    monkeypatch.setattr(srv, "load_cached_session", lambda: True)
    monkeypatch.setattr(srv, "login_url", lambda: "https://login")
    srv._have_session.set()
    monkeypatch.setattr(srv, "build_universe", lambda: [("TCS", 1, "NSE")])

    def expired(*a):
        raise srv.AuthError("session expired (401)")

    cleared = []
    monkeypatch.setattr(srv, "scan_symbol", expired)
    monkeypatch.setattr(
        srv, "clear_session", lambda: (cleared.append(1), srv._have_session.clear())
    )

    class Done(Exception):
        pass

    def wait(timeout):
        raise Done

    monkeypatch.setattr(srv._have_session, "wait", wait)
    with pytest.raises(Done):
        srv.scan_loop()
    assert cleared and srv.STATE["needsLogin"] is True and "log in again" in srv.STATE["error"]


def test_every_response_carries_a_request_id(served):
    """common.logging_setup binds one id per request and echoes it back."""
    req = urllib.request.Request(served + "/healthz", headers={"X-Request-ID": "probe-7"})
    with urllib.request.urlopen(req, timeout=5) as r:
        assert r.headers["X-Request-ID"] == "probe-7"
    with urllib.request.urlopen(served + "/healthz", timeout=5) as r:
        rid = r.headers["X-Request-ID"]
    assert rid and rid != "probe-7" and len(rid) == 16
