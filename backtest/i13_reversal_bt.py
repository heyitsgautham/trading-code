#!/usr/bin/env python
"""I13 - liquidation-cascade reversal on Binance perps.

Locked spec: docs/PREREG-I13.md. IS-only sweep, 2022-01-01..2024-12-31. The
OOS split (2025-01-01..2026-07-31) is hard-blocked in main(), same house
convention as i11_tsmom_bt.py / i12_carry_bt.py - the IS gate (PREREG-I13
section 6) has not been passed and no OOS read is authorised this session.

Strategy (PREREG section 3). Hourly bars, PIT liquid-N (i11_core.pit_universe())
perp universe. At each hourly close, per eligible symbol, compute the return
over the trailing W hours, standardised (literally divided, no horizon
scaling) by that symbol's trailing 30-day (720h) HOURLY return volatility.
z <= -Z fires a long (crash) event, z >= +Z fires a short (spike) event.
Entry is a market order at the OPEN of the NEXT hourly bar after the event
bar - no lookahead, closed candles only. Exit is a pure time exit H hours
later, at that bar's open - no stop, no target, by design (PREREG section 2:
brackets have twice produced random-entry-equivalent results in this repo,
so I13 uses a fixed time exit only). Equal notional, at most K=10 concurrent
positions, gross capped at 1.0x, unlevered. Costs 8bps/side (16bps round
trip, default) plus real funding via crypto_funding.funding_bps()'s sign
convention. Long-only and short-only are separate cells, reported
separately (PREREG section 3).

Data sources, all read defensively (skip unreadable/truncated files, count
and report):
  - hourly perp OHLC: data/crypto_perp_1h/{SYM}.csv.gz (298 symbols). Same
    directory i11_core.load_daily()/i12_carry_bt.py already read; load_hourly()
    below is the HOURLY analogue of load_daily() - NOT a call to load_daily()
    itself, because load_daily() resamples straight to DAILY bars and throws
    away the hourly resolution this strategy needs. Its caching pattern
    (per-symbol cache file, mtime-invalidated against the source file) is
    mirrored here, writing to data/cache_crypto_hourly/ instead of
    cache_crypto_daily/, and keeping only the two columns (open, close) this
    strategy actually uses (no OHLC/volume needed for event detection or
    execution).
  - universe: i11_core.load_daily() (full 298-symbol daily resample, already
    cached) + i11_core.pit_universe(), through i11_tsmom_bt.build_universe_by_year()
    for the disclosed year-1 (2022) bootstrap exception - crypto data starts
    exactly 2022-01-01, so 2022 has no prior-year data anywhere in the
    archive (see i11_core.py's module docstring). Same house convention
    already used by I11/I12.
  - funding: real settlements via data/crypto_funding_wide/{SYM}.csv.gz
    (preferred, 297/298 symbols), fallback data/crypto_funding/{SYM}.csv.gz
    (legacy 51-symbol set), loaded through crypto_funding.load(). A
    vectorised cumulative-sum grid is built for speed (this strategy trades
    one leg at a time, not a spot/perp pair, so there is no I12-style /2
    convention here); self-check 6 cross-checks the vectorised sum against
    crypto_funding.funding_bps() directly on real data.

Return convention: gross_return = side_sign * (exit_open / entry_open - 1.0),
side_sign = +1 long, -1 short - a LINEAR sign flip, matching the convention
already used by i11_core.simulate_book (position P&L = sign * (price ratio -
1)), not literal short-sale compounding. This choice is load-bearing for
self-check 7: null_flip must mirror the real leg's gross return EXACTLY,
which only holds under a linear sign flip.

null_flip semantics (PREREG P4, "direction reversed"): the IDENTICAL trade
set as 'real' for the same (W, Z, H, side) - same symbol/entry_bar/exit_bar,
chosen by the same event detection under the same K-cap scheduler - with
side_sign flipped. This differs from I12's null_flip (which independently
re-selects an opposite-signed candidate pool): I13's self-check 7 requires
an EXACT mirror of the gross leg, only achievable by reusing the same trade
set. Disclosed here, not hidden.

null_random semantics (PREREG P4, "random entry times, matched count and
horizon"): draw random (symbol, entry_bar) pairs from the same PIT-eligible,
vol-populated decision-point pool 'real' could have chosen from, run them
through the IDENTICAL K-cap greedy scheduler, same H, truncated to n_real
accepted trades (an oversampled pool makes a shortfall negligible; any
shortfall is reported, not hidden).

Only pandas/numpy - scipy is not installed, t-stats are computed by hand. No
em-dashes. Not committed to git.
"""
import argparse
import glob
import heapq
import json
import os
import sys
import time
import warnings

import numpy as np
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import crypto_funding as _cf
import i11_core
from i11_tsmom_bt import build_universe_by_year

PERP_1H_DIR = os.path.join(BASE, "data", "crypto_perp_1h")
CACHE_HOURLY_DIR = os.path.join(BASE, "data", "cache_crypto_hourly")
FUND_WIDE_DIR = os.path.join(BASE, "data", "crypto_funding_wide")
FUND_FALLBACK_DIR = os.path.join(BASE, "data", "crypto_funding")
RESULTS_DIR = os.path.join(BASE, "results")

IS_START, IS_END = "2022-01-01", "2024-12-31"
OOS_START, OOS_END = "2025-01-01", "2026-07-31"
IS_HOURS = int((pd.Timestamp(IS_END) + pd.Timedelta(hours=23) - pd.Timestamp(IS_START))
               / pd.Timedelta(hours=1)) + 1  # 26304 for the locked window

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


# --------------------------------------------------------------------------
# event candidate extraction + K-cap greedy scheduler
# --------------------------------------------------------------------------

def bar_index(full_idx, ts):
    return int(full_idx.searchsorted(pd.Timestamp(ts)))


