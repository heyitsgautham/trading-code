"""I14 NIFTY weekly short-premium: lot and margin schedule, IST time helpers,
Dhan 1m option series loader and the front-week expiry calendar.

Moved out of i14_shortprem_bt.py unchanged; i14_shortprem_bt re-exports every name.
See docs/PREREG-I14.md."""

import json
import sys
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


DATA_DIR = HERE / "data"
OPT_DIR = DATA_DIR / "dhan_options_1m" / "NIFTY" / "WEEK"
BHAV_DIR = DATA_DIR / "bhav_full"
CACHE_DIR = DATA_DIR / "cache_nifty_straddle"
RESULTS_DIR = HERE / "results"

IST_OFFSET = 19800
EPOCH = pd.Timestamp("1970-01-01")

IS_START, IS_END = "2022-01-01", "2024-12-31"
OOS_START, OOS_END = "2025-01-01", "2026-07-08"

SESSION_START, SESSION_END = time(9, 15), time(15, 30)
SQUARE_OFF = time(15, 15)

WING_DEFAULT = 5
STRIKE_STEP = 50.0

LOT_SWITCH_DATE = date(2024, 11, 1)
LOT_BEFORE, LOT_AFTER = 50, 75

CAP = 500_000.0  # nominal Rs 5L, used for all tail/drawdown ratio reporting

# margin approximation - see module docstring "Margin" section
MARGIN_REF_SPOT = 25000.0
MARGIN_REF_LOT = 75.0
MARGIN_BASE_NAKED = 200_000.0     # midpoint of PREREG's stated 1.8-2.2L/lot
MARGIN_BASE_IRONFLY = 65_000.0    # midpoint of PREREG's stated 50-80k/lot

ENTRY_GRID = ["09:30", "10:15", "11:00", "12:15"]
DTE_GRID = [0, 1, 2]
SL_GRID = [1.3, 1.6, 2.0]
TP_GRID = [0.35, 0.60, None]
STRUCT_GRID = ["ironfly", "naked"]


# ===========================================================================
# lot size, margin
# ===========================================================================

def lot_size(d):
    """NIFTY lot size by date: 50 before 2024-11-01, 75 from that date on
    (PREREG wording: "75 from 2024-11 onward and 50 before that")."""
    if isinstance(d, str):
        d = date.fromisoformat(d)
    return LOT_AFTER if d >= LOT_SWITCH_DATE else LOT_BEFORE


def margin_naked(spot, lot):
    return MARGIN_BASE_NAKED * (spot / MARGIN_REF_SPOT) * (lot / MARGIN_REF_LOT)


def margin_ironfly(spot, lot):
    return MARGIN_BASE_IRONFLY * (spot / MARGIN_REF_SPOT) * (lot / MARGIN_REF_LOT)


# ===========================================================================
# timestamp handling - ts is epoch seconds UTC, IST = ts + 19800
# ===========================================================================

def ist_to_ts(day, t):
    """Inverse of pd.to_datetime(ts + 19800, unit='s'): given an IST
    wall-clock (day, time), return the raw `ts` value that would produce it.
    Pure calendar arithmetic on naive timestamps - never touches the local
    system timezone."""
    ist_dt = pd.Timestamp(datetime.combine(day, t))
    return int((ist_dt - EPOCH).total_seconds()) - IST_OFFSET


def in_session(t):
    return SESSION_START <= t <= SESSION_END


# ===========================================================================
# data loading - 6 of the 42 WEEK series files, cached, IS window only
# ===========================================================================

def _wing_fname(offset, side):
    off = "ATM" if offset == 0 else f"ATM{offset:+d}"
    return f"{off}_{side}.parquet"


