"""Tests for option-chain-dashboard/server.py. Every NSE call is faked.

Run from the repo root: `uv run pytest option-chain-dashboard`
"""

import json
import socketserver
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

SERVER = Path(__file__).with_name("server.py")


@pytest.fixture
def ocd(load_module, tmp_path):
    return load_module(f"ocd_server_{id(tmp_path)}", SERVER)


def test_cached_serves_fresh_then_cache_then_stale(ocd, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(ocd.time, "time", lambda: clock[0])
    calls = []

    def producer():
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("NSE 403")
        return {"n": len(calls)}

    assert ocd.cached("k", 2, producer) == ({"n": 1}, "fresh")
    clock[0] += 1
    assert ocd.cached("k", 2, producer) == ({"n": 1}, "cache")
    clock[0] += 5  # past the TTL, and the producer now fails
    assert ocd.cached("k", 2, producer) == ({"n": 1}, "stale")
    assert len(calls) == 2


def test_cached_raises_when_nothing_to_fall_back_on(ocd):
    def boom():
        raise RuntimeError("down")

    with pytest.raises(RuntimeError):
        ocd.cached("never-fetched", 2, boom)


def test_fetch_chain_resolves_nearest_expiry_and_api_type(ocd, monkeypatch):
    urls = []

    def fake_get(url, referer=None):
        urls.append(url)
        if "contract-info" in url:
            return json.dumps({"expiryDates": ["30-Dec-2025", "27-Jan-2026"]}).encode()
        return b'{"records": {}}'

    monkeypatch.setattr(ocd, "nse_get", fake_get)
    assert ocd.fetch_chain("NIFTY", "index") == {"records": {}}
    assert urls[-1].endswith("type=Indices&symbol=NIFTY&expiry=30-Dec-2025")
    ocd.fetch_chain("TCS", "equity", "27-Jan-2026")
    assert urls[-1].endswith("type=Equity&symbol=TCS&expiry=27-Jan-2026")
    assert len(urls) == 3  # explicit expiry skips the contract-info lookup


def test_fetch_symbols_splits_indices_from_stocks(ocd, monkeypatch):
    monkeypatch.setattr(
        ocd, "nse_get", lambda url, referer=None: json.dumps(["TCS", "NIFTY", "INFY"]).encode()
    )
    out = ocd.fetch_symbols()
    assert out["stocks"] == ["INFY", "TCS"]
    assert out["indices"] == ocd.INDICES


@pytest.mark.parametrize(
    "query,want",
    [
        ("symbol=nifty&type=index", ("NIFTY", "index", "")),
        ("symbol=M%26M&expiry=30-Dec-2025", ("M&M", "equity", "30-Dec-2025")),
        ("symbol=BAJAJ-AUTO&type=EQUITY", ("BAJAJ-AUTO", "equity", "")),
    ],
)
def test_parse_chain_query_accepts_nse_shapes(ocd, query, want):
    assert ocd.parse_chain_query(query) == want


@pytest.mark.parametrize(
    "query",
    [
        "",
        "symbol=NIFTY%26foo%3Dbar%3F",
        "symbol=TCS&type=futures",
        "symbol=TCS&expiry=2025-12-30",
        "symbol=" + "A" * 21,
    ],
)
def test_parse_chain_query_rejects_everything_else(ocd, query):
    with pytest.raises(ValueError):
        ocd.parse_chain_query(query)


@pytest.fixture
def served(ocd):
    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), ocd.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def _get(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_http_chain_tags_the_source(ocd, served, monkeypatch):
    monkeypatch.setattr(ocd, "fetch_chain", lambda s, k, e: {"records": {"sym": s, "kind": k}})
    code, body = _get(served + "/api/chain?symbol=TCS&type=equity&expiry=27-Jan-2026")
    assert code == 200
    assert body["records"] == {"sym": "TCS", "kind": "equity"} and body["_source"] == "fresh"
    code, body = _get(served + "/api/chain?symbol=TCS&type=equity&expiry=27-Jan-2026")
    assert body["_source"] == "cache"


def test_http_chain_falls_back_to_sample_when_nse_fails(ocd, served, monkeypatch):
    def down(s, k, e):
        raise RuntimeError("NSE 403 after retries")

    monkeypatch.setattr(ocd, "fetch_chain", down)
    code, body = _get(served + "/api/chain?symbol=NIFTY&type=index")
    assert code == 200 and body["_source"] == "sample"
    assert "NSE 403" in body["_note"] and body["records"]["data"]


def test_http_chain_rejects_bad_input_before_calling_nse(ocd, served, monkeypatch):
    def must_not_run(*a):
        raise AssertionError("fetch_chain called with invalid input")

    monkeypatch.setattr(ocd, "fetch_chain", must_not_run)
    code, body = _get(served + "/api/chain?symbol=TCS&type=crypto")
    assert code == 400 and "type" in body["error"]


def test_http_symbols_fallback_and_health(ocd, served, monkeypatch):
    def down():
        raise RuntimeError("down")

    monkeypatch.setattr(ocd, "fetch_symbols", down)
    code, body = _get(served + "/api/symbols")
    assert code == 200 and body["_source"] == "fallback" and "RELIANCE" in body["stocks"]

    code, body = _get(served + "/healthz")
    assert code == 200 and body["service"] == "option-chain-dashboard"
    assert body["status"] == "ok" and body["cachedKeys"] == 0


def test_every_response_carries_a_request_id(served):
    """common.logging_setup binds one id per request and echoes it back."""
    req = urllib.request.Request(served + "/healthz", headers={"X-Request-ID": "probe-7"})
    with urllib.request.urlopen(req, timeout=5) as r:
        assert r.headers["X-Request-ID"] == "probe-7"
    with urllib.request.urlopen(served + "/healthz", timeout=5) as r:
        rid = r.headers["X-Request-ID"]
    assert rid and rid != "probe-7" and len(rid) == 16
