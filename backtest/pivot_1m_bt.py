"""Floor-pivot / 5m-S&R combos, 1m entries — follow-up to pivot_bt.py (5m DEAD).

Levels:
  - Daily floor pivots from prev day H/L/C: P, R1/S1, R2/S2.
  - Intraday 5m swing S/R: fractal high/low (K=2 bars each side) on the 5m
    resample, CONFIRMED at the close of the K-th bar after the pivot bar
    (no repaint), reset each session. Latest confirmed level is the live S/R.

Arms (long side; shorts mirrored):
  p_r1    cross-up P        -> tgt R1,  sl S1     (5m baseline moved to 1m)
  p_r2    cross-up P        -> tgt R2,  sl S1
  p_swsl  cross-up P        -> tgt R1,  sl 5m swing-low
  r1_r2   cross-up R1       -> tgt R2,  sl P
  s1_bnc  low<=S1, close>S1 -> tgt P,   sl S2     (support bounce)
  sw_brk  cross-up swing-hi -> tgt next daily level above, sl swing-low

House rules: signal on closed 1m candle, fill next 1m open; 1 trade/arm/day;
both-hit -> stop; 15:15 squareoff; IS 2022-24 / OOS 2025-26.

Usage: python3.11 pivot_1m_bt.py [--universe liquid50 | --index NIFTY,BANKNIFTY]
                                 [--slip-bp 3]
"""
import argparse
import json

import numpy as np
import pandas as pd

from engine import metrics
from engine.data import RESULTS_DIR, load_1m, resample, universe
from pivot_bt import NOTIONAL, SQUAREOFF, equity_cost, fut_cost, load_index_1m

K = 2                      # fractal half-width on 5m
BAR5 = np.timedelta64(5, "m")

# (tag, dir, signal key, target level, stop level)
ARMS = [
    ("L_p_r1",   1, "xup_P",     "R1",   "S1"),
    ("L_p_r2",   1, "xup_P",     "R2",   "S1"),
    ("L_p_swsl", 1, "xup_P",     "R1",   "SW"),
    ("L_r1_r2",  1, "xup_R1",    "R2",   "P"),
    ("L_s1_bnc", 1, "bounce_S1", "P",    "S2"),
    ("L_sw_brk", 1, "xup_SW",    "NEXT", "SW"),
    ("S_p_s1",  -1, "xdn_P",     "S1",   "R1"),
    ("S_p_s2",  -1, "xdn_P",     "S2",   "R1"),
    ("S_p_swsl", -1, "xdn_P",    "S1",   "SW"),
    ("S_s1_s2", -1, "xdn_S1",    "S2",   "P"),
    ("S_r1_fde", -1, "fade_R1",  "P",    "R2"),
    ("S_sw_brk", -1, "xdn_SW",   "NEXT", "SW"),
]


def prep(sym, index=False):
    raw = load_index_1m(sym) if index else \
        load_1m(sym, ca_adjust=True, muhurat_filter=True, cache=True)
    m1 = resample(raw, 1, session_filter=True).reset_index(drop=True)
    m5 = resample(raw, 5, session_filter=True)
    day = m1["datetime"].dt.date
    daily = m1.groupby(day).agg(H=("high", "max"), L=("low", "min"),
                                C=("close", "last")).shift(1)
    piv = (daily["H"] + daily["L"] + daily["C"]) / 3.0
    for name, s in [("P", piv), ("R1", 2 * piv - daily["L"]),
                    ("S1", 2 * piv - daily["H"]),
                    ("R2", piv + (daily["H"] - daily["L"])),
                    ("S2", piv - (daily["H"] - daily["L"]))]:
        m1[name] = day.map(s)
    return m1, m5


