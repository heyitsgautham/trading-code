"""Phase-2 validation suite: CA adjustment, Muhurat filter, parquet cache.

Run from backtest/:  python3.11 tests/test_data_layer.py
"""
import sys
from datetime import date
from pathlib import Path

import pandas as pd

BT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BT))
from engine.data import load_1m, ca_events, MUHURAT_GLITCH_DATE  # noqa: E402


def overnight_gaps(df):
    """close(day) -> open(next day) pct moves."""
    daily = df.groupby(df["datetime"].dt.date).agg(o=("open", "first"), c=("close", "last"))
    return (daily["o"].shift(-1) / daily["c"] - 1).dropna() * 100


def main():
    fails = []

    # --- 1. CA adjustment kills the split gaps -----------------------------
    for sym in ("NESTLEIND", "BAJFINANCE"):
        raw = load_1m(sym, ca_adjust=False, muhurat_filter=False)
        adj = load_1m(sym, ca_adjust=True, muhurat_filter=False)
        graw, gadj = overnight_gaps(raw), overnight_gaps(adj)
        worst_raw, worst_adj = graw.min(), gadj.min()
        events = ca_events(sym)
        print(f"{sym}: CA events {[(str(d.date()), f) for d, f in events]}")
        print(f"  worst overnight gap raw {worst_raw:+.1f}%  adjusted {worst_adj:+.1f}%")
        if worst_raw > -45:
            fails.append(f"{sym}: expected a big raw split gap, got {worst_raw:+.1f}%")
        if worst_adj < -25:
            fails.append(f"{sym}: CA adjust left a {worst_adj:+.1f}% gap")
        # adjusted series continuous at each event date
        for d, f in events:
            pre = adj[adj["datetime"] < d]
            post = adj[adj["datetime"] >= d]
            if pre.empty or post.empty:
                continue
            jump = post["open"].iloc[0] / pre["close"].iloc[-1] - 1
            print(f"  event {d.date()} f={f}: adjusted boundary jump {jump*100:+.2f}%")
            if abs(jump) > 0.10:
                fails.append(f"{sym} {d.date()}: adjusted boundary jump {jump*100:+.1f}%")

    # --- 2. rupee P&L preserved: price/f * vol*f == price*vol --------------
    sym = "NESTLEIND"
    raw = load_1m(sym, ca_adjust=False)
    adj = load_1m(sym, ca_adjust=True)
    tr_raw = (raw["close"] * raw["volume"]).sum()
    tr_adj = (adj["close"] * adj["volume"]).sum()
    rel = abs(tr_adj - tr_raw) / tr_raw
    print(f"turnover invariance: rel diff {rel:.2e}")
    if rel > 1e-9:
        fails.append(f"turnover not preserved by CA adjust: {rel}")

    # --- 3. Muhurat glitch filter ------------------------------------------
    # DATA-INVENTORY: 34 symbols with one bogus candle on 2024-11-01
    sym = "RELIANCE"
    raw = load_1m(sym, muhurat_filter=False)
    filt = load_1m(sym, muhurat_filter=True)
    n_muh = (raw["datetime"].dt.date == MUHURAT_GLITCH_DATE).sum()
    n_left = (filt["datetime"].dt.date == MUHURAT_GLITCH_DATE).sum()
    print(f"muhurat: {sym} had {n_muh} rows on {MUHURAT_GLITCH_DATE}, {n_left} after filter")
    if n_left:
        fails.append("muhurat filter left rows behind")
    if len(raw) - len(filt) != n_muh:
        fails.append("muhurat filter dropped wrong rows")

    # --- 4. cache fidelity ---------------------------------------------------
    a = load_1m("SBIN", cache=False)
    b = load_1m("SBIN", cache=True)   # (re)builds parquet, then reads it
    c = load_1m("SBIN", cache=True)   # cached read
    if not (a.equals(b) and a.equals(c)):
        fails.append("parquet cache read differs from gz read")
    else:
        print("cache: parquet read identical to gz read")

    print("\n" + ("FAIL:\n - " + "\n - ".join(fails) if fails else "ALL DATA-LAYER TESTS PASS"))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
