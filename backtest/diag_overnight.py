#!/usr/bin/env python3
"""Diagnostic: where does price go AFTER a confluence signal fires?

For every fresh signal (vmult 1.5, 10:00-14:30 window) measure, in bps and in
the signal's direction:
  rest_of_day = signal-bar close -> same-day close     (what intraday captures)
  overnight   = same-day close   -> next day's open    (what a gap-hold captures)
  to_next_open= signal-bar close -> next day's open    (sum of both)

Pure measurement, no costs, no position logic. Tells us WHERE the edge lives.
"""
import numpy as np
import pandas as pd

from backtest import DATA_DIR, components, build_signals, load_1m, resample

WINDOW = ("10:00", "14:30")

rows = []
syms = sorted(f.name[:-7] for f in DATA_DIR.glob("*.csv.gz"))
for k, sym in enumerate(syms, 1):
    try:
        df = build_signals(components(resample(load_1m(sym), 15)),
                           vol_mult=1.5, fresh_only=True)
    except Exception as e:
        print(f"{sym}: SKIP ({e})", flush=True)
        continue
    df["date"] = df["datetime"].dt.date
    tstr = df["datetime"].dt.strftime("%H:%M")
    day_close = df.groupby("date")["close"].transform("last")
    first_open = df.groupby("date")["open"].first()
    last_close = df.groupby("date")["close"].last()
    dates = sorted(first_open.index)
    nxt = {d: dates[i + 1] for i, d in enumerate(dates[:-1])}
    nxt2 = {d: dates[i + 2] for i, d in enumerate(dates[:-2])}
    next_open = df["date"].map(lambda d: first_open.get(nxt.get(d), np.nan))
    next_close = df["date"].map(lambda d: last_close.get(nxt.get(d), np.nan))
    next2_close = df["date"].map(lambda d: last_close.get(nxt2.get(d), np.nan))

    m = (df["esig"] != 0) & (tstr >= WINDOW[0]) & (tstr <= WINDOW[1]) & next2_close.notna()
    d = df.loc[m, "esig"].to_numpy()
    c = df.loc[m, "close"].to_numpy()
    dc = day_close[m].to_numpy()
    no = next_open[m].to_numpy()
    nc = next_close[m].to_numpy()
    n2c = next2_close[m].to_numpy()
    rows.append(pd.DataFrame({
        "dir": d,
        "date": df.loc[m, "datetime"].dt.strftime("%Y-%m-%d").to_numpy(),
        "rest_of_day": d * (dc - c) / c * 1e4,
        "overnight": d * (no - dc) / dc * 1e4,
        "to_next_open": d * (no - c) / c * 1e4,
        "to_next_close": d * (nc - c) / c * 1e4,
        "to_day2_close": d * (n2c - c) / c * 1e4,
    }))
    if k % 50 == 0 or k == len(syms):
        print(f"({k}/{len(syms)}) {sym}", flush=True)

a = pd.concat(rows, ignore_index=True)
print(f"\nsignals measured: {len(a):,}  "
      f"(long {int((a['dir'] > 0).sum()):,} / short {int((a['dir'] < 0).sum()):,})")
cols = ("rest_of_day", "overnight", "to_next_open", "to_next_close", "to_day2_close")
for col in cols:
    s = a[col]
    t = s.mean() / s.std() * np.sqrt(len(s))
    print(f"{col:13} mean {s.mean():+7.2f} bps | median {s.median():+6.2f} | "
          f"win% {100 * (s > 0).mean():4.1f} | tstat {t:+8.1f}")
for lab, g in (("LONG", a[a["dir"] > 0]), ("SHORT", a[a["dir"] < 0])):
    print(f"  {lab:5} " + " | ".join(f"{c} {g[c].mean():+7.2f}" for c in cols)
          + f"  (n={len(g):,})")

print("\n== LONG signals: regime split (walk-forward boundary 2025-01-01) ==")
L = a[a["dir"] > 0]
for lab, g in (("IS  2022-2024", L[L["date"] < "2025-01-01"]),
               ("OOS 2025-2026", L[L["date"] >= "2025-01-01"])):
    s = g["overnight"]
    t = s.mean() / s.std() * np.sqrt(len(s)) if len(s) > 1 else 0
    print(f"  {lab}: overnight {s.mean():+7.2f} bps (t {t:+6.1f}) | "
          f"to_next_open {g['to_next_open'].mean():+7.2f} | "
          f"win% {100 * (s > 0).mean():4.1f} | n={len(g):,}")
print("\n== LONG overnight by year ==")
yr = L["date"].str[:4]
for y, g in L.groupby(yr):
    print(f"  {y}: {g['overnight'].mean():+7.2f} bps  (n={len(g):,})")
