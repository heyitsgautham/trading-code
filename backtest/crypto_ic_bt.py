"""Multi-timeframe Inside-Candle (IC) breakout strategy — crypto perps.

Port of indicators/crypto-ic-strat.md (30m IC -> 5m breakout+HA+Supertrend
triple confirmation -> 1m bracket exit). Trade-record schema and bracket-walk
idiom copied from smc_bt.py (dir/entry/exit/reason/gross/costs/net/net_bps/
risk_pct); capital sizing reuses ict_capital.py UNMODIFIED via
crypto_ic_capital.py so C1 lines up with the repo's I1-I5 table.

# ponytail: funding rate is NOT modelled. Binance USDS-M charges/pays funding
# every 8h (00:00/08:00/16:00 UTC) on open notional. --max-hold-min default
# 1440 (24h) means most trades span 2-3 funding stamps; on the long side in a
# positive-funding regime (the historical norm for BTC/ETH perps) this is a
# real, unmodelled drag, and the reverse for shorts. Numbers here are
# "spot-equivalent perp" P&L, not true perp P&L.

  ./crypto_ic_bt.py --selftest
  ./crypto_ic_bt.py --arms all --oos-arms baseline
"""
import argparse
import gzip
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "alert-system"))
from engine.data import resample, RESULTS_DIR   # noqa: E402
from indicators import supertrend               # noqa: E402

DATA_DIR = HERE / "data" / "crypto_1m"
SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "DOGEUSDT"]
NOTIONAL = 100_000
OOS_START = "2025-01-01"

BASE = dict(breakout_mode="body", ha_strict=False, st_tf=5, arm_bars=8,
            be_at_1r=False, direction="both", mc_size_filter=True,
            ema_gate=False, sl_buf_bp=5.0, rr=1.5, max_hold_min=1440)

# ~12-arm one-at-a-time ablation off BASE (RESEARCH-LOG discipline: never a
# full grid). Order matters only for the printed table.
ARMS = {
    "baseline": dict(BASE),
    "breakout_close": dict(BASE, breakout_mode="close"),
    "breakout_full": dict(BASE, breakout_mode="full"),
    "ha_strict": dict(BASE, ha_strict=True),
    "st_tf30": dict(BASE, st_tf=30),
    "arm_bars4": dict(BASE, arm_bars=4),
    "arm_bars16": dict(BASE, arm_bars=16),
    "be_at_1r": dict(BASE, be_at_1r=True),
    "mc_filter_off": dict(BASE, mc_size_filter=False),
    "long_only": dict(BASE, direction="long"),
    "short_only": dict(BASE, direction="short"),
    "ema200_gate": dict(BASE, ema_gate=True),
}


# ---------------------------------------------------------------- data
def load_crypto_1m(sym):
    """Local loader for backtest/data/crypto_1m/{SYM}.csv.gz — UTC-naive,
    24/7, no CA/session filtering (crypto has none). Do NOT use
    engine.data.load_1m, which is hardcoded to the NSE store."""
    p = DATA_DIR / f"{sym}.csv.gz"
    df = pd.read_csv(p, parse_dates=["datetime"]).sort_values("datetime").reset_index(drop=True)
    return df


# ---------------------------------------------------------------- indicators
def heikin_ashi(o, h, l, c):
    """Causal HA: haOpen seeded (o0+c0)/2, then running average of prior HA
    bar. No .shift(-n), no centered windows."""
    n = len(o)
    ha_o = np.empty(n)
    ha_c = np.empty(n)
    ha_c[0] = (o[0] + h[0] + l[0] + c[0]) / 4.0
    ha_o[0] = (o[0] + c[0]) / 2.0
    for i in range(1, n):
        ha_c[i] = (o[i] + h[i] + l[i] + c[i]) / 4.0
        ha_o[i] = (ha_o[i - 1] + ha_c[i - 1]) / 2.0
    ha_h = np.maximum.reduce([h, ha_o, ha_c])
    ha_l = np.minimum.reduce([l, ha_o, ha_c])
    return ha_o, ha_h, ha_l, ha_c


