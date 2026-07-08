"""Backtest the Supertrend flip system (ATR 10, mult 3, hl2) on the 1m archive.

Signals are identical to the live feed (alert-system supertrend): a BUY when
the trend flips up on a *closed* candle, SELL when it flips down. Two variants:

  eod  — intraday cash equity: enter at the flip candle close (entries only
         before --cutoff, never on the day's last bar), exit at the opposite
         flip or square off at the day's last candle. Long and short.
  flip — flip-to-flip reference (holds overnight until the opposite flip).
         Uses the same intraday cost model, so treat it as signal quality,
         not a tradeable CNC result (delivery STT/DP charges would differ).

Costs per trade: adverse slippage (--slip per side) on top of an Indian
intraday-equity charge model (brokerage min(15, 0.05%)/order, STT 0.025% on
sell, exchange txn 0.00297%, SEBI, stamp 0.003% on buy, 18% GST).

Usage:  python supertrend_backtest.py [--tf 15] [--symbols RELIANCE,TCS]
Writes: results/supertrend_trades_<tf>m.csv.gz + supertrend_summary_<tf>m.json
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "alert-system"))
from indicators import supertrend  # noqa: E402

DATA_DIR = HERE / "data" / "1m"
OUT_DIR = HERE / "results"

ST_LENGTH, ST_MULT, ST_SRC = 10, 3.0, "hl2"
WARMUP = 3 * ST_LENGTH


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def charges(buy_val, sell_val):
    """Intraday equity round-trip statutory + brokerage charges (INR)."""
    brok = min(15.0, 0.0005 * buy_val) + min(15.0, 0.0005 * sell_val)
    stt = 0.00025 * sell_val
    txn = 0.0000297 * (buy_val + sell_val)
    sebi = 0.000001 * (buy_val + sell_val)
    stamp = 0.00003 * buy_val
    gst = 0.18 * (brok + txn + sebi)
    return brok + stt + txn + sebi + stamp + gst


def load_15m(path, tf):
    df = pd.read_csv(path)
    df["datetime"] = pd.to_datetime(df["datetime"])
    g = df.set_index("datetime").resample(f"{tf}min", label="left", closed="left")
    out = pd.DataFrame({
        "open": g["open"].first(), "high": g["high"].max(),
        "low": g["low"].min(), "close": g["close"].last(),
        "volume": g["volume"].sum(),
    }).dropna(subset=["close"]).reset_index()
    t = out["datetime"].dt.time
    keep = (t >= pd.Timestamp("09:15").time()) & (t <= pd.Timestamp("15:25").time())
    return out[keep].reset_index(drop=True)


def make_trade(sym, variant, side, ei, xi, df, qty_notional, slip, reason):
    e_close = float(df["close"].iloc[ei])
    x_close = float(df["close"].iloc[xi])
    if side == "LONG":
        entry = e_close * (1 + slip)
        exit_ = x_close * (1 - slip)
    else:
        entry = e_close * (1 - slip)
        exit_ = x_close * (1 + slip)
    qty = int(qty_notional // entry)
    if qty <= 0:
        return None
    buy_px, sell_px = (entry, exit_) if side == "LONG" else (exit_, entry)
    gross = (sell_px - buy_px) * qty
    cost = charges(buy_px * qty, sell_px * qty)
    net = gross - cost
    return {
        "symbol": sym, "variant": variant, "side": side,
        "entry_time": df["datetime"].iloc[ei], "exit_time": df["datetime"].iloc[xi],
        "entry": round(entry, 2), "exit": round(exit_, 2), "qty": qty,
        "gross": round(gross, 2), "costs": round(cost, 2), "net": round(net, 2),
        "net_pct": round(100 * net / (entry * qty), 4),
        "bars": xi - ei, "reason": reason,
    }


def simulate(sym, df, notional, cutoff, slip):
    """Run both variants over one symbol's candles. Returns list of trades."""
    _st, direction = supertrend(df, ST_LENGTH, ST_MULT, ST_SRC)
    d = direction.to_numpy()
    n = len(df)
    dates = df["datetime"].dt.date.to_numpy()
    times = df["datetime"].dt.time.to_numpy()
    cutoff_t = pd.Timestamp(cutoff).time()
    last_of_day = np.zeros(n, dtype=bool)
    last_of_day[:-1] = dates[:-1] != dates[1:]
    last_of_day[-1] = True

    flips = [i for i in range(max(WARMUP, 1), n) if d[i] != d[i - 1]]
    trades = []

    # ---- eod variant: intraday only -------------------------------------
    pos = None                      # (side, entry_idx)
    fset = set(flips)
    for i in range(max(WARMUP, 1), n):
        flip = i in fset
        if pos:
            side, ei = pos
            opposite = flip and ((side == "LONG" and d[i] == 1) or
                                 (side == "SHORT" and d[i] == -1))
            if opposite or last_of_day[i]:
                t = make_trade(sym, "eod", side, ei, i, df, notional, slip,
                               "flip" if opposite else "eod")
                if t:
                    trades.append(t)
                pos = None
        if flip and pos is None and not last_of_day[i] and times[i] <= cutoff_t:
            pos = ("LONG" if d[i] == -1 else "SHORT", i)

    # ---- flip variant: flip-to-flip, overnight allowed -------------------
    for a, b in zip(flips, flips[1:]):
        side = "LONG" if d[a] == -1 else "SHORT"
        t = make_trade(sym, "flip", side, a, b, df, notional, slip, "flip")
        if t:
            trades.append(t)
    return trades