def extract_candidates(z, elig, Z, side, is_start_i, is_end_i):
    """From a wide z-score DataFrame, return (entry_bar, sym_idx, abs_z)
    numpy arrays for every EVENT bar t with entry_bar = t+1 falling inside
    [is_start_i, is_end_i]. entry_bar is a POSITION into the shared hourly
    index (see build_panels() - integer offsets are exact hour counts).
    side='long' fires on z <= -Z (crash), side='short' fires on z >= +Z
    (spike). Eligibility (PIT universe) is applied here, not upstream, so
    the same z matrix is reused across every (Z, side) combination."""
    zvals = z.to_numpy()
    elig_np = elig.reindex(columns=z.columns).to_numpy()
    if side == "long":
        fire = (zvals <= -Z) & elig_np
    else:
        fire = (zvals >= Z) & elig_np
    rows, cols = np.nonzero(fire)
    entry_bar = rows + 1
    keep = (entry_bar >= is_start_i) & (entry_bar <= is_end_i)
    entry_bar = entry_bar[keep]
    cols = cols[keep]
    abs_z = np.abs(zvals[rows[keep], cols])
    return entry_bar, cols, abs_z


def schedule_trades(entry_bar, sym_idx, abs_z, H, is_end_i, K=K_MAX_CONCURRENT):
    """Greedy, time-ordered, K-concurrent-slot scheduler - the ONLY place
    the K=10 cap is enforced (self-check 8). Processes candidate events in
    entry_bar order; within a tied entry_bar, the most extreme |z| events
    take priority for any open room (a disclosed, reasonable tie-break, not
    specified by PREREG). Positions exit at entry_bar+H exactly (pure time
    exit, self-check 4); a slot frees up for reuse the instant its holder's
    exit_bar is reached (same-bar reuse allowed, exits-before-entries at any
    given bar, matching the i12_carry_bt.run() convention).

    Trades whose exit_bar would fall after is_end_i are dropped BEFORE
    scheduling (keeps the IS sweep's trade lifecycle - entry through exit -
    fully inside the IS window; no OOS-period price/funding data is ever
    touched by an IS cell).

    Returns (entry_bar, exit_bar, sym_idx) numpy arrays of ACCEPTED trades,
    sorted by entry_bar."""
    exit_bar = entry_bar + H
    keep = exit_bar <= is_end_i
    entry_bar, sym_idx, abs_z, exit_bar = (entry_bar[keep], sym_idx[keep],
                                            abs_z[keep], exit_bar[keep])
    if len(entry_bar) == 0:
        return (np.array([], dtype=np.int64), np.array([], dtype=np.int64),
                np.array([], dtype=np.int64))

    order = np.lexsort((-abs_z, entry_bar))
    entry_bar = entry_bar[order]
    sym_idx = sym_idx[order]
    exit_bar = exit_bar[order]

    acc_entry, acc_exit, acc_sym = [], [], []
    open_heap = []
    n = len(entry_bar)
    i = 0
    while i < n:
        t = entry_bar[i]
        while open_heap and open_heap[0] <= t:
            heapq.heappop(open_heap)
        room = K - len(open_heap)
        j = i
        while j < n and entry_bar[j] == t:
            j += 1
        take = min(room, j - i)
        for k in range(i, i + take):
            heapq.heappush(open_heap, exit_bar[k])
            acc_entry.append(entry_bar[k])
            acc_exit.append(exit_bar[k])
            acc_sym.append(sym_idx[k])
        i = j
    return np.array(acc_entry, dtype=np.int64), np.array(acc_exit, dtype=np.int64), \
        np.array(acc_sym, dtype=np.int64)


def concurrent_series(entry_bar, exit_bar, is_start_i, is_end_i):
    """Per-hour open-position COUNT over [is_start_i, is_end_i], via a
    sweep-line diff array (increment at entry_bar, decrement at exit_bar).
    Used for the 'avg concurrent positions' metric and self-check 8's
    max-never-exceeds-K assertion."""
    span = is_end_i - is_start_i + 2
    diff = np.zeros(span, dtype=np.int64)
    if len(entry_bar):
        np.add.at(diff, entry_bar - is_start_i, 1)
        np.add.at(diff, exit_bar - is_start_i, -1)
    conc = np.cumsum(diff)[:-1]
    return conc


# --------------------------------------------------------------------------
# funding grid - vectorised cumulative-sum lookup, cross-checked against
# crypto_funding.funding_bps() in self-check 6
# --------------------------------------------------------------------------

def _find_funding_source(symbol):
    for d in (FUND_WIDE_DIR, FUND_FALLBACK_DIR):
        p = os.path.join(d, f"{symbol}.csv.gz")
        if os.path.exists(p) and os.path.getsize(p) > 0:
            return d
    return None


def build_funding_grid(symbols, full_idx):
    """DataFrame, index=full_idx, columns=symbols, rate at each settlement
    hour (0.0 elsewhere). Settlements land exactly on the hour (0/8/16 UTC
    per crypto_funding._self_check's own grid assertion), and full_idx is a
    continuous hourly grid starting on the hour, so a plain reindex aligns
    settlements exactly - verified below (n_aligned must equal the source
    row count, or a symbol is reported as misaligned rather than silently
    dropped)."""
    cols = {}
    misaligned = []
    no_funding = []
    for s in symbols:
        d = _find_funding_source(s)
        if d is None:
            cols[s] = pd.Series(0.0, index=full_idx)
            no_funding.append(s)
            continue
        df = _cf.load(s, data_dir=d)
        if df.empty:
            cols[s] = pd.Series(0.0, index=full_idx)
            no_funding.append(s)
            continue
        ser = df.set_index("datetime")["rate"]
        ser = ser[~ser.index.duplicated(keep="first")]
        # only settlements inside [full_idx.min(), full_idx.max()] can ever
        # be touched by a trade in this panel - restrict the alignment check
        # to that range so funding history extending past our loaded price
        # range (e.g. MATICUSDT's funding file runs to 2026-07-31 while its
        # perp price data ends 2024-09-11, see docs/DATA-INVENTORY.md #14b)
        # does not spuriously fail the check.
        ser_in_range = ser[(ser.index >= full_idx.min()) & (ser.index <= full_idx.max())]
        aligned = ser_in_range.reindex(full_idx)
        n_matched = aligned.notna().sum()
        if n_matched != len(ser_in_range):
            misaligned.append((s, len(ser_in_range), int(n_matched)))
        cols[s] = aligned.fillna(0.0)
    grid = pd.DataFrame(cols)
    if misaligned:
        warnings.warn(f"i13: funding settlement alignment mismatch for "
                       f"{len(misaligned)} symbols (first 5: {misaligned[:5]}) - "
                       f"these symbols' funding will undercount", stacklevel=2)
    if no_funding:
        print(f"i13: no funding data for {len(no_funding)}/{len(symbols)} symbols "
              f"(funding treated as 0): {no_funding[:10]}"
              f"{'...' if len(no_funding) > 10 else ''}", flush=True)
    return grid


