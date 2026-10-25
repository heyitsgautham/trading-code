"""Crypto IC (impulse-correction) backtest simulation: exit walk, the per-arm
simulator, stats, IS/OOS split, trade costing and the random-entry nulls.

Moved out of crypto_ic_bt.py unchanged; crypto_ic_bt re-exports every name."""

import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "alert-system"))
from crypto_ic_prep import (
    NOTIONAL,
    OOS_START,
)


# ---------------------------------------------------------------- exit walk
def walk_exit(o, h, l, c, j0, j_end, direc, raw_entry, stop0, tp, risk, be_at_1r):
    """1m bracket walk. Same-bar stop/target ambiguity -> STOP fills first
    (conservative). be_at_1r moves the stop to breakeven once 1R is touched,
    effective from the NEXT bar checked (no intrabar lookahead)."""
    stop = stop0
    moved_be = False
    r1 = raw_entry + direc * risk        # price level where +1R is touched
    for k in range(j0, j_end + 1):
        if direc == 1:
            if l[k] <= stop:
                return k, stop, ("be" if moved_be else "sl")
            if tp is not None and h[k] >= tp:
                return k, tp, "tp"
            if be_at_1r and not moved_be and h[k] >= r1:
                moved_be = True
                stop = raw_entry
        else:
            if h[k] >= stop:
                return k, stop, ("be" if moved_be else "sl")
            if tp is not None and l[k] <= tp:
                return k, tp, "tp"
            if be_at_1r and not moved_be and l[k] <= r1:
                moved_be = True
                stop = raw_entry
    return j_end, c[j_end], "time"


# ---------------------------------------------------------------- simulation
def simulate(P, arm, fee_bp, slip_bp, debug=False):
    sym = P["sym"]
    o5, h5, l5, c5, ts5, n5 = P["o5"], P["h5"], P["l5"], P["c5"], P["ts5"], P["n5"]
    ts1, o1, h1, l1, c1, n1 = P["ts1"], P["o1"], P["h1"], P["l1"], P["c1"], P["n1"]
    ha_o, ha_h, ha_l, ha_c = P["ha_o"], P["ha_h"], P["ha_l"], P["ha_c"]

    if arm["st_tf"] == 5:
        st_arr, dir_arr = P["st5"], P["dir5"]
    else:
        st_arr, dir_arr = P["st30m"], P["dir30m"]
    ema_arr = P["ema30m"] if arm["ema_gate"] else None
    events = P["events_on"] if arm["mc_size_filter"] else P["events_off"]

    slip = slip_bp / 1e4
    buf = arm["sl_buf_bp"] / 1e4
    rr = arm["rr"]
    mode = arm["breakout_mode"]
    ha_strict = arm["ha_strict"]
    want_long = arm["direction"] in ("both", "long")
    want_short = arm["direction"] in ("both", "short")
    max_hold = arm["max_hold_min"]

    trades = []
    event_ptr = 0
    cur = None
    busy_until = None

    for j in range(n5):
        t5 = ts5[j]

        while event_ptr < len(events) and events[event_ptr]["ic_close_time"] <= t5:
            e = events[event_ptr]
            event_ptr += 1
            if busy_until is not None and e["ic_close_time"] < busy_until:
                continue
            if cur is None:
                cur = dict(mc_high=e["mc_high"], mc_low=e["mc_low"], start=e["ic_close_time"],
                           expiry=e["ic_close_time"] + pd.Timedelta(30 * arm["arm_bars"], unit="min"),
                           ever_broke=False)
            else:
                if not (cur["mc_low"] <= e["mc_low"] and e["mc_high"] <= cur["mc_high"]):
                    # new MC range escapes the active one -> cancel & re-arm
                    cur = dict(mc_high=e["mc_high"], mc_low=e["mc_low"], start=e["ic_close_time"],
                               expiry=e["ic_close_time"] + pd.Timedelta(30 * arm["arm_bars"], unit="min"),
                               ever_broke=False)
                # else: nested inside current range -> ignore, keep watching original

        if cur is None:
            continue
        if t5 >= cur["expiry"]:
            cur = None
            continue

        mc_hi, mc_lo = cur["mc_high"], cur["mc_low"]
        o_, h_, l_, c_ = o5[j], h5[j], l5[j], c5[j]

        if mode == "close":
            brk_l, brk_s = c_ > mc_hi, c_ < mc_lo
        elif mode == "full":
            brk_l, brk_s = l_ > mc_hi, h_ < mc_lo
        else:  # body (default)
            brk_l, brk_s = min(o_, c_) > mc_hi, max(o_, c_) < mc_lo

        ha_ok_l = ha_c[j] > ha_o[j] and (not ha_strict or ha_l[j] >= ha_o[j])
        ha_ok_s = ha_c[j] < ha_o[j] and (not ha_strict or ha_h[j] <= ha_o[j])
        st_ok_l = (dir_arr[j] == -1) and (c_ > st_arr[j])
        st_ok_s = (dir_arr[j] == 1) and (c_ < st_arr[j])
        ema_ok_l = True if ema_arr is None else (c_ > ema_arr[j])
        ema_ok_s = True if ema_arr is None else (c_ < ema_arr[j])

        direc = 0
        if want_long and brk_l and ha_ok_l and st_ok_l and ema_ok_l:
            direc = 1
        elif want_short and brk_s and ha_ok_s and st_ok_s and ema_ok_s:
            direc = -1

        if direc != 0:
            raw_entry = c_
            stop = mc_lo * (1 - buf) if direc == 1 else mc_hi * (1 + buf)
            risk = direc * (raw_entry - stop)
            if not (np.isfinite(risk) and risk > 0):
                cur = None
                continue
            risk_pct = risk / raw_entry
            if not (np.isfinite(risk_pct) and risk_pct > 0):
                cur = None
                continue
            entry = raw_entry * (1 + direc * slip)
            tp = raw_entry + direc * rr * risk

            t_entry1 = t5 + pd.Timedelta(5, unit="min")
            j0 = int(np.searchsorted(ts1, np.datetime64(t_entry1), side="left"))
            if j0 >= n1:
                cur = None
                continue
            j_end = min(j0 + max_hold - 1, n1 - 1)

            xk, raw_exit, reason = walk_exit(o1, h1, l1, c1, j0, j_end, direc,
                                              raw_entry, stop, tp, risk, arm["be_at_1r"])
            exit_px = raw_exit * (1 - direc * slip)
            qty = NOTIONAL / entry
            gross = direc * (exit_px - entry) * qty
            costs = (entry * qty + exit_px * qty) * fee_bp / 1e4
            net = gross - costs
            rec = dict(
                sym=sym, dir=direc,
                entry_time=str(t_entry1), exit_time=str(pd.Timestamp(ts1[xk])),
                entry=float(entry), exit=float(exit_px), reason=reason,
                gross=float(gross), costs=float(costs), net=float(net),
                net_bps=float(net / NOTIONAL * 1e4), risk_pct=float(risk_pct),
            )
            if debug:
                rec.update(dbg_t5=str(t5), dbg_raw_entry=float(raw_entry),
                           dbg_stop=float(stop), dbg_tp=float(tp),
                           dbg_j0_ts1=str(pd.Timestamp(ts1[j0])),
                           dbg_max_hold=int(max_hold))
            trades.append(rec)
            busy_until = pd.Timestamp(ts1[xk]) + pd.Timedelta(1, unit="min")
            cur = None
            continue

        # no entry this bar -> track breakout-then-reentry cancellation
        if mc_lo <= c_ <= mc_hi:
            if cur["ever_broke"]:
                cur = None
                continue
        else:
            cur["ever_broke"] = True

    return trades


