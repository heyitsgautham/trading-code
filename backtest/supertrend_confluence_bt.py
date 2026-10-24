"""2026-only backtest: long-only Supertrend flip-to-flip with a VWAP+volume
entry filter — exactly the live /supertrend "confirmed BUY" logic.

ENTRY (all 3 required):
  1. Supertrend(10,3,hl2) flips to uptrend on a closed candle          (trend)
  2. close > session VWAP at the flip bar                              (location)
  3. flip-bar volume >= its trailing 20-bar average                    (participation)
EXIT: the next Supertrend flip to downtrend ("exit the long" — bare flip).
Long only, one position at a time, holds until the opposite flip (overnight ok).

Evaluated on 2026 TRADES ONLY. Indicators are seeded on a 2025-Q4 lead-in so the
Supertrend / volume-average are fully warmed at the year start; every counted
trade is ENTERED in 2026 (and therefore also exits in 2026).

Also runs a RAW baseline (enter on EVERY BUY flip, no filter) over the same
period so the filter's value is measurable. Entry is at the flip candle's close
(same convention as supertrend_backtest.py, applied identically to both arms, so
the comparison is clean). Two cost models per trade:
  intraday  — intraday-equity charges (optimistic; ~stock-futures execution proxy)
  delivery  — cash CNC charges: STT 0.1% BOTH sides (the realistic cost for a
              multi-hour/overnight hold, and the documented edge-killer)

Usage:  python supertrend_confluence_bt.py [--tf 15] [--symbols RELIANCE,TCS]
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
from indicators import session_vwap, supertrend  # noqa: E402

DATA_DIR = HERE / "data" / "1m"
OUT_DIR = HERE / "results"
ST_LENGTH, ST_MULT, ST_SRC = 10, 3.0, "hl2"
WARMUP = 3 * ST_LENGTH
VOL_LEN = 20
LEAD_IN = "2025-10-01"     # warm-up lead-in; no trade counted before TEST_YEAR
TEST_YEAR = 2026


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def charges_intraday(buy_val, sell_val):
    brok = min(15.0, 0.0005 * buy_val) + min(15.0, 0.0005 * sell_val)
    stt = 0.00025 * sell_val
    txn = 0.0000297 * (buy_val + sell_val)
    sebi = 0.000001 * (buy_val + sell_val)
    stamp = 0.00003 * buy_val
    gst = 0.18 * (brok + txn + sebi)
    return brok + stt + txn + sebi + stamp + gst


def charges_delivery(buy_val, sell_val):
    brok = 0.0                                   # discount-broker CNC = free
    stt = 0.001 * (buy_val + sell_val)           # 0.1% BOTH sides (delivery)
    txn = 0.0000297 * (buy_val + sell_val)
    sebi = 0.000001 * (buy_val + sell_val)
    stamp = 0.00015 * buy_val                    # 0.015% on buy (delivery)
    dp = 15.0                                    # DP charge on the sell leg
    gst = 0.18 * (brok + txn + sebi + dp)
    return brok + stt + txn + sebi + stamp + dp + gst


def load_tf(path, tf):
    df = pd.read_csv(path)
    df["datetime"] = pd.to_datetime(df["datetime"])
    df = df[df["datetime"] >= LEAD_IN]
    if df.empty:
        return df
    g = df.set_index("datetime").resample(f"{tf}min", label="left", closed="left")
    out = pd.DataFrame({
        "open": g["open"].first(), "high": g["high"].max(),
        "low": g["low"].min(), "close": g["close"].last(),
        "volume": g["volume"].sum(),
    }).dropna(subset=["close"]).reset_index()
    t = out["datetime"].dt.time
    keep = (t >= pd.Timestamp("09:15").time()) & (t <= pd.Timestamp("15:25").time())
    return out[keep].reset_index(drop=True)


def build_trade(sym, ei, xi, df, notional, slip):
    e_close = float(df["close"].iloc[ei])
    x_close = float(df["close"].iloc[xi])
    entry = e_close * (1 + slip)                 # long: pay up on entry
    exit_ = x_close * (1 - slip)                 #       give up on exit
    qty = int(notional // entry)
    if qty <= 0:
        return None
    buy_val, sell_val = entry * qty, exit_ * qty
    gross = sell_val - buy_val
    ci = charges_intraday(buy_val, sell_val)
    cd = charges_delivery(buy_val, sell_val)
    et, xt = df["datetime"].iloc[ei], df["datetime"].iloc[xi]
    return {
        "symbol": sym, "entry_time": et, "exit_time": xt,
        "entry": round(entry, 2), "exit": round(exit_, 2), "qty": qty,
        "gross": round(gross, 2),
        "net_intraday": round(gross - ci, 2), "net_delivery": round(gross - cd, 2),
        "pct_intraday": round(100 * (gross - ci) / buy_val, 4),
        "pct_delivery": round(100 * (gross - cd) / buy_val, 4),
        "gross_pct": round(100 * gross / buy_val, 4),
        "bars": xi - ei, "days": round((xt - et).total_seconds() / 86400, 2),
    }


def simulate(sym, df, notional, slip, use_filter):
    """Long-only flip-to-flip; optional VWAP+volume entry filter. 2026 entries."""
    _st, direction = supertrend(df, ST_LENGTH, ST_MULT, ST_SRC)
    d = direction.to_numpy()
    n = len(df)
    close = df["close"].to_numpy(dtype=float)
    vol = df["volume"].to_numpy(dtype=float)
    vwap = session_vwap(df).to_numpy()
    vol_avg = df["volume"].rolling(VOL_LEN).mean().shift(1).to_numpy()
    years = df["datetime"].dt.year.to_numpy()

    trades = []
    pos_i = None
    for i in range(max(WARMUP, 1), n):
        if d[i] == d[i - 1]:
            continue                              # not a flip
        if d[i] == -1:                            # flip UP -> potential BUY
            if pos_i is None:
                confirmed = (close[i] > vwap[i] and not np.isnan(vol_avg[i])
                             and vol[i] >= vol_avg[i])
                if (not use_filter) or confirmed:
                    pos_i = i
        else:                                     # flip DOWN -> exit the long
            if pos_i is not None:
                if years[pos_i] == TEST_YEAR:     # count only 2026 entries
                    t = build_trade(sym, pos_i, i, df, notional, slip)
                    if t:
                        trades.append(t)
                pos_i = None
    return trades


def summarize(tr, cost):
    """Summary for one cost model ('intraday' or 'delivery')."""
    if tr.empty:
        return {"trades": 0}
    net, pct = f"net_{cost}", f"pct_{cost}"
    wins = tr[tr[net] > 0]
    losses = tr[tr[net] <= 0]
    eq = tr.sort_values("exit_time")[net].cumsum()
    dd = float((eq.cummax() - eq).max())
    return {
        "trades": len(tr),
        "win_rate_pct": round(100 * len(wins) / len(tr), 1),
        "profit_factor": round(wins[net].sum() / max(1e-9, -losses[net].sum()), 2),
        "avg_net_pct": round(tr[pct].mean(), 4),
        "median_net_pct": round(tr[pct].median(), 4),
        "avg_net_per_trade": round(tr[net].mean(), 1),
        "total_net": round(tr[net].sum()),
        "avg_gross_pct": round(tr["gross_pct"].mean(), 4),
        "max_drawdown": round(-dd),
        "avg_hold_days": round(tr["days"].mean(), 2),
        "by_month_net": {str(m): round(g[net].sum())
                         for m, g in tr.groupby(tr["exit_time"].dt.month)},
    }


def run(files, tf, notional, slip, use_filter, label):
    all_tr = []
    for k, f in enumerate(files, 1):
        sym = f.name.replace(".csv.gz", "")
        try:
            df = load_tf(f, tf)
            if len(df) < WARMUP * 2:
                continue
            all_tr += simulate(sym, df, notional, slip, use_filter)
        except Exception as e:
            log(f"  {sym}: FAILED {e}")
        if k % 40 == 0:
            log(f"  [{label}] {k}/{len(files)} symbols ({len(all_tr)} trades)")
    tr = pd.DataFrame(all_tr)
    return tr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tf", type=int, default=15)
    ap.add_argument("--notional", type=float, default=100000)
    ap.add_argument("--slip", type=float, default=0.0002)
    ap.add_argument("--symbols", default="")
    args = ap.parse_args()

    files = sorted(DATA_DIR.glob("*.csv.gz"))
    if args.symbols:
        want = {s.strip().upper() for s in args.symbols.split(",")}
        files = [f for f in files if f.name.replace(".csv.gz", "").upper() in want]
    log(f"2026 long-only ST flip-to-flip | {len(files)} symbols, tf={args.tf}m, "
        f"notional={args.notional:.0f}, slip={args.slip}")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = {"timeframe": f"{args.tf}m", "period": "2026 entries only",
           "symbols": len(files), "config": vars(args), "arms": {}}

    for use_filter, name in [(True, "confirmed"), (False, "raw")]:
        log(f"--- running {name} arm ---")
        tr = run(files, args.tf, args.notional, args.slip, use_filter, name)
        tr.to_csv(OUT_DIR / f"st_conf2026_{name}_{args.tf}m.csv.gz", index=False)
        out["arms"][name] = {
            "intraday": summarize(tr, "intraday"),
            "delivery": summarize(tr, "delivery"),
        }
        log(f"  {name}: {len(tr)} trades")

    (OUT_DIR / f"st_conf2026_summary_{args.tf}m.json").write_text(json.dumps(out, indent=1))

    # ---- readable console report ----------------------------------------
    def line(name, cost):
        s = out["arms"][name][cost]
        if not s.get("trades"):
            return f"{name:>9} {cost:>8} | no trades"
        return (f"{name:>9} {cost:>8} | n={s['trades']:>5}  win={s['win_rate_pct']:>4}%  "
                f"PF={s['profit_factor']:>4}  avg={s['avg_net_pct']:>+7.3f}%  "
                f"gross={s['avg_gross_pct']:>+6.3f}%  Rs/tr={s['avg_net_per_trade']:>+7.0f}  "
                f"total=Rs{s['total_net']:>+12,}  DD=Rs{s['max_drawdown']:>+12,}  "
                f"hold={s['avg_hold_days']:.1f}d")

    print("\n" + "=" * 122)
    print(f"  2026 LONG-ONLY SUPERTREND FLIP-TO-FLIP  |  {args.tf}m  |  {len(files)} F&O stocks"
          f"  |  Rs{args.notional:,.0f}/trade  |  slip {args.slip*1e4:.0f}bp/side")
    print("=" * 122)
    for name in ("confirmed", "raw"):
        for cost in ("intraday", "delivery"):
            print("  " + line(name, cost))
        print("-" * 122)
    print("\n  monthly net (confirmed / delivery):",
          out["arms"]["confirmed"]["delivery"].get("by_month_net", {}))
    print("  monthly net (raw / delivery)      :",
          out["arms"]["raw"]["delivery"].get("by_month_net", {}))
    print()


if __name__ == "__main__":
    main()
