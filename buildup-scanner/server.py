#!/usr/bin/env python3
"""F&O buildup scanner: static server + hardened NSE proxy (port 8001).

Two-column scan of every NSE F&O stock -> its buildup state, from two axes:

  PRICE axis : today's spot % change = (live spot - prev close) / prev close
  OI    axis : total F&O OI change for the underlying (futures + options)

    spot up   + OI up   -> Long Buildup     (fresh longs, bullish)
    spot down + OI up   -> Short Buildup     (fresh shorts, bearish)
    spot down + OI down -> Long Unwinding    (longs exiting)
    spot up   + OI down -> Short Covering    (shorts exiting)

Why these sources (NSE reality, verified live):
  - NSE removed the old bulk equity price-change feed (equity-stockIndices ->
    404) and blocks per-stock quote APIs (quote-equity 403, quote-derivative
    404). So there is NO live "spot % change" feed anymore.
  - We reconstruct it: PREV CLOSE from the daily security bhavcopy (one CSV,
    fetched once/day) + LIVE SPOT from the OI-spurts feed. % change = derived.
  - OI change + live spot for ALL ~215 F&O underlyings come from ONE reliable
    call: /api/live-analysis-oi-spurts-underlyings.

So a full refresh is just 1 live call (+ 1 CSV once/day) -> the page is instant.

NSE hardening mirrors option-chain-dashboard: curl_cffi Chrome impersonation
(Akamai fingerprints plain urllib/requests -> 403), cookie priming, throttle,
retry+re-prime on 401/403. Config via env: BUS_PORT, BUS_MIN_INTERVAL,
BUS_REFRESH.
"""

import csv
import datetime as dt
import http.server
import io
import json
import logging
import os
import re
import socketserver
import sys
import threading
import time
from pathlib import Path
from typing import NotRequired, TypedDict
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

PORT = int(os.environ.get("BUS_PORT", 8001))
MIN_INTERVAL = float(os.environ.get("BUS_MIN_INTERVAL", 0.35))  # s between NSE hits
REFRESH = float(os.environ.get("BUS_REFRESH", 30))  # s between OI-spurts polls
# Reversal signal (strict: price turn + OI confirm + volume expansion, all required)
REV_MIN_PTS = int(os.environ.get("BUS_REV_MIN_PTS", 10))  # need >=~5 min of history first
REV_TURN = int(os.environ.get("BUS_REV_TURN", 3))  # momentum lookback (snapshots)
REV_MOVE = float(os.environ.get("BUS_REV_MOVE", 0.4))  # % recovery off low / drop off high
REV_VOL = float(os.environ.get("BUS_REV_VOL", 1.2))  # recent vol rate vs day avg multiplier
HERE = Path(__file__).parent
HOME = "https://www.nseindia.com/"
OC_REF = "https://www.nseindia.com/option-chain"
OI_SPURTS = "https://www.nseindia.com/api/live-analysis-oi-spurts-underlyings"
BHAV = "https://archives.nseindia.com/products/content/sec_bhavdata_full_{d}.csv"
# indices appear in the OI feed too; this is a STOCK scanner, so drop them
INDICES = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "NIFTYIT"}


# ---- Records -------------------------------------------------------------
class BuildupRow(TypedDict):
    """One stock in the scan table, as /api/scan serves it."""

    symbol: str
    spot: float | None  # live LTP from the OI-spurts feed
    prevClose: float | None  # from the latest security bhavcopy
    spotChg: float | None  # % vs prevClose, 2 dp
    volume: float | None  # F&O volume
    oiChg: float | None  # total F&O OI change
    signal: str  # buildup quadrant, "" when an axis did not move
    reversal: NotRequired[str]  # "BUY" | "SELL" | ""
    revStars: NotRequired[int]  # 0-3


class SpurtRecord(TypedDict, total=False):
    """The fields this scanner reads from NSE's live-analysis-oi-spurts feed."""

    symbol: str
    underlyingValue: float
    changeInOI: float
    volume: float


class ScanState(TypedDict):
    """Scan progress, served as /api/scan meta and summarised by /healthz."""

    cycle: int
    count: int
    updated: float | None
    prevAsOf: str | None
    error: str | None


logger = logging.getLogger("buildup-scanner")


def log(*a):
    logger.info(" ".join(str(x) for x in a))


# ---- NSE session (thread-safe prime + throttle) ---------------------------
_session = None
_primed = False
_net_lock = threading.Lock()
_last_hit = 0.0


def _get_session():
    global _session
    if _session is None:
        _session = creq.Session(impersonate="chrome")
    return _session


def _prime():
    global _primed
    s = _get_session()
    for url in (HOME, OC_REF):
        s.get(url, timeout=10)
    _primed = True
    log("primed NSE session")


