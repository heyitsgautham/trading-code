#!/usr/bin/env python3
"""'No-brain' overnight strategy on NIFTY / BANKNIFTY index futures.

Rule: buy at market close (last 1m candle's close), sell at next morning's
open (first 1m candle's open). Every trading day. No signals, no conditions.

Data: 1m index candles via the same Alice Blue chart API (exchange
"NSE::index"; NIFTY token 26000, BANKNIFTY 26009), cached to data/idx/.
Futures P&L proxied on the index level (basis/rollover not modeled).

Realistic Rs.20L deployment: 1 NIFTY lot (75) + 1 BANKNIFTY lot (35) at
today's lot sizes throughout (assumption flagged), margin ~Rs.4-5L total.
Costs per round trip: brokerage 2xRs.15, STT 0.02% sell, exchange txn
0.00173%+SEBI, stamp 0.002% buy, 18% GST, slippage 1bp/side (index futures
spreads are razor thin; 2bp variant printed too).
"""
import json
import time as _time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import requests

HERE = Path(__file__).resolve().parent
IDX_DIR = HERE / "data" / "idx"
BASE = "https://a3.aliceblueonline.com/"
EP = BASE + "open-api/od/ChartAPIService/api/chart/history"

INDICES = {"NIFTY": ("^NSEI", 75), "BANKNIFTY": ("^NSEBANK", 35)}
CAPITAL = 2_000_000
BROKERAGE, GST = 15.0, 0.18


def fut_costs(buy_val, sell_val):
    txn = (buy_val + sell_val) * (0.0000173 + 0.000001)
    stt = sell_val * 0.0002
    stamp = buy_val * 0.00002
    return 2 * BROKERAGE + txn + stt + stamp + GST * (2 * BROKERAGE + txn)


def download(name, ysym):
    """Daily open/close from Yahoo Finance (Alice Blue session expired; the
    no-brain rule only needs daily opens and closes anyway)."""
    out = IDX_DIR / f"{name}_daily.csv.gz"
    if out.exists():
        return pd.read_csv(out, parse_dates=["date"])
    r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{ysym}",
                     params={"range": "5y", "interval": "1d"},
                     headers={"User-Agent": "Mozilla/5.0"}, timeout=25)
    j = r.json()["chart"]["result"][0]
    q = j["indicators"]["quote"][0]
    df = pd.DataFrame({
        "date": pd.to_datetime(j["timestamp"], unit="s", utc=True)
                  .tz_convert("Asia/Kolkata").normalize().tz_localize(None),
        "open": q["open"], "close": q["close"],
    }).dropna().reset_index(drop=True)
    df = df[df["date"] >= "2022-01-27"].reset_index(drop=True)  # match stock backtests
    IDX_DIR.mkdir(parents=True, exist_ok=True)
    df.to_csv(out, index=False, compression="gzip")
    print(f"downloaded {name}: {len(df):,} days "
          f"{df['date'].iloc[0].date()} -> {df['date'].iloc[-1].date()}", flush=True)
    return df


def nobrain(name, ysym, lot, slip):
    df = download(name, ysym)
    day_close = pd.Series(df["close"].to_numpy(), index=df["date"].dt.date)
    day_open = pd.Series(df["open"].to_numpy(), index=df["date"].dt.date)
    dates = day_close.index.tolist()
    rows = []
    for i in range(len(dates) - 1):
        epx = float(day_close.iloc[i]) * (1 + slip)       # buy at close
        xpx = float(day_open.iloc[i + 1]) * (1 - slip)    # sell next open
        gross = (xpx - epx) * lot
        net = gross - fut_costs(epx * lot, xpx * lot)
        rows.append({"exit": str(dates[i + 1]), "net": net,
                     "bps": (xpx - epx) / epx * 1e4})
    t = pd.DataFrame(rows)
    return t


def report(name, t, lot):
    print(f"\n== {name} (1 lot = {lot}, slip applied) ==")
    print(f"  nights {len(t):,} | avg {t['bps'].mean():+.2f} bps | "
          f"win {100 * (t['net'] > 0).mean():.1f}%")
    for y, g in t.groupby(t["exit"].str[:4]):
        print(f"    {y}: {g['net'].sum():+12,.0f}  (n={len(g)})")
    eq = t.set_index("exit")["net"].cumsum()
    dd = (eq - eq.cummax()).min()
    print(f"  TOTAL {t['net'].sum():+,.0f} | maxDD {dd:+,.0f}")
    return t


for slip in (0.0001, 0.0002):
    print(f"\n######## slippage {slip * 1e4:.0f} bp/side ########")
    total = None
    for name, (token, lot) in INDICES.items():
        t = report(name, nobrain(name, token, lot, slip), lot)
        t = t.set_index("exit")["net"]
        total = t if total is None else total.add(t, fill_value=0)
    eq = total.cumsum()
    dd = (eq - eq.cummax()).min()
    print(f"\n  == COMBINED (1 NIFTY + 1 BANKNIFTY lot) on Rs.{CAPITAL:,.0f} ==")
    print(f"  total {total.sum():+,.0f} ({100 * total.sum() / CAPITAL:+.1f}% | "
          f"{100 * total.sum() / CAPITAL / 4.4:+.1f}%/yr) | "
          f"maxDD {dd:+,.0f} ({100 * dd / CAPITAL:+.1f}%)")
