"""VWAP mean reversion fade -- ksi-plans/vwap-mean-reversion.md.

Fade a k-sigma stretch of close away from session VWAP. Entry fires on the
close of the bar that first crosses the band (no repaint: decision and fill
both use that bar's own closed print). Target is VWAP touch; stop is a wider
k'-sigma band. Both target and stop are frozen at their entry-bar value
(VWAP/sigma keep moving after entry in reality, but a moving target can't be
expressed as a static price for the vectorised resolver, and freezing it is
the stricter approximation -- price must revert all the way to where VWAP
*was*, not chase a drifting line).

Session handling:
  nse_stock / nse_index -- use the loader's own session id (09:15-15:29 IST,
    15:20 square-off already enforced upstream).
  crypto / fx           -- the loader's `sess` field never resets for these
    (no clock, no squareoff, so a >60min-gap session runs for the whole
    series). Both get a daily-UTC session built here instead, per the brief
    ("crypto session = 00:00 UTC day"; fx uses the same convention for
    symmetry -- stated here, not the London window).

Reuses: i25_core.i25_data for bars/loading, i25_core.i25_engine.resolve/dedupe
for the vectorised TP/SL/time walk, i25_core.i25_costs for round-trip bps,
i25_core.i25_run.score/gate for the house scoring and gate (identical
convention to every other I25-family script in this repo).
`orb_bt.py:53` session_vwap is NOT reimported because it works on a
resampled 5m/15m DataFrame with a different (h+l+c)/3 typical price on
OHLC bars; here VWAP has to be computed on the same 1m Bars struct the
sigma band and the resolver both need, so the same typical-price formula is
reapplied directly on `Bars` arrays instead of going through a DataFrame
round-trip.

Usage:
    python3 vwap_mr_bt.py --market nse_stock --split is --cheapest
    python3 vwap_mr_bt.py --market nse_stock --split is --sweep
    python3 vwap_mr_bt.py --market crypto --split is --sweep
    python3 vwap_mr_bt.py --market nse_stock --split oos --k 2 --sigma session --kstop 3
"""
import argparse
import json
import os
import sys

import numpy as np
import pandas as pd
from joblib import Parallel, delayed

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "i25_core"))
sys.path.insert(0, HERE)

import i25_costs as C           # noqa: E402
import i25_data as D            # noqa: E402
import i25_engine as E          # noqa: E402
import i25_run as R             # noqa: E402  (score/gate reuse)

SPLITS = R.SPLITS
RESULTS = os.path.join(HERE, "results")

# entry window, in minutes since local midnight, per market. NSE uses the
# plan's literal 09:30-14:30 IST clock. crypto/fx have no clock session, so
# an analogous buffer (60min after/before the UTC day boundary) stands in.
ENTRY_WINDOW = {
    "nse_stock": (9 * 60 + 30, 14 * 60 + 30),
    "nse_index": (9 * 60 + 30, 14 * 60 + 30),
    "crypto": (60, 1440 - 60),
    "fx": (60, 1440 - 60),
}
MAX_HOLD = 1500          # bar cap; sess_end (NSE clock or daily UTC) forces flatten first


def _daily_session(b):
    """Rebuild sess/sess_end as a 00:00 UTC daily reset (crypto/fx)."""
    day = b.dt.astype("datetime64[D]")
    _, sess = np.unique(day, return_inverse=True)
    sess_end = np.zeros(len(sess), bool)
    sess_end[:-1] = sess[1:] != sess[:-1]
    sess_end[-1] = True
    return D.Bars(sym=b.sym, market=b.market, dt=b.dt, o=b.o, h=b.h, l=b.l,
                  c=b.c, v=b.v, sess=sess, sess_end=sess_end, atr=b.atr)


