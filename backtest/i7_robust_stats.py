"""I7 robustness checks, shared pieces: horizons, bootstrap settings, headline
event rebuild and the overlap-aware t-stat helpers (naive, Newey-West,
cluster, block bootstrap, non-overlapping thinning).

Moved out of i7_robustness.py unchanged; i7_robustness re-exports every name."""

import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "alert-system"))
from i7_signal_study import (
    IS_START,
    OOS_START,
    build_master,
    daily_sigma_bps,
    edges_for_events,
    event_fields,
    load_df15,
    raw_events,
    tf_arrays,
)

TF, SIZE = 60, 96


HORIZONS = [4, 12, 24, 48, 72]
BOOT_ITERS = 2000
BOOT_SEED = 20260820          # independent of the study's SEED=7

# scratch location of the two delisted-perp downloads for the survivorship
# recheck (section 2) -- session scratchpad, NOT part of the repo's tracked
# data/crypto_1m/. If absent, that recheck is skipped and reported as such.
SCRATCH_DL = Path("/private/tmp/claude-501/-Users-gauthamkrishna-Projects-trading/"
                   "bcf0e378-984c-4743-9c22-a02420e185cc/scratchpad/binance_dl")


# ============================================================== headline events
def build_headline_events(symbols):
    """Detect events ONCE at tf=60/size=96 (reused i7_signal_study code),
    filter to the headline cell's base mask (IS window, vr_adx filter, tag
    both == no tag mask), return one record per surviving event with its
    demeaned edge at every horizon in HORIZONS."""
    df15_by_sym, sigma_by_sym = {}, {}
    for sym in symbols:
        try:
            df15 = load_df15(sym)
        except Exception as ex:
            print(f"  {sym}: SKIP (load failed: {ex})")
            continue
        if len(df15) < 500:
            continue
        df15_by_sym[sym] = df15
        sigma_by_sym[sym] = daily_sigma_bps(df15)
    symbols = sorted(df15_by_sym)

    master_ts_vals, price_master, universe_curve = build_master(df15_by_sym)

    recs = []
    for sym in symbols:
        P = tf_arrays(df15_by_sym[sym], TF)
        daily_ts_sym, sigma_sym = sigma_by_sym[sym]
        ev = raw_events(P, SIZE)
        if len(ev["i"]) == 0:
            continue
        fld = event_fields(P, ev)
        base = fld["is_mask"] & fld["vr_pass"] & fld["adx_pass"]
        if not base.any():
            continue
        raw, dem, vn = edges_for_events(
            fld["entry_ts"], fld["entry_price"], ev["dir"],
            master_ts_vals, price_master[sym], universe_curve,
            daily_ts_sym, sigma_sym, HORIZONS)
        idxs = np.where(base)[0]
        for k in idxs:
            rec = dict(sym=sym, ts=fld["entry_ts"][k], dir=int(ev["dir"][k]),
                        tag=str(ev["tag"][k]))
            for H in HORIZONS:
                rec[f"dem_{H}"] = float(dem[H][k])
            recs.append(rec)
    return recs, dict(symbols=symbols, df15_by_sym=df15_by_sym,
                       master_ts_vals=master_ts_vals, price_master=price_master,
                       universe_curve=universe_curve)


def h_arrays(recs, H):
    key = f"dem_{H}"
    sym = np.array([r["sym"] for r in recs], dtype=object)
    ts = np.array([r["ts"] for r in recs])
    dem = np.array([r[key] for r in recs], dtype=float)
    m = np.isfinite(dem)
    order = np.argsort(ts[m])
    return sym[m][order], ts[m][order], dem[m][order]


# ============================================================== own stats code
def naive_stats(dem):
    n = len(dem)
    mean = float(dem.mean())
    sd = float(dem.std(ddof=1))
    se = sd / np.sqrt(n)
    t = mean / se if se > 0 else float("nan")
    return dict(n=int(n), mean_bps=round(mean, 3), se=round(se, 4), tstat=round(t, 3))


