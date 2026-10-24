"""Inverted-FVG study core: liquid-50 universe, inversion detection, the
per-symbol trade run and forward-signal helpers.

Moved out of ifvg_bt.py unchanged; ifvg_bt re-exports every name."""

import json
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "i25_core"))
import i25_costs as C  # noqa: E402
import i25_data as D  # noqa: E402
import i25_engine as E  # noqa: E402
import i25_run as R  # noqa: E402

import ict_core as ic  # noqa: E402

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