def day_swings(g5, t1):
    """As-of arrays (swhi, swlo) per 1m bar: latest CONFIRMED 5m fractal,
    confirmed at close of bar j+K (start time t5[j+K] + 5m), session-local."""
    h5, l5 = g5["high"].to_numpy(), g5["low"].to_numpy()
    t5 = g5["datetime"].to_numpy()
    n5 = len(g5)
    swhi = np.full(len(t1), np.nan)
    swlo = np.full(len(t1), np.nan)
    for j in range(K, n5 - K):
        confirm = t5[j + K] + BAR5
        pos = np.searchsorted(t1, confirm)
        if pos >= len(t1):
            continue
        if h5[j] > h5[j - K:j].max() and h5[j] > h5[j + 1:j + K + 1].max():
            swhi[pos:] = h5[j]
        if l5[j] < l5[j - K:j].min() and l5[j] < l5[j + 1:j + K + 1].min():
            swlo[pos:] = l5[j]
    return swhi, swlo


def run_symbol(sym, m1, m5, slip, cost_fn):
    trades = {tag: [] for tag, *_ in ARMS}
    m5_by_day = dict(iter(m5.groupby(m5["datetime"].dt.date, sort=False)))
    for d, g in m1.groupby(m1["datetime"].dt.date, sort=False):
        lev = {k: g[k].iloc[0] for k in ("P", "R1", "S1", "R2", "S2")}
        if not np.isfinite(lev["P"]) or d not in m5_by_day:
            continue
        o = g["open"].to_numpy()
        h = g["high"].to_numpy()
        lo = g["low"].to_numpy()
        c = g["close"].to_numpy()
        dt = g["datetime"].to_numpy()
        bt = g["datetime"].dt.time.to_numpy()
        n = len(g)
        if n < 5:
            continue
        sq = next((i for i in range(n) if bt[i] >= SQUAREOFF), n - 1)
        swhi, swlo = day_swings(m5_by_day[d], dt)

        cp = np.concatenate([[np.nan], c[:-1]])
        P, R1, S1, R2, S2 = (lev[k] for k in ("P", "R1", "S1", "R2", "S2"))
        with np.errstate(invalid="ignore"):
            sig = {
                "xup_P":     (c > P) & (cp <= P),
                "xdn_P":     (c < P) & (cp >= P),
                "xup_R1":    (c > R1) & (cp <= R1),
                "xdn_S1":    (c < S1) & (cp >= S1),
                "bounce_S1": (lo <= S1) & (c > S1),
                "fade_R1":   (h >= R1) & (c < R1),
                "xup_SW":    (c > swhi) & (cp <= swhi),
                "xdn_SW":    (c < swlo) & (cp >= swlo),
            }

        daily_sorted = sorted(v for v in (P, R1, S1, R2, S2) if np.isfinite(v))

        for tag, dr, skey, tkey, skey_sl in ARMS:
            for pi in np.flatnonzero(sig[skey]):
                e = pi + 1
                if pi < 1 or e >= sq:
                    continue
                epx = o[e] * (1 + dr * slip)
                if tkey == "NEXT":
                    above = [v for v in daily_sorted if dr * (v - epx) > 0]
                    tgt = min(above) if dr > 0 and above else \
                        (max(above) if above else np.nan)
                else:
                    tgt = lev[tkey]
                stop = (swlo[pi] if dr > 0 else swhi[pi]) if skey_sl == "SW" \
                    else lev[skey_sl]
                if not (np.isfinite(tgt) and np.isfinite(stop)):
                    continue
                if not (dr * (tgt - epx) > 0 and dr * (epx - stop) > 0):
                    continue
                qty = int(NOTIONAL // epx)
                if qty <= 0:
                    continue
                seg_stop = (lo[e:sq] <= stop) if dr > 0 else (h[e:sq] >= stop)
                seg_tgt = (h[e:sq] >= tgt) if dr > 0 else (lo[e:sq] <= tgt)
                si = np.argmax(seg_stop) if seg_stop.any() else 10**9
                ti = np.argmax(seg_tgt) if seg_tgt.any() else 10**9
                if si <= ti and si < 10**9:
                    xi, xpx_raw, reason = e + si, stop, "stop"
                elif ti < 10**9:
                    xi, xpx_raw, reason = e + ti, tgt, "target"
                elif sq < n and bt[sq] >= SQUAREOFF:
                    xi, xpx_raw, reason = sq, o[sq], "squareoff"
                else:
                    xi, xpx_raw, reason = n - 1, c[n - 1], "eod_close"
                xpx = xpx_raw * (1 - dr * slip)
                gross = dr * (xpx - epx) * qty
                cost = cost_fn(epx, xpx, qty, dr)
                trades[tag].append({
                    "symbol": sym, "dir": "LONG" if dr > 0 else "SHORT",
                    "entry_time": str(dt[e]), "exit_time": str(dt[xi]),
                    "entry_px": epx, "exit_px": xpx, "qty": qty,
                    "gross": gross, "costs": cost, "net": gross - cost,
                    "exit_reason": reason,
                })
                break            # 1 trade/arm/day
    return trades


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--universe", default="liquid50")
    ap.add_argument("--index", default=None, help="idx_1m names, e.g. NIFTY,BANKNIFTY")
    ap.add_argument("--slip-bp", type=float, default=3.0)
    a = ap.parse_args()
    slip = a.slip_bp / 1e4

    if a.index:
        syms, is_index, cost_fn, cost_name = \
            a.index.split(","), True, fut_cost, "futures"
    else:
        syms, is_index, cost_fn, cost_name = \
            (a.universe.split(",") if "," in a.universe else universe(a.universe)), \
            False, equity_cost, "intraday_equity"
    label = a.index or a.universe
    print(f"pivot 1m combos: {label}, slip {a.slip_bp}bp, {cost_name} costs\n")

    buckets = {tag: [] for tag, *_ in ARMS}
    for k, sym in enumerate(syms, 1):
        try:
            m1, m5 = prep(sym, index=is_index)
        except FileNotFoundError:
            continue
        tr = run_symbol(sym, m1, m5, slip, cost_fn)
        for tag in buckets:
            buckets[tag].extend(tr[tag])
        if k % 10 == 0 or k == len(syms):
            print(f"  ({k}/{len(syms)}) {sym}")

    cfg = {"notional": NOTIONAL,
           "window": {"is": ["2022-01-01", "2025-01-01"],
                      "oos": ["2025-01-01", "2026-12-31"]}}
    report, rows = {}, []
    for tag, *_ in ARMS:
        s = metrics.summarize(pd.DataFrame(buckets[tag]), cfg)
        report[tag] = s
        hd = s["headline"]
        oos = s.get("oos", {})
        rows.append([tag, hd.get("trades", 0), hd.get("profit_factor"),
                     hd.get("win_rate_pct"), hd.get("avg_net_bps"),
                     hd.get("avg_gross_bps"), hd.get("tstat"),
                     oos.get("avg_net_bps"), oos.get("tstat")])

    hdr = ["arm", "trades", "PF", "win%", "net_bps", "gross_bps", "t",
           "oos_bps", "oos_t"]
    w = [max(len(str(hdr[i])), max((len(str(r[i])) for r in rows), default=0))
         for i in range(len(hdr))]
    print("\n" + "  ".join(str(x).ljust(w[i]) for i, x in enumerate(hdr)))
    print("  ".join("-" * w[i] for i in range(len(hdr))))
    for r in rows:
        print("  ".join(str(x if x is not None else "—").ljust(w[i])
                        for i, x in enumerate(r)))

    out = RESULTS_DIR / f"pivot_1m_combos_{label.lower().replace(',', '_')}.json"
    out.write_text(json.dumps({
        "strategy": "floor-pivot + 5m swing S/R combos, 1m entries",
        "universe": label, "timeframe": 1, "slippage_bp": a.slip_bp,
        "costs": cost_name,
        "arms": {t[0]: {"dir": t[1], "signal": t[2], "tgt": t[3], "sl": t[4]}
                 for t in ARMS},
        "notes": "5m fractal K=2 swings confirmed K bars later, session-local; "
                 "signal on closed 1m candle, fill next 1m open; 1 trade/arm/day; "
                 "both-hit -> stop; 15:15 squareoff.",
        "configs": report,
    }, indent=1, default=str))
    print(f"\nsaved: {out}")


if __name__ == "__main__":
    main()
