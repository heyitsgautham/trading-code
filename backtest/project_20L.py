#!/usr/bin/env python3
"""Replay the overnight strategy on Rs.20L capital, two deployment styles.

A) UNLEVERAGED: 20 slots x Rs.1L notional (assumes fractional sizing - a
   cash-like projection; real futures lots don't come this small)
B) REALISTIC FUTURES: 4 slots x Rs.20L notional (~1 lot each, ~25% margin
   => ~Rs.20L margin deployed, i.e. ~4x leverage on capital)

Both use the futures cost model on the recorded raw fills; per-trade net is
recomputed for the chosen notional (flat fees don't scale, so bigger notional
is slightly more efficient). Slippage 2bps/side (+ 5bps variant for B).
"""
import pandas as pd

from backtest import RESULTS_DIR
from overnight_bt import fut_costs
from portfolio import replay

CAPITAL = 2_000_000


def nets(tdf, notional, slip):
    epx = tdf["epx"] * (1 + slip)
    xpx = tdf["xpx"] * (1 - slip)
    qty = (notional // tdf["epx"]).astype(int)
    gross = (xpx - epx) * qty
    return gross - [fut_costs(b, s) for b, s in zip(epx * qty, xpx * qty)]


def scenario(tdf, label, slots, notional, slip):
    t = tdf.copy()
    t["net"] = nets(t, notional, slip)
    port = replay(t[["entry_time", "exit_time", "net"]], slots)
    yearly = port.groupby(port["exit_time"].str[:4])["net"].sum()
    daily = port.groupby(port["exit_time"].str[:10])["net"].sum()
    eq = daily.cumsum()
    dd = (eq - eq.cummax()).min()
    total = daily.sum()
    span = (pd.Timestamp(daily.index[-1]) - pd.Timestamp(daily.index[0])).days
    print(f"\n== {label} ==")
    print(f"  slots {slots} x {notional:,.0f} | trades taken {len(port):,}")
    for y, v in yearly.items():
        print(f"    {y}: {v:+12,.0f}  ({100 * v / CAPITAL:+6.1f}% of capital)")
    print(f"  TOTAL {total:+,.0f}  ({100 * total / CAPITAL:+.1f}% | "
          f"{total / CAPITAL * 365 / span * 100:+.1f}%/yr) | "
          f"maxDD {dd:,.0f} ({100 * dd / CAPITAL:.1f}%)")


tdf = pd.read_csv(RESULTS_DIR / "overnight_trades.csv.gz")
scenario(tdf, "A: unleveraged, 20 x Rs.1L (2bps slip)", 20, 100_000, 0.0002)
scenario(tdf, "B: futures 4 lots x Rs.20L, ~4x leverage (2bps slip)", 4, 2_000_000, 0.0002)
scenario(tdf, "B-conservative: same but 5bps slip", 4, 2_000_000, 0.0005)
