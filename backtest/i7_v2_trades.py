"""I7 v2 crypto structure-break study: constants, per-symbol 1h prep, event
filters, trade pricing with funding, and trade-level statistics.

Moved out of i7_v2_bt.py unchanged; i7_v2_bt re-exports every name."""

import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "alert-system"))
from crypto_funding import funding_bps  # noqa: E402
from crypto_ic_bt import load_crypto_1m  # noqa: E402
from engine.data import resample  # noqa: E402
from smc_bt import adx_fn  # noqa: E402
from smc_core import detect_structure  # noqa: E402

TF_MIN = 60
STRUCT_SIZE = 96
VOL_SMA_N = 20
VOL_RATIO_MIN = 1.5
ADX_N = 14
ADX_MIN = 20.0

HORIZON_H_DEFAULT = 48.0
TAKER_BPS_DEFAULT = 5.0
SLIP_BPS_DEFAULT = 3.0
GROSS_CAP_X_DEFAULT = 3.0

CAPITAL = 1_000_000.0
NOTIONAL = 100_000.0     # equal, FIXED $ per position -- 10% of CAPITAL;
                          # matches i7_core.NOTIONAL's convention. At this
                          # size the 3x gross cap = 30 concurrent positions,
                          # which real concurrency (mean ~9, observed max
                          # ~41 across 51 symbols) does occasionally exceed
                          # -- the cap is a live constraint, not decorative.

IS_START = pd.Timestamp("2022-01-01")
OOS_START = pd.Timestamp("2025-01-01")
OOS_END = pd.Timestamp("2027-01-01")     # exclusive; data currently ends ~2026-08

SEED = 7
ANN_DAYS = 365.0          # crypto trades 24/7 -- not the NSE 252


# ---------------------------------------------------------------- data prep
def prep(sym):
    """Load 1m, resample to 60m (label=left/closed=left), detect structure at
    size=96, precompute the volume-ratio and ADX filter arrays -- same
    definitions/constants as i7_core.py and i7_signal_study.py."""
    df1 = load_crypto_1m(sym)
    df60 = resample(df1, TF_MIN)

    o = df60["open"].to_numpy(float)
    h = df60["high"].to_numpy(float)
    l = df60["low"].to_numpy(float)
    c = df60["close"].to_numpy(float)
    v = df60["volume"].to_numpy(float)
    ts60 = df60["datetime"].to_numpy()

    vsma = pd.Series(v).rolling(VOL_SMA_N).mean().to_numpy()
    adx = adx_fn(h, l, c, ADX_N)
    events, _bias = detect_structure(o, h, l, c, STRUCT_SIZE)

    return dict(
        sym=sym, o=o, h=h, l=l, c=c, v=v, ts60=ts60, n60=len(c),
        vsma=vsma, adx=adx, events=events,
        ts1=df1["datetime"].to_numpy(), c1=df1["close"].to_numpy(float),
        n1=len(df1),
    )


def filter_events(P):
    """BOS + CHoCH (tag='both' -- no tag filtering at all), break-bar
    volume-ratio >= 1.5 and ADX >= 20, with a next bar to enter on. Returns
    (i_arr, dir_arr, tag_arr)."""
    keep_i, keep_dir, keep_tag = [], [], []
    for e in P["events"]:
        i = e["i"]
        if i + 1 >= P["n60"]:
            continue
        vs = P["vsma"][i]
        if not (vs == vs and vs > 0 and P["v"][i] / vs >= VOL_RATIO_MIN):
            continue
        if not (P["adx"][i] >= ADX_MIN):
            continue
        keep_i.append(i)
        keep_dir.append(e["dir"])
        keep_tag.append(e["tag"])
    return (np.array(keep_i, dtype=int),
            np.array(keep_dir, dtype=np.int8),
            np.array(keep_tag, dtype=object))


# ---------------------------------------------------------------- pricing
def price_trades(P, sym, i_arr, dir_arr, tag_arr, mode_label,
                  horizon_hours, taker_bps, slip_bps):
    """Entry = market at open of the 60m bar after the signal bar (i+1).
    Exit = close of the last available 1m bar at/before entry+horizon_hours
    (pure time exit, no stop/target). Vectorized entry/exit lookup; funding
    looped per trade (crypto_funding.funding_bps, real settlement history).

    gross_bps / net_bps follow i7_core.py's convention: gross_bps already
    has slippage baked into the price (entry/exit adjusted before the ratio
    is taken); net_bps = gross_bps - fee_bps - funding_bps (all costs)."""
    if len(i_arr) == 0:
        return []
    entry_idx = i_arr + 1
    entry_ts = P["ts60"][entry_idx]
    entry_raw = P["o"][entry_idx]
    sig_ts = P["ts60"][i_arr]

    horizon_min = int(round(horizon_hours * 60))
    target_ts = entry_ts + np.timedelta64(horizon_min, "m")
    ts1 = P["ts1"]
    c1 = P["c1"]
    n1 = P["n1"]
    last_ts1 = ts1[-1] if n1 else None
    have_fwd = (n1 > 0) & (target_ts <= last_ts1) if n1 else np.zeros(len(target_ts), bool)
    raw_idx = np.searchsorted(ts1, target_ts, side="right") - 1
    raw_idx = np.clip(raw_idx, 0, max(n1 - 1, 0))

    slip = slip_bps / 1e4
    trades = []
    for k in range(len(entry_idx)):
        if not have_fwd[k]:
            continue
        d = int(dir_arr[k])
        er = float(entry_raw[k])
        xk = int(raw_idx[k])
        xr = float(c1[xk])
        e_ts = entry_ts[k]
        x_ts = ts1[xk]

        entry_px = er * (1 + d * slip)
        exit_px = xr * (1 - d * slip)
        gross_bps = d * (exit_px / entry_px - 1) * 1e4
        fee_bps = taker_bps * (1 + exit_px / entry_px)
        fbps = funding_bps(sym, pd.Timestamp(e_ts), pd.Timestamp(x_ts), d)
        net_bps = gross_bps - fee_bps - fbps
        hold_hours = (x_ts - e_ts) / np.timedelta64(1, "h")

        trades.append(dict(
            sym=sym, dir=d, tag=str(tag_arr[k]), mode=mode_label,
            sig_time=pd.Timestamp(sig_ts[k]),
            entry_time=pd.Timestamp(e_ts), exit_time=pd.Timestamp(x_ts),
            entry=entry_px, exit=exit_px,
            gross_bps=float(gross_bps), fee_bps=float(fee_bps),
            funding_bps=float(fbps), net_bps=float(net_bps),
            hold_hours=float(hold_hours),
            target_ts=pd.Timestamp(target_ts[k]),
        ))
    return trades


