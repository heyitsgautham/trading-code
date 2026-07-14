"""ORB + VWAP + RSI intraday breakout — backtest of indicators/orb-vwap-rsi.pine.

Faithful NSE port of the Pine INDICATOR (which has no position sizing, so exit
conventions are chosen here). Order-flow filter is ES/NAS100-only in the Pine =>
OFF on NSE. See RESEARCH-LOG cross-cutting lessons #1/#5: intraday has no edge in
any family tested — this is measured, not assumed.

Pine -> NSE adaptation (documented in the run report):
  - ORB window 09:15-09:30 IST (Pine 0930-0945 is the US cash open).
  - Single timeframe (default 5m): bias RSI(14) + entry RSI(9) both on the run TF
    (Pine uses 5m bias / 1m entry via request.security — simplified to one TF).
  - session VWAP (daily reset), retest required, one signal/direction/day.
  - SL = opposite ORB (dynamic per trade); TP = entry +/- risk*R.
  - Entry fills at the NEXT bar open (house rule 6, no repaint).

Reuses engine loader/costs/metrics. Not a registry strategy (dynamic per-trade
stop can't be expressed in the YAML sl_tp schema); saves a report.json under
results/ and prints a table.

Usage: python3.11 orb_bt.py [--universe liquid50] [--tf 5] [--slip-bp 3]
"""
import argparse
import json
from datetime import time as dtime
from pathlib import Path

import numpy as np
import pandas as pd

from engine import metrics
from engine.costs import intraday_equity_fill
from engine.data import DATA_DIR, RESULTS_DIR, load_1m, resample, universe

IDX_1M_DIR = DATA_DIR.parent / "idx_1m"          # data/idx_1m/<NAME>.parquet

ORB_START = dtime(9, 15)
ORB_END = dtime(9, 30)          # ORB = bars with start-time in [09:15, 09:30)
SQUAREOFF = dtime(15, 15)
NOTIONAL = 100_000


def rsi(close, n):
    """Wilder RSI (RMA smoothing), matching Pine ta.rsi closely enough."""
    d = close.diff()
    up = d.clip(lower=0)
    dn = -d.clip(upper=0)
    ru = up.ewm(alpha=1 / n, adjust=False).mean()
    rd = dn.ewm(alpha=1 / n, adjust=False).mean()
    rs = ru / rd
    return (100 - 100 / (1 + rs)).to_numpy()


def session_vwap(df):
    tp = (df["high"] + df["low"] + df["close"]) / 3.0
    grp = df["datetime"].dt.date
    pv = (tp * df["volume"]).groupby(grp).cumsum()
    vv = df["volume"].groupby(grp).cumsum()
    return (pv / vv).to_numpy()


def load_index_1m(name):
    """idx_1m parquet: epoch 'timestamp' (IST = utc-naive + 5:30), no reliable
    spot volume pre-2025. Returns engine-shaped df (datetime + ohlcv)."""
    df = pd.read_parquet(IDX_1M_DIR / f"{name}.parquet")
    df["datetime"] = pd.to_datetime(df["timestamp"], unit="s") + pd.Timedelta("5:30:00")
    return df[["datetime", "open", "high", "low", "close", "volume"]] \
        .sort_values("datetime").reset_index(drop=True)


def prep(sym, tf, index=False, use_vwap=True):
    raw = load_index_1m(sym) if index else \
        load_1m(sym, ca_adjust=True, muhurat_filter=True, cache=True)
    df = resample(raw, tf, session_filter=True)
    df["vwap"] = session_vwap(df) if use_vwap else np.nan
    df["bias_rsi"] = rsi(df["close"], 14)
    df["entry_rsi"] = rsi(df["close"], 9)
    return df


