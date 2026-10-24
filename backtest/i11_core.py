#!/usr/bin/env python
"""Core library for I11 - vol-targeted time-series momentum on Binance perps.

Ported ideas, credited:
- point-in-time universe: i6_costs.pit_ranks() (NSE) -> pit_universe() (crypto)
- real funding, never a flat approximation: crypto_funding.funding_bps()
- dollar-notional book simulation with turnover cost + funding: i8_funding_bt.py
- daily-frequency stats matching i10_xmom_bt.py's metrics() shape

Data sources (see docs/DATA-INVENTORY.md #14, #14b):
- backtest/data/crypto_perp_1h/{SYM}.csv.gz - hourly perp klines, PREFERRED,
  has true quote_volume. A background fetch is still growing this directory;
  load_daily() treats it as such (mtime-based cache invalidation, tolerant
  file reads).
- backtest/data/crypto_1m/{SYM}.csv.gz - 1-minute perp klines, 51 symbols,
  5.2GB on disk. Fallback only. Resampled once, then cached to
  backtest/data/cache_crypto_daily/ - re-resampling 5.2GB every run is not
  acceptable.
- backtest/data/crypto_funding/{SYM}.csv.gz - real funding settlements, via
  crypto_funding.py.

IMPORTANT data-availability note, load-bearing for pit_universe() callers:
crypto data starts exactly 2022-01-01 (docs/DATA-INVENTORY.md #14) - there is
NO 2021 data anywhere in this repo, for any symbol. pit_universe(daily, 2022,
...) will therefore legitimately return an EMPTY list (no symbol can ever
have prior-year, i.e. 2021, history). This is correct, intentional PIT
behaviour, not a bug - see i11_tsmom_bt.build_universe_by_year() for how the
strategy script handles the resulting year-1 bootstrap problem (a disclosed,
one-time exception, kept out of this file so pit_universe() itself stays a
pure, exact mirror of i6_costs.pit_ranks()).
"""
import glob
import os
import warnings

import numpy as np
import pandas as pd

import crypto_funding as _cf

BASE = os.path.dirname(os.path.abspath(__file__))
PERP_1H_DIR = os.path.join(BASE, "data", "crypto_perp_1h")
PERP_1M_DIR = os.path.join(BASE, "data", "crypto_1m")
CACHE_DIR = os.path.join(BASE, "data", "cache_crypto_daily")

ANNUALISATION_DAYS = 365.0  # crypto trades every day, no session calendar

# set by load_daily(), for callers that want to report provenance
LAST_LOAD_SOURCE = None
LAST_LOAD_N_SYMBOLS = 0
LAST_LOAD_N_SKIPPED = 0

_funding_warned = set()


# --------------------------------------------------------------------------
# loading + daily resampling, with an on-disk cache
# --------------------------------------------------------------------------

def _list_symbol_files(directory):
    """*.csv.gz files directly under directory. Skips the _raw/ cache dir
    and any bookkeeping file (e.g. _symbol_fetch_order.txt) by construction
    (glob only matches *.csv.gz) and defensively skips anything starting
    with an underscore in case that ever changes."""
    if not os.path.isdir(directory):
        return []
    out = []
    for p in sorted(glob.glob(os.path.join(directory, "*.csv.gz"))):
        if os.path.basename(p).startswith("_"):
            continue
        out.append(p)
    return out


def _read_symbol_csv(path, usecols):
    """Read one symbol csv.gz. Returns None on any empty/truncated/unreadable
    file instead of raising - the fetch archive is being written to live."""
    try:
        if os.path.getsize(path) == 0:
            return None
        df = pd.read_csv(path, usecols=usecols, parse_dates=["datetime"])
    except Exception:
        return None
    if df.empty:
        return None
    return df


def _resample_to_daily(df, has_quote_volume):
    d = df.set_index("datetime").sort_index()
    agg = {"open": "first", "high": "max", "low": "min", "close": "last",
           "volume": "sum"}
    if has_quote_volume:
        agg["quote_volume"] = "sum"
    daily = d.resample("1D", label="left", closed="left").agg(agg)
    return daily.dropna(subset=["close"])


def _cache_path(symbol, source):
    return os.path.join(CACHE_DIR, f"{source}__{symbol}.csv.gz")