def funding_cumsum_grid(fund_grid):
    return fund_grid.cumsum()


def funding_frac_for_trades(fund_cumsum_np, entry_bar, exit_bar, sym_idx, side_sign):
    """Vectorised funding cost, DECIMAL fraction, signed exactly like
    crypto_funding.funding_bps()/1e4: positive = cost, negative = credit.
    fsum = settlements strictly inside (entry_ts, exit_ts] = cumsum[exit] -
    cumsum[entry] (cumsum is INCLUSIVE at each row, so this difference
    excludes the entry row's own settlement and includes the exit row's -
    exactly the (open, closed] convention crypto_funding.funding_bps() uses,
    see self-check 6)."""
    fsum = fund_cumsum_np[exit_bar, sym_idx] - fund_cumsum_np[entry_bar, sym_idx]
    return side_sign * fsum


# --------------------------------------------------------------------------
# trade assembly + metrics
# --------------------------------------------------------------------------

def build_trades(entry_bar, exit_bar, sym_idx, columns, open_wide_np, full_idx,
                  side, fund_cumsum_np, cost_bps_side):
    side_sign = 1.0 if side == "long" else -1.0
    entry_open = open_wide_np[entry_bar, sym_idx]
    exit_open = open_wide_np[exit_bar, sym_idx]
    valid = np.isfinite(entry_open) & np.isfinite(exit_open) & (entry_open > 0)
    n_invalid = int((~valid).sum())
    entry_bar, exit_bar, sym_idx = entry_bar[valid], exit_bar[valid], sym_idx[valid]
    entry_open, exit_open = entry_open[valid], exit_open[valid]

    gross = side_sign * (exit_open / entry_open - 1.0)
    cost_frac = 2.0 * cost_bps_side / 1e4
    cost = np.full(len(gross), cost_frac)
    funding = funding_frac_for_trades(fund_cumsum_np, entry_bar, exit_bar, sym_idx, side_sign)
    net = gross - cost - funding

    syms = np.array(columns)[sym_idx]
    entry_ts = full_idx[entry_bar]
    exit_ts = full_idx[exit_bar]

    tr = pd.DataFrame(dict(
        sym=syms, entry_bar=entry_bar, exit_bar=exit_bar,
        t0=entry_ts, t1=exit_ts, hold_h=(exit_bar - entry_bar),
        gross=gross, cost=cost, funding=funding, net=net, side=side,
    ))
    return tr, n_invalid


def _tstat(x):
    x = np.asarray(x, dtype=float)
    n = len(x)
    if n < 2:
        return None
    sd = x.std(ddof=1)
    if sd <= 0:
        return None
    return float(x.mean() / (sd / np.sqrt(n)))


def overlap_adjusted_t(t, n, H):
    if t is None or n <= 0:
        return None
    eff_n = IS_HOURS / H
    return float(t * np.sqrt(min(eff_n, n) / n))


def cell_metrics(tr, W, Z, H, side, is_start_i, is_end_i):
    if tr.empty:
        return dict(n=0, W=W, Z=Z, H=H, side=side, eff_n=round(IS_HOURS / H, 2))
    net = tr["net"].to_numpy()
    n = len(net)
    t = _tstat(net)
    adj_t = overlap_adjusted_t(t, n, H)
    conc = concurrent_series(tr["entry_bar"].to_numpy(), tr["exit_bar"].to_numpy(),
                              is_start_i, is_end_i)
    per_year = tr.assign(y=tr["t1"].dt.year).groupby("y")["net"]
    per_year_bps = {int(k): round(float(v.mean() * 1e4), 3) for k, v in per_year}
    per_year_n = {int(k): int(len(v)) for k, v in per_year}
    out = dict(
        n=int(n), W=W, Z=Z, H=H, side=side,
        net_bps_per_trade=round(float(net.mean() * 1e4), 3),
        gross_bps_per_trade=round(float(tr["gross"].mean() * 1e4), 3),
        cost_bps_per_trade=round(float(tr["cost"].mean() * 1e4), 3),
        funding_bps_per_trade=round(float(tr["funding"].mean() * 1e4), 4),
        tstat=round(t, 3) if t is not None else None,
        adj_tstat=round(adj_t, 3) if adj_t is not None else None,
        eff_n=round(IS_HOURS / H, 2),
        avg_concurrent=round(float(conc.mean()), 3),
        max_concurrent=int(conc.max()) if len(conc) else 0,
        pf=(round(float(net[net > 0].sum() / -net[net < 0].sum()), 3)
            if (net < 0).any() else None),
        frac_pos=round(float((net > 0).mean()), 4),
        worst_trade_bps=round(float(net.min() * 1e4), 3),
        pct5_trade_bps=round(float(np.percentile(net, 5) * 1e4), 3),
        per_year_bps=per_year_bps,
        per_year_n=per_year_n,
    )
    return out


# --------------------------------------------------------------------------
# high-level per-cell driver (shared by sweep, single-cell CLI, mechanism study)
# --------------------------------------------------------------------------

