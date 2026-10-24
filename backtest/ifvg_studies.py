"""Inverted-FVG follow-up studies: cheapest-first test, horizon and disaster-stop
curves, candidate trades and the beta-neutral alpha read.

Moved out of ifvg_bt.py unchanged; ifvg_bt re-exports every name."""

import json
import os
import sys

import numpy as np
import pandas as pd
from joblib import Parallel, delayed

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "i25_core"))
import i25_costs as C  # noqa: E402
import i25_data as D  # noqa: E402
import i25_engine as E  # noqa: E402

from ifvg_core import (
    RESULTS,
    SPLITS,
    _fwd_signal,
    _universe_index,
    find_inversions,
    liquid50,
)


def cheapest_first_test(tf=15, horizons=(4, 16, 26), min_gap_atr=0.10, max_age=20,
                        confirm_depth=0.0):
    market = "nse_stock"
    syms = liquid50()
    start, end = SPLITS["is"]
    print(f"[cheapest] {market} liquid-50 IS {start}..{end} tf={tf}m "
          f"min_gap_atr={min_gap_atr} max_age={max_age} confirm_depth={confirm_depth}",
          flush=True)

    parts = Parallel(n_jobs=8)(
        delayed(_fwd_signal)(market, s, start, end, tf, min_gap_atr, max_age,
                             confirm_depth, horizons) for s in syms)
    parts = [p for p in parts if p is not None]
    df = pd.concat(parts, ignore_index=True)

    print("[cheapest] building equal-weight liquid-50 index for the cross-sectional check",
          flush=True)
    idx = _universe_index(market, syms, start, end, tf)
    idx_ret = idx.pct_change().fillna(0.0)

    out = {}
    for h in horizons:
        idx_fwd = (idx.shift(-h) / idx - 1.0) * 1e4
        idx_fwd = idx_fwd.reindex(df["dt"]).to_numpy()
        for side, m in (("long", df.dirn == 1), ("short", df.dirn == -1)):
            sub = df[m]
            if len(sub) < 5:
                continue
            gross = sub[f"fwd{h}"].to_numpy()
            bench = df.dirn[m].to_numpy() * idx_fwd[m.to_numpy()]
            alpha = gross - bench
            t_gross = float(np.mean(gross) / (np.std(gross, ddof=1) / np.sqrt(len(gross))))
            valid_a = alpha[np.isfinite(alpha)]
            t_alpha = (float(np.mean(valid_a) / (np.std(valid_a, ddof=1) / np.sqrt(len(valid_a))))
                       if len(valid_a) > 2 else float("nan"))
            key = f"h{h}_{side}"
            out[key] = dict(n=int(len(sub)), gross_bps=round(float(np.mean(gross)), 3),
                            t_gross=round(t_gross, 2),
                            alpha_bps=round(float(np.mean(valid_a)), 3) if len(valid_a) else None,
                            t_alpha=round(t_alpha, 2) if len(valid_a) > 2 else None)
            print(f"  {key:14s} n={out[key]['n']:6d}  gross={out[key]['gross_bps']:+7.2f}bps "
                  f"t={out[key]['t_gross']:6.2f}  alpha={out[key]['alpha_bps']}bps "
                  f"t={out[key]['t_alpha']}", flush=True)

    p = os.path.join(RESULTS, "ifvg_cheapest_is.json")
    json.dump(dict(meta=dict(market=market, tf=tf, horizons=list(horizons),
                             min_gap_atr=min_gap_atr, max_age=max_age,
                             confirm_depth=confirm_depth, n_syms=len(syms)),
                   cells=out), open(p, "w"), indent=1)
    print(f"[cheapest] wrote {p}", flush=True)
    return out


# ---------------------------------------------------------------- horizon curve
# (no TP, no SL: does gross keep climbing with the hold, the way the cheapest
#  test's h4/h16/h26 already suggested? cost is fixed per trade, so somewhere
#  on this curve gross either crosses cost or it doesn't.)

