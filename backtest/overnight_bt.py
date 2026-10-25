#!/usr/bin/env python3
"""Backtest the overnight-continuation variant as a real strategy.

Rules (fixed by the diagnostic, no tuning here):
  - fresh BUY confluence on 15m bars (vol_mult 1.5), signal between 10:00-14:30
  - LONG only; enter at the NEXT 15m bar's open (no lookahead)
  - hold overnight; exit at the NEXT trading day's first bar open (09:15)
  - naturally max one trade per symbol per day (position spans the entry window)

Fills are recorded RAW (no slippage); cost/slippage scenarios are applied
arithmetically afterwards so one simulation yields all execution routes:
  cash_btst  : delivery costs (STT 0.1% both sides, stamp, DP, GST) + 2bps slip
  futures    : futures costs (STT 0.02% sell, lower txn) + 2bps slip/side
  futures_c  : same but 5bps slip/side (spread + basis/tracking, conservative)

Futures P&L is proxied on spot prices - basis noise is NOT modeled (flagged).
Outputs: per-year and IS/OOS tables per scenario + a 10-slot portfolio replay.
"""
import json
from datetime import time as dtime

import numpy as np
import pandas as pd

from backtest import (
    DATA_DIR,
    RESULTS_DIR,
    WARMUP_DAYS,
    build_signals,
    components,
    load_1m,
    resample,
)
from portfolio import replay

IS_END = "2025-01-01"
NOTIONAL = 100_000
W0, W1 = dtime(10, 0), dtime(14, 30)

BROKERAGE = 15.0
GST = 0.18


def cash_costs(buy_val, sell_val):          # delivery / BTST
    txn = (buy_val + sell_val) * (0.0000297 + 0.000001)
    stt = (buy_val + sell_val) * 0.001
    stamp = buy_val * 0.00015
    return 2 * BROKERAGE + txn + stt + stamp + 16.0 + GST * (2 * BROKERAGE + txn)


def fut_costs(buy_val, sell_val):           # stock futures (spot-proxied)
    txn = (buy_val + sell_val) * (0.0000173 + 0.000001)
    stt = sell_val * 0.0005  # STT 0.05%, Budget 2026, eff. 2026-04-01 (was 0.0002)
    stamp = buy_val * 0.00002
    return 2 * BROKERAGE + txn + stt + stamp + GST * (2 * BROKERAGE + txn)


SCENARIOS = {"cash_btst": (cash_costs, 0.0002),
             "futures": (fut_costs, 0.0002),
             "futures_c": (fut_costs, 0.0005)}