# ---------------------------------------------------------------- metrics
def stats(trades):
    if not trades:
        return dict(n=0)
    nb = np.array([t["net_bps"] for t in trades])
    rp = np.array([t["risk_pct"] for t in trades])
    wins = nb[nb > 0]; losses = nb[nb <= 0]
    wr = len(wins) / len(nb) * 100
    pf = wins.sum() / abs(losses.sum()) if len(losses) and losses.sum() != 0 else np.inf
    tst = nb.mean() / (nb.std(ddof=1) / np.sqrt(len(nb))) if len(nb) > 1 and nb.std() > 0 else 0.0
    r_per_trade = np.array([t["net"] / (t["risk_pct"] * NOTIONAL) for t in trades])
    per_year = {}
    per_sym = {}
    for tr in trades:
        per_year.setdefault(tr["entry_time"][:4], []).append(tr["net_bps"])
        per_sym.setdefault(tr["sym"], []).append(tr["net_bps"])
    py = {y: dict(n=len(v), net_bps=round(float(np.mean(v)), 1),
                  wr=round(sum(1 for x in v if x > 0) / len(v) * 100, 1))
          for y, v in sorted(per_year.items())}
    ps = {s: dict(n=len(v), net_bps=round(float(np.mean(v)), 1),
                  wr=round(sum(1 for x in v if x > 0) / len(v) * 100, 1))
          for s, v in sorted(per_sym.items())}
    return dict(n=len(nb), wr=round(wr, 1), pf=round(float(pf), 2),
                net_bps=round(float(nb.mean()), 1), tstat=round(float(tst), 2),
                avg_R=round(float(r_per_trade.mean()), 3),
                risk_pct_bps_median=round(float(np.median(rp)) * 1e4, 1),
                risk_pct_bps_p10=round(float(np.percentile(rp, 10)) * 1e4, 1),
                risk_pct_bps_p90=round(float(np.percentile(rp, 90)) * 1e4, 1),
                per_year=py, per_sym=ps)