def horizon_curve(market, syms, split, horizons, min_gap_atr=0.10, max_age=20,
                  confirm_depth=0.0, side="long", tf=15):
    start, end = SPLITS[split]
    idx = _universe_index(market, syms, start, end, tf)
    out = {}
    for h in horizons:
        parts = []
        for s in syms:
            try:
                b = D.load(market, s, tf=tf)
            except Exception:  # noqa: BLE001
                continue
            b = b.slice(start, end)
            if b is None or len(b) < 500:
                continue
            gap_i, dirn, trig_j, far, near, gap_atr = find_inversions(
                b, min_gap_atr, max_age, confirm_depth)
            if len(trig_j) == 0:
                continue
            if side == "long":
                m = dirn == 1
            elif side == "short":
                m = dirn == -1
            else:
                m = np.ones(len(dirn), bool)
            dirn, trig_j = dirn[m], trig_j[m]
            if len(trig_j) == 0:
                continue
            n = len(b)
            ent_i = trig_j + 1
            okv = ent_i < n - 1
            ent_i, dirn = ent_i[okv], dirn[okv]
            if len(ent_i) == 0:
                continue
            ex_i = np.minimum(ent_i + h, n - 1)
            order = np.argsort(ent_i, kind="stable")
            keep = E.dedupe(ent_i, ex_i, order)
            if not keep.any():
                continue
            sel = np.flatnonzero(keep)
            sel = sel[np.argsort(ent_i[sel], kind="stable")]
            ei, xi, d = ent_i[sel], ex_i[sel], dirn[sel]
            epx, xpx = b.o[ei], b.c[xi]
            gross = d * (xpx - epx) / epx * 1e4
            cost = C.rt_bps(market, s, float(np.median(epx)))
            parts.append(pd.DataFrame(dict(
                sym=s, dt_e=b.dt[ei], dt_x=b.dt[xi], dirn=d,
                gross=gross, net=gross - cost)))
        if not parts:
            continue
        df = pd.concat(parts, ignore_index=True)
        lvl_e = idx.reindex(pd.DatetimeIndex(df.dt_e), method="ffill").to_numpy()
        lvl_x = idx.reindex(pd.DatetimeIndex(df.dt_x), method="ffill").to_numpy()
        mkt_ret = (lvl_x / lvl_e - 1.0) * 1e4
        alpha = df.gross.to_numpy() - df.dirn.to_numpy() * mkt_ret
        alpha = alpha[np.isfinite(alpha)]

        def _stat(x):
            x = x[np.isfinite(x)]
            t = (float(np.mean(x) / (np.std(x, ddof=1) / np.sqrt(len(x))))
                 if len(x) > 2 and np.std(x, ddof=1) > 0 else 0.0)
            return round(float(np.mean(x)), 3), round(t, 2)

        g_m, g_t = _stat(df.gross.to_numpy())
        n_m, n_t = _stat(df.net.to_numpy())
        a_m, a_t = _stat(alpha)
        out[str(h)] = dict(n=int(len(df)), gross_bps=g_m, t_gross=g_t,
                           net_bps=n_m, t_net=n_t, alpha_bps=a_m, t_alpha=a_t)
        print(f"  h={h:4d}  n={len(df):6d}  gross={g_m:+7.2f} t={g_t:6.2f}  "
              f"net={n_m:+7.2f} t={n_t:6.2f}  alpha={a_m:+7.2f} t={a_t:6.2f}", flush=True)
    return out


# ---------------------------------------------------------------- disaster-stop test

def disaster_stop_curve(market, syms, split, h, disaster_mults, min_gap_atr=0.10,
                        max_age=20, confirm_depth=0.0, side="long", tf=15):
    """Same entries as horizon_curve at hold=h, but with a wide fixed-ATR stop
    from entry instead of no stop at all. If gross barely moves, the stop is
    free risk control; if it collapses, the edge needs the unstoped tail."""
    start, end = SPLITS[split]
    out = {}
    for mult in disaster_mults:
        parts = []
        for s in syms:
            try:
                b = D.load(market, s, tf=tf)
            except Exception:  # noqa: BLE001
                continue
            b = b.slice(start, end)
            if b is None or len(b) < 500:
                continue
            # A multi-session hold needs resolve() to stop treating every
            # day's last bar as a forced flatten. i25_data keeps the series
            # index-contiguous across session gaps; only sess_end forces the
            # intraday square-off inside resolve(), so neutralise it here
            # (session markets only -- crypto/fx have no such flag anyway).
            se2 = np.zeros(len(b), bool)
            se2[-1] = True
            b = D.Bars(sym=b.sym, market=b.market, dt=b.dt, o=b.o, h=b.h, l=b.l,
                       c=b.c, v=b.v, sess=b.sess, sess_end=se2, atr=b.atr)
            gap_i, dirn, trig_j, far, near, gap_atr = find_inversions(
                b, min_gap_atr, max_age, confirm_depth)
            if len(trig_j) == 0:
                continue
            m = dirn == 1 if side == "long" else (dirn == -1 if side == "short"
                                                   else np.ones(len(dirn), bool))
            dirn, trig_j = dirn[m], trig_j[m]
            if len(trig_j) == 0:
                continue
            n = len(b)
            ent_i = trig_j + 1
            okv = ent_i < n - 1
            ent_i, dirn = ent_i[okv], dirn[okv]
            if len(ent_i) == 0:
                continue
            ent_px = b.o[ent_i]
            atr_e = b.atr[ent_i]
            sl = ent_px - dirn * mult * atr_e
            tp = np.where(dirn == 1, ent_px * 1e6, -ent_px * 1e6)
            ex_i, ex_px, reason = E.resolve(b, ent_i, ent_px, sl, tp, dirn, h)
            order = np.argsort(ent_i, kind="stable")
            keep = E.dedupe(ent_i, ex_i, order)
            if not keep.any():
                continue
            sel = np.flatnonzero(keep)
            sel = sel[np.argsort(ent_i[sel], kind="stable")]
            d, epx, xpx = dirn[sel], ent_px[sel], ex_px[sel]
            gross = d * (xpx - epx) / epx * 1e4
            cost = C.rt_bps(market, s, float(np.median(epx)))
            parts.append(pd.DataFrame(dict(sym=s, gross=gross, net=gross - cost,
                                           reason=reason[sel])))
        if not parts:
            continue
        df = pd.concat(parts, ignore_index=True)
        g = df.gross.to_numpy()
        t = (float(np.mean(g) / (np.std(g, ddof=1) / np.sqrt(len(g))))
             if len(g) > 2 else 0.0)
        sl_rate = float((df.reason == 1).mean())
        out[str(mult)] = dict(n=int(len(df)), gross_bps=round(float(np.mean(g)), 3),
                              t=round(t, 2), sl_rate=round(sl_rate, 3))
        print(f"  disaster_stop={mult}xATR  n={len(df):6d}  gross={out[str(mult)]['gross_bps']:+7.2f} "
              f"t={out[str(mult)]['t']:6.2f}  sl_hit={sl_rate:.1%}", flush=True)
    return out


