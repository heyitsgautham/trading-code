"""Floor-pivot cross intraday — 5m close crosses daily pivot P, target R1/S1.

Spec (user, 2026-07-14): classic floor pivots from prev day H/L/C
(P=(H+L+C)/3, R1=2P-L, S1=2P-H). Long: 5m close crosses above P -> enter next
bar open, target R1, stop S1. Short mirrored (target S1, stop R1). Intended
vehicle is ATM CE/PE; this backtests the SIGNAL on spot (stocks,
intraday_equity costs) and index (futures_rt costs) — RESEARCH-LOG §4 shows
the long-option vehicle needs its own test if the signal survives.

House rules: signal on closed candle, fill next bar open; 1 signal/direction/
day; both-hit-same-bar -> stop wins; 15:15 squareoff; IS 2022-24 / OOS 2025-26.

Usage: python3.11 pivot_bt.py [--universe liquid50 | --index NIFTY,BANKNIFTY]
                              [--tf 5] [--slip-bp 3]
"""
import argparse
import json
from datetime import time as dtime
from pathlib import Path

import numpy as np
import pandas as pd

from engine import metrics
from engine.costs import futures_rt, intraday_equity_fill
from engine.data import DATA_DIR, RESULTS_DIR, load_1m, resample, universe

IDX_1M_DIR = DATA_DIR.parent / "idx_1m"
SQUAREOFF = dtime(15, 15)
NOTIONAL = 100_000


def load_index_1m(name):
    """idx_1m parquet: epoch 'timestamp' (IST = utc-naive + 5:30)."""
    df = pd.read_parquet(IDX_1M_DIR / f"{name}.parquet")
    df["datetime"] = pd.to_datetime(df["timestamp"], unit="s") + pd.Timedelta("5:30:00")
    return df[["datetime", "open", "high", "low", "close", "volume"]] \
        .sort_values("datetime").reset_index(drop=True)


def prep(sym, tf, index=False):
    raw = load_index_1m(sym) if index else \
        load_1m(sym, ca_adjust=True, muhurat_filter=True, cache=True)
    df = resample(raw, tf, session_filter=True)
    # prev trading day H/L/C -> today's P/R1/S1
    day = df["datetime"].dt.date
    daily = df.groupby(day).agg(H=("high", "max"), L=("low", "min"),
                                C=("close", "last")).shift(1)
    piv = (daily["H"] + daily["L"] + daily["C"]) / 3.0
    df["P"] = day.map(piv)
    df["R1"] = day.map(2 * piv - daily["L"])
    df["S1"] = day.map(2 * piv - daily["H"])
    return df


