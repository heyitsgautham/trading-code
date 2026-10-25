"""I13 crypto short-horizon reversal: hourly perp loader, PIT universe,
wide panels and the z-score signal inputs.

Moved out of i13_reversal_bt.py unchanged; i13_reversal_bt re-exports every name.
See docs/PREREG-I13.md."""

import glob
import os
import sys

import numpy as np
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import i11_core
from i11_tsmom_bt import build_universe_by_year

PERP_1H_DIR = os.path.join(BASE, "data", "crypto_perp_1h")
CACHE_HOURLY_DIR = os.path.join(BASE, "data", "cache_crypto_hourly")
FUND_WIDE_DIR = os.path.join(BASE, "data", "crypto_funding_wide")
FUND_FALLBACK_DIR = os.path.join(BASE, "data", "crypto_funding")
RESULTS_DIR = os.path.join(BASE, "results")

IS_START, IS_END = "2022-01-01", "2024-12-31"
OOS_START, OOS_END = "2025-01-01", "2026-07-31"
IS_HOURS = int((pd.Timestamp(IS_END) + pd.Timedelta(23, unit="h") - pd.Timestamp(IS_START))
               / pd.Timedelta(1, unit="h")) + 1  # 26304 for the locked window

VOL_WINDOW_H = 30 * 24   # trailing 30-day HOURLY return vol, 720 hours
MIN_DAYS = 200            # house default, matches i11_core/i11/i12
K_MAX_CONCURRENT = 10     # PREREG section 3/4, fixed, NOT swept
LIQUID_N_DEFAULT = 50     # PREREG section 4, fixed, NOT swept

# locked grid, PREREG section 4 - 72 cells
W_GRID = [4, 12, 24]
Z_GRID = [2.0, 3.0, 4.0]
H_GRID = [4, 12, 24, 72]
SIDE_GRID = ["long", "short"]

COST_BPS_SIDE_DEFAULT = 8.0
NULL_RANDOM_SEED = 7
NULL_RANDOM_OVERSAMPLE = 4.0


# --------------------------------------------------------------------------
# hourly loading (hourly analogue of i11_core.load_daily(), see module
# docstring for why load_daily() itself is not reused)
# --------------------------------------------------------------------------

def _list_symbol_files(directory):
    if not os.path.isdir(directory):
        return []
    out = []
    for p in sorted(glob.glob(os.path.join(directory, "*.csv.gz"))):
        if os.path.basename(p).startswith("_"):
            continue
        out.append(p)
    return out


def _hourly_cache_path(symbol):
    return os.path.join(CACHE_HOURLY_DIR, f"perp_1h__{symbol}.csv.gz")


def load_hourly(symbols=None):
    """dict[symbol -> DataFrame(open, close)], hourly, UTC-naive, indexed by
    bar-open datetime, from data/crypto_perp_1h/. Per-symbol cache under
    data/cache_crypto_hourly/, rebuilt only when the source file's mtime is
    newer than the cache file's (mirrors i11_core.load_daily()'s cache
    invalidation exactly). Skips unreadable/truncated/empty files, counts and
    reports.

    Returns (dict, n_skipped)."""
    os.makedirs(CACHE_HOURLY_DIR, exist_ok=True)
    files = _list_symbol_files(PERP_1H_DIR)
    out, skipped = {}, 0
    for path in files:
        sym = os.path.basename(path).replace(".csv.gz", "")
        if symbols is not None and sym not in symbols:
            continue
        cpath = _hourly_cache_path(sym)
        df = None
        if os.path.exists(cpath) and os.path.getmtime(cpath) >= os.path.getmtime(path):
            try:
                cached = pd.read_csv(cpath, parse_dates=["datetime"])
                if not cached.empty:
                    df = cached.set_index("datetime")
            except Exception:
                df = None
        if df is None:
            try:
                if os.path.getsize(path) == 0:
                    skipped += 1
                    continue
                raw = pd.read_csv(path, usecols=["datetime", "open", "close"],
                                   parse_dates=["datetime"])
            except Exception:
                skipped += 1
                continue
            if raw.empty:
                skipped += 1
                continue
            df = raw.set_index("datetime").sort_index()
            df = df[~df.index.duplicated(keep="first")]
            try:
                df.to_csv(cpath)
            except Exception:
                pass  # cache write failure is not fatal, just slower next run
        out[sym] = df
    print(f"i13: load_hourly symbols={len(out)} skipped={skipped}", flush=True)
    return out, skipped


