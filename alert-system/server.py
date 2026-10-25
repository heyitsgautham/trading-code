#!/usr/bin/env python3
"""F&O 15m alert system: Alice Blue (a3 open-api) data + scanner + web UI.

Scans every NSE F&O stock on the 15-minute timeframe and raises a BUY or SELL
alert when all four conditions align (see indicators.py):

    BUY : close > VWAP, close > MAC channel, MACD line > signal, volume rising
    SELL: close < VWAP, close < MAC channel, MACD line < signal, volume falling

Data source: the user's Alice Blue account via the NEW a3 "open-api"
(OAuth-style). See ALICEBLUE_API.md for the full protocol. In short:
  1. user opens  https://ant.aliceblueonline.com/?appcode=<APP_CODE>  and logs in
  2. Alice Blue redirects to our redirect URL  http://127.0.0.1:9000/?authCode=..&userId=..
  3. we compute checksum = SHA256(userId+authCode+apiSecret) and POST it to
     open-api/od/v1/vendor/getUserDetails -> userSession
  4. every data call sends  Authorization: Bearer <userSession>
  5. 15m OHLCV per stock from open-api/od/ChartAPIService/api/chart/history

Because the redirect URL IS this server, login completes automatically: click
the "Login" button on the page, authenticate, and scanning starts. The session
is cached to session.json for the trading day; re-login is needed once a day (or
on a 401). A background thread continuously refreshes a shared snapshot the page
reads instantly.

Credentials (never committed) via config.json next to this file:
    { "user_id": "<client-id>", "app_code": "<app-key>", "api_secret": "..." }
or env: ALICE_USER_ID, ALICE_APP_CODE, ALICE_API_SECRET.

Config via env: ALERT_PORT (9000), ALERT_TIMEFRAMES ("3,15"), ALERT_MIN_INTERVAL,
ALERT_CYCLE_PAUSE, ALERT_LOOKBACK_DAYS, plus indicator overrides MAC_LENGTH,
MAC_MODE, VOL_LENGTH, VOL_MODE.
"""

import html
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
from urllib.parse import parse_qs, urlparse

# The repo root holds common/, shared by every live service.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aliceblue import (
    MIN_INTERVAL,
    AuthError,
    _have_session,
    _resample,
    build_universe,
    clear_session,
    exchange_authcode,
    fetch_1m,
    load_cached_session,
    load_credentials,
    login_url,
    save_session,
)
from common.logging_setup import RequestContextMixin  # noqa: E402
from common.logging_setup import configure as configure_logging  # noqa: E402
from indicators import IndicatorConfig, analyze, supertrend_flips

HERE = Path(__file__).parent
PORT = int(os.environ.get("ALERT_PORT", 9000))
# target timeframes (minutes) computed each scan from shared 1-min data
TIMEFRAMES = [int(x) for x in os.environ.get("ALERT_TIMEFRAMES", "3,15").split(",") if x.strip()]
DEFAULT_TF = int(os.environ.get("ALERT_DEFAULT_TF", 15 if 15 in TIMEFRAMES else TIMEFRAMES[-1]))
CYCLE_PAUSE = float(os.environ.get("ALERT_CYCLE_PAUSE", 30))  # s rest between full scans

# Supertrend signal feed (cleaned long-only flips across the whole F&O universe)
ST_LENGTH = int(os.environ.get("ST_LENGTH", 10))
ST_MULT = float(os.environ.get("ST_MULT", 3.0))
ST_SRC = os.environ.get("ST_SRC", "hl2")
# BUY-side cleaning (see supertrend-backtest-verdict): ADX trend-strength gate +
# N-bar persistence. Mirrors indicators/tsm_s3_supertrend_labels.pine defaults.
ST_ADX_LEN = int(os.environ.get("ST_ADX_LEN", 14))
ST_DI_LEN = int(os.environ.get("ST_DI_LEN", 14))
ST_ADX_THR = float(os.environ.get("ST_ADX_THR", 20.0))
ST_CONFIRM_BARS = int(os.environ.get("ST_CONFIRM_BARS", 2))
SIGNAL_DAYS = int(os.environ.get("ALERT_SIGNAL_DAYS", 7))  # feed retention

