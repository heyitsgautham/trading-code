"""Alice Blue a3 open-api client: credentials, daily session, candles, universe.

The protocol is documented in ALICEBLUE_API.md. This module only reads market
data (chart history and contract masters). It never places, modifies or
cancels orders.

Env: ALICE_USER_ID, ALICE_APP_CODE, ALICE_API_SECRET (override config.json),
ALERT_MIN_INTERVAL (seconds between data calls), ALERT_LOOKBACK_DAYS.
"""

import hashlib
import json
import logging
import os
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import requests

HERE = Path(__file__).parent
MIN_INTERVAL = float(os.environ.get("ALERT_MIN_INTERVAL", 0.55))  # s between hits (~2 req/s limit)
LOOKBACK_DAYS = int(os.environ.get("ALERT_LOOKBACK_DAYS", 12))  # history depth for EMAs/VWAP
IST = "Asia/Kolkata"

BASE = "https://a3.aliceblueonline.com/"
LOGIN_BASE = "https://ant.aliceblueonline.com/?appcode="
SESSION_EP = "open-api/od/v1/vendor/getUserDetails"
HISTORY_EP = "open-api/od/ChartAPIService/api/chart/history"
CM_URL = "https://v2api.aliceblueonline.com/restpy/static/contract_master/V2/%s.csv"
SESSION_FILE = HERE / "session.json"

logger = logging.getLogger("alert-system.aliceblue")


def log(*a):
    logger.info(" ".join(str(x) for x in a))


def today():
    return time.strftime("%Y-%m-%d")


class AuthError(Exception):
    """Raised on a 401 so the scan loop drops back to the login-wait state."""


# ---- credentials -----------------------------------------------------------
def load_credentials():
    cfg = {}
    if (HERE / "config.json").exists():
        cfg = json.loads((HERE / "config.json").read_text())
    uid = os.environ.get("ALICE_USER_ID") or cfg.get("user_id")
    app = os.environ.get("ALICE_APP_CODE") or cfg.get("app_code")
    # accept legacy "api_key" as an alias for the App Secret Key
    sec = os.environ.get("ALICE_API_SECRET") or cfg.get("api_secret") or cfg.get("api_key")
    return (str(uid) if uid else None), app, sec


# ---- session (userSession token) -------------------------------------------
_sess_lock = threading.Lock()
SESSION = {"token": None, "user_id": None, "day": None}
_have_session = threading.Event()


def login_url():
    _, app, _ = load_credentials()
    return LOGIN_BASE + app if app else ""


def _apply_session(token, user_id):
    with _sess_lock:
        SESSION.update(token=token, user_id=user_id, day=today())
    _have_session.set()


def load_cached_session():
    if not SESSION_FILE.exists():
        return False
    try:
        d = json.loads(SESSION_FILE.read_text())
    except (OSError, ValueError):
        logger.warning("ignoring unreadable %s", SESSION_FILE.name)
        return False
    if d.get("day") == today() and d.get("token"):
        _apply_session(d["token"], d.get("user_id"))
        log("reusing cached session from today")
        return True
    return False


def save_session(token, user_id):
    SESSION_FILE.write_text(json.dumps({"token": token, "user_id": user_id, "day": today()}))
    _apply_session(token, user_id)
    log(f"session established for {user_id}")


def clear_session():
    with _sess_lock:
        SESSION.update(token=None)
    _have_session.clear()
    try:
        SESSION_FILE.unlink(missing_ok=True)
    except OSError:
        logger.warning("could not delete %s", SESSION_FILE.name, exc_info=True)


def exchange_authcode(user_id, auth_code):
    """Exchange (userId, authCode) for a userSession via the vendor endpoint."""
    _, _, secret = load_credentials()
    if not secret:
        raise RuntimeError("missing api_secret")
    checksum = hashlib.sha256(f"{user_id}{auth_code}{secret}".encode()).hexdigest()
    r = requests.post(BASE + SESSION_EP, json={"checkSum": checksum}, timeout=20)
    j = r.json()
    if j.get("stat") != "Ok" or not j.get("userSession"):
        raise RuntimeError(j.get("emsg") or j)
    return j["userSession"]


# ---- Alice Blue data calls (throttled) -------------------------------------
_net_lock = threading.Lock()
_last_hit = 0.0


def _throttle():
    global _last_hit
    gap = MIN_INTERVAL - (time.time() - _last_hit)
    if gap > 0:
        time.sleep(gap)
    _last_hit = time.time()


