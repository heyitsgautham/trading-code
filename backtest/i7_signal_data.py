"""I7 signal study inputs: IS/OOS bounds and grids, 15m loading, daily sigma,
per-timeframe arrays, structure events, demeaned forward edges and the
master demeaning grid.

Moved out of i7_signal_study.py unchanged; i7_signal_study re-exports every name."""

import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "alert-system"))
from crypto_ic_bt import load_crypto_1m  # noqa: E402
from engine.data import resample  # noqa: E402
from smc_bt import adx_fn  # noqa: E402
from smc_core import detect_structure  # noqa: E402

IS_START = pd.Timestamp("2022-01-01")
OOS_START = pd.Timestamp("2025-01-01")

TF_SIZE = [(15, 25), (15, 96), (60, 25), (60, 96), (240, 25)]
TAGS = ["CHoCH", "BOS", "both"]
FILTERS = ["none", "vr_adx"]
HORIZONS_H = [1, 2, 4, 8, 12, 24, 48, 72, 168]

VOL_SMA_N = 20            # matches i7_core / smc_bt.py e["vr"] window
VOL_RATIO_MIN = 1.5       # matches I2's vr1.5
ADX_N = 14
ADX_MIN = 20.0            # matches I2's adx20
VOL_WIN_DAYS = 30         # trailing realized-vol window
SEED = 7
GRID_MIN = 15             # master demeaning-grid granularity (minutes)

# Warmup buffer before IS_START: size=96 @ tf=240 needs 96*240min = 16 days
# of prior bars; 30d trailing vol needs 31 days of prior daily bars. 40 days
# covers both with margin. Buffer after OOS_START: the max horizon is 168h
# (7 days) -- an event signalled on 2024-12-31 needs price data up to ~8 days
# into 2025 to compute its forward return. Per the house "filter on the EVENT
# timestamp" rule this sliver of Jan-2025 price data is unavoidable and
# sanctioned; it is NOT used to detect any event and no 2025+ event is ever
# included (is_mask below filters on the SIGNAL bar timestamp).
LOAD_START = IS_START - pd.Timedelta(40, unit="D")
LOAD_END = OOS_START + pd.Timedelta(max(HORIZONS_H), unit="h") + pd.Timedelta(1, unit="D")


# ---------------------------------------------------------------- data prep
def load_df15(sym):
    """1m -> 15m, truncated to [LOAD_START, LOAD_END). Only place raw 1m data
    is read/parsed; every coarser frame is derived from this by re-resampling
    (valid since 60/240/1440 are all multiples of 15)."""
    df1 = load_crypto_1m(sym)
    df1 = df1[(df1["datetime"] >= LOAD_START) & (df1["datetime"] < LOAD_END)]
    df1 = df1.reset_index(drop=True)
    return resample(df1, 15)


def daily_sigma_bps(df15):
    """Trailing 30-day realized vol of daily returns, in bps, CAUSAL: the
    value attached to day D is computed from returns strictly before D
    (rolling(30) then shift(1) -- excludes D's own return, which is not yet
    known at any intraday timestamp on day D)."""
    df1440 = resample(df15, 1440)
    ts = df1440["datetime"].to_numpy()
    close = df1440["close"].to_numpy(float)
    ret = np.diff(close) / close[:-1]
    sig = pd.Series(ret).rolling(VOL_WIN_DAYS).std().shift(1).to_numpy() * 1e4
    return ts[1:], sig   # sig[k] is the causal sigma attached to day ts[1:][k]


def tf_arrays(df15, tf):
    """tf==15 reuses df15 directly; 60/240 are re-resampled FROM df15 (see
    load_df15 docstring)."""
    df_tf = df15 if tf == 15 else resample(df15, tf)
    o = df_tf["open"].to_numpy(float)
    h = df_tf["high"].to_numpy(float)
    l = df_tf["low"].to_numpy(float)
    c = df_tf["close"].to_numpy(float)
    v = df_tf["volume"].to_numpy(float)
    ts = df_tf["datetime"].to_numpy()
    vsma = pd.Series(v).rolling(VOL_SMA_N).mean().to_numpy()
    adx = adx_fn(h, l, c, ADX_N)
    return dict(o=o, h=h, l=l, c=c, v=v, ts=ts, vsma=vsma, adx=adx, n=len(o))


# ---------------------------------------------------------------- events
def raw_events(P, size):
    """detect_structure once; return event arrays with an entry bar
    available (i+1 < n). No tag/filter/IS masking here -- that happens once
    per cell downstream, on the shared array."""
    events, _bias = detect_structure(P["o"], P["h"], P["l"], P["c"], size)
    if not events:
        z = np.array([], dtype=int)
        return dict(i=z, dir=z.astype(np.int8), tag=np.array([], dtype=object))
    i_arr = np.array([e["i"] for e in events])
    dir_arr = np.array([e["dir"] for e in events], dtype=np.int8)
    tag_arr = np.array([e["tag"] for e in events], dtype=object)
    keep = i_arr + 1 < P["n"]
    return dict(i=i_arr[keep], dir=dir_arr[keep], tag=tag_arr[keep])