def build_ic_events(df30, mc_size_filter):
    """30m Inside-Candle events: bar t is IC iff high[t]<=high[t-1] and
    low[t]>=low[t-1] (full range inside full range, wicks included). MC =
    bar t-1. mc_size_filter: MC range >= mean 30m range of the 20 bars
    strictly BEFORE the MC bar (causal — rolling(20).mean().shift(1))."""
    h = df30["high"].to_numpy(float)
    l = df30["low"].to_numpy(float)
    ts = df30["datetime"]
    n = len(df30)
    rng = h - l
    rng_ma20 = pd.Series(rng).rolling(20).mean().shift(1).to_numpy()
    events = []
    for t in range(1, n):
        if h[t] <= h[t - 1] and l[t] >= l[t - 1]:
            if mc_size_filter:
                ref = rng_ma20[t - 1]
                if not (ref == ref and rng[t - 1] >= ref):   # ref==ref: not NaN
                    continue
            events.append(dict(
                ic_idx=t, mc_idx=t - 1,
                mc_high=h[t - 1], mc_low=l[t - 1],
                ic_close_time=ts.iloc[t] + pd.Timedelta(minutes=30),
            ))
    return events


def map_htf_asof(ts_htf, avail_offset_min, values, ts5):
    """Map higher-timeframe arrays onto the 5m index WITHOUT lookahead: a
    value formed on the HTF bar labelled `ts_htf[i]` only becomes usable from
    `ts_htf[i] + avail_offset_min` onward (asof/backward join)."""
    avail = ts_htf + pd.Timedelta(minutes=avail_offset_min)
    base = pd.DataFrame({"avail": avail})
    for k, v in values.items():
        base[k] = v
    base = base.sort_values("avail")
    right = pd.DataFrame({"datetime": ts5})
    merged = pd.merge_asof(right, base, left_on="datetime", right_on="avail", direction="backward")
    return {k: merged[k].to_numpy() for k in values}