def load_daily(symbols=None, data_root=None):
    """dict[symbol -> DataFrame] of DAILY OHLCV bars, UTC, indexed by date.

    Prefers backtest/data/crypto_perp_1h/ (has true quote_volume) if it
    exists and has at least one readable symbol file; otherwise resamples
    backtest/data/crypto_1m/. Per-symbol results are cached under
    backtest/data/cache_crypto_daily/, keyed by source, and rebuilt only
    when the source file's mtime is newer than the cache file's (so the
    still-growing crypto_perp_1h/ archive is picked up automatically).

    symbols: optional iterable to restrict to (both source and cache).
    data_root: optional override of backtest/data/ (mainly for tests).

    Sets module globals LAST_LOAD_SOURCE / LAST_LOAD_N_SYMBOLS /
    LAST_LOAD_N_SKIPPED so callers can report provenance without changing
    this function's return type.
    """
    global LAST_LOAD_SOURCE, LAST_LOAD_N_SYMBOLS, LAST_LOAD_N_SKIPPED

    root_1h = os.path.join(data_root, "crypto_perp_1h") if data_root else PERP_1H_DIR
    root_1m = os.path.join(data_root, "crypto_1m") if data_root else PERP_1M_DIR

    files_1h = _list_symbol_files(root_1h)
    if files_1h:
        source = "perp_1h"
        files = files_1h
        cols = ["datetime", "open", "high", "low", "close", "volume", "quote_volume"]
        has_qv = True
    else:
        source = "crypto_1m"
        files = _list_symbol_files(root_1m)
        cols = ["datetime", "open", "high", "low", "close", "volume"]
        has_qv = False

    os.makedirs(CACHE_DIR, exist_ok=True)
    out, skipped = {}, 0
    for path in files:
        sym = os.path.basename(path).replace(".csv.gz", "")
        if symbols is not None and sym not in symbols:
            continue

        cpath = _cache_path(sym, source)
        daily = None
        if os.path.exists(cpath) and os.path.getmtime(cpath) >= os.path.getmtime(path):
            try:
                cached = pd.read_csv(cpath, parse_dates=["datetime"])
                if not cached.empty:
                    daily = cached.set_index("datetime")
            except Exception:
                daily = None

        if daily is None:
            df = _read_symbol_csv(path, cols)
            if df is None:
                skipped += 1
                continue
            daily = _resample_to_daily(df, has_qv)
            if daily.empty:
                skipped += 1
                continue
            try:
                daily.to_csv(cpath)
            except Exception:
                pass  # cache write failure is not fatal, just slower next run

        out[sym] = daily

    LAST_LOAD_SOURCE = source
    LAST_LOAD_N_SYMBOLS = len(out)
    LAST_LOAD_N_SKIPPED = skipped
    print(f"i11_core.load_daily: source={source} dir={root_1h if source == 'perp_1h' else root_1m} "
          f"symbols={len(out)} skipped={skipped}", flush=True)
    return out


# --------------------------------------------------------------------------
# point-in-time universe
# --------------------------------------------------------------------------

def _rank_by_year(daily, rank_year, n, min_days):
    """Rank all symbols by median daily quote volume WITHIN rank_year
    (true quote_volume if the column is present, else close*volume),
    requiring >= min_days bars in that year. Top-n symbols, best first.

    Private helper: this is the mechanism pit_universe() calls with
    rank_year = year - 1. It is exposed (not name-mangled) so
    i11_tsmom_bt.py's documented year-1 bootstrap exception can reuse the
    exact same ranking logic with rank_year = year itself, rather than
    reimplementing it - see that module's build_universe_by_year().
    """
    scores = []
    for sym, df in daily.items():
        yr = df[df.index.year == rank_year]
        if len(yr) < min_days:
            continue
        if "quote_volume" in yr.columns and yr["quote_volume"].notna().any():
            qv = yr["quote_volume"]
        else:
            qv = yr["close"] * yr["volume"]
        med = qv.median()
        if pd.isna(med):
            continue
        scores.append((float(med), sym))
    scores.sort(key=lambda z: (-z[0], z[1]))
    return [s for _, s in scores[:n]]


def pit_universe(daily, year, n, min_days=200):
    """Symbols eligible for `year`: top-n by the PRIOR calendar year's
    median daily quote volume, requiring >= min_days bars in that prior
    year. A symbol with no prior-year data at all is ineligible. Mirrors
    i6_costs.pit_ranks() exactly (prior-year ranking, minimum-history
    requirement, no lookahead)."""
    return _rank_by_year(daily, year - 1, n, min_days)