class Context:
    """Bag of pre-computed, cell-independent state: panels, eligibility,
    funding cumsum, bar bookkeeping. Built once per (liquid_n, cost) run and
    reused across every (W, Z, H, side) cell so the expensive vectorised
    steps (rolling vol, funding grid) happen exactly once."""

    def __init__(self, liquid_n=LIQUID_N_DEFAULT):
        self.liquid_n = liquid_n
        years = sorted(set(pd.date_range(IS_START, IS_END, freq="D").year))
        self.universe_by_year = build_universe(years, liquid_n)
        for y in years:
            print(f"  universe {y}: {len(self.universe_by_year.get(y, []))} symbols", flush=True)
        syms = union_symbols(self.universe_by_year)
        hourly, n_skipped = load_hourly(symbols=syms)
        self.n_skipped = n_skipped
        self.n_requested = len(syms)
        self.n_loaded = len(hourly)
        self.open_wide, self.close_wide, self.full_idx = build_panels(hourly)
        self.open_np = self.open_wide.to_numpy()
        self.columns = list(self.open_wide.columns)
        self.elig = eligibility_mask(self.full_idx, self.columns, self.universe_by_year)
        self.vol_h = compute_vol_h(self.close_wide)
        self.fund_grid = build_funding_grid(self.columns, self.full_idx)
        self.fund_cumsum_np = funding_cumsum_grid(self.fund_grid).to_numpy()
        self.is_start_i = bar_index(self.full_idx, IS_START)
        self.is_end_i = bar_index(self.full_idx, IS_END + " 23:00:00")
        self._z_cache = {}

    def z_for(self, W):
        if W not in self._z_cache:
            self._z_cache[W] = compute_z(self.close_wide, self.vol_h, W)
        return self._z_cache[W]


def run_cell(ctx, W, Z, H, side, mode="real", cost_bps_side=COST_BPS_SIDE_DEFAULT,
             seed=NULL_RANDOM_SEED, n_target=None):
    """Return a trades DataFrame for one (W, Z, H, side) cell, one of
    mode in {real, null_flip, null_random}.

    null_flip reuses the REAL cell's own trade set (same symbol/entry/exit)
    with side flipped - see module docstring.
    null_random draws n_target (or the real cell's own n, if n_target is
    None) random (symbol, entry_bar) pairs from the same PIT-eligible,
    vol-populated pool, then runs the SAME K-cap scheduler - see module
    docstring."""
    z = ctx.z_for(W)
    entry_bar, sym_idx, abs_z = extract_candidates(z, ctx.elig, Z, side,
                                                     ctx.is_start_i, ctx.is_end_i)

    if mode in ("real", "null_flip"):
        acc_entry, acc_exit, acc_sym = schedule_trades(entry_bar, sym_idx, abs_z, H,
                                                         ctx.is_end_i)
        real_side = side if mode == "real" else ("short" if side == "long" else "long")
        tr, n_invalid = build_trades(acc_entry, acc_exit, acc_sym, ctx.columns,
                                      ctx.open_np, ctx.full_idx, real_side,
                                      ctx.fund_cumsum_np, cost_bps_side)
        return tr, n_invalid

    if mode == "null_random":
        if n_target is None:
            real_entry, real_exit, real_sym = schedule_trades(entry_bar, sym_idx, abs_z, H,
                                                                ctx.is_end_i)
            n_target = len(real_entry)
        if n_target == 0:
            return pd.DataFrame(), 0
        rng = np.random.default_rng(seed)
        valid_mask = (ctx.elig.to_numpy()) & np.isfinite(ctx.vol_h.reindex(
            columns=ctx.columns).to_numpy())
        pool_rows, pool_cols = np.nonzero(valid_mask)
        pool_entry_bar = pool_rows + 1
        keep = (pool_entry_bar >= ctx.is_start_i) & (pool_entry_bar <= ctx.is_end_i - H)
        pool_entry_bar, pool_cols = pool_entry_bar[keep], pool_cols[keep]
        if len(pool_entry_bar) == 0:
            return pd.DataFrame(), 0
        n_draw = min(len(pool_entry_bar), int(max(n_target * NULL_RANDOM_OVERSAMPLE, 200)))
        draw_idx = rng.choice(len(pool_entry_bar), size=n_draw, replace=False)
        rnd_entry_bar = pool_entry_bar[draw_idx]
        rnd_cols = pool_cols[draw_idx]
        rnd_abs_z = rng.random(n_draw)  # arbitrary, unbiased tie-break for the scheduler
        acc_entry, acc_exit, acc_sym = schedule_trades(rnd_entry_bar, rnd_cols, rnd_abs_z, H,
                                                         ctx.is_end_i)
        if len(acc_entry) > n_target:
            acc_entry, acc_exit, acc_sym = acc_entry[:n_target], acc_exit[:n_target], acc_sym[:n_target]
        elif len(acc_entry) < n_target:
            print(f"i13: null_random shortfall - wanted {n_target} trades, "
                  f"pool/K-cap only produced {len(acc_entry)} (W={W} Z={Z} H={H} "
                  f"side={side})", flush=True)
        tr, n_invalid = build_trades(acc_entry, acc_exit, acc_sym, ctx.columns,
                                      ctx.open_np, ctx.full_idx, side,
                                      ctx.fund_cumsum_np, cost_bps_side)
        return tr, n_invalid

    raise ValueError(f"unknown mode {mode}")


# --------------------------------------------------------------------------
# sweep (locked 72-cell grid, IS only)
# --------------------------------------------------------------------------

