"""Independent re-implementation / audit check for ONE arm of mr_rsi2_bt.py:

    LONG_X5_sma200|tgt1.0_S4.0_TS5
    = RSI(2)<5 daily, close>SMA200, enter next open, exit at +1.0% intraday
      touch OR -4.0% stop OR 5-trading-day time-stop, futures costs, 3bp/side
      slippage, liquid-50 universe.

Written from scratch (own day-loop, own RSI recursion) to cross-check
backtest/mr_rsi2_bt.py's report without reusing its simulation code. Only
shared infra (engine/data.py loaders, engine/costs.py cost route) is reused,
since those are common plumbing, not the strategy logic under audit.

This script is a standalone audit artifact — not part of the production
pipeline, does not touch registry.db, not wired into the runner.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from engine.data import load_1m, universe          # noqa: E402
from engine.costs import ROUTES                     # noqa: E402

futures_rt = ROUTES["futures"]["fn"]

IS_END = "2025-01-01"
OOS_END = "2026-12-31"
NOTIONAL = 100_000
X = 5           # RSI2 < 5
TARGET = 1.0    # %
STOP = 4.0      # %
TS = 5          # trading days, entry day counts as day 1


def wilder_rsi2(close):
    """Own recursive Wilder RSI(2), no pandas .ewm — independent of the
    engine's implementation, cross-checks the same math a different way."""
    n = len(close)
    rsi = np.full(n, np.nan)
    if n < 3:
        return rsi
    diffs = np.diff(close)
    gains = np.where(diffs > 0, diffs, 0.0)
    losses = np.where(diffs < 0, -diffs, 0.0)
    period = 2
    avg_gain = np.nan
    avg_loss = np.nan
    for i in range(len(diffs)):
        g, l = gains[i], losses[i]
        if i == 0:
            avg_gain, avg_loss = g, l
        else:
            avg_gain = (avg_gain * (period - 1) + g) / period
            avg_loss = (avg_loss * (period - 1) + l) / period
        if avg_loss == 0:
            rsi[i + 1] = 100.0
        else:
            rs = avg_gain / avg_loss
            rsi[i + 1] = 100 - 100 / (1 + rs)
    return rsi


def build_daily(sym):
    raw = load_1m(sym, ca_adjust=True, muhurat_filter=True, cache=True)
    day = raw["datetime"].dt.date
    g = raw.groupby(day, sort=True)
    d = pd.DataFrame({
        "date": list(g.groups.keys()),
        "open": g["open"].first().values,
        "high": g["high"].max().values,
        "low": g["low"].min().values,
        "close": g["close"].last().values,
    })
    d = d.sort_values("date").reset_index(drop=True)
    return d