def split(trades):
    return ([t for t in trades if t["entry_time"] < OOS_START],
            [t for t in trades if t["entry_time"] >= OOS_START])


# ---------------------------------------------------------------- null controls
def _cost_trade(sym, direc, raw_entry, entry, exit_raw, reason, xk, ts1, risk_pct,
                 fee_bp, slip):
    exit_px = exit_raw * (1 - direc * slip)
    qty = NOTIONAL / entry
    gross = direc * (exit_px - entry) * qty
    costs = (entry * qty + exit_px * qty) * fee_bp / 1e4
    net = gross - costs
    return dict(sym=sym, dir=direc, exit_time=str(pd.Timestamp(ts1[xk])),
                entry=float(entry), exit=float(exit_px), reason=reason,
                gross=float(gross), costs=float(costs), net=float(net),
                net_bps=float(net / NOTIONAL * 1e4), risk_pct=float(risk_pct))


def simulate_null(P, arm, fee_bp, slip_bp, mode, rng):
    """Adversarial null controls. Reuse the IDENTICAL bracket geometry, cost
    model (fee_bp/slip_bp), and 1m walk_exit() as the real simulate() run,
    but destroy the signal:
      mode='flip'   direction-flip - same entry bar/price and same |risk|
                    distance as the REAL baseline trade, direction inverted
                    (stop/tp mirrored symmetric about entry).
      mode='random' random-entry - same per-symbol trade count and same
                    dir/risk_pct distribution as the REAL baseline, but the
                    entry bar is drawn uniformly at random (fixed rng) from
                    the 5m timeline, decoupled from any IC/breakout signal.
    """
    real_trades = simulate(P, arm, fee_bp, slip_bp)
    sym = P["sym"]
    o5, h5, l5, c5, ts5, n5 = P["o5"], P["h5"], P["l5"], P["c5"], P["ts5"], P["n5"]
    ts1, o1, h1, l1, c1, n1 = P["ts1"], P["o1"], P["h1"], P["l1"], P["c1"], P["n1"]
    slip = slip_bp / 1e4
    rr = arm["rr"]
    max_hold = arm["max_hold_min"]
    out = []

    if mode == "flip":
        for t in real_trades:
            direc = t["dir"]
            raw_entry = t["entry"] / (1 + direc * slip)      # undo original slip
            risk = t["risk_pct"] * raw_entry
            new_dir = -direc
            new_stop = raw_entry - new_dir * risk             # mirrored, same |risk|
            new_tp = raw_entry + new_dir * rr * risk
            entry = raw_entry * (1 + new_dir * slip)
            t_entry1 = pd.Timestamp(t["entry_time"])
            j0 = int(np.searchsorted(ts1, np.datetime64(t_entry1), side="left"))
            if j0 >= n1:
                continue
            j_end = min(j0 + max_hold - 1, n1 - 1)
            xk, raw_exit, reason = walk_exit(o1, h1, l1, c1, j0, j_end, new_dir,
                                              raw_entry, new_stop, new_tp, risk, arm["be_at_1r"])
            rec = _cost_trade(sym, new_dir, raw_entry, entry, raw_exit, reason, xk, ts1,
                               t["risk_pct"], fee_bp, slip)
            rec["entry_time"] = str(t_entry1)
            out.append(rec)
        return out

    elif mode == "random":
        n = len(real_trades)
        dirs = np.array([t["dir"] for t in real_trades])
        risk_pcts = np.array([t["risk_pct"] for t in real_trades])
        js = rng.integers(0, n5 - 1, size=n)
        perm = rng.permutation(n)
        for i in range(n):
            j = int(js[i])
            direc = int(dirs[perm[i]])
            risk_pct = float(risk_pcts[perm[i]])
            raw_entry = c5[j]
            risk = risk_pct * raw_entry
            stop = raw_entry - direc * risk
            tp = raw_entry + direc * rr * risk
            entry = raw_entry * (1 + direc * slip)
            t_entry1 = ts5[j] + pd.Timedelta(5, unit="min")
            j0 = int(np.searchsorted(ts1, np.datetime64(t_entry1), side="left"))
            if j0 >= n1:
                continue
            j_end = min(j0 + max_hold - 1, n1 - 1)
            xk, raw_exit, reason = walk_exit(o1, h1, l1, c1, j0, j_end, direc,
                                              raw_entry, stop, tp, risk, arm["be_at_1r"])
            rec = _cost_trade(sym, direc, raw_entry, entry, raw_exit, reason, xk, ts1,
                               risk_pct, fee_bp, slip)
            rec["entry_time"] = str(t_entry1)
            out.append(rec)
        return out
    else:
        raise ValueError(mode)