def nse_get(url, referer=OC_REF, accept="application/json, text/plain, */*"):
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
                r = s.get(url, headers={"Referer": referer, "Accept": accept}, timeout=20)
                if r.status_code in (401, 403):
                    _primed = False
                    time.sleep(0.5 * (attempt + 1))
                    continue
                r.raise_for_status()
                return r.content
            raise RuntimeError(f"NSE {r.status_code} after retries")
        finally:
            _last_hit = time.time()


# ---- Buildup classification ------------------------------------------------
def classify(spot_chg: float | None, oi_chg: float | None) -> str:
    """4-quadrant buildup from spot price change vs total OI change."""
    if spot_chg is None or oi_chg is None:
        return ""
    if spot_chg > 0 and oi_chg > 0:
        return "Long Buildup"
    if spot_chg < 0 and oi_chg > 0:
        return "Short Buildup"
    if spot_chg < 0 and oi_chg < 0:
        return "Long Unwinding"
    if spot_chg > 0 and oi_chg < 0:
        return "Short Covering"
    return ""  # no move on an axis -> unclassified


# ---- Prev close (daily bhavcopy, cached per day) --------------------------
_prev: dict = {"day": None, "map": {}, "asof": None}


def load_prev_close():
    """Prev-close per stock from the most recent security bhavcopy.
    Walks back from yesterday to skip weekends/holidays. Cached once/day."""
    today = dt.date.today()
    if _prev["day"] == today.isoformat() and _prev["map"]:
        return _prev["map"], _prev["asof"]
    for back in range(1, 11):  # start yesterday; today's isn't published intraday
        d = today - dt.timedelta(days=back)
        stamp = d.strftime("%d%m%Y")
        try:
            raw = nse_get(BHAV.format(d=stamp), referer=HOME, accept="text/csv,*/*")
        except Exception as e:  # holiday (404) or a blocked fetch: try the day before
            logger.debug("no bhavcopy for %s: %s", stamp, e)
            continue
        if len(raw) < 1000:
            continue
        m = {}
        for row in csv.DictReader(io.StringIO(raw.decode("utf-8", "replace"))):
            row = {k.strip(): (v.strip() if v else v) for k, v in row.items()}
            if row.get("SERIES") != "EQ":
                continue
            try:
                m[row["SYMBOL"]] = float(row["CLOSE_PRICE"])
            except (KeyError, ValueError):
                pass
        if m:
            _prev.update(day=today.isoformat(), map=m, asof=d.isoformat())
            log(f"prev-close loaded: {len(m)} stocks as of {d.isoformat()}")
            return m, d.isoformat()
    raise RuntimeError("no recent bhavcopy found")


# ---- Live OI + spot (one bulk call) ---------------------------------------
def fetch_oi_spurts() -> list[SpurtRecord]:
    """[{symbol, changeInOI, underlyingValue}, ...] for all F&O underlyings."""
    data = json.loads(nse_get(OI_SPURTS, referer=HOME)).get("data", [])
    out = []
    for r in data:
        sym = r.get("symbol", "")
        if sym and sym not in INDICES:
            out.append(r)
    return out


# ---- Background scanner (fills the shared snapshot) ------------------------
_snap_lock = threading.Lock()


SNAPSHOT: list[BuildupRow] = []
STATE: ScanState = {"cycle": 0, "count": 0, "updated": None, "prevAsOf": None, "error": None}


# ---- Intraday history (record every cycle -> replay by time) ---------------
# NSE gives only the live snapshot, so to "view 10:30" we record our own 30s
# snapshots to a daily JSONL and serve the one at/just-before a requested time.
HIST_DIR = HERE / "history"
_hist_lock = threading.Lock()
HISTORY: list[dict] = []  # [{"ts": float, "rows": [...]}] for the current day
_hist_day = None  # "YYYY-MM-DD" the in-memory HISTORY belongs to


def _hist_file(day):
    return HIST_DIR / f"history-{day}.jsonl"


def _hist_row(r: BuildupRow) -> dict:
    """Only the displayed fields (prevClose is a constant baseline -> dropped)."""
    return {
        "symbol": r["symbol"],
        "spotChg": r["spotChg"],
        "spot": r["spot"],
        "volume": r["volume"],
        "oiChg": r["oiChg"],
        "signal": r["signal"],
        "reversal": r.get("reversal", ""),
        "revStars": r.get("revStars", 0),
    }


def load_history(day):
    global HISTORY, _hist_day
    HISTORY, _hist_day = [], day
    f = _hist_file(day)
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                try:
                    HISTORY.append(json.loads(line))
                except ValueError:
                    pass
        log(f"history: recovered {len(HISTORY)} snapshots for {day}")