def event_fields(P, ev):
    """Entry = open of the bar AFTER the signal bar. Signal ts used for the
    IS filter and the no-lookahead check. vr/adx computed on the SIGNAL bar
    (break bar), matching i7_core._filter_events exactly."""
    i = ev["i"]
    entry_idx = i + 1
    entry_ts = P["ts"][entry_idx]
    entry_price = P["o"][entry_idx]
    signal_ts = P["ts"][i]
    vs = P["vsma"][i]
    with np.errstate(invalid="ignore", divide="ignore"):
        vr = P["v"][i] / vs
    vr_pass = np.isfinite(vr) & (vs > 0) & (vr >= VOL_RATIO_MIN)
    adx_pass = np.isfinite(P["adx"][i]) & (P["adx"][i] >= ADX_MIN)
    is_mask = (signal_ts >= IS_START.to_datetime64()) & (signal_ts < OOS_START.to_datetime64())
    return dict(entry_ts=entry_ts, entry_price=entry_price, signal_ts=signal_ts,
                vr_pass=vr_pass, adx_pass=adx_pass, is_mask=is_mask)


# ---------------------------------------------------------------- measurement (shared: real events AND random control)
def edges_for_events(entry_ts, entry_price, dir_v, master_ts_vals, price_master_sym,
                      universe_curve, daily_ts_sym, sigma_sym, horizons):
    """THE measurement code. Same function for real signals and the
    matched-random null control -- only the (entry_ts, entry_price, dir_v)
    inputs differ. No exits, no stops, no clock: just dir * fwd_return."""
    n = len(entry_ts)
    M = len(master_ts_vals)
    idx = np.searchsorted(master_ts_vals, entry_ts)
    idx_c = np.clip(idx, 0, M - 1)
    aligned = (idx < M) & (master_ts_vals[idx_c] == entry_ts)

    day = entry_ts.astype("datetime64[D]").astype("datetime64[ns]")
    Md = len(daily_ts_sym)
    didx = np.searchsorted(daily_ts_sym, day)
    didx_c = np.clip(didx, 0, Md - 1)
    day_ok = (didx < Md) & (daily_ts_sym[didx_c] == day)
    sigma_bps = np.full(n, np.nan)
    sigma_bps[day_ok] = sigma_sym[didx[day_ok]]

    out_raw, out_dem, out_vn = {}, {}, {}
    for H in horizons:
        steps = H * 60 // GRID_MIN
        assert H * 60 % GRID_MIN == 0, f"horizon {H}h not a multiple of {GRID_MIN}min"
        fwd_ok = aligned & (idx + steps < M)
        raw_ret = np.full(n, np.nan)
        raw_ret[fwd_ok] = price_master_sym[idx[fwd_ok] + steps] / entry_price[fwd_ok] - 1.0
        um = np.full(n, np.nan)
        um[fwd_ok] = universe_curve[H][idx[fwd_ok]]
        raw_edge = dir_v * raw_ret * 1e4
        dem_edge = dir_v * (raw_ret - um) * 1e4
        sH = sigma_bps * np.sqrt(H / 24.0)
        with np.errstate(invalid="ignore", divide="ignore"):
            vn = np.where(sH > 0, dem_edge / sH, np.nan)
        out_raw[H] = raw_edge
        out_dem[H] = dem_edge
        out_vn[H] = vn
    return out_raw, out_dem, out_vn


# ---------------------------------------------------------------- master demeaning grid
def build_master(df15_by_sym):
    """Universal 15-min price grid, one column per symbol, reindexed onto a
    SHARED timestamp axis (union of all symbols' ranges). Universe mean
    forward-return curve built once per horizon (tf/size-independent -- every
    entry timestamp from every (tf,size) config lands exactly on this 15-min
    grid since 15/60/240 are all multiples of 15)."""
    syms = sorted(df15_by_sym)
    starts = [df15_by_sym[s]["datetime"].iloc[0] for s in syms]
    ends = [df15_by_sym[s]["datetime"].iloc[-1] for s in syms]
    master_ts = pd.date_range(min(starts), max(ends), freq=f"{GRID_MIN}min")
    price_master = {}
    for s in syms:
        ser = df15_by_sym[s].set_index("datetime")["open"].reindex(master_ts)
        price_master[s] = ser.to_numpy(float)
    stack = np.vstack([price_master[s] for s in syms])   # (n_syms, M)
    M = stack.shape[1]

    universe_curve = {}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)
        for H in HORIZONS_H:
            steps = H * 60 // GRID_MIN
            fwd = np.full_like(stack, np.nan)
            fwd[:, :M - steps] = stack[:, steps:] / stack[:, :M - steps] - 1.0
            universe_curve[H] = np.nanmean(fwd, axis=0)
    return master_ts.values, price_master, universe_curve


# ---------------------------------------------------------------- cell aggregation
def cell_stats(vals, syms):
    n = len(vals)
    if n < 2:
        return dict(n=int(n), mean_bps=None, tstat=None, frac_pos=None, n_symbols=int(len(set(syms))) if n else 0)
    mean = float(np.mean(vals))
    sd = float(np.std(vals, ddof=1))
    tstat = mean / (sd / np.sqrt(n)) if sd > 0 else 0.0
    sym_means = pd.Series(vals).groupby(pd.Series(syms).values).mean()
    frac_pos = float((sym_means > 0).mean())
    return dict(n=int(n), mean_bps=round(mean, 3), tstat=round(tstat, 3),
                frac_pos=round(frac_pos, 3), n_symbols=int(len(sym_means)))
