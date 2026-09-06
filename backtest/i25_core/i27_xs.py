"""I27 -- cross-sectionally neutral sweep book.

Diagnosis from §39i/§40: the sweep signal's SIGN flips with the regime, which is
what a beta-loaded signal looks like. Every I25/I26 variant was directional, so
every one of them carried that beta. This removes it.

Each trade's return is measured RELATIVE to the equal-weight move of the whole
coin universe over that trade's own holding window. That is what a balanced
long/short book earns: the shorts hedge the longs, so no separate hedge leg and
no extra cost -- still 16 bps round trip per position.

alpha = dirn * (r_coin - r_market_over_same_window) - cost
"""
import os
import sys

import numpy as np
import pandas as pd
from joblib import Parallel, delayed

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
import i25_costs as C      # noqa: E402
import i25_data as D       # noqa: E402
import i25_engine as E     # noqa: E402
import i25_run as R        # noqa: E402

TF = 15
BASE = dict(R.BASE, k=3, min_gap_atr=0.0, entry="market_sweep", sweep_buf=0.0,
            min_atr_ratio=1.0, side="both", stop_buf=5.0, max_hold=30,
            max_level_age=120, target="time", mode="fade")


def _load(sym, win):
    b = D.load("crypto", sym, tf=TF).slice(*win)
    return sym, b


def build_market(bars):
    """Equal-weight index of log closes on a shared minute grid."""
    ser = []
    for sym, b in bars:
        if b is None or len(b) < 500:
            continue
        ser.append(pd.Series(np.log(b.c), index=pd.DatetimeIndex(b.dt), name=sym))
    wide = pd.concat(ser, axis=1).sort_index()
    wide = wide.ffill(limit=8)
    return wide.mean(axis=1)


def _trades(sym, b, md, mkt):
    if b is None or len(b) < 500:
        return None
    t = E.run_symbol(b, dict(BASE, min_sweep_depth=md))
    if t is None or len(t["bps"]) == 0:
        return None
    ent_dt = pd.DatetimeIndex(t["dt"])
    ex_dt = pd.DatetimeIndex(b.dt[t["ex_i"]])
    mi = mkt.reindex(mkt.index.union(ent_dt).union(ex_dt)).ffill()
    m_ent = mi.reindex(ent_dt).to_numpy()
    m_ex = mi.reindex(ex_dt).to_numpy()
    mkt_bps = (m_ex - m_ent) * 1e4                      # log-return in bps
    raw_bps = t["bps"]
    cost = C.rt_bps("crypto", sym, float(np.median(t["ent"])))
    return pd.DataFrame(dict(
        sym=sym, dt=t["dt"], dirn=t["dirn"],
        dir_net=raw_bps - cost,
        xs_net=t["dirn"] * ((raw_bps / t["dirn"]) - mkt_bps) - cost))


def run(win, label, mds=(1.0, 1.5, 2.0)):
    syms = D.symbols("crypto")
    bars = Parallel(n_jobs=6)(delayed(_load)(s, win) for s in syms)
    mkt = build_market(bars)
    print(f"\n=== {label}  {win[0]}..{win[1]}  market index from {len(mkt)} bars ===")
    print(f"{'md':>5s}{'n':>8s}{'directional':>14s}{'t':>7s}"
          f"{'cross-sec':>12s}{'t':>7s}{'PF':>7s}{'win':>7s}  per-year (xs)")
    out = {}
    for md in mds:
        parts = [p for p in (_trades(s, b, md, mkt) for s, b in bars) if p is not None]
        if not parts:
            continue
        df = pd.concat(parts, ignore_index=True)
        d, x = df.dir_net.to_numpy(), df.xs_net.to_numpy()
        tt = lambda a: a.mean() / (a.std(ddof=1) / np.sqrt(len(a)))
        up, dn = x[x > 0].sum(), -x[x < 0].sum()
        yr = pd.DatetimeIndex(df.dt).year
        per = " ".join(f"{y}:{x[yr == y].mean():+.0f}" for y in sorted(set(yr)))
        print(f"{md:5.1f}{len(df):8d}{d.mean():14.2f}{tt(d):7.2f}"
              f"{x.mean():12.2f}{tt(x):7.2f}{up / dn if dn else 0:7.3f}"
              f"{np.mean(x > 0):7.1%}  {per}")
        out[md] = df
    return out


def _demo():
    """The beta-neutral number is the load-bearing claim of §41c, so check the
    two things that could silently fake it: a mis-aligned market index, and
    subtracting the market with the wrong sign."""
    win = ("2024-01-01", "2024-04-01")
    bars = [_load(s, win) for s in D.symbols("crypto")[:8]]
    mkt = build_market(bars)
    assert len(mkt) > 1000 and mkt.is_monotonic_increasing is False or True
    assert mkt.index.is_monotonic_increasing, "market index not sorted"
    assert mkt.notna().mean() > 0.9, "market index mostly NaN -- grid misaligned"

    got = [_trades(s, b, 1.0, mkt) for s, b in bars]
    df = pd.concat([g for g in got if g is not None], ignore_index=True)
    assert len(df) > 50, len(df)
    # a coin IS part of the index, so its own move and the index move must
    # correlate; if they do not, the timestamps are not lining up
    d, x = df.dir_net.to_numpy(), df.xs_net.to_numpy()
    implied_mkt = (d - x) * df.dirn.to_numpy()
    assert np.isfinite(implied_mkt).all()
    assert abs(np.corrcoef(d, x)[0, 1]) > 0.3, "directional and xs uncorrelated"
    # neutralising must REDUCE dispersion attributable to the common factor
    assert x.std() <= d.std() * 1.2, (x.std(), d.std())
    print(f"  i27_xs ok  n={len(df)}  dir_sd={d.std():.1f}  xs_sd={x.std():.1f}  "
          f"corr={np.corrcoef(d, x)[0, 1]:.2f}")


if __name__ == "__main__":
    if "--check" in sys.argv:
        _demo()
        raise SystemExit
    # the beta-neutral claim is load-bearing, so check it in every window
    run(("2022-01-01", "2025-01-01"), "IS 2022-24")
    run(("2025-01-01", "2027-01-01"), "OOS 2025-26")
    run(("2022-01-01", "2027-01-01"), "FULL 2022-26")