# --------------------------------------------------------------------------
# volatility
# --------------------------------------------------------------------------

def realised_vol(returns, window=30):
    """Annualised (sqrt(365)) realised vol of daily log returns, trailing
    `window` days, NaN until a full window of history exists. Works on a
    Series (one symbol / one portfolio) or a DataFrame (wide, per-symbol)."""
    return returns.rolling(window, min_periods=window).std(ddof=1) * np.sqrt(365.0)


# --------------------------------------------------------------------------
# funding (wide), real settlements only - built from crypto_funding.load()
# so behaviour matches crypto_funding.funding_bps() exactly (see
# _self_check_funding_matches_bps below and the strategy script's own
# self-check).
# --------------------------------------------------------------------------

def load_funding_wide(symbols):
    """Wide funding-rate matrix (decimal rate per settlement), index =
    settlement datetime, columns = symbols. Symbols with no funding file
    are simply absent from the columns (warned once) - downstream code
    must treat a missing column as 0 funding, matching
    crypto_funding.funding_bps()'s own fallback."""
    cols = {}
    for s in symbols:
        df = _cf.load(s)
        if df.empty:
            if s not in _funding_warned:
                warnings.warn(f"i11_core: no funding data for {s}, funding treated as 0", stacklevel=2)
                _funding_warned.add(s)
            continue
        cols[s] = df.set_index("datetime")["rate"]
    if not cols:
        return pd.DataFrame()
    return pd.DataFrame(cols).sort_index()


# --------------------------------------------------------------------------
# portfolio simulator
# --------------------------------------------------------------------------

def simulate_book(weights, close, funding_wide=None, cost_one_way=8.0):
    """Daily P&L for a book defined by a DAILY target-weight matrix.

    weights: DataFrame, index = decision day t (daily, no gaps), columns =
    symbols, values = the weight held from close(t) to close(t+1) (already
    forward-filled by the caller between rebalances - flat/zero for symbols
    not held that day).
    close: DataFrame, same columns, daily close prices (may have extra
    columns/rows; reindexed to `weights`'s index/columns).
    funding_wide: optional wide funding-rate matrix from load_funding_wide()
    (index = settlement datetime). None/empty => funding is 0 throughout.
    cost_one_way: bps charged per unit of one-way turnover.

    Returns a DataFrame indexed by the return-REALISATION day t+1, columns
    price / funding / cost / ret / turnover / gross:
    - price:    sum_i w[t,i] * (close[t+1,i]/close[t,i] - 1)
    - turnover: sum_i |w[t,i] - w[t-1,i]| (w[-1] := 0, i.e. the very first
      row pays full entry cost)
    - cost:     turnover * cost_one_way / 1e4, charged against the SAME
      period as price (the cost of entering w[t] reduces the return earned
      while holding w[t])
    - funding:  -sum_i w[t,i] * (sum of settlement rates strictly inside
      (t, t+1]) - positive weight (long) paying a positive rate LOSES;
      exact same sign convention as crypto_funding.funding_bps()
    - ret:      price + funding - cost
    - gross:    sum_i |w[t,i]|, the book's gross exposure over (t, t+1]

    No lookahead: row t+1 uses only weights decided at/before t and prices
    at t, t+1. Nothing here reads weights.loc[t+1:] to produce row t+1.
    """
    idx = weights.index
    cols = list(weights.columns)
    n = len(idx)
    if n < 2:
        return pd.DataFrame(columns=["price", "funding", "cost", "ret", "turnover", "gross"])

    w = weights.reindex(columns=cols).fillna(0.0).to_numpy(dtype=float)
    px = close.reindex(index=idx, columns=cols).to_numpy(dtype=float)

    w_prev = np.vstack([np.zeros((1, w.shape[1])), w[:-1]])
    turnover = np.abs(w - w_prev).sum(axis=1)
    cost = turnover * cost_one_way / 1e4

    with np.errstate(invalid="ignore", divide="ignore"):
        fwd = px[1:] / px[:-1] - 1.0
    fwd = np.where(np.isfinite(fwd), fwd, 0.0)
    price_ret = (w[:-1] * fwd).sum(axis=1)

    if funding_wide is not None and not funding_wide.empty:
        fw = funding_wide.reindex(columns=cols)
        f_idx = fw.index.values.astype("datetime64[ns]")
        f_vals = np.nan_to_num(fw.to_numpy(dtype=float), nan=0.0)
        t_vals = idx.values.astype("datetime64[ns]")
        fa = np.searchsorted(f_idx, t_vals[:-1], side="right")
        fb = np.searchsorted(f_idx, t_vals[1:], side="right")
        csum = np.vstack([np.zeros((1, f_vals.shape[1])), np.cumsum(f_vals, axis=0)])
        settle_sum = csum[fb] - csum[fa]
        fund_ret = -(w[:-1] * settle_sum).sum(axis=1)
    else:
        fund_ret = np.zeros(n - 1)

    ret = price_ret + fund_ret - cost[:-1]
    gross = np.abs(w).sum(axis=1)

    return pd.DataFrame({
        "price": price_ret,
        "funding": fund_ret,
        "cost": cost[:-1],
        "ret": ret,
        "turnover": turnover[:-1],
        "gross": gross[:-1],
    }, index=idx[1:])


