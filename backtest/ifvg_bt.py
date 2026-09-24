"""Inverse fair value gap (IFVG), standalone, both sides, TP/SL exit.

Plan: ksi-plans/ifvg.md. Same 3-bar imbalance as an ordinary FVG, but traded
in the OPPOSITE direction once a later closed bar's BODY closes fully through
the gap's far edge (the gap "fails"). No CHoCH filter, no MTF tap.

RESEARCH-LOG §12's `ab001` found this trigger has standalone positive
expectancy under a fixed next-day-open clock exit, long only. This script
tests it fresh: both sides, and both a clock exit and the plan's TP/SL exit,
so the §15 "does TP/SL kill the clock-exit edge" question gets a number.

Stages
------
--stage cheapest   Reproduce ab001 directly: gross forward return + a
                    market-relative cross-sectional check, IS-only, liquid-50
                    nse_stock, long/short separate, no cost model. Kill-check.
--stage is         Full IS sweep, every market, both exit styles, using the
                    shared i25 scoring/gate harness.
--stage oos        ONE read of the IS-selected winning cell(s) on OOS.

    python3 ifvg_bt.py --stage cheapest
    python3 ifvg_bt.py --stage is --market nse_stock
    python3 ifvg_bt.py --stage oos --market nse_stock --cell <key>
"""
import argparse
import json
import os
import sys

import numpy as np
import pandas as pd
from joblib import Parallel, delayed

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "i25_core"))
import ict_core as ic          # noqa: E402
import i25_costs as C          # noqa: E402
import i25_data as D           # noqa: E402
import i25_engine as E         # noqa: E402
import i25_run as R            # noqa: E402

RESULTS = os.path.join(HERE, "results")
os.makedirs(RESULTS, exist_ok=True)

SPLITS = R.SPLITS  # {"is": (2022-01-01, 2025-01-01), "oos": (2025-01-01, 2027-01-01)}


def liquid50():
    u = json.load(open(os.path.join(RESULTS, "liquid_universe.json")))
    return u[:50]


# ---------------------------------------------------------------- signal

def find_inversions(b, min_gap_atr, max_age, confirm_depth):
    """Every FVG that later inverts.

    Bullish gap zone [bot=h[i-2], top=l[i]] sits BELOW price (support); its far
    edge is `bot`. Bearish gap zone [bot=h[i], top=l[i-2]] sits ABOVE price
    (resistance); its far edge is `top`. An inversion fires on the first bar
    j in (gap_i, gap_i+max_age] whose full BODY (min/max of open,close) closes
    past the far edge by >= confirm_depth * ATR(j). Trade direction is the
    OPPOSITE of the original gap (bullish gap fails -> short; bearish gap
    fails -> long). Returns arrays: gap_i, trade_dir, trig_j, far, near, gap_atr.
    """
    idx, dirn, bot, top = ic.find_fvgs(b.h, b.l, b.atr, min_gap_atr)
    m = len(idx)
    e = np.empty(0, np.int64)
    if m == 0:
        return e, e.astype(np.int8), e.copy(), np.empty(0), np.empty(0), np.empty(0)

    far = np.where(dirn == 1, bot, top)
    near = np.where(dirn == 1, top, bot)
    trade_dir = (-dirn).astype(np.int8)
    gap_atr = (top - bot) / np.maximum(b.atr[idx], 1e-12)

    n = len(b)
    o, c = b.o, b.c
    body_lo = np.minimum(o, c)
    body_hi = np.maximum(o, c)
    a = b.atr

    H = max_age
    off = np.arange(1, H + 1)[None, :]
    w = idx[:, None] + off
    valid = w < n
    ww = np.clip(w, 0, n - 1)
    lo, hi, atrw = body_lo[ww], body_hi[ww], a[ww]

    cond_short = hi < (far[:, None] - confirm_depth * atrw)   # bullish gap fails down
    cond_long = lo > (far[:, None] + confirm_depth * atrw)    # bearish gap fails up
    cond = np.where((trade_dir == -1)[:, None], cond_short, cond_long) & valid

    any_ = cond.any(1)
    first = np.where(any_, cond.argmax(1), -1)
    trig_j = np.where(any_, idx + 1 + first, -1)
    keep = trig_j >= 0
    return idx[keep], trade_dir[keep], trig_j[keep], far[keep], near[keep], gap_atr[keep]


