#!/usr/bin/env python3
"""The same 4-condition confluence on DAILY candles = a swing strategy.

Same indicator code (components/build_signals from backtest.py -> alert-system
indicators.py), same walk-forward honesty (tune < 2025-01-01, judge after), but
a swing simulator instead of the intraday one:

  - signal on day t's close -> enter at day t+1's OPEN (--entry open, default,
    zero lookahead) or at day t's own close (--entry close, executable with an
    MOC order ~15:28 but the bar isn't quite closed - small lookahead, flagged)
  - LONG-ONLY by default (cash can't short overnight)
  - exits: flip (opposite signal -> next open) | ndayN (close of Nth day after
    entry) | sl_tp % | trail % - all with a --max-hold cap (default 20 days)
  - DELIVERY cost model: STT 0.1% both sides (the killer), stamp 0.015% buy,
    NSE txn + SEBI + 18% GST, DP fee Rs.16 on sell, brokerage Rs.15/order,
    slippage 2 bps/side in the fill

Note: on daily bars the VWAP condition degenerates to "close above the day's
typical price (H+L+C)/3" - a strong-close filter. Same code, different meaning.

Run:  python swing.py                # full universe, walk-forward grid
      python swing.py --limit 20     # smoke test
"""
import argparse
import json
import time

import pandas as pd

from backtest import DATA_DIR, RESULTS_DIR, build_signals, components, load_1m, summarize

IS_END = "2025-01-01"
NOTIONAL = 100_000
WARMUP_BARS = 60            # trading days for EMA(26)+signal(9) etc. to settle

# ---- delivery cost model (per fill) -----------------------------------------
BROKERAGE = 15.0
STT_DLV = 0.001             # 0.1% BOTH sides for delivery
EXCH_TXN = 0.0000297
SEBI_FEE = 0.000001
STAMP_BUY = 0.00015         # 0.015% buy side (delivery)
GST_RATE = 0.18
DP_SELL = 16.0              # flat DP charge on sell
SLIP = 0.0002


def dlv_costs(value, is_buy):
    txn = value * (EXCH_TXN + SEBI_FEE)
    stt = value * STT_DLV
    stamp = value * STAMP_BUY if is_buy else 0.0
    dp = 0.0 if is_buy else DP_SELL
    return BROKERAGE + txn + stt + stamp + dp + GST_RATE * (BROKERAGE + txn)


def resample_daily(df1m):
    g = df1m.set_index("datetime").resample("1D")
    out = pd.DataFrame({
        "open": g["open"].first(), "high": g["high"].max(),
        "low": g["low"].min(), "close": g["close"].last(),
        "volume": g["volume"].sum(),
    }).dropna(subset=["close"]).reset_index()
    return out