CFG = IndicatorConfig(
    mac_length=int(os.environ.get("MAC_LENGTH", 20)),
    mac_mode=os.environ.get("MAC_MODE", "band"),
    vol_length=int(os.environ.get("VOL_LENGTH", 20)),
    vol_mode=os.environ.get("VOL_MODE", "avg"),
)

logger = logging.getLogger("alert-system")


def log(*a):
    logger.info(" ".join(str(x) for x in a))


# ---- background scanner ----------------------------------------------------
_snap_lock = threading.Lock()
SNAPSHOT: dict[str, dict] = {}
STATE = {
    "cycle": 0,
    "scanned": 0,
    "total": 0,
    "updated": None,
    "error": None,
    "connected": False,
    "needsLogin": True,
    "loginUrl": "",
    "timeframes": TIMEFRAMES,
    "defaultTf": DEFAULT_TF,
    "config": {
        "macLength": CFG.mac_length,
        "macMode": CFG.mac_mode,
        "volLength": CFG.vol_length,
        "volMode": CFG.vol_mode,
        "stLength": ST_LENGTH,
        "stMult": ST_MULT,
        "stSrc": ST_SRC,
        "adxThr": ST_ADX_THR,
        "adxLen": ST_ADX_LEN,
        "confirmBars": ST_CONFIRM_BARS,
    },
}

# Supertrend flip feed: key "SYM|tf|isotime" -> event (guarded by _snap_lock)
SIGNALS: dict[str, dict] = {}

# Append-only history of every flip we ever see, for outcome analysis / paper
# validation (the "data flywheel" — OI/confluence edges have no backtest data,
# so they must be measured forward from a persisted log). One JSON per line.
HISTORY_FILE = HERE / "signals_history.jsonl"
_logged: set[str] = set()  # keys already persisted, to survive restarts


def _load_logged_keys():
    if not HISTORY_FILE.exists():
        return
    try:
        for line in HISTORY_FILE.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
                _logged.add(f"{e['symbol']}|{e['tf']}|{e['time']}")
            except (ValueError, KeyError, TypeError):
                continue  # a torn or foreign line; the rest of the file still counts
    except OSError:
        logger.exception("history preload failed; already-logged flips may be re-appended")
    if _logged:
        log(f"loaded {len(_logged)} prior signals from history")


def _append_history(events):
    try:
        with HISTORY_FILE.open("a", encoding="utf-8") as f:
            for e in events:
                f.write(json.dumps(e) + "\n")
    except (OSError, TypeError, ValueError):
        # the flywheel file is irreplaceable, so a failed append is an error
        logger.exception("history write failed for %d events", len(events))


def _merge_signals(sym, tf_minutes, events):
    cutoff = time.time() - SIGNAL_DAYS * 86400
    to_log = []
    with _snap_lock:
        for e in events:
            if e["epoch"] < cutoff:
                continue
            key = f"{sym}|{tf_minutes}|{e['time']}"
            SIGNALS[key] = {"symbol": sym, "tf": tf_minutes, **e}
            # Persist once, with FINAL values: a BUY still `pending` (too new to
            # judge persistence) keeps updating the live snapshot but isn't logged
            # until it resolves, so history holds only settled confirmed flags.
            if key not in _logged and not e.get("pending"):
                _logged.add(key)
                to_log.append(SIGNALS[key])
        if len(SIGNALS) > 8000:  # hard cap, drop oldest
            for k in sorted(SIGNALS, key=lambda k: SIGNALS[k]["epoch"])[:2000]:
                del SIGNALS[k]
    if to_log:  # write outside the lock
        _append_history(to_log)


def _set_state(**kw):
    with _snap_lock:
        STATE.update(kw)


