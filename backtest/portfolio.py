#!/usr/bin/env python3
"""Capital-constrained portfolio replay of a backtest trade file.

The engine simulates every symbol independently (unlimited concurrency); a real
account has finite capital. This replays a trades csv.gz chronologically with K
slots of `notional` each: a trade is taken only if a slot is free at its entry
time (first come, first served). Reports return on deployed capital, drawdown,
and the daily P&L distribution — the numbers an account would actually see.

Usage: python portfolio.py results/oos_15m_<cfg>.csv.gz --slots 5 --notional 100000
       (--variant eod  to filter a multi-variant trades file, e.g. the baseline)
"""
import argparse
import heapq
from pathlib import Path

import pandas as pd


def replay(tdf, slots):
    tdf = tdf.sort_values("entry_time").reset_index(drop=True)
    busy, taken = [], []
    for t in tdf.itertuples():
        while busy and busy[0] <= t.entry_time:
            heapq.heappop(busy)
        if len(busy) < slots:
            heapq.heappush(busy, t.exit_time)
            taken.append(t)
    return pd.DataFrame(taken)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("trades_file")
    ap.add_argument("--slots", type=int, default=5)
    ap.add_argument("--notional", type=float, default=100_000)
    ap.add_argument("--variant", default="")
    a = ap.parse_args()

    tdf = pd.read_csv(a.trades_file)
    if a.variant and "variant" in tdf:
        tdf = tdf[tdf["variant"] == a.variant]
    if tdf.empty:
        print("no trades")
        return
    capital = a.slots * a.notional
    port = replay(tdf, a.slots)

    daily = port.groupby(port["exit_time"].str[:10])["net"].sum()
    span_days = (pd.Timestamp(daily.index[-1]) - pd.Timestamp(daily.index[0])).days or 1
    equity = daily.cumsum()
    dd = equity - equity.cummax()
    total = daily.sum()
    ann = total / capital * 365 / span_days * 100
    win_days = int((daily > 0).sum())

    print(f"file: {Path(a.trades_file).name}"
          + (f" [variant={a.variant}]" if a.variant else ""))
    print(f"capital: {a.slots} slots x {a.notional:,.0f} = {capital:,.0f}")
    print(f"period: {daily.index[0]} -> {daily.index[-1]} ({span_days} days)")
    print(f"trades taken: {len(port):,} of {len(tdf):,} generated "
          f"({100 * len(port) / len(tdf):.0f}%)")
    print(f"total net P&L: {total:,.0f}  ({100 * total / capital:+.1f}% on capital, "
          f"{ann:+.1f}%/yr annualized)")
    print(f"max drawdown: {dd.min():,.0f}  ({100 * dd.min() / capital:.1f}% of capital)")
    print(f"trading days: {len(daily)}  |  green days: {win_days} "
          f"({100 * win_days / len(daily):.0f}%)")
    print(f"avg day: {daily.mean():,.0f}  |  best: {daily.max():,.0f}  "
          f"worst: {daily.min():,.0f}")


if __name__ == "__main__":
    main()