def newey_west_t(dem_sorted, L):
    """Bartlett-kernel HAC (Newey-West 1987) variance of a sample mean, on a
    series already sorted in time. L = truncation lag."""
    n = len(dem_sorted)
    mean = float(dem_sorted.mean())
    e = dem_sorted - mean
    gamma0 = float(np.dot(e, e)) / n
    lrv = gamma0
    for j in range(1, min(L, n - 1) + 1):
        w = 1.0 - j / (L + 1)
        gamma_j = float(np.dot(e[j:], e[:-j])) / n
        lrv += 2 * w * gamma_j
    var_mean = lrv / n
    if not (var_mean > 0):
        return dict(se=float("nan"), tstat=float("nan"), lag=L)
    se = float(np.sqrt(var_mean))
    t = mean / se
    return dict(se=round(se, 4), tstat=round(t, 3), lag=L)


def cluster_se_t(dem, groups):
    """CR1 cluster-robust SE/t for a constant-only (mean) regression."""
    n = len(dem)
    mean = float(dem.mean())
    e = dem - mean
    df = pd.DataFrame({"e": e, "g": groups})
    sums = df.groupby("g")["e"].sum().to_numpy()
    G = len(sums)
    meat = float(np.sum(sums ** 2))
    c = (G / (G - 1)) * ((n - 1) / (n - 1)) if G > 1 else float("nan")   # k=1
    var = c * meat / n ** 2 if G > 1 else float("nan")
    if not (var > 0):
        return dict(se=float("nan"), tstat=float("nan"), n_clusters=int(G))
    se = float(np.sqrt(var))
    t = mean / se
    return dict(se=round(se, 4), tstat=round(t, 3), n_clusters=int(G))


def block_bootstrap(ts, dem, H, n_iter=BOOT_ITERS, seed=BOOT_SEED):
    block_hours = 2 * H          # instructed minimum: block length >= 2x horizon
    rng = np.random.default_rng(seed)
    t0 = IS_START.to_datetime64()
    t1 = OOS_START.to_datetime64()
    edges = np.arange(t0, t1, np.timedelta64(block_hours, "h"))
    if edges[-1] != t1:
        edges = np.append(edges, t1)
    n_blocks = len(edges) - 1
    bid = np.clip(np.searchsorted(edges, ts, side="right") - 1, 0, n_blocks - 1)
    block_vals = [dem[bid == b] for b in range(n_blocks)]
    boot_means = np.full(n_iter, np.nan)
    for it in range(n_iter):
        picks = rng.integers(0, n_blocks, size=n_blocks)
        parts = [block_vals[p] for p in picks if len(block_vals[p])]
        if parts:
            vals = np.concatenate(parts)
            boot_means[it] = vals.mean()
    bm = boot_means[np.isfinite(boot_means)]
    obs_mean = float(dem.mean())
    boot_mean = float(bm.mean())
    boot_se = float(bm.std(ddof=1))
    t_boot = obs_mean / boot_se if boot_se > 0 else float("nan")
    p_low = float(np.mean(bm <= 0))
    p_high = float(np.mean(bm >= 0))
    p_val = min(2 * min(p_low, p_high), 1.0)
    return dict(block_hours=block_hours, n_blocks=int(n_blocks),
                boot_mean=round(boot_mean, 3), boot_se=round(boot_se, 4),
                tstat_implied=round(t_boot, 3), p_value=round(p_val, 4),
                n_iter=n_iter)


def thin_nonoverlapping(sym, ts, dem, H):
    """Per symbol, sorted by time, keep an event only if its entry is >= H
    hours after the previously KEPT event on that same symbol."""
    keep = []
    last_ts = {}
    gap = np.timedelta64(H, "h")
    for idx in range(len(ts)):     # already time-sorted globally
        s = sym[idx]
        t = ts[idx]
        lt = last_ts.get(s)
        if lt is None or (t - lt) >= gap:
            keep.append(idx)
            last_ts[s] = t
    keep = np.array(keep, dtype=int)
    return sym[keep], ts[keep], dem[keep]