def simulate_symbol(sym, slip=0.0003, entry_lag_minutes=0, tiebreak="stop_first",
                     min_entry_date=None):
    """Own from-scratch day-loop for the single arm. Returns list of trade dicts.

    entry_lag_minutes: 0 = daily open (09:15 print). 30 = use the 1m bar's
    open at 09:30 instead (auction-sensitivity poke, Part C-1).
    min_entry_date: if set, skip entries strictly before this date (Part C-3
    survivorship poke — symbol had no tradable futures contract yet).
    """
    d = build_daily(sym)
    if len(d) < 210:
        return []
    close = d["close"].to_numpy()
    open_ = d["open"].to_numpy()
    high = d["high"].to_numpy()
    low = d["low"].to_numpy()
    dates = d["date"].to_numpy()
    rsi2 = wilder_rsi2(close)
    sma200 = pd.Series(close).rolling(200, min_periods=200).mean().to_numpy()

    signal = (rsi2 < X) & (close > sma200)

    # optional: 09:30 1m-open lookup table (only built if needed, expensive)
    m1_open_0930 = None
    if entry_lag_minutes:
        raw = load_1m(sym, ca_adjust=True, muhurat_filter=True, cache=True)
        raw = raw.copy()
        raw["d"] = raw["datetime"].dt.date
        raw["t"] = raw["datetime"].dt.time
        target_t = pd.Timestamp("09:30").time() if entry_lag_minutes == 15 \
            else (pd.Timestamp("09:15") + pd.Timedelta(minutes=entry_lag_minutes)).time()
        sub = raw[raw["t"] == target_t].set_index("d")["open"]
        m1_open_0930 = sub

    trades = []
    n = len(close)
    in_pos = False
    entry_i = entry_px = qty = None
    for i in range(1, n):
        was_open = in_pos  # snapshot BEFORE exit processing: a position that
        # exits today must not be allowed to re-enter today (no same-day
        # exit+re-entry), matching the spec's stated bookkeeping rule.
        if in_pos:
            if i > entry_i:  # exit not eligible on the entry day itself
                direction = 1
                stop_px = entry_px * (1 - STOP / 100.0)
                target_px = entry_px * (1 + TARGET / 100.0)
                stop_hit = low[i] <= stop_px
                target_hit = high[i] >= target_px
                exit_raw = None
                hit_kind = None
                if stop_hit and target_hit:
                    hit_kind = tiebreak  # 'stop_first' or 'target_first'
                elif stop_hit:
                    hit_kind = "stop_first"
                elif target_hit:
                    hit_kind = "target_first"

                if hit_kind == "stop_first":
                    gapped = open_[i] <= stop_px
                    exit_raw = open_[i] if gapped else stop_px
                elif hit_kind == "target_first":
                    gapped = open_[i] >= target_px
                    exit_raw = open_[i] if gapped else target_px
                elif (i - entry_i + 1) >= TS:
                    exit_raw = close[i]

                if exit_raw is not None:
                    exit_fill = exit_raw * (1 - slip)
                    buy_val = entry_px * qty
                    sell_val = exit_fill * qty
                    gross = (exit_fill - entry_px) * qty
                    cost = futures_rt(buy_val, sell_val)
                    trades.append({
                        "symbol": sym, "entry_date": str(dates[entry_i]),
                        "exit_date": str(dates[i]), "entry_px": entry_px,
                        "exit_px": exit_fill, "qty": qty,
                        "gross": gross, "costs": cost, "net": gross - cost,
                    })
                    in_pos = False

        if not was_open and signal[i - 1]:
            if min_entry_date is not None and str(dates[i]) < min_entry_date:
                continue
            if entry_lag_minutes:
                d_i = dates[i]
                if d_i not in m1_open_0930.index:
                    continue
                raw_open = float(m1_open_0930.loc[d_i])
            else:
                raw_open = open_[i]
            fill = raw_open * (1 + slip)
            q = int(NOTIONAL // fill)
            if q > 0:
                in_pos = True
                entry_i = i
                entry_px = fill
                qty = q
    return trades


def run(slip=0.0003, entry_lag_minutes=0, tiebreak="stop_first",
        exclude_syms=None, min_entry_dates=None, syms=None):
    syms = syms if syms is not None else universe("liquid50")
    exclude_syms = exclude_syms or set()
    min_entry_dates = min_entry_dates or {}
    all_trades = []
    for sym in syms:
        if sym in exclude_syms:
            continue
        try:
            trs = simulate_symbol(sym, slip=slip, entry_lag_minutes=entry_lag_minutes,
                                   tiebreak=tiebreak,
                                   min_entry_date=min_entry_dates.get(sym))
        except FileNotFoundError:
            continue
        all_trades.extend(trs)
    return pd.DataFrame(all_trades)


def block(t):
    if len(t) == 0:
        return {"trades": 0}
    net = t["net"]
    bps = 1e4 * net / (t["entry_px"] * t["qty"])
    return {
        "trades": int(len(t)),
        "win_rate_pct": round(100 * float((net > 0).mean()), 1),
        "avg_net_bps": round(float(bps.mean()), 2),
        "profit_factor": round(float(net[net > 0].sum() / -net[net <= 0].sum()), 3)
        if (net <= 0).any() else None,
        "total_net": round(float(net.sum())),
    }


def report(t, label):
    print(f"\n=== {label} ===")
    isb = block(t[t["entry_date"] < IS_END])
    oob = block(t[(t["entry_date"] >= IS_END) & (t["entry_date"] < OOS_END)])
    print("  IS :", isb)
    print("  OOS:", oob)
    print("  ALL:", block(t))
    per_year = {}
    for y, g in t.groupby(t["entry_date"].str[:4]):
        per_year[y] = block(g)
    for y, b in sorted(per_year.items()):
        print(f"  {y}: {b}")
    return isb, oob


if __name__ == "__main__":
    print("Baseline (own implementation, 09:15 daily open, 3bp slip, stop-first tie):")
    t0 = run()
    report(t0, "BASELINE")

    print("\n\nPart C pokes:")

    t1 = run(entry_lag_minutes=15)  # 09:30 open instead of 09:15
    report(t1, "C1: entry at day+1 09:30 1m open (auction sensitivity)")

    t2 = run(slip=0.0005)
    report(t2, "C2: slip 5bp/side")

    late_fno = {"JIOFIN", "BSE", "PAYTM"}
    t3 = run(exclude_syms=late_fno)
    report(t3, "C3: exclude late-F&O-listing liquid50 symbols (JIOFIN/BSE/PAYTM)")

    t4 = run(tiebreak="target_first")
    report(t4, "C4: target-first (instead of stop-first) same-day tiebreak")

    # Precise survivorship: use each symbol's actual futures-listing date as a
    # floor on entry eligibility, rather than dropping the whole symbol.
    fut_oi = pd.read_csv(HERE / "data" / "fut_oi.csv", parse_dates=["date"])
    first_listed = fut_oi.groupby("symbol")["date"].min()
    min_dates = {s: str(first_listed[s].date()) for s in universe("liquid50")
                 if s in first_listed.index}
    t5 = run(min_entry_dates=min_dates)
    report(t5, "C3b: entries gated by each symbol's actual futures-listing date")

    print("\nDone.")