def summarize(tr):
    if tr.empty:
        return {"trades": 0}
    wins = tr[tr["net"] > 0]
    losses = tr[tr["net"] <= 0]
    eq = tr.sort_values("exit_time")["net"].cumsum()
    dd = float((eq.cummax() - eq).max())
    return {
        "trades": len(tr),
        "win_rate_pct": round(100 * len(wins) / len(tr), 1),
        "profit_factor": round(wins["net"].sum() / max(1e-9, -losses["net"].sum()), 2),
        "avg_net_per_trade": round(tr["net"].mean(), 1),
        "avg_net_pct": round(tr["net_pct"].mean(), 4),
        "median_net_pct": round(tr["net_pct"].median(), 4),
        "total_net": round(tr["net"].sum()),
        "total_costs": round(tr["costs"].sum()),
        "total_gross": round(tr["gross"].sum()),
        "max_drawdown": round(-dd),
        "avg_bars_held": round(tr["bars"].mean(), 1),
        "long_trades": int((tr["side"] == "LONG").sum()),
        "short_trades": int((tr["side"] == "SHORT").sum()),
        "long_net": round(tr[tr["side"] == "LONG"]["net"].sum()),
        "short_net": round(tr[tr["side"] == "SHORT"]["net"].sum()),
        "by_year_net": {str(y): round(g["net"].sum())
                        for y, g in tr.groupby(tr["exit_time"].dt.year)},
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tf", type=int, default=15)
    ap.add_argument("--notional", type=float, default=100000)
    ap.add_argument("--cutoff", default="14:30")
    ap.add_argument("--slip", type=float, default=0.0002)
    ap.add_argument("--symbols", default="", help="comma list; empty = all")
    args = ap.parse_args()

    files = sorted(DATA_DIR.glob("*.csv.gz"))
    if args.symbols:
        want = {s.strip().upper() for s in args.symbols.split(",")}
        files = [f for f in files if f.name.replace(".csv.gz", "").upper() in want]
    log(f"supertrend backtest: {len(files)} symbols, tf={args.tf}m, "
        f"ST({ST_LENGTH},{ST_MULT},{ST_SRC}), notional={args.notional:.0f}, "
        f"cutoff={args.cutoff}, slip={args.slip}")

    all_trades = []
    for k, f in enumerate(files, 1):
        sym = f.name.replace(".csv.gz", "")
        try:
            df = load_15m(f, args.tf)
            if len(df) < WARMUP * 3:
                log(f"  {sym}: only {len(df)} bars, skipped")
                continue
            all_trades += simulate(sym, df, args.notional, args.cutoff, args.slip)
        except Exception as e:
            log(f"  {sym}: FAILED {e}")
        if k % 20 == 0:
            log(f"  {k}/{len(files)} symbols done ({len(all_trades)} trades so far)")

    tr = pd.DataFrame(all_trades)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    trades_path = OUT_DIR / f"supertrend_trades_{args.tf}m.csv.gz"
    tr.to_csv(trades_path, index=False)

    summary = {
        "strategy": f"supertrend({ST_LENGTH},{ST_MULT},{ST_SRC}) flip",
        "timeframe": f"{args.tf}m",
        "config": vars(args),
        "symbols": len(files),
        "period": [str(tr["entry_time"].min()), str(tr["exit_time"].max())] if not tr.empty else [],
        "variants": {v: summarize(tr[tr["variant"] == v]) for v in ("eod", "flip")},
    }
    if not tr.empty:
        eod = tr[tr["variant"] == "eod"]
        by_sym = eod.groupby("symbol")["net"].sum().sort_values()
        summary["best_symbols_eod"] = {s: round(v) for s, v in by_sym.tail(10)[::-1].items()}
        summary["worst_symbols_eod"] = {s: round(v) for s, v in by_sym.head(10).items()}

    sum_path = OUT_DIR / f"supertrend_summary_{args.tf}m.json"
    sum_path.write_text(json.dumps(summary, indent=1))
    log(f"wrote {trades_path.name} ({len(tr)} trades) and {sum_path.name}")
    print(json.dumps(summary["variants"], indent=1))


if __name__ == "__main__":
    main()