def run_sweep(ctx, cost_bps_side=COST_BPS_SIDE_DEFAULT, out_path=None):
    rows = []
    t0 = time.time()
    for side in SIDE_GRID:
        for W in W_GRID:
            for Z in Z_GRID:
                for H in H_GRID:
                    tr, n_invalid = run_cell(ctx, W, Z, H, side, mode="real",
                                              cost_bps_side=cost_bps_side)
                    m = cell_metrics(tr, W, Z, H, side, ctx.is_start_i, ctx.is_end_i)
                    m["n_invalid_price"] = n_invalid
                    rows.append(m)
                    print("side=%-5s W=%-3d Z=%-3s H=%-3d | n=%-6s net %8s t %6s adj_t %6s "
                          "pf %6s conc %5s" % (
                              side, W, Z, H, m.get("n"), m.get("net_bps_per_trade"),
                              m.get("tstat"), m.get("adj_tstat"), m.get("pf"),
                              m.get("avg_concurrent")), flush=True)
    runtime = time.time() - t0
    rows.sort(key=lambda r: -(r.get("net_bps_per_trade") if r.get("net_bps_per_trade")
                               is not None else -1e18))
    out_path = out_path or os.path.join(RESULTS_DIR, "i13_reversal_sweep_is.json")
    meta = dict(is_start=IS_START, is_end=IS_END, is_hours=IS_HOURS,
                liquid_n=ctx.liquid_n, k_max_concurrent=K_MAX_CONCURRENT,
                cost_bps_side=cost_bps_side, n_symbols_loaded=ctx.n_loaded,
                n_symbols_requested=ctx.n_requested, n_symbols_skipped=ctx.n_skipped,
                runtime_sec=round(runtime, 1))
    json.dump(dict(meta=meta, cells=rows), open(out_path, "w"), indent=1, default=str)
    print(f"\nsweep runtime {runtime:.1f}s -> {out_path}")
    print("\nTOP 12 by net bps/trade:")
    for m in rows[:12]:
        print("  side=%-5s W=%-3d Z=%-3s H=%-3d n=%-6s net %8sbps t %6s adj_t %6s "
              "pf %6s frac_pos %6s worst %8s" % (
                  m["side"], m["W"], m["Z"], m["H"], m.get("n"),
                  m.get("net_bps_per_trade"), m.get("tstat"), m.get("adj_tstat"),
                  m.get("pf"), m.get("frac_pos"), m.get("worst_trade_bps")))
    return rows


# --------------------------------------------------------------------------
# mechanism study (P1/P2), separate from the sweep - PREREG section 5
# --------------------------------------------------------------------------

def run_mechanism(ctx, sweep_rows, cost_bps_side=COST_BPS_SIDE_DEFAULT, out_path=None):
    valid = [r for r in sweep_rows if r.get("n", 0) > 0 and r.get("net_bps_per_trade") is not None]
    if not valid:
        raise SystemExit("i13 mechanism study: no cell in the sweep produced any trade - "
                          "cannot pick a (W,H,side) to fix for P1/P2")
    best = max(valid, key=lambda r: r["net_bps_per_trade"])
    W_best, H_best, Z_best, side_best = best["W"], best["H"], best["Z"], best["side"]
    print(f"i13 mechanism: winning cell by net bps/trade = side={side_best} W={W_best} "
          f"Z={Z_best} H={H_best} net={best['net_bps_per_trade']}bps n={best['n']}", flush=True)

    # ---- P1: fixed (W, H, side) = winning combination, vary Z ----
    p1_rows = []
    for Z in Z_GRID:
        tr, _ = run_cell(ctx, W_best, Z, H_best, side_best, mode="real",
                          cost_bps_side=cost_bps_side)
        net_bps = round(float(tr["net"].mean() * 1e4), 3) if not tr.empty else None
        p1_rows.append(dict(Z=Z, n=int(len(tr)), net_bps_per_trade=net_bps))
        print(f"  P1 Z={Z}: n={len(tr)} net_bps={net_bps}", flush=True)
    p1_vals = [r["net_bps_per_trade"] for r in p1_rows]
    p1_monotone = all((p1_vals[i] if p1_vals[i] is not None else -1e18) <=
                       (p1_vals[i + 1] if p1_vals[i + 1] is not None else -1e18)
                       for i in range(len(p1_vals) - 1))

    # ---- P2: fixed (W, Z, side) = winning combination, vary H ----
    p2_rows = []
    for H in H_GRID:
        tr, _ = run_cell(ctx, W_best, Z_best, H, side_best, mode="real",
                          cost_bps_side=cost_bps_side)
        net_bps = float(tr["net"].mean() * 1e4) if not tr.empty else None
        per_hour = round(net_bps / H, 4) if net_bps is not None else None
        p2_rows.append(dict(H=H, n=int(len(tr)),
                             net_bps_per_trade=round(net_bps, 3) if net_bps is not None else None,
                             net_bps_per_hour_held=per_hour))
        print(f"  P2 H={H}: n={len(tr)} net_bps={net_bps} per_hour={per_hour}", flush=True)
    p2_vals = [r["net_bps_per_hour_held"] for r in p2_rows]
    p2_declining = all((p2_vals[i] if p2_vals[i] is not None else 1e18) >=
                        (p2_vals[i + 1] if p2_vals[i + 1] is not None else 1e18)
                        for i in range(len(p2_vals) - 1))

    out = dict(
        winning_cell=dict(W=W_best, Z=Z_best, H=H_best, side=side_best,
                           net_bps_per_trade=best["net_bps_per_trade"], n=best["n"]),
        p1_gradient=dict(fixed=dict(W=W_best, H=H_best, side=side_best),
                          rows=p1_rows, monotone_increasing_in_Z=p1_monotone),
        p2_decay=dict(fixed=dict(W=W_best, Z=Z_best, side=side_best),
                      rows=p2_rows, declining_with_H=p2_declining),
    )
    out_path = out_path or os.path.join(RESULTS_DIR, "i13_mechanism.json")
    json.dump(out, open(out_path, "w"), indent=1, default=str)
    print(f"\nP1 monotone increasing in Z: {p1_monotone}")
    print(f"P2 declining per-hour edge with H: {p2_declining}")
    print(f"-> {out_path}")
    return out


# --------------------------------------------------------------------------
# self-checks
# --------------------------------------------------------------------------