def build_universe(years, n=LIQUID_N_DEFAULT):
    """{year: [perp symbols]}, PIT liquid-N via i11_core.pit_universe(),
    through i11_tsmom_bt.build_universe_by_year() for the disclosed year-1
    bootstrap exception. REUSES i11_core.pit_universe() exactly, per task
    instructions - not reimplemented."""
    daily = i11_core.load_daily()
    print(f"i13: universe daily load source={i11_core.LAST_LOAD_SOURCE} "
          f"symbols={i11_core.LAST_LOAD_N_SYMBOLS} skipped={i11_core.LAST_LOAD_N_SKIPPED}",
          flush=True)
    return build_universe_by_year(daily, years, n, MIN_DAYS)


def union_symbols(universe_by_year):
    s = set()
    for syms in universe_by_year.values():
        s |= set(syms)
    return s


# --------------------------------------------------------------------------
# panel construction
# --------------------------------------------------------------------------

def build_panels(hourly_dict):
    """(open_wide, close_wide), columns = symbols, reindexed onto a
    CONTINUOUS hourly pd.date_range spanning the loaded data's min..max
    timestamp. The continuous reindex is load-bearing: it guarantees bar
    position i+1 is EXACTLY one hour after bar position i for every symbol,
    so entry/exit bar arithmetic (t+1, t+1+H) is exact integer offsetting,
    never dependent on a particular symbol's own (possibly gappy) raw index.
    Missing bars (a symbol not yet listed, delisted, or with a genuine data
    hole) become NaN and are filtered out downstream wherever a trade would
    need that bar's price."""
    opens = {s: df["open"] for s, df in hourly_dict.items()}
    closes = {s: df["close"] for s, df in hourly_dict.items()}
    open_raw = pd.DataFrame(opens).sort_index()
    close_raw = pd.DataFrame(closes).sort_index()
    full_idx = pd.date_range(close_raw.index.min(), close_raw.index.max(), freq="1h")
    open_wide = open_raw.reindex(full_idx)
    close_wide = close_raw.reindex(full_idx)
    return open_wide, close_wide, full_idx


def eligibility_mask(full_idx, columns, universe_by_year):
    """Bool DataFrame, shape (len(full_idx), len(columns)) - True where
    `columns[j]` is in that YEAR's PIT universe. Year of bar i is
    full_idx[i].year; membership for year Y depends only on Y-1 data (or the
    disclosed 2022 bootstrap), already baked into universe_by_year by
    build_universe()/build_universe_by_year() - this function only broadcasts
    that per-year membership across the hourly bar grid, no new lookahead is
    introduced here."""
    elig = pd.DataFrame(False, index=full_idx, columns=columns)
    years = full_idx.year.values
    for yr, syms in universe_by_year.items():
        rows = years == yr
        cols = [s for s in syms if s in elig.columns]
        if not cols or not rows.any():
            continue
        elig.loc[rows, cols] = True
    return elig


def compute_vol_h(close_wide):
    """Trailing 30-day (720h) HOURLY log-return volatility, NOT annualised -
    NOT i11_core.realised_vol() (that function is daily-window,
    sqrt(365)-annualised; PREREG section 3 standardises the W-hour return
    directly by the raw hourly vol, no horizon or annualisation scaling).
    Rolling window is right-aligned by construction (pandas default): vol_h
    at row t uses rows [t-719, t] inclusive, never t+1 or later - see
    self-check 2."""
    logret = np.log(close_wide / close_wide.shift(1))
    vol_h = logret.rolling(VOL_WINDOW_H, min_periods=VOL_WINDOW_H).std(ddof=1)
    return vol_h


def compute_retW(close_wide, W):
    """Log return over the trailing W hours, ending at (and using) row t -
    np.log(close[t]/close[t-W]). Right-aligned, no lookahead - see self-check 1."""
    return np.log(close_wide / close_wide.shift(W))


def compute_z(close_wide, vol_h, W):
    retW = compute_retW(close_wide, W)
    with np.errstate(invalid="ignore", divide="ignore"):
        z = retW / vol_h
    return z