def run_symbol(sym, df, side, slip, cost_fn):
    trades = []
    for _, g in df.groupby(df["datetime"].dt.date, sort=False):
        P = g["P"].iloc[0]
        R1 = g["R1"].iloc[0]
        S1 = g["S1"].iloc[0]
        if not np.isfinite(P):
            continue
        o = g["open"].to_numpy()
        h = g["high"].to_numpy()
        lo = g["low"].to_numpy()
        c = g["close"].to_numpy()
        dt = g["datetime"].to_numpy()
        bt = g["datetime"].dt.time.to_numpy()
        n = len(g)
        if n < 3:
            continue
        sq = next((i for i in range(n) if bt[i] >= SQUAREOFF), n - 1)

        triggered = False
        pos = None

        def close_out(i, px, reason):
            nonlocal pos
            d, qty, epx = pos["dir"], pos["qty"], pos["px"]
            xpx = px * (1 - d * slip)
            gross = d * (xpx - epx) * qty
            cost = cost_fn(epx, xpx, qty, d)
            trades.append({
                "symbol": sym, "dir": "LONG" if d > 0 else "SHORT",
                "entry_time": str(pos["t"]), "exit_time": str(dt[i]),
                "entry_px": epx, "exit_px": xpx, "qty": qty,
                "gross": gross, "costs": cost, "net": gross - cost,
                "exit_reason": reason,
            })
            pos = None

        for i in range(n):
            if pos is not None:
                d = pos["dir"]
                if i >= sq:
                    close_out(i, o[i], "squareoff")
                else:
                    hit_stop = (lo[i] <= pos["stop"]) if d > 0 else (h[i] >= pos["stop"])
                    hit_tgt = (h[i] >= pos["tgt"]) if d > 0 else (lo[i] <= pos["tgt"])
                    if hit_stop:
                        close_out(i, pos["stop"], "stop")
                    elif hit_tgt:
                        close_out(i, pos["tgt"], "target")

            # entry from previous bar's confirmed cross, at this bar's open
            if pos is None and i > 1 and not triggered and i < sq:
                pi = i - 1
                d = 0
                if side == "long" and c[pi] > P and c[pi - 1] <= P:
                    d = 1
                elif side == "short" and c[pi] < P and c[pi - 1] >= P:
                    d = -1
                if d != 0:
                    epx = o[i] * (1 + d * slip)
                    tgt, stop = (R1, S1) if d > 0 else (S1, R1)
                    # entry must sit between stop and target (gap sanity)
                    if d * (tgt - epx) > 0 and d * (epx - stop) > 0:
                        qty = int(NOTIONAL // epx)
                        if qty > 0:
                            pos = {"dir": d, "px": epx, "qty": qty,
                                   "stop": stop, "tgt": tgt, "t": dt[i]}
                            triggered = True
        if pos is not None:
            close_out(n - 1, c[n - 1], "eod_close")
    return trades


def equity_cost(epx, xpx, qty, d):
    return intraday_equity_fill(epx * qty, is_buy=(d > 0)) \
        + intraday_equity_fill(xpx * qty, is_buy=(d < 0))


def fut_cost(epx, xpx, qty, d):
    buy_val, sell_val = (epx * qty, xpx * qty) if d > 0 else (xpx * qty, epx * qty)
    return futures_rt(buy_val, sell_val)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--universe", default="liquid50")
    ap.add_argument("--index", default=None, help="idx_1m names, e.g. NIFTY,BANKNIFTY")
    ap.add_argument("--tf", type=int, default=5)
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
    print(f"pivot-cross backtest: {label}, {a.tf}m, slip {a.slip_bp}bp, "
          f"{cost_name} costs\n")

    buckets = {"long": [], "short": []}
    for k, sym in enumerate(syms, 1):
        try:
            df = prep(sym, a.tf, index=is_index)
        except FileNotFoundError:
            continue
        for side in buckets:
            buckets[side].extend(run_symbol(sym, df, side, slip, cost_fn))
        if k % 10 == 0 or k == len(syms):
            print(f"  ({k}/{len(syms)}) {sym}")

    cfg = {"notional": NOTIONAL,
           "window": {"is": ["2022-01-01", "2025-01-01"],
                      "oos": ["2025-01-01", "2026-12-31"]}}
    report = {}
    rows = []
    for tag, tr in buckets.items():
        s = metrics.summarize(pd.DataFrame(tr), cfg)
        report[tag] = s
        hd = s["headline"]
        rows.append([tag, hd.get("trades", 0), hd.get("profit_factor"),
                     hd.get("win_rate_pct"), hd.get("avg_net_bps"),
                     hd.get("avg_gross_bps"), hd.get("tstat"),
                     hd.get("total_net")])

    hdr = ["config", "trades", "PF", "win%", "net_bps", "gross_bps", "t", "total_net"]
    w = [max(len(str(hdr[i])), max((len(str(r[i])) for r in rows), default=0))
         for i in range(len(hdr))]
    print("\n" + "  ".join(str(x).ljust(w[i]) for i, x in enumerate(hdr)))
    print("  ".join("-" * w[i] for i in range(len(hdr))))
    for r in rows:
        print("  ".join(str(x if x is not None else "—").ljust(w[i])
                        for i, x in enumerate(r)))

    out = RESULTS_DIR / f"pivot_cross_{label.lower().replace(',', '_')}_{a.tf}m.json"
    out.write_text(json.dumps({
        "strategy": "floor-pivot P cross, target R1/S1, stop S1/R1",
        "universe": label, "timeframe": a.tf, "slippage_bp": a.slip_bp,
        "costs": cost_name,
        "notes": "signal = 5m close crosses prev-day floor pivot; fill next bar "
                 "open; 1 signal/direction/day; both-hit -> stop; 15:15 squareoff.",
        "configs": report,
    }, indent=1, default=str))
    print(f"\nsaved: {out}")


if __name__ == "__main__":
    main()