def run_symbol_ifvg(b, cfg):
    """Build trades: next-bar-open entry, SL back inside the gap, TP or clock exit."""
    gap_i, trade_dir, trig_j, far, near, gap_atr = find_inversions(
        b, cfg["min_gap_atr"], cfg["max_age"], cfg["confirm_depth"])
    if len(gap_i) == 0:
        return None
    n = len(b)
    ent_i = trig_j + 1
    ok = ent_i < n - 1
    gap_i, trade_dir, ent_i, far, near, gap_atr = (
        x[ok] for x in (gap_i, trade_dir, ent_i, far, near, gap_atr))
    if len(ent_i) == 0:
        return None
    ent_px = b.o[ent_i]
    atr_e = b.atr[ent_i]
    sl = near - trade_dir * cfg["stop_buf"] * atr_e
    risk = np.abs(ent_px - sl)
    good = np.isfinite(risk) & (risk > 0) & np.isfinite(ent_px)
    gap_i, trade_dir, ent_i, ent_px, sl, risk, gap_atr = (
        x[good] for x in (gap_i, trade_dir, ent_i, ent_px, sl, risk, gap_atr))
    if len(ent_i) == 0:
        return None

    if cfg["target"] == "time":
        tp = np.where(trade_dir == 1, ent_px * 1e6, -ent_px * 1e6)
    else:
        rr = float(cfg["target"])
        tp = ent_px + trade_dir * rr * risk

    ex_i, ex_px, reason = E.resolve(b, ent_i, ent_px, sl, tp, trade_dir, cfg["max_hold"])
    order = np.argsort(ent_i, kind="stable")
    keep = E.dedupe(ent_i, ex_i, order)
    if not keep.any():
        return None
    sel = np.flatnonzero(keep)
    sel = sel[np.argsort(ent_i[sel], kind="stable")]
    d, ei, xi = trade_dir[sel], ent_i[sel], ex_i[sel]
    epx, xpx = ent_px[sel], ex_px[sel]
    ret = d * (xpx - epx) / epx * 1e4
    return dict(sym=b.sym, dt=b.dt[ei], ent_i=ei, ex_i=xi, dirn=d, ent=epx, exit=xpx,
                bps=ret, reason=reason[sel], hold=(xi - ei).astype(np.int32),
                risk_bps=risk[sel] / epx * 1e4, gap_atr=gap_atr[sel])


def _one(market, sym, cfgs, start, end, tf):
    try:
        b = D.load(market, sym, tf=tf)
    except Exception as ex:  # noqa: BLE001
        return {"__err__": f"{sym}: {ex}"}
    b = b.slice(start, end)
    if b is None or len(b) < 500:
        return {}
    out = {}
    for name, cfg in cfgs.items():
        t = run_symbol_ifvg(b, cfg)
        if t is None or len(t["bps"]) == 0:
            continue
        cost = C.rt_bps(market, sym, np.median(t["ent"]))
        out[name] = pd.DataFrame(dict(
            sym=sym, dt=t["dt"], dirn=t["dirn"], gross=t["bps"],
            net=t["bps"] - cost, net_stress=t["bps"] - C.stress_mult(market) * cost,
            reason=t["reason"], hold=t["hold"], risk_bps=t["risk_bps"], cost=cost))
    return out


# ---------------------------------------------------------------- cheapest first test

def _fwd_signal(market, sym, start, end, tf, min_gap_atr, max_age, confirm_depth, horizons):
    b = D.load(market, sym, tf=tf)
    b = b.slice(start, end)
    if b is None or len(b) < 500:
        return None
    gap_i, trade_dir, trig_j, far, near, gap_atr = find_inversions(
        b, min_gap_atr, max_age, confirm_depth)
    if len(trig_j) == 0:
        return None
    c = b.c
    n = len(b)
    rows = dict(sym=sym, dt=b.dt[trig_j], dirn=trade_dir)
    for h in horizons:
        k2 = np.minimum(trig_j + h, n - 1)
        rows[f"fwd{h}"] = trade_dir * (c[k2] - c[trig_j]) / c[trig_j] * 1e4
    return pd.DataFrame(rows)


