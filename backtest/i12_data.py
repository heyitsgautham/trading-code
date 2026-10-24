"""I12 crypto cash-and-carry: spot/perp/funding symbol resolution, the hourly
loader and the PIT universe.

Moved out of i12_carry_bt.py unchanged; i12_carry_bt re-exports every name.
See docs/PREREG-I12.md."""

import glob
import os
import sys

import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "scripts"))
from fetch_binance_spot_wide import load_perp_symbols, resolve_universe

import crypto_funding as _cf
import i11_core
from i11_tsmom_bt import build_universe_by_year

SPOT_WIDE_DIR = os.path.join(BASE, "data", "crypto_spot_1h_wide")
SPOT_FALLBACK_DIR = os.path.join(BASE, "data", "crypto_spot_1h")
PERP_DIR = os.path.join(BASE, "data", "crypto_perp_1h")
FUND_WIDE_DIR = os.path.join(BASE, "data", "crypto_funding_wide")
FUND_FALLBACK_DIR = os.path.join(BASE, "data", "crypto_funding")
RESULTS_DIR = os.path.join(BASE, "results")

IS_START, IS_END = "2022-01-01", "2024-12-31"
OOS_START, OOS_END = "2025-01-01", "2026-07-31"

COST_PER_LEG_DEFAULT = 8.0   # bps per leg, one way
LEGS_ROUND_TRIP = 4          # spot in, perp in, spot out, perp out
T_EXIT = 0.0                 # fixed, not swept (PREREG section 4)
MIN_DAYS = 200                # fixed, not swept - matches i11_core/i11 house default
LIQUID_N_DEFAULT = 250        # fixed, not swept - effectively "all eligible symbols";
                               # PIT machinery still applies (no lookahead, min_days).

# locked grid, PREREG section 4 - 48 cells
T_GRID = [0.5, 2.0, 5.0, 10.0]         # bps per 8h, trailing mean
MAXH_GRID = [720, 2160, 4320]          # hours
L_GRID = [21, 63]                      # settlements
N_GRID = [10, 25]                      # max concurrent pairs

# I9's original 49-symbol static universe, for the P5 replication control
# ONLY (docs/PREREG-I12.md section 4: "T=0.5/MAXH=720/L=21 is the I9
# replication cell... restrict to I9's original 49-symbol spot universe").
LEGACY_LOOKBACK, LEGACY_MAXH, LEGACY_NPAIRS = 21, 720, 10


# --------------------------------------------------------------------------
# symbol resolution (reuses fetch_binance_spot_wide's exact matching logic,
# no network call - the local spot_usdt set is whatever files already exist)
# --------------------------------------------------------------------------

def _local_symbols(directory):
    out = set()
    for p in glob.glob(os.path.join(directory, "*.csv.gz")):
        try:
            if os.path.getsize(p) == 0:
                continue
        except OSError:
            continue
        out.add(os.path.basename(p)[:-len(".csv.gz")])
    return out


def resolve_symbol_map(legacy=False):
    """perp_symbol -> {spot_symbol, multiplier}, via
    fetch_binance_spot_wide.resolve_universe() reused unchanged, fed a LOCAL
    (no-network) spot_usdt set. legacy=True restricts the spot_usdt set to
    ONLY the legacy crypto_spot_1h/ directory (I9's original 49 symbols) -
    used solely for the P5 replication control."""
    if legacy:
        spot_usdt = _local_symbols(SPOT_FALLBACK_DIR)
    else:
        spot_usdt = _local_symbols(SPOT_WIDE_DIR) | _local_symbols(SPOT_FALLBACK_DIR)
    eligible, ineligible = resolve_universe(PERP_DIR, spot_usdt=spot_usdt)
    return eligible, ineligible


def _find_spot_file(spot_symbol, legacy=False):
    dirs = (SPOT_FALLBACK_DIR,) if legacy else (SPOT_WIDE_DIR, SPOT_FALLBACK_DIR)
    for d in dirs:
        p = os.path.join(d, f"{spot_symbol}.csv.gz")
        if os.path.exists(p) and os.path.getsize(p) > 0:
            return p, d
    return None, None


def _find_funding_dir(perp_symbol):
    for d in (FUND_WIDE_DIR, FUND_FALLBACK_DIR):
        p = os.path.join(d, f"{perp_symbol}.csv.gz")
        if os.path.exists(p) and os.path.getsize(p) > 0:
            return d
    return None


# --------------------------------------------------------------------------
# data loading
# --------------------------------------------------------------------------