def load_series(fname):
    """One WEEK series file, trimmed to session hours + the IS window, with
    day/tod columns added. Cached under data/cache_nifty_straddle/,
    mtime-invalidated against the source parquet (mirrors i13_reversal_bt's
    _hourly_cache_path pattern). Deliberately never extends past IS_END -
    OOS data is never read/cached by this script at all."""
    src = OPT_DIR / fname
    if not src.exists():
        raise FileNotFoundError(f"missing NIFTY WEEK series file: {src}")
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache = CACHE_DIR / (fname.replace(".parquet", "") + "__is.parquet")
    if cache.exists() and cache.stat().st_mtime >= src.stat().st_mtime:
        return pd.read_parquet(cache)
    df = pd.read_parquet(src, columns=["ts", "open", "high", "low", "close", "strike", "spot"])
    dt = pd.to_datetime(df["ts"] + IST_OFFSET, unit="s")
    df["day"] = dt.dt.date
    df["tod"] = dt.dt.time
    df = df[(df["tod"] >= SESSION_START) & (df["tod"] <= SESSION_END)]
    is_start_d, is_end_d = date.fromisoformat(IS_START), date.fromisoformat(IS_END)
    df = df[(df["day"] >= is_start_d) & (df["day"] <= is_end_d)]
    df = df.sort_values("ts").reset_index(drop=True)
    df.to_parquet(cache)
    return df


def to_ts_dict(df):
    d = {}
    for r in df.itertuples(index=False):
        d[r.ts] = r
    return d


def build_day_bars(call_raw, put_raw):
    """Structure-independent merged (call, put) OHLC+tod per day, sorted by
    ts - used only for the SL/TP/eod walk-forward scan (wing prices are
    fetched separately, only at the resolved entry_ts/exit_ts)."""
    c = call_raw[["ts", "open", "high", "low", "close", "day", "tod"]].add_suffix("_c")
    c = c.rename(columns={"ts_c": "ts"})
    p = put_raw[["ts", "open", "high", "low", "close"]].add_suffix("_p")
    p = p.rename(columns={"ts_p": "ts"})
    merged = c.merge(p, on="ts").sort_values("ts")
    out = {}
    for day, g in merged.groupby("day_c"):
        arr_ts = g["ts"].to_numpy()
        bars = list(zip(
            g["ts"].tolist(), g["open_c"].tolist(), g["high_c"].tolist(),
            g["low_c"].tolist(), g["close_c"].tolist(), g["open_p"].tolist(),
            g["high_p"].tolist(), g["low_p"].tolist(), g["close_p"].tolist(),
            g["tod_c"].tolist(),
        ))
        out[day] = (arr_ts, bars)
    return out


# ===========================================================================
# expiry / DTE calendar - inferred from bhav_full (option data has no
# expiry column, DATA-INVENTORY section 3)
# ===========================================================================

def list_bhav_days(start, end):
    days = []
    for f in sorted(BHAV_DIR.glob("*.csv.gz")):
        try:
            d = datetime.strptime(f.name[:8], "%Y%m%d").date()
        except ValueError:
            continue
        if start <= d <= end:
            days.append(d)
    return days


def nifty_front_week_expiry(day):
    f = BHAV_DIR / f"{day.strftime('%Y%m%d')}.csv.gz"
    if not f.exists():
        return None
    df = pd.read_csv(f, usecols=["FinInstrmTp", "TckrSymb", "XpryDt"])
    df = df[(df["FinInstrmTp"] == "IDO") & (df["TckrSymb"] == "NIFTY")]
    if df.empty:
        return None
    ex = sorted(pd.to_datetime(df["XpryDt"].unique()).date)
    ex = [e for e in ex if e >= day]
    return ex[0] if ex else None


def build_expiry_calendar(days):
    cache = CACHE_DIR / "expiry_calendar.json"
    if cache.exists():
        raw = json.load(open(cache))
        cal = {date.fromisoformat(k): date.fromisoformat(v) for k, v in raw.items()}
        if all(d in cal for d in days):
            return cal
    cal = {}
    for d in days:
        e = nifty_front_week_expiry(d)
        if e is not None:
            cal[d] = e
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    json.dump({d.isoformat(): e.isoformat() for d, e in cal.items()}, open(cache, "w"))
    return cal


def build_days_by_dte(is_start, is_end, buffer_days=15):
    is_start_d, is_end_d = date.fromisoformat(is_start), date.fromisoformat(is_end)
    all_days = list_bhav_days(is_start_d, is_end_d + timedelta(days=buffer_days))
    cal = build_expiry_calendar(all_days)
    idx = {d: i for i, d in enumerate(all_days)}
    days_by_dte = defaultdict(list)
    for d in all_days:
        if not (is_start_d <= d <= is_end_d):
            continue
        exp = cal.get(d)
        if exp is None or exp not in idx:
            continue
        dte = idx[exp] - idx[d]
        days_by_dte[dte].append(d)
    return dict(days_by_dte), cal, all_days