def self_check():
    print("-- self-checks --")

    # ---- 1. NO LOOKAHEAD IN THE EVENT: z at bar t uses only closes <= t,
    # entry is at the OPEN of bar t+1. Synthetic: one symbol, flat baseline
    # with small alternating noise (keeps vol_h nonzero and well-defined),
    # ONE big jump placed exactly at bar E. W=1 makes the 1-bar return at E
    # equal to the jump itself, so z(E) is extreme while z(E-1) (computed
    # from bars strictly before the jump) is not.
    n_bars = 900
    idx1 = pd.date_range("2023-01-01", periods=n_bars, freq="1h")
    ratios = 1.0 + 0.001 * np.sin(np.arange(n_bars))  # tiny nonzero return each step
    ratios[0] = 1.0
    E = 800
    ratios[E] = 1.5  # bar E's OWN return (close[E]/close[E-1]) is a 50% spike
    close1 = 100.0 * np.cumprod(ratios)  # close1[i] = close1[i-1]*ratios[i] for i>=1
    close_df = pd.DataFrame({"SYN": close1}, index=idx1)
    vol_h1 = compute_vol_h(close_df)
    z1 = compute_z(close_df, vol_h1, W=1)
    elig1 = pd.DataFrame(True, index=idx1, columns=["SYN"])

    # the jump is a SPIKE (price up) -> the 'short' side detector (z >= +Z)
    entry_full, sym_full, absz_full = extract_candidates(z1, elig1, Z=3.0, side="short",
                                                           is_start_i=0, is_end_i=n_bars - 1)
    fired_at_E = E in set((entry_full - 1).tolist())  # event bar = entry_bar - 1
    entry_at_E = E in set(entry_full.tolist())
    entry_at_Eplus1 = (E + 1) in set(entry_full.tolist())
    assert fired_at_E, "the jump at bar E must fire an event AT bar E"
    assert not entry_at_E, \
        "a spike realised in bar E's own close must NOT trigger an entry executed AT bar E"
    assert entry_at_Eplus1, \
        "the event at bar E must trigger an entry at bar E+1 (the next bar's open), not later"

    # truncation-invariance: z computed with the full series vs a series
    # truncated to end exactly at bar E-1 (i.e. the jump at E does not exist
    # yet) must agree on every bar <= E-1 - proves z at any bar t uses only
    # closes <= t, independent of what exists after t.
    close_trunc = close_df.iloc[:E]  # bars 0..E-1 only
    vol_h_trunc = compute_vol_h(close_trunc)
    z_trunc = compute_z(close_trunc, vol_h_trunc, W=1)
    cmp_n = E - 1
    diff = (z1["SYN"].iloc[:cmp_n].to_numpy() - z_trunc["SYN"].iloc[:cmp_n].to_numpy())
    diff = diff[np.isfinite(diff)]
    assert len(diff) > 0 and np.nanmax(np.abs(diff)) < 1e-9, \
        f"z-score before the jump must be identical whether or not future data exists, max diff {np.nanmax(np.abs(diff)) if len(diff) else None}"
    print(f"  1. no lookahead in the event (spike realised in bar {E}'s close fires an "
          f"event AT {E}, entry at {E+1} not {E}; z before {E} unchanged by truncating "
          f"the series right after it, max diff {np.nanmax(np.abs(diff)):.2e}): PASS")

    # ---- 2. NO LOOKAHEAD IN THE VOL ESTIMATE: trailing 30d hourly vol at t
    # uses only data <= t. Insert an enormous return strictly AFTER a
    # decision bar t_dec; vol_h at t_dec must be identical whether computed
    # on the full series or one truncated right after t_dec.
    n2 = 1000
    idx2 = pd.date_range("2023-01-01", periods=n2, freq="1h")
    rng2 = np.random.default_rng(1)
    rets2 = 1.0 + 0.0005 * rng2.standard_normal(n2)
    close2_full = np.cumprod(rets2)
    t_dec = 750
    close2_full = close2_full.copy()
    close2_full[t_dec + 1] *= 50.0  # enormous move at the VERY NEXT bar after t_dec
    close2_df_full = pd.DataFrame({"SYN": close2_full}, index=idx2)
    close2_df_trunc = close2_df_full.iloc[:t_dec + 1]  # ends exactly at t_dec, does
                                                          # not contain the spike at all
    vol_full = compute_vol_h(close2_df_full)
    vol_trunc = compute_vol_h(close2_df_trunc)
    v_full = float(vol_full["SYN"].iloc[t_dec])
    v_trunc = float(vol_trunc["SYN"].iloc[t_dec])
    assert np.isfinite(v_full) and np.isfinite(v_trunc)
    assert abs(v_full - v_trunc) < 1e-12, (v_full, v_trunc)
    print(f"  2. no lookahead in the vol estimate (trailing-30d hourly vol at bar "
          f"{t_dec} = {v_full:.6f}, identical whether computed on the full series or "
          f"one truncated to end AT {t_dec} - the 50x spike one bar later never "
          f"enters the window): PASS")

    # ---- 3. NO LOOKAHEAD IN THE UNIVERSE: year Y membership depends only on
    # Y-1 data (mirrors i11/i12's own self-check pattern, same underlying
    # i11_core.pit_universe() call).
    idx3 = pd.date_range("2022-01-01", "2023-12-31", freq="D")
    ones = pd.Series(1.0, index=idx3)

    def mk(vol, start_date):
        d = pd.DataFrame({"close": ones.copy(), "volume": ones.copy() * vol}, index=idx3)
        d.loc[:pd.Timestamp(start_date) - pd.Timedelta(days=1)] = np.nan
        return d.dropna()

    daily_syn = {
        "OLD_A": mk(1000.0, "2022-01-01"),
        "OLD_B": mk(500.0, "2022-01-01"),
        "NEWMID": mk(999999.0, "2022-08-01"),  # ~150 days of 2022 - below min_days=200
    }
    uni_2023 = i11_core.pit_universe(daily_syn, 2023, n=10, min_days=200)
    assert "NEWMID" not in uni_2023, uni_2023
    assert "OLD_A" in uni_2023 and "OLD_B" in uni_2023, uni_2023
    print("  3. no lookahead in the universe (mid-2022 listing excluded from the "
          "2023 universe): PASS")

    # ---- 4. EXIT TIMING: a position entered at bar t+1 open, held H hours,
    # exits at bar t+1+H open, exactly H bars later.
    n4 = 200
    idx4 = pd.date_range("2023-01-01", periods=n4, freq="1h")
    rng4 = np.random.default_rng(2)
    ratios4 = 1.0 + 0.001 * rng4.standard_normal(n4)
    ratios4[0] = 1.0
    E4 = 50
    ratios4[E4] = 0.7  # a crash IS bar E4's own return (long-side event)
    close4 = 100.0 * np.cumprod(ratios4)
    close4_df = pd.DataFrame({"SYN": close4}, index=idx4)
    # vol needs a warm-up window of 720h which this 200-bar synthetic does not
    # have; bypass compute_vol_h here and hand-supply a constant, nonzero vol
    # so the event still fires deterministically - the WARM-UP requirement
    # itself is already exercised for real by check 2/6 above and by the
    # sweep's own IS run (vol_h is NaN, hence no event, for the archive's
    # first 720 hours, by construction of compute_vol_h's min_periods).
    vol4_const = pd.DataFrame({"SYN": np.full(n4, 0.02)}, index=idx4)
    z4 = compute_z(close4_df, vol4_const, W=1)
    elig4 = pd.DataFrame(True, index=idx4, columns=["SYN"])
    entry4, sym4, absz4 = extract_candidates(z4, elig4, Z=3.0, side="long",
                                              is_start_i=0, is_end_i=n4 - 1)
    assert len(entry4) >= 1 and entry4[0] == E4 + 1, (entry4, E4)
    H4 = 20
    acc_entry4, acc_exit4, acc_sym4 = schedule_trades(entry4, sym4, absz4, H4, n4 - 1)
    assert len(acc_entry4) == 1
    assert acc_entry4[0] == E4 + 1
    assert acc_exit4[0] == acc_entry4[0] + H4
    assert acc_exit4[0] - acc_entry4[0] == H4
    print(f"  4. exit timing (event at bar {E4}, entry at {acc_entry4[0]} = E+1, "
          f"exit at {acc_exit4[0]} = entry+{H4} exactly): PASS")

    # ---- 5. COST ACCOUNTING: total cost == 16bps * n_trades * notional,
    # exactly (cost_bps_side default = 8.0, round trip 16.0).
    n5 = 50
    entry5 = np.arange(1, n5 + 1, dtype=np.int64)
    exit5 = entry5 + 3
    sym5 = np.zeros(n5, dtype=np.int64)
    open_np5 = np.ones((max(exit5) + 1, 1)) * 100.0
    full_idx5 = pd.date_range("2023-01-01", periods=max(exit5) + 1, freq="1h")
    fund_cumsum5 = np.zeros((max(exit5) + 1, 1))
    tr5, _ = build_trades(entry5, exit5, sym5, ["SYN"], open_np5, full_idx5, "long",
                           fund_cumsum5, cost_bps_side=8.0)
    total_cost_bps = float(tr5["cost"].sum() * 1e4)
    expected = 16.0 * len(tr5)
    assert abs(total_cost_bps - expected) < 1e-9, (total_cost_bps, expected)
    print(f"  5. cost accounting (total cost = {total_cost_bps:.6f}bps == "
          f"16.0 * {len(tr5)} trades = {expected:.6f}bps, exactly): PASS")

    # ---- 6. FUNDING SIGN: long pays positive funding, short receives.
    # Cross-check the vectorised cumsum-grid method against
    # crypto_funding.funding_bps() directly, on real BTCUSDT data.
    fdf = _cf.load("BTCUSDT")
    assert not fdf.empty, "self-check needs real BTCUSDT funding data"
    pos = fdf[fdf["rate"] > 0]
    assert not pos.empty
    i_mid = len(pos) // 2
    t0b = pos["datetime"].iloc[i_mid] - pd.Timedelta(hours=2)
    t1b = pos["datetime"].iloc[i_mid] + pd.Timedelta(hours=10)
    long_bps_ref = _cf.funding_bps("BTCUSDT", t0b, t1b, +1)
    short_bps_ref = _cf.funding_bps("BTCUSDT", t0b, t1b, -1)
    assert long_bps_ref > 0 > short_bps_ref, (long_bps_ref, short_bps_ref)
    assert abs(long_bps_ref + short_bps_ref) < 1e-9

    full_idx6 = pd.date_range(t0b.floor("h") - pd.Timedelta(hours=5),
                               t1b.floor("h") + pd.Timedelta(hours=5), freq="1h")
    fgrid6 = build_funding_grid(["BTCUSDT"], full_idx6)
    fcum6 = funding_cumsum_grid(fgrid6).to_numpy()
    eb6 = bar_index(full_idx6, t0b.floor("h"))
    xb6 = bar_index(full_idx6, t1b.floor("h"))
    long_frac = funding_frac_for_trades(fcum6, np.array([eb6]), np.array([xb6]),
                                         np.array([0]), side_sign=1.0)[0]
    short_frac = funding_frac_for_trades(fcum6, np.array([eb6]), np.array([xb6]),
                                          np.array([0]), side_sign=-1.0)[0]
    assert long_frac > 0 > short_frac
    assert abs(long_frac * 1e4 - long_bps_ref) < 1e-6, (long_frac * 1e4, long_bps_ref)
    assert abs(short_frac * 1e4 - short_bps_ref) < 1e-6, (short_frac * 1e4, short_bps_ref)
    print(f"  6. funding sign (long pays {long_frac*1e4:.4f}bps, short receives "
          f"{short_frac*1e4:.4f}bps; vectorised grid matches "
          f"crypto_funding.funding_bps() to {abs(long_frac*1e4-long_bps_ref):.2e}bps): PASS")

    # ---- 7. NULL_FLIP MIRRORS THE GROSS LEG EXACTLY (pre-cost, pre-funding).
    n7 = 30
    entry7 = np.arange(1, n7 + 1, dtype=np.int64)
    exit7 = entry7 + 5
    sym7 = (np.arange(n7) % 3).astype(np.int64)
    rng7 = np.random.default_rng(3)
    open_np7 = 100.0 * np.cumprod(1.0 + 0.01 * rng7.standard_normal((int(exit7.max()) + 1, 3)), axis=0)
    full_idx7 = pd.date_range("2023-01-01", periods=open_np7.shape[0], freq="1h")
    fund_cumsum7 = np.zeros_like(open_np7)
    tr_long, _ = build_trades(entry7, exit7, sym7, ["A", "B", "C"], open_np7, full_idx7,
                               "long", fund_cumsum7, cost_bps_side=8.0)
    tr_short, _ = build_trades(entry7, exit7, sym7, ["A", "B", "C"], open_np7, full_idx7,
                                "short", fund_cumsum7, cost_bps_side=8.0)
    diff7 = (tr_long["gross"].to_numpy() + tr_short["gross"].to_numpy())
    assert np.abs(diff7).max() < 1e-12, diff7
    print(f"  7. null_flip mirrors the gross leg exactly (same entry/exit prices, "
          f"opposite side: long.gross + short.gross max abs = {np.abs(diff7).max():.2e}): PASS")

    # ---- 8. CONCURRENCY CAP: never more than K=10 open simultaneously.
    # Synthetic overload: 25 candidate symbols all firing at the SAME bar -
    # the scheduler must accept exactly K=10 of them.
    K = 10
    n8 = 25
    entry8 = np.full(n8, 5, dtype=np.int64)
    sym8 = np.arange(n8, dtype=np.int64)
    absz8 = np.linspace(2.0, 6.0, n8)
    acc_e8, acc_x8, acc_s8 = schedule_trades(entry8, sym8, absz8, H=4, is_end_i=1000, K=K)
    assert len(acc_e8) == K, f"expected exactly {K} accepted from {n8} same-bar candidates, got {len(acc_e8)}"
    conc8 = concurrent_series(acc_e8, acc_x8, is_start_i=0, is_end_i=20)
    assert conc8.max() <= K, f"concurrency exceeded K: max={conc8.max()}"
    # also check on a real IS run for one cheap, event-rich cell
    ctx_small = Context(liquid_n=10)
    tr8, _ = run_cell(ctx_small, W=4, Z=2.0, H=4, side="long", mode="real")
    if not tr8.empty:
        conc_real = concurrent_series(tr8["entry_bar"].to_numpy(), tr8["exit_bar"].to_numpy(),
                                       ctx_small.is_start_i, ctx_small.is_end_i)
        assert conc_real.max() <= K, f"real-run concurrency exceeded K: max={conc_real.max()}"
        print(f"  8. concurrency cap (25 same-bar candidates -> exactly {K} accepted; "
              f"real IS run W4/Z2/H4/long max concurrent = {conc_real.max()} <= {K}): PASS")
    else:
        print(f"  8. concurrency cap (25 same-bar candidates -> exactly {K} accepted; "
              f"real-run cross-check produced 0 trades, synthetic proof stands): PASS")

    print("\nALL SELF-CHECKS PASS")


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="is", choices=["is", "oos"])
    ap.add_argument("--window-h", type=int, default=4)
    ap.add_argument("--zscore", type=float, default=2.0)
    ap.add_argument("--hold-h", type=int, default=24)
    ap.add_argument("--side", default="long", choices=["long", "short"])
    ap.add_argument("--liquid-n", type=int, default=LIQUID_N_DEFAULT)
    ap.add_argument("--mode", default="real", choices=["real", "null_random", "null_flip", "all"])
    ap.add_argument("--cost-bps-side", type=float, default=COST_BPS_SIDE_DEFAULT)
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--self-check", action="store_true")
    ap.add_argument("--mechanism", action="store_true")
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    if a.self_check:
        self_check()
        return

    # HARD BLOCK: the OOS split (2025-01-01..2026-07-31) is never read in
    # this session - PREREG-I13.md section 6, the IS gate has not been
    # passed. Same house convention as i11_tsmom_bt.py / i12_carry_bt.py.
    if a.split == "oos":
        raise SystemExit("OOS split is locked for this session - not to be run "
                          "until the IS gate (PREREG-I13.md section 6) is passed.")

    t0 = time.time()
    ctx = Context(liquid_n=a.liquid_n)
    print(f"panels {ctx.open_wide.shape} loaded in {time.time()-t0:.1f}s "
          f"(symbols requested={ctx.n_requested} loaded={ctx.n_loaded} "
          f"skipped={ctx.n_skipped})", flush=True)

    if a.sweep:
        rows = run_sweep(ctx, cost_bps_side=a.cost_bps_side, out_path=a.out or None)
        if a.mechanism:
            run_mechanism(ctx, rows, cost_bps_side=a.cost_bps_side)
        print(f"total runtime {time.time()-t0:.1f}s")
        return

    if a.mechanism:
        sweep_path = os.path.join(RESULTS_DIR, "i13_reversal_sweep_is.json")
        if os.path.exists(sweep_path):
            rows = json.load(open(sweep_path))["cells"]
        else:
            rows = run_sweep(ctx, cost_bps_side=a.cost_bps_side)
        run_mechanism(ctx, rows, cost_bps_side=a.cost_bps_side)
        print(f"total runtime {time.time()-t0:.1f}s")
        return

    modes = ["real", "null_random", "null_flip"] if a.mode == "all" else [a.mode]
    res = {}
    for m in modes:
        tr, n_invalid = run_cell(ctx, a.window_h, a.zscore, a.hold_h, a.side, mode=m,
                                  cost_bps_side=a.cost_bps_side)
        met = cell_metrics(tr, a.window_h, a.zscore, a.hold_h, a.side,
                            ctx.is_start_i, ctx.is_end_i)
        met["n_invalid_price"] = n_invalid
        res[m] = met
        print(f"{m:12s} n={met.get('n')} net_bps={met.get('net_bps_per_trade')} "
              f"t={met.get('tstat')} adj_t={met.get('adj_tstat')} pf={met.get('pf')}")

    p = a.out or os.path.join(RESULTS_DIR, f"i13_reversal_{a.split}.json")
    meta = dict(split=a.split, window_h=a.window_h, zscore=a.zscore, hold_h=a.hold_h,
                side=a.side, liquid_n=a.liquid_n, cost_bps_side=a.cost_bps_side,
                is_start=IS_START, is_end=IS_END,
                exit_mix="100%% time exit (H hours after entry), no stop, no target")
    json.dump(dict(meta=meta, results=res), open(p, "w"), indent=1, default=str)
    print(f"runtime {time.time()-t0:.1f}s -> {p}")


if __name__ == "__main__":
    main()
