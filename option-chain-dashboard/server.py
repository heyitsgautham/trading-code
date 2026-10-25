#!/usr/bin/env python3
"""Option chain dashboard: static server + hardened NSE proxy.

NSE sits behind Akamai, which fingerprints the TLS handshake (plain
urllib/requests get 403 regardless of headers). curl_cffi impersonates Chrome's
JA3 fingerprint to get through; we prime cookies via the homepage first.

Hardening (measured against NSE: partial 403s start ~70 req/s or a few hundred
rapid hits, so a single dashboard is never close — these protect against
refresh-spam and transient failures, not normal use):
  - TTL cache: identical requests within CACHE_TTL served from memory.
  - Throttle: min interval between real NSE hits, serialized by a lock.
  - Retry + re-prime on 401/403 with backoff.
  - Stale fallback: on failure, serve last-good cached data flagged STALE,
    then sample.json, so the UI never shows a blank/error state.
Config via env: OCD_PORT, OCD_CACHE_TTL, OCD_MIN_INTERVAL.
"""

import http.server
import json
import logging
import os
import re
import socketserver
import sys
import threading
import time
from pathlib import Path
from typing import Literal, NamedTuple
from urllib.parse import parse_qs, urlparse

# The repo root holds common/, shared by every live service.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common.logging_setup import RequestContextMixin  # noqa: E402
from common.logging_setup import configure as configure_logging  # noqa: E402

try:
    from curl_cffi import requests as creq

    _HAVE_CURL_CFFI = True
except ImportError:
    _HAVE_CURL_CFFI = False

PORT = int(os.environ.get("OCD_PORT", 8000))
CACHE_TTL = float(
    os.environ.get("OCD_CACHE_TTL", 2)
)  # seconds; coalesces bursts, won't stale a >=2s refresh
MIN_INTERVAL = float(os.environ.get("OCD_MIN_INTERVAL", 0.35))  # s between NSE hits
HERE = Path(__file__).parent
OC_REF = "https://www.nseindia.com/option-chain"
INDICES = ["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50"]


logger = logging.getLogger("option-chain-dashboard")


def log(*a):
    logger.info(" ".join(str(x) for x in a))


# ---- NSE session (thread-safe prime + throttle) ---------------------------
_session = None
_primed = False
_net_lock = threading.Lock()  # serialize + throttle real NSE calls
_last_hit = 0.0


def _get_session():
    global _session
    if _session is None:
        _session = creq.Session(impersonate="chrome")
    return _session


def _prime():
    global _primed
    s = _get_session()
    for url in ("https://www.nseindia.com/", OC_REF):
        s.get(url, timeout=10)
    _primed = True
    log("primed NSE session")


def nse_get(url, referer=OC_REF):
    """One throttled, retrying NSE GET. Returns raw bytes. Raises on failure."""
    global _primed, _last_hit
    if not _HAVE_CURL_CFFI:
        raise RuntimeError("curl_cffi not installed -> pip install curl_cffi")
    s = _get_session()
    with _net_lock:
        gap = MIN_INTERVAL - (time.time() - _last_hit)
        if gap > 0:
            time.sleep(gap)
        try:
            for attempt in range(3):
                if not _primed:
                    _prime()
                r = s.get(
                    url,
                    headers={"Referer": referer, "Accept": "application/json, text/plain, */*"},
                    timeout=15,
                )
                if r.status_code in (401, 403):
                    _primed = False
                    time.sleep(0.5 * (attempt + 1))  # backoff, then re-prime
                    continue
                r.raise_for_status()
                return r.content
            raise RuntimeError(f"NSE {r.status_code} after retries")
        finally:
            _last_hit = time.time()


# ---- TTL cache with stale fallback ----------------------------------------
_cache: dict[str, tuple[float, dict]] = {}  # key -> (fetched_at, data_dict)
_cache_lock = threading.Lock()


def cached(key, ttl, producer):
    """Return (data, source). source in fresh|cache|stale. Serves stale on error."""
    now = time.time()
    with _cache_lock:
        hit = _cache.get(key)
    if hit and now - hit[0] < ttl:
        return hit[1], "cache"
    try:
        data = producer()
        with _cache_lock:
            _cache[key] = (now, data)
        return data, "fresh"
    except Exception as e:
        if hit:
            logger.warning("fetch failed (%s); serving STALE for %s", e, key)
            return hit[1], "stale"
        raise


# ---- Data producers -------------------------------------------------------
def _nearest_expiry(symbol):
    raw = nse_get(f"https://www.nseindia.com/api/option-chain-contract-info?symbol={symbol}")
    return json.loads(raw)["expiryDates"][0]


def fetch_chain(symbol, kind, expiry=None):
    api_type = "Indices" if kind == "index" else "Equity"
    if not expiry:
        expiry = _nearest_expiry(symbol)
    url = (
        f"https://www.nseindia.com/api/option-chain-v3"
        f"?type={api_type}&symbol={symbol}&expiry={expiry}"
    )
    return json.loads(nse_get(url))