def _universe_index(market, syms, start, end, tf):
    """Equal-weight universe price index, one level per distinct timestamp seen."""
    rets = []
    for s in syms:
        try:
            b = D.load(market, s, tf=tf)
        except Exception:  # noqa: BLE001
            continue
        b = b.slice(start, end)
        if b is None or len(b) < 50:
            continue
        r = pd.Series(b.c, index=pd.DatetimeIndex(b.dt)).pct_change()
        rets.append(r[~r.index.duplicated()])
    if not rets:
        return None
    df = pd.concat(rets, axis=1)
    avg = df.mean(axis=1, skipna=True).fillna(0.0)
    idx = (1.0 + avg).cumprod()
    return idx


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

    print(f"[cheapest] building equal-weight liquid-50 index for the cross-sectional check",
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


# ---------------------------------------------------------------- IS / OOS sweep

BASE = dict(min_gap_atr=0.10, max_age=20, confirm_depth=0.0, stop_buf=0.20, max_hold=120)

CLOCK_HOLD = {"nse_stock": 26, "nse_index": 26, "crypto": 96, "fx": 96}  # bars, ~1 session/day

def build_grid(market):
    ch = CLOCK_HOLD[market]
    cells = {}
    for mg in (0.10, 0.25):
        for ma in (10, 20):
            for cd in (0.0, 0.25):
                for sb in (0.15, 0.30):
                    base = dict(min_gap_atr=mg, max_age=ma, confirm_depth=cd, stop_buf=sb)
                    # (a) clock/time exit -- same stop, no TP, forced flatten at CLOCK_HOLD
                    cells[f"clock|g{mg}|a{ma}|c{cd}|s{sb}"] = dict(
                        base, target="time", max_hold=ch)
                    # (b) TP/SL exit -- the plan's proposal, R in {1,2}
                    for rr in (1.0, 2.0):
                        cells[f"tpsl_rr{rr}|g{mg}|a{ma}|c{cd}|s{sb}"] = dict(
                            base, target=str(rr), max_hold=max(ch, 240))
    return cells


def run_sweep(market, split, syms=None, cells=None, tf=15, out_name=None):
    start, end = SPLITS[split]
    syms = syms or D.symbols(market)
    cells = cells if cells is not None else build_grid(market)
    print(f"[sweep] {market} {split} tf={tf}m {start}..{end} syms={len(syms)} "
          f"cells={len(cells)}", flush=True)
    res = Parallel(n_jobs=8, verbose=5)(
        delayed(_one)(market, s, cells, start, end, tf) for s in syms)
    errs = [r["__err__"] for r in res if "__err__" in r]
    if errs:
        print(f"[sweep] {len(errs)} load failures, first 3: {errs[:3]}", flush=True)
    out_cells = {}
    for k in cells:
        parts = [r[k] for r in res if k in r]
        if not parts:
            continue
        df = pd.concat(parts, ignore_index=True)
        s = R.score(df, market)
        ok, g = R.gate(s, market)
        s["gate"], s["gate_passed"] = g, ok
        out_cells[k] = s
    rank = sorted(out_cells.items(), key=lambda kv: -kv[1]["t"])
    print(f"\n{'cell':40s} {'n':>7s} {'net':>8s} {'t':>6s} {'gross':>8s} "
          f"{'stress':>8s} {'PF':>6s} {'win':>6s} tp/sl/tm    gate")
    for k, s in rank[:25]:
        m = s["exit_mix"]
        print(f"{k:40s} {s['n']:7d} {s['net_bps']:8.2f} {s['t']:6.2f} "
              f"{s['gross_bps']:8.2f} {s['net_stress_bps']:8.2f} {s['pf']:6.2f} "
              f"{s['win']:6.2%} {m['tp']:.2f}/{m['sl']:.2f}/{m['time']:.2f}  "
              f"{'PASS' if s['gate_passed'] else ''}")
    p = os.path.join(RESULTS, f"ifvg_{out_name or (market + '_' + split)}.json")
    json.dump(dict(meta=dict(market=market, split=split, tf=tf, start=start, end=end,
                             n_syms=len(syms), n_cells=len(cells), load_errors=errs[:20]),
                   cells=out_cells), open(p, "w"), indent=1, default=str)
    print(f"[sweep] wrote {p}", flush=True)
    return out_cells


# ---------------------------------------------------------------- beta-neutral check

def beta_neutral_check(market, split, syms, cfg, tf=15):
    """Net each trade of the equal-weight universe move over ITS OWN hold window."""
    start, end = SPLITS[split]
    idx = _universe_index(market, syms, start, end, tf)
    parts = []
    for s in syms:
        b = D.load(market, s, tf=tf)
        b = b.slice(start, end)
        if b is None or len(b) < 500:
            continue
        t = run_symbol_ifvg(b, cfg)
        if t is None or len(t["bps"]) == 0:
            continue
        dt_ent = pd.DatetimeIndex(b.dt[t["ent_i"]])
        dt_exi = pd.DatetimeIndex(b.dt[t["ex_i"]])
        lvl_e = idx.reindex(dt_ent, method="ffill").to_numpy()
        lvl_x = idx.reindex(dt_exi, method="ffill").to_numpy()
        mkt_ret_bps = (lvl_x / lvl_e - 1.0) * 1e4
        alpha = t["bps"] - t["dirn"] * mkt_ret_bps
        parts.append(pd.DataFrame(dict(sym=s, alpha=alpha, gross=t["bps"])))
    if not parts:
        return None
    df = pd.concat(parts, ignore_index=True)
    a = df.alpha.to_numpy()
    a = a[np.isfinite(a)]
    t = float(np.mean(a) / (np.std(a, ddof=1) / np.sqrt(len(a)))) if len(a) > 2 else 0.0
    return dict(n=len(a), alpha_bps=round(float(np.mean(a)), 3), t=round(t, 2))


# ---------------------------------------------------------------- self-check

def _demo():
    """Minimal assert-based self-check on synthetic bars: a manufactured
    bullish gap that gets inverted downward must be detected with trade_dir=-1."""
    n = 40
    dt = np.datetime64("2022-01-01") + np.arange(n).astype("timedelta64[m]")
    o = np.full(n, 100.0)
    h = np.full(n, 100.5)
    l = np.full(n, 99.5)
    c = np.full(n, 100.0)
    # bar 5: low jumps up (start of bullish gap): bar5.low(107) > bar3.high(101)
    h[3], l[3], c[3], o[3] = 101.0, 100.5, 100.8, 100.6
    h[5], l[5], c[5], o[5] = 108.0, 107.0, 107.5, 107.2
    # bars 6..9 drift, then bar 10's body closes fully below far edge (bot=101.0)
    for i in range(6, 10):
        h[i], l[i], o[i], c[i] = 104.0, 102.0, 103.5, 102.5
    h[10], l[10], o[10], c[10] = 100.5, 98.0, 100.0, 98.5   # body [98.5,100.0] < 101.0
    atr = np.full(n, 1.0)

    class B:
        def __len__(self):
            return len(self.c)
    b = B()
    b.h, b.l, b.o, b.c, b.atr, b.dt = h, l, o, c, atr, dt
    b.sym = "TEST"
    b.sess = np.zeros(n, np.int64)
    b.sess_end = np.zeros(n, bool)
    b.sess_end[-1] = True

    gap_i, trade_dir, trig_j, far, near, gap_atr = find_inversions(b, 0.5, 10, 0.0)
    assert len(gap_i) >= 1, "expected at least one bullish gap"
    assert trade_dir[0] == -1, f"bullish gap inversion must trade short, got {trade_dir[0]}"
    assert trig_j[0] == 10, f"expected trigger at bar 10, got {trig_j[0]}"
    print("ifvg_bt _demo ok:", dict(gap_i=int(gap_i[0]), trade_dir=int(trade_dir[0]),
                                    trig_j=int(trig_j[0])))


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", default="demo",
                    choices=("demo", "cheapest", "is", "oos"))
    ap.add_argument("--market", default="nse_stock")
    ap.add_argument("--universe", default="liquid50", choices=("liquid50", "full"))
    ap.add_argument("--tf", type=int, default=15)
    ap.add_argument("--out", default="")
    ap.add_argument("--cell", default="", help="JSON dict of one cfg for --stage oos")
    a = ap.parse_args()

    if a.stage == "demo":
        _demo()
        return
    if a.stage == "cheapest":
        cheapest_first_test(tf=a.tf)
        return
    if a.stage == "is":
        syms = liquid50() if (a.universe == "liquid50" and a.market == "nse_stock") else None
        run_sweep(a.market, "is", syms=syms, tf=a.tf, out_name=a.out or f"{a.market}_is")
        return
    if a.stage == "oos":
        if not a.cell:
            raise SystemExit("--stage oos requires --cell '<json cfg>'")
        cfg = json.loads(a.cell)
        syms = liquid50() if (a.universe == "liquid50" and a.market == "nse_stock") else None
        run_sweep(a.market, "oos", syms=syms, cells={"winner": cfg}, tf=a.tf,
                  out_name=a.out or f"{a.market}_oos")


if __name__ == "__main__":
    main()