# --------------------------------------------------------------------------
# stats
# --------------------------------------------------------------------------

def stats(ret_df):
    """total return, CAGR, annualised vol, Sharpe, maxDD, t-stat of the mean
    daily return (by hand: mean/(std/sqrt(n)), scipy is not installed),
    per-calendar-year returns, plus (when the input columns are present)
    average gross leverage, annualised turnover, total cost bps, total
    funding bps. Field names/computations match i10_xmom_bt.metrics() where
    the concept is shared; annualisation uses 365 (daily series, crypto
    trades every day) rather than i10's per-rebalance-period annualisation."""
    if ret_df is None or ret_df.empty:
        return dict(n_periods=0)
    r = ret_df["ret"].to_numpy(dtype=float)
    n = len(r)
    per_year = ANNUALISATION_DAYS
    eq = np.cumprod(1.0 + r)
    peak = np.maximum.accumulate(eq)
    years = n / per_year
    sd = r.std(ddof=1)

    out = dict(
        n_periods=int(n),
        years=round(float(years), 3),
        total_return_pct=round(float((eq[-1] - 1) * 100), 3),
        cagr_pct=round(float((eq[-1] ** (1.0 / years) - 1) * 100), 3)
        if years > 0 and eq[-1] > 0 else None,
        ann_vol_pct=round(float(sd * np.sqrt(per_year) * 100), 4) if sd > 0 else None,
        sharpe=round(float(r.mean() / sd * np.sqrt(per_year)), 3) if sd > 0 else None,
        max_dd_pct=round(float((eq / peak - 1).min() * 100), 3),
        mean_bps=round(float(r.mean() * 1e4), 4),
        tstat=round(float(r.mean() / (sd / np.sqrt(n))), 3) if sd > 0 and n > 1 else None,
    )
    if "price" in ret_df:
        out["price_bps"] = round(float(ret_df["price"].mean() * 1e4), 4)
    if "cost" in ret_df:
        out["cost_bps"] = round(float(ret_df["cost"].mean() * 1e4), 4)
        out["total_cost_bps"] = round(float(ret_df["cost"].sum() * 1e4), 3)
    if "funding" in ret_df:
        out["funding_bps"] = round(float(ret_df["funding"].mean() * 1e4), 4)
        out["total_funding_bps"] = round(float(ret_df["funding"].sum() * 1e4), 3)
    if "turnover" in ret_df:
        out["avg_turnover"] = round(float(ret_df["turnover"].mean()), 5)
        out["total_turnover"] = round(float(ret_df["turnover"].sum()), 3)
        out["ann_turnover"] = round(float(ret_df["turnover"].sum() / years), 3) if years > 0 else None
    if "gross" in ret_df:
        out["avg_gross_leverage"] = round(float(ret_df["gross"].mean()), 4)
        out["max_gross_leverage"] = round(float(ret_df["gross"].max()), 4)

    yr = ret_df.assign(y=ret_df.index.year).groupby("y")["ret"]
    out["per_year_pct"] = {int(k): round(float(np.prod(1.0 + v.to_numpy()) - 1) * 100, 3)
                            for k, v in yr}
    return out