def simulate_symbol(sym):
    df = build_signals(components(resample(load_1m(sym), 15)),
                       vol_mult=1.5, fresh_only=True, direction="long")
    start = df["datetime"].min() + pd.Timedelta(WARMUP_DAYS, unit="D")
    df = df[df["datetime"] >= start].reset_index(drop=True)
    if df.empty:
        return []
    o = df["open"].to_numpy()
    esig = df["esig"].to_numpy()
    dts = df["datetime"]
    tt = dts.dt.time.to_numpy()
    dates = dts.dt.strftime("%Y-%m-%d").to_numpy()
    # first bar index of each trading day, in date order
    first_idx = {}
    for i, d in enumerate(dates):
        first_idx.setdefault(d, i)
    days = sorted(first_idx)
    nxt = {d: days[k + 1] for k, d in enumerate(days[:-1])}

    trades, busy_until = [], ""
    for i in range(1, len(df)):
        d = dates[i]
        if d <= busy_until or d not in nxt:
            continue
        if esig[i - 1] == 1 and W0 <= tt[i] <= W1:
            j = first_idx[nxt[d]]
            epx, xpx = o[i], o[j]
            qty = int(NOTIONAL // epx)
            if qty > 0:
                trades.append({"symbol": sym, "entry_time": str(dts.iloc[i]),
                               "exit_time": str(dts.iloc[j]),
                               "epx": epx, "xpx": xpx, "qty": qty})
                busy_until = d                    # one overnight position per day
    return trades


def scenario_net(t, costs_fn, slip):
    epx, xpx = t["epx"] * (1 + slip), t["xpx"] * (1 - slip)
    gross = (xpx - epx) * t["qty"]
    return gross - costs_fn(epx * t["qty"], xpx * t["qty"])


def block(label, tdf, col):
    s = tdf[col]
    if len(s) < 2:
        return f"  {label:14} n={len(s)}"
    t = s.mean() / s.std() * np.sqrt(len(s))
    bps = s.mean() / NOTIONAL * 1e4
    return (f"  {label:14} n={len(s):6,} | win {100 * (s > 0).mean():4.1f}% | "
            f"avg {s.mean():+8.1f} ({bps:+5.1f} bps) | total {s.sum():+12,.0f} | "
            f"t {t:+6.1f}")


def main():
    syms = sorted(f.name[:-7] for f in DATA_DIR.glob("*.csv.gz"))
    print(f"overnight strategy | {len(syms)} symbols | 15m fresh BUY vm1.5 "
          f"10:00-14:30 -> next open", flush=True)
    all_tr = []
    for k, sym in enumerate(syms, 1):
        try:
            all_tr.extend(simulate_symbol(sym))
        except Exception as e:
            print(f"  {sym}: SKIP ({e})", flush=True)
        if k % 50 == 0 or k == len(syms):
            print(f"  ({k}/{len(syms)}) {sym}  trades so far {len(all_tr):,}", flush=True)

    tdf = pd.DataFrame(all_tr)
    for name, (fn, slip) in SCENARIOS.items():
        tdf[name] = [scenario_net(t, fn, slip) for t in all_tr]
    tdf["year"] = tdf["exit_time"].str[:4]
    tdf["gross_bps"] = (tdf["xpx"] - tdf["epx"]) / tdf["epx"] * 1e4

    print(f"\ntrades: {len(tdf):,} | raw gross {tdf['gross_bps'].mean():+.1f} bps "
          f"| win {100 * (tdf['gross_bps'] > 0).mean():.1f}%")
    for name in SCENARIOS:
        print(f"\n== scenario: {name} ==")
        print(block("FULL 2022-26", tdf, name))
        print(block("IS  <2025", tdf[tdf["exit_time"] < IS_END], name))
        print(block("OOS >=2025", tdf[tdf["exit_time"] >= IS_END], name))
        for y, g in tdf.groupby("year"):
            print(block(f"  {y}", g, name))

    # 10-slot portfolio replay on the futures scenario
    port_in = tdf.rename(columns={"futures": "net"})[
        ["entry_time", "exit_time", "net"]]
    port = replay(port_in, 10)
    daily = port.groupby(port["exit_time"].str[:10])["net"].sum()
    eq = daily.cumsum()
    dd = (eq - eq.cummax()).min()
    cap = 10 * NOTIONAL
    span = (pd.Timestamp(daily.index[-1]) - pd.Timestamp(daily.index[0])).days
    print(f"\n== portfolio replay: 10 slots x {NOTIONAL:,.0f} (futures scenario) ==")
    print(f"  taken {len(port):,}/{len(tdf):,} | net {daily.sum():+,.0f} "
          f"({100 * daily.sum() / cap:+.1f}% on {cap:,.0f}; "
          f"{daily.sum() / cap * 365 / span * 100:+.1f}%/yr) | maxDD {dd:,.0f} "
          f"({100 * dd / cap:.1f}%) | green days "
          f"{100 * (daily > 0).mean():.0f}%")

    tdf.to_csv(RESULTS_DIR / "overnight_trades.csv.gz", index=False,
               compression="gzip")
    summary = {name: {"full": float(tdf[name].sum()),
                      "oos": float(tdf.loc[tdf['exit_time'] >= IS_END, name].sum())}
               for name in SCENARIOS}
    (RESULTS_DIR / "overnight_summary.json").write_text(json.dumps(summary, indent=1))
    print(f"\ntrades file: {RESULTS_DIR / 'overnight_trades.csv.gz'}", flush=True)


if __name__ == "__main__":
    main()