def record_history(ts, rows):
    global HISTORY, _hist_day
    day = time.strftime("%Y-%m-%d", time.localtime(ts))
    snap = {"ts": ts, "rows": [_hist_row(r) for r in rows]}
    with _hist_lock:
        if day != _hist_day:  # new trading day -> fresh log
            HISTORY, _hist_day = [], day
        HISTORY.append(snap)
    try:
        HIST_DIR.mkdir(exist_ok=True)
        with open(_hist_file(day), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(snap) + "\n")
    except OSError:
        logger.exception("history write failed; replay for this cycle is lost")


def history_at(hhmm):
    """Snapshot recorded at/just-before HH:MM today. Returns (snap_dict, note)."""
    try:
        h, m = (int(x) for x in hhmm.split(":")[:2])
    except (ValueError, AttributeError):
        return None, "bad time format"
    with _hist_lock:
        snaps = list(HISTORY)
    if not snaps:
        return None, "no history recorded yet today"
    lt = time.localtime(snaps[-1]["ts"])  # anchor to the recorded day
    target = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, h, m, 59, 0, 0, -1))
    chosen = None
    for s in snaps:
        if s["ts"] <= target:
            chosen = s
        else:
            break
    if chosen is None:  # asked before first record
        return snaps[0], "before first snapshot; showing earliest"
    return chosen, None


# ---- Reversal signal (from the recorded intraday price path) ---------------
# A reversal = price dipped below open then turned back up (BUY), or popped
# above open then rolled over (SELL) -- CONFIRMED by OI building + volume
# expanding. Built from our own 30s series (NSE has no intraday OHL feed).
_series_lock = threading.Lock()
SERIES: dict[str, list[dict]] = {}  # symbol -> [{"ts","spot","vol","oi"}, ...] for the day
SERIES_CAP = 1500


def update_series(ts, rows):
    with _series_lock:
        for r in rows:
            s = SERIES.setdefault(r["symbol"], [])
            s.append({"ts": ts, "spot": r["spot"], "vol": r["volume"], "oi": r["oiChg"]})
            if len(s) > SERIES_CAP:
                del s[0]


def _rebuild_series_from_history():
    with _series_lock:
        SERIES.clear()
        with _hist_lock:
            snaps = list(HISTORY)
        for snap in snaps:
            for r in snap["rows"]:
                SERIES.setdefault(r["symbol"], []).append(
                    {
                        "ts": snap["ts"],
                        "spot": r.get("spot"),
                        "vol": r.get("volume"),
                        "oi": r.get("oiChg"),
                    }
                )


def compute_reversal(sym):
    """Return (signal, stars): signal in {'BUY','SELL',''}, stars 0-3."""
    with _series_lock:
        s = list(SERIES.get(sym, []))
    spots = [p["spot"] for p in s if p["spot"] is not None]
    vols = [p["vol"] for p in s if p["vol"] is not None]
    if len(spots) < REV_MIN_PTS or len(vols) < REV_MIN_PTS:
        return "", 0
    O, C, H, L = spots[0], spots[-1], max(spots), min(spots)
    cur_oi = s[-1]["oi"] or 0
    ref = spots[-1 - REV_TURN] if len(spots) > REV_TURN else spots[0]  # momentum anchor
    # volume expansion: recent traded rate vs the day's average rate (vol is cumulative)
    span = min(REV_TURN, len(vols) - 1)
    recent_rate = (vols[-1] - vols[-1 - span]) / span if span > 0 else 0
    avg_rate = (vols[-1] - vols[0]) / (len(vols) - 1) if len(vols) > 1 else 0
    vol_exp = avg_rate > 0 and recent_rate >= avg_rate * REV_VOL
    if not (cur_oi > 0 and vol_exp):  # strict: OI + volume both mandatory
        return "", 0
    if L < O and O:  # dipped below open -> look for bounce
        recov = (C - L) / L * 100
        if recov >= REV_MOVE and C > ref:  # recovered off low + rising now
            stars = 1 + (1 if C > O else 0) + (1 if recov >= 2 * REV_MOVE else 0)
            return "BUY", min(stars, 3)
    if H > O and O:  # popped above open -> look for rollover
        drop = (H - C) / H * 100
        if drop >= REV_MOVE and C < ref:  # dropped off high + falling now
            stars = 1 + (1 if C < O else 0) + (1 if drop >= 2 * REV_MOVE else 0)
            return "SELL", min(stars, 3)
    return "", 0