def fetch_symbols():
    raw = nse_get("https://www.nseindia.com/api/master-quote", "https://www.nseindia.com/")
    all_syms = json.loads(raw)
    return {"indices": INDICES, "stocks": sorted(s for s in all_syms if s not in INDICES)}


# small inline favicon (chart bars) -> kills the /favicon.ico 404
FAVICON = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
    b'<rect width="16" height="16" fill="#4a7a4a"/>'
    b'<rect x="2" y="8" width="3" height="6" fill="#c6efce"/>'
    b'<rect x="6.5" y="4" width="3" height="10" fill="#fff"/>'
    b'<rect x="11" y="6" width="3" height="8" fill="#ffc7ce"/></svg>'
)


# ---- Request validation ---------------------------------------------------
# Query values are pasted into NSE URLs, so only accept the shapes NSE uses:
# tickers like M&M or BAJAJ-AUTO, and expiries like 30-Dec-2025.
SYMBOL_RE = re.compile(r"^[A-Z0-9&-]{1,20}$")
EXPIRY_RE = re.compile(r"^\d{1,2}-[A-Za-z]{3}-\d{4}$")
KINDS = ("equity", "index")


class ChainQuery(NamedTuple):
    """A validated /api/chain request."""

    symbol: str  # NSE ticker, upper-cased
    kind: Literal["equity", "index"]
    expiry: str  # "" = nearest listed expiry


def parse_chain_query(query: str) -> ChainQuery:
    """Validate /api/chain params; raises ValueError naming the bad one."""
    q = parse_qs(query)
    symbol = q.get("symbol", [""])[0].strip().upper()
    kind = q.get("type", ["equity"])[0].strip().lower()
    expiry = q.get("expiry", [""])[0].strip()
    if not SYMBOL_RE.match(symbol):
        raise ValueError("symbol must be an NSE ticker such as NIFTY or M&M")
    if kind not in KINDS:
        raise ValueError(f"type must be one of {', '.join(KINDS)}")
    if expiry and not EXPIRY_RE.match(expiry):
        raise ValueError("expiry must look like 30-Dec-2025")
    return ChainQuery(symbol, kind, expiry)  # type: ignore[arg-type]  # kind checked above


def health():
    """Liveness for /healthz: how many NSE payloads are cached and how fresh."""
    with _cache_lock:
        ages = [time.time() - ts for ts, _ in _cache.values()]
    return {
        "status": "ok",
        "service": "option-chain-dashboard",
        "curlCffi": _HAVE_CURL_CFFI,
        "cachedKeys": len(ages),
        "newestCacheAgeSeconds": round(min(ages), 1) if ages else None,
    }


class Handler(RequestContextMixin, http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(HERE), **k)

    def _send(self, body, ctype, code=200, extra=None):
        if isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200, source=None):
        if source and isinstance(obj, dict):
            obj = {**obj, "_source": source}
        self._send(json.dumps(obj), "application/json", code)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/favicon.ico":
            return self._send(FAVICON, "image/svg+xml", extra={"Cache-Control": "max-age=86400"})

        if path == "/api/symbols":
            try:
                data, src = cached("symbols", 3600, fetch_symbols)
                self._json(data, source=src)
            except Exception as e:
                logger.warning("symbol list fetch failed: %s; serving fallback list", e)
                self._json(
                    {
                        "indices": INDICES[:3],
                        "stocks": ["RELIANCE", "TCS", "HDFCBANK", "INFY", "SBIN"],
                        "error": str(e),
                    },
                    source="fallback",
                )
            return

        if path == "/healthz":
            return self._json(health())

        if path == "/api/chain":
            try:
                symbol, kind, expiry = parse_chain_query(urlparse(self.path).query)
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
            key = f"chain:{symbol}:{kind}:{expiry}"
            try:
                data, src = cached(key, CACHE_TTL, lambda: fetch_chain(symbol, kind, expiry))
                self._json(data, source=src)
            except Exception as e:
                logger.warning("chain fetch failed for %s: %s", key, e)
                sample = HERE / "sample.json"
                if sample.exists():
                    d = json.loads(sample.read_text())
                    d["_note"] = f"SAMPLE DATA (NSE fetch failed: {e})"
                    self._json(d, source="sample")
                else:
                    self._json({"error": str(e)}, 502)
            return

        if path == "/":
            self.path = "/index.html"
        return super().do_GET()

    def log_message(self, *a):
        pass  # NSE calls logged via log(); skip per-asset access spam


if __name__ == "__main__":
    configure_logging("option-chain-dashboard")
    if not _HAVE_CURL_CFFI:
        log("WARNING: curl_cffi missing -> live data disabled. pip install curl_cffi")
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    with socketserver.ThreadingTCPServer(("", PORT), Handler) as httpd:
        log(
            f"Option chain dashboard -> http://localhost:{PORT}"
            f"  (cache {CACHE_TTL}s, throttle {MIN_INTERVAL}s)"
        )
        httpd.serve_forever()