def vwap_sigma(b, sigma_window):
    """Session VWAP and rolling sigma of (close - vwap), closed bars only.

    sigma_window: int bar-count for a rolling stdev, or "session" for an
    expanding (session-to-date) stdev. Both reset at every session boundary.
    """
    tp = (b.h + b.l + b.c) / 3.0
    df = pd.DataFrame(dict(sess=b.sess, tp=tp, v=np.maximum(b.v, 0.0)))
    pv = (df.tp * df.v).groupby(df.sess).cumsum()
    vv = df.v.groupby(df.sess).cumsum()
    vwap = (pv / vv.replace(0, np.nan)).to_numpy()
    dist = pd.Series(b.c - vwap)
    g = dist.groupby(df.sess)
    if sigma_window == "session":
        sigma = g.expanding(min_periods=5).std(ddof=0)
    else:
        mp = max(5, sigma_window // 3)
        sigma = g.rolling(sigma_window, min_periods=mp).std(ddof=0)
    sigma = sigma.reset_index(level=0, drop=True).sort_index().to_numpy()
    return vwap, sigma


def run_symbol(market, sym, start, end, k, sigma_window, k_stop, side="both", tf=1):
    b = D.load(market, sym, tf=tf)
    b = b.slice(start, end)
    if b is None or len(b) < 1000:
        return None
    if market in ("crypto", "fx"):
        b = _daily_session(b)

    vwap, sigma = vwap_sigma(b, sigma_window)
    dist = b.c - vwap
    ok = np.isfinite(vwap) & np.isfinite(sigma) & (sigma > 1e-9)

    lo, hi = ENTRY_WINDOW[market]
    mins = ((b.dt - b.dt.astype("datetime64[D]")).astype("timedelta64[m]")
            .astype(np.int64))
    in_win = (mins >= lo) & (mins <= hi)

    above = ok & in_win & (dist > k * sigma)     # price stretched above vwap -> fade short
    below = ok & in_win & (dist < -k * sigma)    # price stretched below vwap -> fade long

    # Fire on the CROSS only: this bar is outside the band, the previous bar
    # (same session) was not. State-based firing re-signals on every bar an
    # excursion persists, which both massively overcounts trades and, worse,
    # lets the entry bar's own range (the move that triggered it) decide the
    # SL/TP outcome via resolve()'s bar-0 check -- a lookahead-shaped artifact.
    same_sess = np.r_[False, b.sess[1:] == b.sess[:-1]]
    above_prev = np.r_[False, above[:-1]] & same_sess
    below_prev = np.r_[False, below[:-1]] & same_sess
    above_x = above & ~above_prev
    below_x = below & ~below_prev

    dirn_all = np.where(above_x, -1, np.where(below_x, 1, 0)).astype(np.int8)
    sig = above_x | below_x
    if side == "long":
        sig &= dirn_all == 1
    elif side == "short":
        sig &= dirn_all == -1
    idx = np.flatnonzero(sig)
    idx = idx[idx < len(b) - 1]          # need a bar after entry to resolve against
    if len(idx) < 5:
        return None

    dirn = dirn_all[idx]
    ent_px = b.c[idx]
    away = -dirn                                  # sign of "further from vwap"
    tp = vwap[idx]                                 # frozen entry-time vwap
    sl = vwap[idx] + away * k_stop * sigma[idx]

    # Resolve starting from the bar AFTER entry -- the entry bar's own
    # high/low is the excursion that triggered the signal, not a fair test
    # of the trade. ent_i+1 is what resolve() walks forward from; hold/dt
    # still key off the true signal bar `idx`.
    xi, xp, reason = E.resolve(b, idx + 1, ent_px, sl, tp, dirn, MAX_HOLD)
    order = np.argsort(idx, kind="stable")
    keep = E.dedupe(idx, xi, order)
    if keep.sum() < 5:
        return None

    idx, dirn, ent_px, xp, reason = idx[keep], dirn[keep], ent_px[keep], xp[keep], reason[keep]
    sl_k, hold = sl[keep], (xi[keep] - idx)
    gross = dirn * (xp - ent_px) / ent_px * 1e4
    cost = C.rt_bps(market, sym, float(np.median(ent_px)))
    risk_bps = np.abs(sl_k - ent_px) / ent_px * 1e4

    return pd.DataFrame(dict(
        sym=sym, dt=b.dt[idx], dirn=dirn, gross=gross, net=gross - cost,
        net_stress=gross - C.stress_mult(market) * cost, reason=reason,
        hold=hold, risk_bps=risk_bps, cost=cost))


def run_cell(market, syms, start, end, k, sigma_window, k_stop, side="both",
             tf=1, jobs=8):
    parts = Parallel(n_jobs=jobs)(
        delayed(run_symbol)(market, s, start, end, k, sigma_window, k_stop, side, tf)
        for s in syms)
    parts = [p for p in parts if p is not None and len(p)]
    if not parts:
        return None
    return pd.concat(parts, ignore_index=True)


def cell_key(k, sigma_window, k_stop, side="both"):
    return f"k{k}|sig{sigma_window}|kstop{k_stop}|{side}"


# ---------------------------------------------------------------- beta-neutral

def beta_neutral(df, market, syms, start, end, tf=1):
    """Net-of-universe-move check (house rule 7).

    For each trade, subtract the equal-weight close-to-close return of the
    traded universe over that trade's own [entry_dt, exit_dt] window. Uses a
    daily equal-weight universe return series (close-to-close) as the proxy;
    intraday trades are short enough that day-level universe attribution is
    a reasonable and much cheaper stand-in for a full intraday basket walk.
    """
    rets = {}
    for s in syms:
        b = D.load(market, s, tf=tf)
        b = b.slice(start, end)
        if b is None or len(b) < 50:
            continue
        day = pd.Series(b.dt).dt.floor("D")
        close = pd.Series(b.c, index=day).groupby(level=0).last()
        rets[s] = close.pct_change()
    if not rets:
        return None
    basket = pd.DataFrame(rets).mean(axis=1)   # equal-weight daily return
    day = pd.to_datetime(df.dt).dt.floor("D")
    mkt = day.map(basket).fillna(0.0).to_numpy()
    net_of_mkt = df.net.to_numpy() - df.dirn.to_numpy() * mkt * 1e4
    return dict(mean_bps=round(float(np.mean(net_of_mkt)), 3),
                t=round(R._t(net_of_mkt), 2))


# ---------------------------------------------------------------- driver

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--market", required=True, choices=list(D.MARKETS))
    ap.add_argument("--split", default="is", choices=list(SPLITS))
    ap.add_argument("--k", type=float, default=2.0)
    ap.add_argument("--sigma", default="session")     # "session", or int bars
    ap.add_argument("--kstop", type=float, default=3.0)
    ap.add_argument("--side", default="both", choices=("both", "long", "short"))
    ap.add_argument("--full210", action="store_true", help="full 210 not liquid-50")
    ap.add_argument("--cheapest", action="store_true")
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    start, end = SPLITS[a.split]
    if a.market in ("nse_stock",):
        all_syms = D.symbols(a.market)
        liquid = json.load(open(os.path.join(RESULTS, "liquid_universe.json")))[:50]
        syms = all_syms if (a.full210 or a.sweep is False and a.cheapest) else liquid
        if a.cheapest:
            syms = all_syms
    else:
        syms = D.symbols(a.market)

    def one_cell(k, sigma_window, k_stop, side="both", universe=None):
        u = universe or syms
        df = run_cell(a.market, u, start, end, k, sigma_window, k_stop, side, jobs=a.jobs)
        s = R.score(df, a.market) if df is not None else None
        ok, g = R.gate(s, a.market) if s else (False, {})
        return df, s, ok, g

    cells = {}
    if a.cheapest:
        df, s, ok, g = one_cell(2.0, "session", 3.0, "both", D.symbols(a.market))
        key = cell_key(2.0, "session", 3.0, "both")
        if s:
            s["gate"] = g
            s["gate_passed"] = ok
        cells[key] = s
        print(f"\n=== CHEAPEST FIRST TEST: {a.market} IS, k=2 sigma=session kstop=3, "
              f"entry 09:30-14:30(or analog), full universe ===")
        if s is None:
            print("  NO TRADES -- dead on arrival")
        else:
            m = s["exit_mix"]
            print(f"  n={s['n']}  net={s['net_bps']:.2f}bps  t={s['t']:.2f}  "
                  f"gross={s['gross_bps']:.2f}bps")
            print(f"  EXIT MIX  tp={m['tp']:.1%}  sl={m['sl']:.1%}  time={m['time']:.1%}")
    elif a.sweep:
        ks = (1.5, 2.0, 2.5)
        sigmas = (30, 60, "session")
        kstops = (2.5, 3.0, 4.0)
        for k in ks:
            for sw in sigmas:
                for ks_ in kstops:
                    if ks_ <= k:
                        continue
                    df, s, ok, g = one_cell(k, sw, ks_, a.side)
                    key = cell_key(k, sw, ks_, a.side)
                    if s:
                        s["gate"] = g
                        s["gate_passed"] = ok
                    cells[key] = s
        rows = [(k, s) for k, s in cells.items() if s]
        rows.sort(key=lambda kv: -kv[1]["t"])
        print(f"\n{'cell':32s} {'n':>7s} {'net':>8s} {'t':>6s} tp/sl/tm       gate")
        for k, s in rows:
            m = s["exit_mix"]
            print(f"{k:32s} {s['n']:7d} {s['net_bps']:8.2f} {s['t']:6.2f} "
                  f"{m['tp']:.2f}/{m['sl']:.2f}/{m['time']:.2f}   "
                  f"{'PASS' if s['gate_passed'] else ''}")
    else:
        df, s, ok, g = one_cell(a.k, a.sigma if a.sigma == "session" else int(a.sigma),
                                 a.kstop, a.side)
        key = cell_key(a.k, a.sigma, a.kstop, a.side)
        if s:
            s["gate"] = g
            s["gate_passed"] = ok
        cells[key] = s
        if s:
            m = s["exit_mix"]
            print(f"n={s['n']} net={s['net_bps']:.2f}bps t={s['t']:.2f} "
                  f"tp/sl/tm={m['tp']:.2f}/{m['sl']:.2f}/{m['time']:.2f} "
                  f"gate={'PASS' if ok else 'FAIL'} {g}")

    os.makedirs(RESULTS, exist_ok=True)
    tag = a.out or f"{a.market}_{a.split}"
    p = os.path.join(RESULTS, f"vwap_mr_{tag}.json")
    json.dump(dict(meta=dict(market=a.market, split=a.split, start=start, end=end,
                             n_syms=len(syms)), cells=cells), open(p, "w"),
              indent=1, default=str)
    print(f"\n[vwap_mr] wrote {p}")


def _demo():
    """Self-check: session VWAP is a valid weighted average and sigma is non-negative."""
    class FakeB:
        pass
    b = FakeB()
    b.h = np.array([10., 11., 12., 10., 11.])
    b.l = np.array([9., 10., 11., 9., 10.])
    b.c = np.array([9.5, 10.5, 11.5, 9.5, 10.5])
    b.v = np.array([100., 200., 100., 100., 200.])
    b.sess = np.array([0, 0, 0, 1, 1])
    vwap, sigma = vwap_sigma(b, "session")
    tp0 = (10 + 9 + 9.5) / 3.0
    assert abs(vwap[0] - tp0) < 1e-9
    assert np.isnan(sigma[0]) or sigma[0] >= 0
    assert vwap[3] != vwap[2]          # session reset happened
    print("vwap_mr_bt self-check ok")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--demo":
        _demo()
    else:
        main()