def build_symbol_trades(P, sym, horizon_hours, taker_bps, slip_bps, rng):
    """Real + null_flip + null_random trades for one symbol. null_random is
    matched (count, exact direction multiset) to the REAL candidate events
    for this symbol, uniform-random entry bar, seeded via the shared rng."""
    i_arr, dir_arr, tag_arr = filter_events(P)
    real = price_trades(P, sym, i_arr, dir_arr, tag_arr, "real",
                         horizon_hours, taker_bps, slip_bps)
    flip = price_trades(P, sym, i_arr, -dir_arr, tag_arr, "null_flip",
                         horizon_hours, taker_bps, slip_bps)

    n = len(i_arr)
    if n and P["n60"] > 1:
        rand_i = rng.integers(0, P["n60"] - 1, size=n)
        rand_dir = dir_arr[rng.permutation(n)]
        rand_tag = np.full(n, "random", dtype=object)
        rnd = price_trades(P, sym, rand_i, rand_dir, rand_tag, "null_random",
                            horizon_hours, taker_bps, slip_bps)
    else:
        rnd = []
    return real, flip, rnd


def run_signals(symbols, horizon_hours, taker_bps, slip_bps, seed=SEED):
    """Full history, all symbols. Returns dict(real=[...], null_flip=[...],
    null_random=[...]) -- splitting into IS/OOS happens downstream so the
    (expensive) detection/pricing pass runs exactly once per invocation."""
    rng = np.random.default_rng(seed)
    out = dict(real=[], null_flip=[], null_random=[])
    P_by_sym = {}
    t0 = time.time()
    for sym in sorted(symbols):
        P = prep(sym)
        P_by_sym[sym] = P
        real, flip, rnd = build_symbol_trades(P, sym, horizon_hours, taker_bps,
                                               slip_bps, rng)
        out["real"].extend(real)
        out["null_flip"].extend(flip)
        out["null_random"].extend(rnd)
    print(f"  signal pass: {len(symbols)} symbols, "
          f"real={len(out['real'])} flip={len(out['null_flip'])} "
          f"random={len(out['null_random'])} trades, "
          f"elapsed={time.time()-t0:.0f}s")
    return out, P_by_sym


# ---------------------------------------------------------------- split
def split_trades(trades, split):
    lo, hi = (IS_START, OOS_START) if split == "is" else (OOS_START, OOS_END)
    return [t for t in trades if lo <= t["entry_time"] < hi]


# ---------------------------------------------------------------- trade-level stats
def trade_stats(trades):
    if not trades:
        return dict(n=0)
    nb = np.array([t["net_bps"] for t in trades])
    gb = np.array([t["gross_bps"] for t in trades])
    fb = np.array([t["funding_bps"] for t in trades])
    hh = np.array([t["hold_hours"] for t in trades])
    n = len(trades)
    wins = nb[nb > 0]
    losses = nb[nb <= 0]
    pf = float(wins.sum() / abs(losses.sum())) if len(losses) and losses.sum() != 0 else None
    tstat = float(nb.mean() / (nb.std(ddof=1) / np.sqrt(n))) if n > 1 and nb.std(ddof=1) > 0 else 0.0
    frac_pos = float((nb > 0).mean())

    per_year, per_sym = {}, {}
    per_dir = {1: [], -1: []}
    for t in trades:
        per_year.setdefault(str(t["entry_time"])[:4], []).append(t["net_bps"])
        per_sym.setdefault(t["sym"], []).append(t["net_bps"])
        per_dir[t["dir"]].append(t["net_bps"])
    py = {y: dict(n=len(v), net_bps=round(float(np.mean(v)), 2))
          for y, v in sorted(per_year.items())}
    ps = {s: dict(n=len(v), net_bps=round(float(np.mean(v)), 2), pos=bool(np.mean(v) > 0))
          for s, v in sorted(per_sym.items())}
    n_sym_pos = sum(1 for x in ps.values() if x["pos"])

    def dir_block(v):
        if not v:
            return dict(n=0, net_bps=None, frac_pos=None)
        a = np.array(v)
        return dict(n=len(a), net_bps=round(float(a.mean()), 2),
                    frac_pos=round(float((a > 0).mean()), 3))

    return dict(
        n=n,
        gross_bps=round(float(gb.mean()), 3),
        net_bps=round(float(nb.mean()), 3),
        funding_bps=round(float(fb.mean()), 3),
        tstat=round(tstat, 3),
        pf=round(pf, 3) if pf is not None else None,
        frac_pos=round(frac_pos, 3),
        avg_hold_hours=round(float(hh.mean()), 2),
        n_symbols=len(ps), n_symbols_positive=n_sym_pos,
        per_year=py, per_sym=ps,
        long=dir_block(per_dir[1]), short=dir_block(per_dir[-1]),
    )