def _history(token, exchange, resolution, from_dt, to_dt):
    """Raw chart/history call -> list of candle dicts. Raises AuthError on 401."""
    with _sess_lock:
        tok = SESSION["token"]
    payload = {
        "token": str(token),
        "exchange": exchange,
        "from": f"{int(from_dt.timestamp())}000",
        "to": f"{int(to_dt.timestamp())}000",
        "resolution": resolution,
    }
    with _net_lock:
        _throttle()
        r = requests.post(
            BASE + HISTORY_EP, json=payload, headers={"Authorization": f"Bearer {tok}"}, timeout=20
        )
    if r.status_code == 401:
        raise AuthError("session expired (401)")
    j = r.json()
    if j.get("stat") != "Ok":
        return []  # no data / non-fatal error for this symbol
    return j.get("result", [])


def _to_df(rows):
    """Normalize raw candle dicts to a tidy IST-tz DataFrame.

    The API's `time` field is a naive IST datetime string
    (e.g. "2026-06-22 09:15:59"); older/epoch responses are also handled.
    """
    if not rows:
        return None
    df = pd.DataFrame(rows)
    df.columns = [c.lower() for c in df.columns]
    df = df.rename(columns={"time": "datetime"})
    raw = df["datetime"]
    # Numeric epochs must be read with an explicit unit: to_datetime() on bare
    # ints assumes nanoseconds and lands every candle in January 1970.
    dt = None if pd.api.types.is_numeric_dtype(raw) else pd.to_datetime(raw, errors="coerce")
    if dt is None or dt.isna().all():  # epoch seconds or millis, as numbers or strings
        ts = pd.to_numeric(raw, errors="coerce")
        unit = "ms" if ts.dropna().iloc[0] > 1e12 else "s"
        dt = pd.to_datetime(ts, unit=unit, utc=True).dt.tz_convert(IST)
    elif dt.dt.tz is None:
        dt = dt.dt.tz_localize(IST)
    else:
        dt = dt.dt.tz_convert(IST)
    df["datetime"] = dt
    for c in ("open", "high", "low", "close", "volume"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df.dropna(subset=["datetime", "close"]).sort_values("datetime").reset_index(drop=True)


def _resample(df, minutes):
    """Aggregate 1-minute candles into `minutes`-minute candles (IST-aligned)."""
    if df is None or df.empty:
        return None
    g = df.set_index("datetime").resample(f"{minutes}min", label="left", closed="left")
    out = (
        pd.DataFrame(
            {
                "open": g["open"].first(),
                "high": g["high"].max(),
                "low": g["low"].min(),
                "close": g["close"].last(),
                "volume": g["volume"].sum(),
            }
        )
        .dropna(subset=["close"])
        .reset_index()
    )
    return out


def fetch_1m(token, exchange):
    """1-minute OHLCV (IST) for the last LOOKBACK_DAYS.

    The chart endpoint only supports "1" (1-min) and "1D" resolutions, so we
    fetch 1-minute candles once and resample to each target timeframe locally.
    """
    to_dt = datetime.now()
    from_dt = to_dt - timedelta(days=LOOKBACK_DAYS)
    return _to_df(_history(token, exchange, "1", from_dt, to_dt))


# ---- F&O universe (V2 contract master) -------------------------------------
def _fresh_csv(exchange):
    path = HERE / f"{exchange}.csv"
    stale = (
        not path.exists()
        or time.strftime("%Y-%m-%d", time.localtime(path.stat().st_mtime)) != today()
    )
    if stale:
        log(f"downloading {exchange} contract master (V2)")
        r = requests.get(CM_URL % exchange, timeout=60)
        r.raise_for_status()
        path.write_text(r.text, encoding="utf-8")
    return path


_universe_cache = {"day": None, "list": None}


def build_universe():
    """[(symbol, token, 'NSE')] for every real F&O stock. Cached per day."""
    if _universe_cache["day"] == today() and _universe_cache["list"]:
        return _universe_cache["list"]
    nfo = pd.read_csv(_fresh_csv("NFO"))
    fno_syms = sorted(
        s
        for s in nfo[nfo["Instrument Type"] == "FUTSTK"]["Symbol"].unique()
        if isinstance(s, str) and "NSETEST" not in s
    )
    nse = pd.read_csv(_fresh_csv("NSE"))
    eq = nse[nse["Group Name"] == "EQ"] if "Group Name" in nse else nse
    tok_by_sym = {}
    for _, row in eq.iterrows():
        tok_by_sym.setdefault(str(row["Symbol"]).upper(), int(row["Token"]))

    universe, missing = [], []
    for sym in fno_syms:
        tok = tok_by_sym.get(sym.upper())
        (universe.append((sym, tok, "NSE")) if tok else missing.append(sym))
    if missing:
        log(f"no NSE cash token for {len(missing)} symbols (skipped): {missing[:6]}...")
    log(f"F&O universe: {len(universe)} stocks")
    _universe_cache.update(day=today(), list=universe)
    return universe