def build_rows(prev: dict[str, float], spurts: list[SpurtRecord]) -> list[BuildupRow]:
    """Join prev-close with the live OI-spurts feed into classified table rows."""
    rows: list[BuildupRow] = []
    for r in spurts:
        sym = r["symbol"]
        spot = r.get("underlyingValue")
        oi_chg = r.get("changeInOI")
        pc = prev.get(sym)
        spot_chg = ((spot - pc) / pc * 100) if (pc and spot) else None
        rows.append(
            {
                "symbol": sym,
                "spot": spot,  # live LTP
                "prevClose": pc,
                "spotChg": round(spot_chg, 2) if spot_chg is not None else None,
                "volume": r.get("volume"),  # F&O volume
                "oiChg": oi_chg,
                "signal": classify(spot_chg, oi_chg),
            }
        )
    return rows


def scan_once(now: float | None = None) -> list[BuildupRow]:
    """One refresh: fetch, classify, score reversals, publish, record history."""
    prev, asof = load_prev_close()
    rows = build_rows(prev, fetch_oi_spurts())
    now = time.time() if now is None else now
    update_series(now, rows)  # extend per-stock price path
    for row in rows:  # then read it for the reversal call
        rev, stars = compute_reversal(row["symbol"])
        row["reversal"], row["revStars"] = rev, stars
    rows.sort(key=lambda x: x["symbol"])
    with _snap_lock:
        SNAPSHOT[:] = rows
        STATE.update(
            {
                "cycle": STATE["cycle"] + 1,
                "count": len(rows),
                "updated": now,
                "prevAsOf": asof,
                "error": None,
            }
        )
    record_history(now, rows)
    log(f"cycle {STATE['cycle']}: {len(rows)} stocks (prev close {asof})")
    return rows


def scan_loop():
    while True:
        try:
            scan_once()
        except Exception as e:
            with _snap_lock:
                STATE["error"] = str(e)
            logger.exception("scan failed: %s", e)
        time.sleep(REFRESH)


# small inline favicon (up/down arrows) -> kills the /favicon.ico 404
FAVICON = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
    b'<rect width="16" height="16" fill="#4a7a4a"/>'
    b'<path d="M4 10 L7 5 L10 10 Z" fill="#c6efce"/>'
    b'<path d="M6 6 L12 6 L9 11 Z" fill="#ffc7ce"/></svg>'
)


HHMM = re.compile(r"^([01]?\d|2[0-3]):[0-5]\d$")


def health():
    """Liveness plus scan freshness for /healthz and the container healthcheck."""
    with _snap_lock:
        state = dict(STATE)
    age = time.time() - state["updated"] if state["updated"] else None
    stale = age is None or age > 3 * REFRESH
    return {
        "status": "degraded" if (state["error"] or stale) else "ok",
        "service": "buildup-scanner",
        "cycle": state["cycle"],
        "count": state["count"],
        "lastUpdateAgeSeconds": round(age, 1) if age is not None else None,
        "error": state["error"],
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

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/favicon.ico":
            return self._send(FAVICON, "image/svg+xml", extra={"Cache-Control": "max-age=86400"})
        if path == "/healthz":
            return self._send(json.dumps(health()), "application/json")
        if path == "/api/scan":
            at = parse_qs(urlparse(self.path).query).get("at", [""])[0].strip()
            if at and not HHMM.match(at):
                return self._send(
                    json.dumps({"error": "at must be HH:MM (24h)"}), "application/json", code=400
                )
            if at:  # replay a recorded time today
                snap, note = history_at(at)
                if snap:
                    payload = {
                        "rows": snap["rows"],
                        "meta": {
                            "historical": True,
                            "at": at,
                            "recordedAt": snap["ts"],
                            "count": len(snap["rows"]),
                            "note": note,
                        },
                    }
                else:
                    payload = {"rows": [], "meta": {"historical": True, "at": at, "error": note}}
            else:
                with _snap_lock:
                    payload = {"rows": list(SNAPSHOT), "meta": dict(STATE)}
            return self._send(json.dumps(payload), "application/json")
        if path == "/":
            self.path = "/index.html"
        return super().do_GET()

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    configure_logging("buildup-scanner")
    if not _HAVE_CURL_CFFI:
        log("WARNING: curl_cffi missing -> live data disabled. pip install curl_cffi")
    load_history(time.strftime("%Y-%m-%d"))  # recover today's snapshots on restart
    _rebuild_series_from_history()  # seed reversal price paths from recovery
    threading.Thread(target=scan_loop, daemon=True).start()
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    with socketserver.ThreadingTCPServer(("", PORT), Handler) as httpd:
        log(
            f"F&O buildup scanner -> http://localhost:{PORT}"
            f"  (refresh {REFRESH}s, throttle {MIN_INTERVAL}s)"
        )
        httpd.serve_forever()