# ---------------------------------------------------------------- IS-selected candidate
# long-only, no CHoCH-shaped stop, disaster-stop only, held to next-day-open
# and beyond (sess_end neutralised so a multi-session hold is possible).

def candidate_trades(market, syms, split, h, disaster_mult, side="long", tf=15,
                     min_gap_atr=0.10, max_age=20, confirm_depth=0.0):
    start, end = SPLITS[split]
    parts = {}
    for s in syms:
        try:
            b = D.load(market, s, tf=tf)
        except Exception:  # noqa: BLE001
            continue
        b = b.slice(start, end)
        if b is None or len(b) < 500:
            continue
        se2 = np.zeros(len(b), bool)
        se2[-1] = True
        bn = D.Bars(sym=b.sym, market=b.market, dt=b.dt, o=b.o, h=b.h, l=b.l,
                    c=b.c, v=b.v, sess=b.sess, sess_end=se2, atr=b.atr)
        gap_i, dirn, trig_j, far, near, gap_atr = find_inversions(
            bn, min_gap_atr, max_age, confirm_depth)
        if len(trig_j) == 0:
            continue
        m = dirn == 1 if side == "long" else (dirn == -1 if side == "short"
                                               else np.ones(len(dirn), bool))
        dirn, trig_j = dirn[m], trig_j[m]
        if len(trig_j) == 0:
            continue
        n = len(bn)
        ent_i = trig_j + 1
        okv = ent_i < n - 1
        ent_i, dirn = ent_i[okv], dirn[okv]
        if len(ent_i) == 0:
            continue
        ent_px = bn.o[ent_i]
        atr_e = bn.atr[ent_i]
        sl = ent_px - dirn * disaster_mult * atr_e if disaster_mult else None
        if sl is None:
            ex_i = np.minimum(ent_i + h, n - 1)
            ex_px = bn.c[ex_i]
            reason = np.full(len(ent_i), 2, np.int8)
        else:
            tp = np.where(dirn == 1, ent_px * 1e6, -ent_px * 1e6)
            ex_i, ex_px, reason = E.resolve(bn, ent_i, ent_px, sl, tp, dirn, h)
        order = np.argsort(ent_i, kind="stable")
        keep = E.dedupe(ent_i, ex_i, order)
        if not keep.any():
            continue
        sel = np.flatnonzero(keep)
        sel = sel[np.argsort(ent_i[sel], kind="stable")]
        d, ei, xi = dirn[sel], ent_i[sel], ex_i[sel]
        epx, xpx = ent_px[sel], ex_px[sel]
        gross = d * (xpx - epx) / epx * 1e4
        cost = C.rt_bps(market, s, float(np.median(epx)))
        risk_bps = (disaster_mult * atr_e[sel] / epx * 1e4) if disaster_mult else np.zeros(len(sel))
        parts[s] = pd.DataFrame(dict(
            sym=s, dt=bn.dt[ei], dt_ex=bn.dt[xi], dirn=d, gross=gross,
            net=gross - cost, net_stress=gross - C.stress_mult(market) * cost,
            reason=reason[sel], hold=(xi - ei).astype(np.int32),
            risk_bps=risk_bps, cost=cost))
    if not parts:
        return None
    return pd.concat(parts.values(), ignore_index=True)


def beta_neutral_alpha(market, syms, split, df, tf=15):
    start, end = SPLITS[split]
    idx = _universe_index(market, syms, start, end, tf)
    lvl_e = idx.reindex(pd.DatetimeIndex(df.dt), method="ffill").to_numpy()
    lvl_x = idx.reindex(pd.DatetimeIndex(df.dt_ex), method="ffill").to_numpy()
    mkt_ret = (lvl_x / lvl_e - 1.0) * 1e4
    alpha = df.gross.to_numpy() - df.dirn.to_numpy() * mkt_ret
    alpha = alpha[np.isfinite(alpha)]
    t = (float(np.mean(alpha) / (np.std(alpha, ddof=1) / np.sqrt(len(alpha))))
         if len(alpha) > 2 else 0.0)
    return dict(n=int(len(alpha)), alpha_bps=round(float(np.mean(alpha)), 3), t=round(t, 2))