def load_all(legacy=False):
    """Return (spot_wide, perp_wide, fund_wide, eligible_map, meta).

    spot_wide / perp_wide: DataFrame, columns = PERP symbol, hourly close.
    spot_wide values are the resolved spot close ALIGNED to perp scale
    (raw_close * multiplier) - a no-op for multiplier==1 symbols, and scale
    -invariant for the return math either way (see module docstring).
    fund_wide: DataFrame, columns = PERP symbol, decimal rate per settlement.
    eligible_map: perp_symbol -> {spot_symbol, multiplier} for symbols that
    actually loaded (spot + perp + funding all readable).
    meta: dict of provenance / skip counters for the report.
    """
    eligible, ineligible = resolve_symbol_map(legacy=legacy)
    perp_symbols = load_perp_symbols(PERP_DIR)

    spot_cols, perp_cols, fund_cols = {}, {}, {}
    used_map = {}
    n_skipped_perp_read = 0
    n_skipped_spot_read = 0
    n_skipped_no_funding = 0
    n_skipped_no_spot_map = 0
    spot_source_counts = {"wide": 0, "fallback": 0}
    fund_source_counts = {"wide": 0, "fallback": 0}

    for p in perp_symbols:
        if p not in eligible:
            n_skipped_no_spot_map += 1
            continue
        info = eligible[p]
        spath, sdir = _find_spot_file(info["spot_symbol"], legacy=legacy)
        if spath is None:
            n_skipped_spot_read += 1
            continue
        fdir = _find_funding_dir(p)
        if fdir is None:
            n_skipped_no_funding += 1
            continue
        ppath = os.path.join(PERP_DIR, f"{p}.csv.gz")
        try:
            pdf = pd.read_csv(ppath, usecols=["datetime", "close"], parse_dates=["datetime"])
            if pdf.empty:
                raise ValueError("empty")
        except Exception:
            n_skipped_perp_read += 1
            continue
        try:
            sdf = pd.read_csv(spath, usecols=["datetime", "close"], parse_dates=["datetime"])
            if sdf.empty:
                raise ValueError("empty")
        except Exception:
            n_skipped_spot_read += 1
            continue
        fdf = _cf.load(p, data_dir=fdir)
        if fdf.empty:
            n_skipped_no_funding += 1
            continue

        perp_cols[p] = pdf.set_index("datetime")["close"].sort_index()
        perp_cols[p] = perp_cols[p][~perp_cols[p].index.duplicated(keep="first")]
        spot_close = sdf.set_index("datetime")["close"].sort_index()
        spot_close = spot_close[~spot_close.index.duplicated(keep="first")]
        spot_cols[p] = spot_close * info["multiplier"]
        fund_cols[p] = fdf.set_index("datetime")["rate"].sort_index()
        used_map[p] = info
        spot_source_counts["wide" if sdir == SPOT_WIDE_DIR else "fallback"] += 1
        fund_source_counts["wide" if fdir == FUND_WIDE_DIR else "fallback"] += 1

    spot_wide = pd.DataFrame(spot_cols).sort_index()
    perp_wide = pd.DataFrame(perp_cols).sort_index()
    fund_wide = pd.DataFrame(fund_cols).sort_index()

    meta = dict(
        n_perp_symbols_seen=len(perp_symbols),
        n_eligible=len(used_map),
        n_skipped_no_spot_map=n_skipped_no_spot_map,
        n_skipped_spot_read=n_skipped_spot_read,
        n_skipped_perp_read=n_skipped_perp_read,
        n_skipped_no_funding=n_skipped_no_funding,
        spot_source_counts=spot_source_counts,
        fund_source_counts=fund_source_counts,
        ineligible_perp_no_spot=len(ineligible),
    )
    print(f"i12: legacy={legacy} eligible={len(used_map)}/{len(perp_symbols)} perp symbols "
          f"(spot_map skip={n_skipped_no_spot_map} spot_read skip={n_skipped_spot_read} "
          f"perp_read skip={n_skipped_perp_read} no_funding skip={n_skipped_no_funding}) "
          f"spot_source={spot_source_counts} fund_source={fund_source_counts}", flush=True)
    return spot_wide, perp_wide, fund_wide, used_map, meta


# --------------------------------------------------------------------------
# point-in-time universe
# --------------------------------------------------------------------------

def build_universe(eligible_perp_syms, years, liquid_n, legacy=False):
    """{year: [perp symbols]}. legacy=True: I9's original static 49-symbol
    universe, unchanged across all years (no PIT filtering - I9 has none;
    this mode exists solely for the P5 replication control). Otherwise: PIT
    liquid-N via i11_core.pit_universe(), through
    i11_tsmom_bt.build_universe_by_year() for the disclosed year-1 bootstrap
    exception (crypto data starts exactly 2022-01-01, so 2022 has no prior-
    year data anywhere in the archive - same house convention as I11/I11b)."""
    if legacy:
        return {y: sorted(eligible_perp_syms) for y in years}
    daily = i11_core.load_daily(symbols=eligible_perp_syms)
    return build_universe_by_year(daily, years, liquid_n, MIN_DAYS)