def scan_symbol(sym, token, exch):
    """Fetch one stock's 1m candles, score every timeframe, merge its flips.

    Raises AuthError on a 401 so the caller can drop back to login.
    """
    df1 = fetch_1m(token, exch)
    tf = {}
    for m in TIMEFRAMES:
        dfm = _resample(df1, m)
        tf[str(m)] = analyze(dfm, CFG)
        _merge_signals(
            sym,
            m,
            supertrend_flips(
                dfm,
                ST_LENGTH,
                ST_MULT,
                tf_minutes=m,
                src=ST_SRC,
                vol_length=CFG.vol_length,
                adx_len=ST_ADX_LEN,
                di_len=ST_DI_LEN,
                adx_thr=ST_ADX_THR,
                confirm_bars=ST_CONFIRM_BARS,
            ),
        )
    return {"symbol": sym, "ts": time.time(), "tf": tf}


def health():
    """Liveness plus broker-session and scan state for /healthz."""
    with _snap_lock:
        st = dict(STATE)
    age = time.time() - st["updated"] if st["updated"] else None
    if st["needsLogin"]:
        status = "needs_login"
    elif st["error"]:
        status = "degraded"
    else:
        status = "ok"
    return {
        "status": status,
        "service": "alert-system",
        "connected": st["connected"],
        "cycle": st["cycle"],
        "scanned": st["scanned"],
        "total": st["total"],
        "lastUpdateAgeSeconds": round(age, 1) if age is not None else None,
        "error": st["error"],
    }


# Alice Blue sends alphanumeric codes; anything else on the redirect is not a
# real login and must not reach the checksum exchange.
OAUTH_PARAM = re.compile(r"^[A-Za-z0-9_-]{1,256}$")


def scan_loop():
    uid, app, sec = load_credentials()
    if not (app and sec):
        _set_state(error="missing app_code / api_secret (config.json)", needsLogin=False)
        log("startup: missing app_code / api_secret")
        return
    load_cached_session()
    _set_state(loginUrl=login_url())

    while True:
        if not _have_session.is_set():
            _set_state(connected=False, needsLogin=True, loginUrl=login_url())
            _have_session.wait(timeout=5)
            continue
        _set_state(connected=True, needsLogin=False, error=None)

        try:
            universe = build_universe()
        except Exception as e:
            logger.warning("universe build failed: %s; retry in %ss", e, CYCLE_PAUSE, exc_info=True)
            _set_state(error=f"universe: {e}")
            time.sleep(CYCLE_PAUSE)
            continue

        _set_state(cycle=STATE["cycle"] + 1, scanned=0, total=len(universe))
        log(f"scan cycle {STATE['cycle']} -> {len(universe)} stocks")

        relogin = False
        for i, (sym, token, exch) in enumerate(universe, 1):
            try:
                res = scan_symbol(sym, token, exch)
            except AuthError as e:
                log(f"{e}; need re-login")
                clear_session()
                _set_state(
                    connected=False, needsLogin=True, error="session expired — please log in again"
                )
                relogin = True
                break
            except Exception as e:
                # one stock's bad payload must not stop the cycle: keep its last
                # good row, flag the error on it, and keep the traceback at debug
                logger.debug("scan of %s failed", sym, exc_info=True)
                with _snap_lock:
                    prev = SNAPSHOT.get(sym)
                res = {**(prev or {"symbol": sym, "tf": {}}), "err": str(e)}
            with _snap_lock:
                SNAPSHOT[sym] = res
                STATE["scanned"] = i
                STATE["updated"] = time.time()

        if relogin:
            continue
        log(f"scan cycle {STATE['cycle']} done; resting {CYCLE_PAUSE}s")
        time.sleep(CYCLE_PAUSE)


# ---- HTTP ------------------------------------------------------------------
FAVICON = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
    b'<rect width="16" height="16" fill="#0b0e14"/>'
    b'<path d="M3 11 L6 6 L9 9 L13 3" stroke="#26d07c" stroke-width="1.6" '
    b'fill="none"/></svg>'
)

LOGGED_IN_HTML = (
    "<!doctype html><meta charset=utf-8>"
    "<meta http-equiv=refresh content='1;url=/'>"
    "<body style='font:15px sans-serif;background:#0b0e14;color:#26d07c;"
    "padding:40px'>✓ Logged in to Alice Blue. Starting scan… "
    "<a style='color:#7c88a1' href='/'>open dashboard</a></body>"
)