def simulate_swing(sym, df, variant, p):
    o = df["open"].to_numpy()
    h = df["high"].to_numpy()
    lo = df["low"].to_numpy()
    c = df["close"].to_numpy()
    sig = df["signal"].to_numpy()
    esig = df["esig"].to_numpy()
    dt = df["datetime"].dt.strftime("%Y-%m-%d").to_numpy()
    n = len(df)
    nday = int(variant[4:]) if variant.startswith("nday") else 0
    trades, pos = [], None

    def close_out(i, px, reason):
        nonlocal pos
        d, qty, epx = pos["dir"], pos["qty"], pos["px"]
        xpx = px * (1 - d * SLIP)
        gross = d * (xpx - epx) * qty
        costs = pos["ecost"] + dlv_costs(xpx * qty, is_buy=(d < 0))
        trades.append({"symbol": sym, "variant": variant,
                       "dir": "LONG" if d > 0 else "SHORT",
                       "entry_time": pos["t"], "exit_time": dt[i],
                       "entry_px": round(epx, 2), "exit_px": round(xpx, 2),
                       "qty": qty, "gross": round(gross, 2),
                       "costs": round(costs, 2), "net": round(gross - costs, 2),
                       "days_held": i - pos["i"], "exit_reason": reason})
        pos = None

    for i in range(1, n):
        if pos is not None:
            d, held = pos["dir"], i - pos["i"]
            if pos.get("flip"):
                close_out(i, o[i], "flip")
            elif nday and held >= nday:
                close_out(i, c[i], f"nday{nday}")
            elif variant == "sl_tp":
                # a daily bar that opens through a level fills at that open
                stop = pos["px"] * (1 - d * p["sl"])
                tgt = pos["px"] * (1 + d * p["tp"])
                if (d > 0 and lo[i] <= stop) or (d < 0 and h[i] >= stop):
                    gap = (o[i] <= stop) if d > 0 else (o[i] >= stop)
                    close_out(i, o[i] if gap else stop, "stop")
                elif (d > 0 and h[i] >= tgt) or (d < 0 and lo[i] <= tgt):
                    gap = (o[i] >= tgt) if d > 0 else (o[i] <= tgt)
                    close_out(i, o[i] if gap else tgt, "target")
            elif variant == "trail":
                prev_stop = pos["best"] * (1 - d * p["trail"])
                if (d > 0 and o[i] <= prev_stop) or (d < 0 and o[i] >= prev_stop):
                    close_out(i, o[i], "trail")  # opened through yesterday's stop
                else:
                    pos["best"] = max(pos["best"], h[i]) if d > 0 else min(pos["best"], lo[i])
                    stop = pos["best"] * (1 - d * p["trail"])
                    if (d > 0 and lo[i] <= stop) or (d < 0 and h[i] >= stop):
                        close_out(i, stop, "trail")
            if pos is not None and i - pos["i"] >= p["max_hold"]:
                close_out(i, c[i], "max_hold")
            elif pos is not None and variant == "flip" and sig[i] == -d:
                pos["flip"] = True
        if pos is None:
            src = i - 1 if p["entry"] == "open" else i     # signal bar
            if esig[src] != 0:
                d = int(esig[src])
                epx = (o[i] if p["entry"] == "open" else c[i]) * (1 + d * SLIP)
                qty = int(NOTIONAL // epx)
                if qty > 0:
                    pos = {"dir": d, "px": epx, "qty": qty, "t": dt[i], "i": i,
                           "best": epx, "ecost": dlv_costs(epx * qty, is_buy=(d > 0))}
    if pos is not None:
        close_out(n - 1, c[n - 1], "data_end")
    return trades


ENTRIES = [
    {"name": "all", "fresh": False, "vol_mult": 1.0},
    {"name": "fresh", "fresh": True, "vol_mult": 1.0},
    {"name": "fresh_vm1.5", "fresh": True, "vol_mult": 1.5},
    {"name": "fresh_vm2.0", "fresh": True, "vol_mult": 2.0},
]
EXITS = ["flip", "nday1", "nday3", "nday5", "nday10",
         ("sl_tp", 0.02, 0.04), ("sl_tp", 0.03, 0.06), ("trail", 0.03), ("trail", 0.05)]


def xname(x):
    if isinstance(x, str):
        return x
    return f"{x[0]} {x[1] * 100:.0f}/{x[2] * 100:.0f}%" if x[0] == "sl_tp" \
        else f"trail {x[1] * 100:.0f}%"


def run(syms, direction, entry_mode, max_hold, date_from, date_to, keep=False):
    out = {f"{e['name']} | {xname(x)}": [] for e in ENTRIES for x in EXITS}
    t0 = time.time()
    for k, sym in enumerate(syms, 1):
        try:
            cdf = components(resample_daily(load_1m(sym)))
        except Exception as err:
            print(f"  {sym}: SKIP ({err})", flush=True)
            continue
        cdf = cdf.iloc[WARMUP_BARS:].reset_index(drop=True)
        mask = pd.Series(True, index=cdf.index)
        if date_from:
            mask &= cdf["datetime"] >= pd.Timestamp(date_from)
        if date_to:
            mask &= cdf["datetime"] < pd.Timestamp(date_to)
        base = cdf[mask].reset_index(drop=True)
        for e in ENTRIES:
            sdf = build_signals(base.copy(), vol_mult=e["vol_mult"],
                                fresh_only=e["fresh"], direction=direction)
            for x in EXITS:
                variant = x if isinstance(x, str) else x[0]
                p = {"entry": entry_mode, "max_hold": max_hold,
                     "sl": x[1] if not isinstance(x, str) and x[0] == "sl_tp" else 0.02,
                     "tp": x[2] if not isinstance(x, str) and x[0] == "sl_tp" else 0.04,
                     "trail": x[1] if not isinstance(x, str) and x[0] == "trail" else 0.03}
                out[f"{e['name']} | {xname(x)}"].extend(
                    simulate_swing(sym, sdf, variant, p))
        if k % 50 == 0 or k == len(syms):
            print(f"  ({k}/{len(syms)}) {sym}  {time.time() - t0:.0f}s", flush=True)
    return out


def table(title, stats, keys=None):
    print(f"\n--- {title} ---")
    cols = ["trades", "win_rate_pct", "profit_factor", "avg_net_per_trade",
            "tstat", "total_net", "total_gross", "total_costs"]
    print(f"{'config':28} " + " ".join(f"{c[:12]:>12}" for c in cols))
    for k in (keys or stats):
        s = stats[k]
        print(f"{k:28} " + " ".join(f"{str(s.get(c, '-')):>12}" for c in cols))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--direction", default="long", choices=["long", "short", "both"])
    ap.add_argument("--entry", default="open", choices=["open", "close"])
    ap.add_argument("--max-hold", type=int, default=20)
    ap.add_argument("--top", type=int, default=5)
    a = ap.parse_args()
    syms = sorted(f.name[:-7] for f in DATA_DIR.glob("*.csv.gz"))
    if a.limit:
        syms = syms[:a.limit]
    print(f"swing universe: {len(syms)} symbols | 1D bars | {a.direction}-only | "
          f"entry={a.entry} | IS < {IS_END} <= OOS", flush=True)

    print("\n=== IS (tuning) ===", flush=True)
    is_tr = run(syms, a.direction, a.entry, a.max_hold, None, IS_END)
    is_stats = {k: summarize(pd.DataFrame(v) if v else None, NOTIONAL)
                for k, v in is_tr.items()}
    ranked = sorted(((s["tstat"], k) for k, s in is_stats.items()
                     if s.get("trades", 0) >= 150 and "tstat" in s), reverse=True)
    table("Swing 1D IS — ranked by t-stat", is_stats, [k for _, k in ranked[:14]])

    print("\n=== OOS (verdict) ===", flush=True)
    oos_tr = run(syms, a.direction, a.entry, a.max_hold, IS_END, None, keep=True)
    keep_keys = [k for _, k in ranked[:a.top]] + ["all | flip"]
    oos_stats = {k: summarize(pd.DataFrame(oos_tr[k]) if oos_tr[k] else None, NOTIONAL)
                 for k in keep_keys}
    table("Swing 1D OOS — the honest numbers", oos_stats, keep_keys)
    for k in keep_keys[:a.top]:
        if oos_tr[k]:
            safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in k)
            pd.DataFrame(oos_tr[k]).to_csv(RESULTS_DIR / f"swing_oos_{safe}.csv.gz",
                                           index=False, compression="gzip")

    report = {"universe": len(syms), "is_end": IS_END, "direction": a.direction,
              "entry": a.entry, "max_hold": a.max_hold,
              "is_stats": is_stats, "oos_stats": oos_stats}
    out = RESULTS_DIR / f"swing_report_{a.direction}_{a.entry}.json"
    out.write_text(json.dumps(report, indent=1))
    print(f"\nreport: {out}", flush=True)


if __name__ == "__main__":
    main()