# ---------------------------------------------------------------- per-symbol prep
def prep(sym):
    df1 = load_crypto_1m(sym)
    df5 = resample(df1, 5)
    df30 = resample(df1, 30)

    o5 = df5["open"].to_numpy(float); h5 = df5["high"].to_numpy(float)
    l5 = df5["low"].to_numpy(float); c5 = df5["close"].to_numpy(float)

    ha_o, ha_h, ha_l, ha_c = heikin_ashi(o5, h5, l5, c5)

    st5_s, dir5_s = supertrend(df5, length=10, mult=3.0, src="hl2")
    st5, dir5 = st5_s.to_numpy(), dir5_s.to_numpy().astype(float)

    st30_s, dir30_s = supertrend(df30, length=10, mult=3.0, src="hl2")
    m30 = map_htf_asof(df30["datetime"], 30,
                        {"st": st30_s.to_numpy(), "dir": dir30_s.to_numpy().astype(float)},
                        df5["datetime"])

    ema30 = df30["close"].ewm(span=200, adjust=False).mean().to_numpy()
    me = map_htf_asof(df30["datetime"], 30, {"ema": ema30}, df5["datetime"])

    return dict(
        sym=sym,
        ts1=df1["datetime"].to_numpy(),
        o1=df1["open"].to_numpy(float), h1=df1["high"].to_numpy(float),
        l1=df1["low"].to_numpy(float), c1=df1["close"].to_numpy(float),
        n1=len(df1),
        ts5=df5["datetime"].tolist(),
        o5=o5, h5=h5, l5=l5, c5=c5, n5=len(df5),
        ha_o=ha_o, ha_h=ha_h, ha_l=ha_l, ha_c=ha_c,
        st5=st5, dir5=dir5, st30m=m30["st"], dir30m=m30["dir"], ema30m=me["ema"],
        events_on=build_ic_events(df30, True),
        events_off=build_ic_events(df30, False),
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
                           expiry=e["ic_close_time"] + pd.Timedelta(minutes=30 * arm["arm_bars"]),
                           ever_broke=False)
            else:
                if not (cur["mc_low"] <= e["mc_low"] and e["mc_high"] <= cur["mc_high"]):
                    # new MC range escapes the active one -> cancel & re-arm
                    cur = dict(mc_high=e["mc_high"], mc_low=e["mc_low"], start=e["ic_close_time"],
                               expiry=e["ic_close_time"] + pd.Timedelta(minutes=30 * arm["arm_bars"]),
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

            t_entry1 = t5 + pd.Timedelta(minutes=5)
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
            busy_until = pd.Timestamp(ts1[xk]) + pd.Timedelta(minutes=1)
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
            t_entry1 = ts5[j] + pd.Timedelta(minutes=5)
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


# ---------------------------------------------------------------- selftest
def selftest():
    print("selftest: IC detection...")
    df30 = pd.DataFrame({
        "datetime": pd.date_range("2024-01-01", periods=5, freq="30min"),
        "open": [100, 101, 100.5, 102, 99],
        "high": [110, 108, 109, 112, 111],
        "low": [95, 96, 97, 90, 94],
        "close": [105, 102, 103, 105, 100],
    })
    ev_all = build_ic_events(df30, mc_size_filter=False)
    # bar1: h=108<=110,l=96>=95 -> IC of bar0. bar2: h=109<=108? NO -> not IC.
    # bar3: h=112<=109? NO. bar4: h=111<=112 and l=94>=90 -> IC of bar3.
    idxs = sorted(e["ic_idx"] for e in ev_all)
    assert idxs == [1, 4], f"IC detection mismatch: {idxs}"
    assert ev_all[0]["mc_high"] == 110 and ev_all[0]["mc_low"] == 95
    print("  OK")

    print("selftest: HA arithmetic...")
    o = np.array([100.0, 102.0, 101.0])
    h = np.array([105.0, 106.0, 103.0])
    l = np.array([99.0, 100.0, 98.0])
    c = np.array([102.0, 101.0, 99.5])
    ha_o, ha_h, ha_l, ha_c = heikin_ashi(o, h, l, c)
    exp_c0 = (100 + 105 + 99 + 102) / 4
    exp_o0 = (100 + 102) / 2
    assert abs(ha_c[0] - exp_c0) < 1e-9 and abs(ha_o[0] - exp_o0) < 1e-9
    exp_o1 = (ha_o[0] + ha_c[0]) / 2
    assert abs(ha_o[1] - exp_o1) < 1e-9
    exp_c1 = (o[1] + h[1] + l[1] + c[1]) / 4
    assert abs(ha_c[1] - exp_c1) < 1e-9
    assert ha_h[0] == max(h[0], ha_o[0], ha_c[0])
    assert ha_l[0] == min(l[0], ha_o[0], ha_c[0])
    print("  OK")

    print("selftest: entry-index-after-close rule (label='left' trap)...")
    ts5 = pd.Timestamp("2024-01-01 10:00:00")     # 5m bar LABEL (start); closes 10:05
    t_entry1 = ts5 + pd.Timedelta(minutes=5)
    ts1 = pd.date_range("2024-01-01 09:55:00", periods=20, freq="1min").to_numpy()
    j0 = int(np.searchsorted(ts1, np.datetime64(t_entry1), side="left"))
    assert pd.Timestamp(ts1[j0]) == t_entry1, "exit walk must start exactly at label+5min"
    assert pd.Timestamp(ts1[j0]) > ts5, "must NOT start at the signal bar's own label (repaint/lookahead)"
    print("  OK")

    print("selftest: stop-before-target on an ambiguous bar...")
    # long trade: same bar's low <= stop AND high >= tp -> must report 'sl'
    o1 = np.array([100.0]); h1 = np.array([112.0]); l1 = np.array([88.0]); c1 = np.array([101.0])
    k, px, reason = walk_exit(o1, h1, l1, c1, 0, 0, 1, 100.0, 90.0, 110.0, 10.0, False)
    assert reason == "sl" and px == 90.0, f"ambiguous bar must fill stop first, got {reason},{px}"
    # short mirror
    k, px, reason = walk_exit(o1, h1, l1, c1, 0, 0, -1, 100.0, 110.0, 90.0, 10.0, False)
    assert reason == "sl" and px == 110.0
    print("  OK")

    print("selftest: risk_pct sign...")
    mc_hi, mc_lo, buf = 110.0, 100.0, 0.0005
    raw_entry = 111.0
    stop_l = mc_lo * (1 - buf)
    risk_l = 1 * (raw_entry - stop_l)
    assert risk_l > 0 and risk_l / raw_entry > 0
    raw_entry_s = 99.0
    stop_s = mc_hi * (1 + buf)
    risk_s = -1 * (raw_entry_s - stop_s)
    assert risk_s > 0 and risk_s / raw_entry_s > 0
    # degenerate: entry already past the (buffered) stop on the wrong side -> risk<=0, must skip
    bad_risk = 1 * (95.0 - stop_l)     # raw_entry below stop for a long
    assert bad_risk <= 0
    print("  OK")

    print("ALL SELFTESTS PASSED")


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default=",".join(SYMBOLS))
    ap.add_argument("--fee-bp", type=float, default=5.0)
    ap.add_argument("--slip-bp", type=float, default=3.0)
    ap.add_argument("--arms", default="all", help="comma list of ARMS keys, or 'all'")
    ap.add_argument("--oos-arms", default="", help="comma list of arm names to print OOS stats for")
    ap.add_argument("--out", default=str(RESULTS_DIR / "crypto_ic_trades.json.gz"))
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--null-control", default="", choices=["", "flip", "random"],
                     help="run adversarial null-control instead of the real ARMS (baseline arm only)")
    ap.add_argument("--null-seed", type=int, default=7)
    a = ap.parse_args()

    if a.selftest:
        selftest()
        return

    if a.null_control:
        syms = a.symbols.split(",")
        rng = np.random.default_rng(a.null_seed)
        trades = []
        t0 = time.time()
        for sym in syms:
            print(f"  prep {sym}...", flush=True)
            P = prep(sym)
            trades.extend(simulate_null(P, ARMS["baseline"], a.fee_bp, a.slip_bp, a.null_control, rng))
            print(f"    done, elapsed={time.time()-t0:.0f}s", flush=True)
        is_t, oos_t = split(trades)
        out = dict(IS=stats(is_t), OOS=stats(oos_t))
        print(f"\n[NULL-CONTROL mode={a.null_control} seed={a.null_seed}]")
        print(json.dumps(out, indent=1, default=str))
        out_path = str(Path(a.out).with_name(f"crypto_ic_null_{a.null_control}.json"))
        Path(out_path).write_text(json.dumps(dict(trades_meta=out, n=len(trades)), indent=1, default=str))
        # also dump raw trades (gross/costs needed for bps decomposition)
        raw_path = str(Path(a.out).with_name(f"crypto_ic_null_{a.null_control}_trades.json.gz"))
        with gzip.open(raw_path, "wt") as f:
            json.dump(trades, f)
        print(f"wrote {out_path}\nwrote {raw_path}")
        return

    syms = a.symbols.split(",")
    arm_names = list(ARMS) if a.arms == "all" else a.arms.split(",")
    oos_names = set(x for x in a.oos_arms.split(",") if x)

    t0 = time.time()
    all_trades = {name: [] for name in arm_names}
    for sym in syms:
        print(f"  prep {sym}...", flush=True)
        P = prep(sym)
        for name in arm_names:
            all_trades[name].extend(simulate(P, ARMS[name], a.fee_bp, a.slip_bp))
        print(f"    done, elapsed={time.time()-t0:.0f}s", flush=True)

    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(a.out, "wt") as f:
        json.dump(all_trades, f)
    print(f"wrote {a.out}")

    print(f"\n{'arm':16s} {'n':>6s} {'net_bps':>9s} {'pf':>6s} {'wr%':>6s} {'avgR':>7s} {'tstat':>7s}")
    for name in arm_names:
        is_t, _ = split(all_trades[name])
        s = stats(is_t)
        if s.get("n", 0) == 0:
            print(f"{name:16s} {'0':>6s}")
            continue
        print(f"{name:16s} {s['n']:6d} {s['net_bps']:9.1f} {s['pf']:6.2f} "
              f"{s['wr']:6.1f} {s['avg_R']:7.3f} {s['tstat']:7.2f}")

    for name in oos_names:
        _, oos_t = split(all_trades[name])
        s = stats(oos_t)
        print(f"\n[OOS] {name}: {json.dumps(s, default=str)}")

    stats_out = str(Path(a.out).with_name(Path(a.out).stem.replace(".json", "") + "_stats.json"))
    full_report = {}
    for name in arm_names:
        is_t, oos_t = split(all_trades[name])
        full_report[name] = dict(IS=stats(is_t))
        if name in oos_names:
            full_report[name]["OOS"] = stats(oos_t)
    Path(stats_out).write_text(json.dumps(full_report, indent=1, default=str))
    print(f"wrote {stats_out}")


if __name__ == "__main__":
    main()