def run_symbol(sym, df, side, tp_r, eod, slip, use_vwap=True):
    """One symbol, one config. tp_r: R-multiple target (ignored if eod=True).
    eod=True -> SL-only, ride to 15:15. Returns list of trade dicts."""
    trades = []
    for _, day in df.groupby(df["datetime"].dt.date, sort=False):
        o = day["open"].to_numpy()
        h = day["high"].to_numpy()
        lo = day["low"].to_numpy()
        c = day["close"].to_numpy()
        vw = day["vwap"].to_numpy()
        brsi = day["bias_rsi"].to_numpy()
        ersi = day["entry_rsi"].to_numpy()
        dt = day["datetime"].to_numpy()
        bt = day["datetime"].dt.time.to_numpy()
        n = len(day)
        if n < 4:
            continue

        # ORB from the opening window
        orb_mask = np.array([ORB_START <= t < ORB_END for t in bt])
        if not orb_mask.any():
            continue
        orb_hi = h[orb_mask].max()
        orb_lo = lo[orb_mask].min()
        if not np.isfinite(orb_hi) or orb_hi <= orb_lo:
            continue
        sq = next((i for i in range(n) if bt[i] >= SQUAREOFF), n - 1)

        armed = False
        triggered = False
        pos = None            # {dir, px, qty, stop, tgt, t, ecost}

        def close_out(i, px, reason):
            nonlocal pos
            d, qty, epx = pos["dir"], pos["qty"], pos["px"]
            xpx = px * (1 - d * slip)
            gross = d * (xpx - epx) * qty
            cost = pos["ecost"] + intraday_equity_fill(xpx * qty, is_buy=(d < 0))
            trades.append({
                "symbol": sym, "dir": "LONG" if d > 0 else "SHORT",
                "entry_time": str(pos["t"]), "exit_time": str(dt[i]),
                "entry_px": epx, "exit_px": xpx, "qty": qty,
                "gross": gross, "costs": cost, "net": gross - cost,
                "exit_reason": reason,
            })
            pos = None

        for i in range(n):
            locked = bt[i] >= ORB_END
            # manage open position at bar i
            if pos is not None:
                d = pos["dir"]
                if i >= sq:
                    close_out(i, o[i], "squareoff")
                else:
                    hit_stop = (lo[i] <= pos["stop"]) if d > 0 else (h[i] >= pos["stop"])
                    hit_tgt = pos["tgt"] is not None and (
                        (h[i] >= pos["tgt"]) if d > 0 else (lo[i] <= pos["tgt"]))
                    if hit_stop:
                        close_out(i, pos["stop"], "stop")       # both -> stop first
                    elif hit_tgt:
                        close_out(i, pos["tgt"], "target")

            # entry from previous bar's confirmed signal, at this bar's open
            if pos is None and i > 0 and not triggered and i < sq:
                pi = i - 1
                if bt[pi] >= ORB_END:
                    prev_c = c[pi - 1] if pi > 0 else c[pi]
                    long_break = c[pi] > orb_hi and prev_c <= orb_hi
                    short_break = c[pi] < orb_lo and prev_c >= orb_lo
                    long_ok = brsi[pi] > 50 and (not use_vwap or c[pi] > vw[pi])
                    short_ok = brsi[pi] < 50 and (not use_vwap or c[pi] < vw[pi])
                    if long_break and long_ok:
                        armed = "long"
                    elif short_break and short_ok:
                        armed = "short"
                    # retest + entry-RSI confirm on the signal bar pi
                    long_sig = (armed == "long" and lo[pi] <= orb_hi and c[pi] > orb_hi
                                and long_ok and ersi[pi] > 50)
                    short_sig = (armed == "short" and h[pi] >= orb_lo and c[pi] < orb_lo
                                 and short_ok and ersi[pi] < 50)
                    d = 0
                    if side == "long" and long_sig:
                        d = 1
                    elif side == "short" and short_sig:
                        d = -1
                    if d != 0:
                        stop = orb_lo if d > 0 else orb_hi
                        risk = (o[i] - stop) if d > 0 else (stop - o[i])
                        if risk > 0:
                            epx = o[i] * (1 + d * slip)
                            qty = int(NOTIONAL // epx)
                            if qty > 0:
                                tgt = None if eod else epx + d * risk * tp_r
                                pos = {"dir": d, "px": epx, "qty": qty, "stop": stop,
                                       "tgt": tgt, "t": dt[i],
                                       "ecost": intraday_equity_fill(epx * qty, is_buy=(d > 0))}
                                triggered = True
        if pos is not None:
            close_out(n - 1, c[n - 1], "eod_close")
    return trades


CONFIGS = [
    ("long", 1.0, False, "long_tp1"),
    ("long", 2.0, False, "long_tp2"),
    ("long", 3.0, False, "long_tp3"),
    ("long", None, True, "long_eod"),
    ("short", 1.0, False, "short_tp1"),
    ("short", 2.0, False, "short_tp2"),
    ("short", 3.0, False, "short_tp3"),
    ("short", None, True, "short_eod"),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--universe", default="liquid50")
    ap.add_argument("--index", default=None, help="idx_1m name, e.g. BANKNIFTY")
    ap.add_argument("--no-vwap", action="store_true", help="disable VWAP gate")
    ap.add_argument("--tf", type=int, default=5)
    ap.add_argument("--slip-bp", type=float, default=3.0)
    a = ap.parse_args()
    slip = a.slip_bp / 1e4
    use_vwap = not a.no_vwap

    syms = [a.index] if a.index else \
        (a.universe.split(",") if "," in a.universe else universe(a.universe))
    label = a.index or a.universe
    print(f"ORB backtest: {label}, {a.tf}m, slip {a.slip_bp}bp, intraday_equity "
          f"costs, VWAP={'on' if use_vwap else 'OFF'}\n")

    buckets = {tag: [] for _, _, _, tag in CONFIGS}
    for k, sym in enumerate(syms, 1):
        try:
            df = prep(sym, a.tf, index=bool(a.index), use_vwap=use_vwap)
        except FileNotFoundError:
            continue
        for side, tp_r, eod, tag in CONFIGS:
            buckets[tag].extend(run_symbol(sym, df, side, tp_r, eod, slip, use_vwap))
        if k % 10 == 0 or k == len(syms):
            print(f"  ({k}/{len(syms)}) {sym}")

    cfg = {"notional": NOTIONAL,
           "window": {"is": ["2022-01-01", "2025-01-01"],
                      "oos": ["2025-01-01", "2026-12-31"]}}
    report = {}
    rows = []
    for _, _, _, tag in CONFIGS:
        s = metrics.summarize(pd.DataFrame(buckets[tag]), cfg)
        report[tag] = s
        h = s["headline"]
        n = h.get("trades", 0)
        wr = h.get("win_rate_pct") or 0
        n_win = round(n * wr / 100)
        rows.append([tag, n, h.get("profit_factor"), h.get("max_drawdown"),
                     n_win, wr, h.get("avg_net_bps"), h.get("tstat"),
                     h.get("total_net")])

    hdr = ["config", "trades", "PF", "max_DD", "win_trades", "win%",
           "net_bps", "t", "total_net"]
    w = [max(len(str(hdr[i])), max((len(str(r[i])) for r in rows), default=0)) for i in range(len(hdr))]
    print("\n" + "  ".join(str(x).ljust(w[i]) for i, x in enumerate(hdr)))
    print("  ".join("-" * w[i] for i in range(len(hdr))))
    for r in rows:
        print("  ".join(str(x if x is not None else "—").ljust(w[i]) for i, x in enumerate(r)))

    slug = (a.index or a.universe).lower()
    out = RESULTS_DIR / f"orb_vwap_rsi_{slug}_{a.tf}m.json"
    out.write_text(json.dumps({
        "strategy": "orb-vwap-rsi.pine (NSE port)",
        "universe": label, "timeframe": a.tf, "slippage_bp": a.slip_bp,
        "costs": "intraday_equity", "orb_window": "09:15-09:30",
        "vwap_filter": use_vwap,
        "notes": "order-flow filter ES/NAS-only (off); single-TF RSI; retest on; "
                 "1 signal/direction/day; SL=opposite ORB."
                 + ("" if use_vwap else " VWAP gate DISABLED (index spot has no "
                    "volume 2022-24)."),
        "configs": report,
    }, indent=1, default=str))
    print(f"\nsaved: {out}")


if __name__ == "__main__":
    main()