# /api/calendar — events from news-alerts/calendar_events.py, cached 1h
_cal_cache = {"ts": 0.0, "events": None}
_cal_lock = threading.Lock()


def calendar_events_cached(days=60):
    with _cal_lock:
        if _cal_cache["events"] is None or time.time() - _cal_cache["ts"] > 3600:
            import sys

            na = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "news-alerts")
            if na not in sys.path:
                sys.path.insert(0, na)
            import calendar_events

            _cal_cache["events"] = calendar_events.upcoming(days)
            _cal_cache["ts"] = time.time()
        return _cal_cache["events"], _cal_cache["ts"]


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

    def do_GET(self):
        parsed = urlparse(self.path)
        path, q = parsed.path, parse_qs(parsed.query)

        if path == "/favicon.ico":
            return self._send(FAVICON, "image/svg+xml", extra={"Cache-Control": "max-age=86400"})

        # OAuth redirect landing: /?authCode=..&userId=..
        if path in ("/", "/index.html") and "authCode" in q:
            auth_code = q["authCode"][0]
            uid = q.get("userId", [None])[0] or load_credentials()[0]
            if not (OAUTH_PARAM.match(auth_code) and uid and OAUTH_PARAM.match(uid)):
                return self._send(
                    "<body style='font:15px sans-serif;color:#c00;padding:40px'>"
                    "Login failed: malformed authCode or userId on the redirect.</body>",
                    "text/html; charset=utf-8",
                    code=400,
                )
            try:
                token = exchange_authcode(uid, auth_code)
                save_session(token, uid)
                return self._send(LOGGED_IN_HTML, "text/html; charset=utf-8")
            except Exception as e:
                logger.warning("login exchange failed: %s", e)
                _set_state(error=f"login failed: {e}")
                return self._send(
                    f"<body style='font:15px sans-serif;color:#c00;"
                    f"padding:40px'>Login failed: {html.escape(str(e))}<br><br>"
                    f"<a href='{html.escape(login_url())}'>try again</a></body>",
                    "text/html; charset=utf-8",
                    code=400,
                )

        if path == "/healthz":
            return self._send(json.dumps(health()), "application/json")

        # explicit login kickoff
        if path == "/login":
            return self._send("", "text/plain", code=302, extra={"Location": login_url()})

        if path == "/api/supertrend":
            with _snap_lock:
                sigs = sorted(SIGNALS.values(), key=lambda e: (-e["epoch"], e["symbol"]))
                meta = dict(STATE)
            return self._send(json.dumps({"signals": sigs, "meta": meta}), "application/json")

        if path in ("/supertrend/clean", "/supertrend/clean/"):
            self.path = "/supertrend_clean.html"
            return super().do_GET()

        if path == "/supertrend":
            self.path = "/supertrend.html"
            return super().do_GET()

        if path == "/api/calendar":
            try:
                events, ts = calendar_events_cached()
                return self._send(json.dumps({"events": events, "fetched": ts}), "application/json")
            except Exception as e:
                logger.warning("calendar fetch failed: %s", e)
                return self._send(json.dumps({"error": str(e)}), "application/json", code=502)

        if path in ("/calendar", "/calendar/"):
            self.path = "/calendar.html"
            return super().do_GET()

        if path == "/api/alerts":
            with _snap_lock:
                rows = sorted(SNAPSHOT.values(), key=lambda r: r.get("symbol", ""))
                meta = dict(STATE)
            return self._send(json.dumps({"rows": rows, "meta": meta}), "application/json")

        if path == "/":
            self.path = "/index.html"
        return super().do_GET()

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    configure_logging("alert-system")
    _load_logged_keys()
    threading.Thread(target=scan_loop, daemon=True).start()
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    with socketserver.ThreadingTCPServer(("", PORT), Handler) as httpd:
        log(
            f"F&O 15m alert system -> http://localhost:{PORT}"
            f"  (timeframes {TIMEFRAMES}m, throttle {MIN_INTERVAL}s)"
        )
        httpd.serve_forever()
