#!/usr/bin/env python3
"""Backtest the alert-system's 4-condition BUY/SELL confluence on 1m history.

Uses the SAME indicator code the live scanner runs (imports alert-system's
indicators.py — session_vwap / macd / mac_channel), applied vectorized across
every bar instead of just the latest one, so backtest and live can't drift.

Trade model (cash equity, strictly intraday):
  - signal evaluated on a CLOSED bar -> enter at the NEXT bar's open (no lookahead)
  - entries only inside [--entry-start, --cutoff] (default 09:15-14:30 IST)
  - everything force-squared-off at the first bar at/after 15:15
  - one position per symbol at a time; symbols independent
  - exit variants compared side by side:
      eod    hold until square-off (baseline)
      flip   exit next open when the opposite signal fires, else square-off
      sl_tp  fixed stop/target %, intra-bar via high/low (both hit -> stop, conservative)
      trail  trailing stop % from the best price since entry

Entry-filter research knobs (all off by default = plain live-scanner signal):
  --fresh-only    enter only on the FIRST bar a signal appears, not while it persists
  --vol-mult K    volume must beat its baseline by K x (sell: fall below baseline/K)
  --hist-rising   MACD-signal spread must also be widening in the trade direction
  --date-from/--date-to   restrict simulated period (walk-forward splits)

Costs modelled per fill (Indian cash intraday): flat brokerage, STT (sell),
NSE txn, SEBI, stamp (buy), 18% GST on brokerage+txn, plus slippage per side.

Run:  python backtest.py                       # all downloaded symbols, 15m
      python backtest.py --timeframe 3 --symbols RELIANCE,TCS --fresh-only
Results land in backtest/results/.
"""
import argparse
import json
import os
import sys
from datetime import time as dtime
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "alert-system"))
from indicators import IndicatorConfig, mac_channel, macd, session_vwap  # noqa: E402

DATA_DIR = HERE / "data" / "1m"
RESULTS_DIR = HERE / "results"

CFG = IndicatorConfig(  # same env knobs as the live scanner
    mac_length=int(os.environ.get("MAC_LENGTH", 20)),
    mac_mode=os.environ.get("MAC_MODE", "band"),
    vol_length=int(os.environ.get("VOL_LENGTH", 20)),
    vol_mode=os.environ.get("VOL_MODE", "avg"),
)

# ---- cost model (cash equity intraday, per fill) ----------------------------
BROKERAGE_FLAT = float(os.environ.get("BT_BROKERAGE", 15.0))  # flat per order
STT_SELL = 0.00025        # 0.025% sell side (intraday equity)
EXCH_TXN = 0.0000297      # NSE 0.00297%
SEBI_FEE = 0.000001       # 0.0001%
STAMP_BUY = 0.00003       # 0.003% buy side
GST_RATE = 0.18           # on brokerage + exchange txn
WARMUP_DAYS = 30          # skip first month per symbol (EMA warm-up)


def fill_costs(value, is_buy):
    txn = value * (EXCH_TXN + SEBI_FEE)
    stt = 0.0 if is_buy else value * STT_SELL
    stamp = value * STAMP_BUY if is_buy else 0.0
    return BROKERAGE_FLAT + txn + stt + stamp + GST_RATE * (BROKERAGE_FLAT + txn)


# ---- data + indicators -------------------------------------------------------
def load_1m(sym):
    df = pd.read_csv(DATA_DIR / f"{sym}.csv.gz", parse_dates=["datetime"])
    return df.sort_values("datetime").reset_index(drop=True)


def resample(df, minutes):
    """Same aggregation the live scanner uses (label/closed = left)."""
    g = df.set_index("datetime").resample(f"{minutes}min", label="left", closed="left")
    out = pd.DataFrame({
        "open": g["open"].first(), "high": g["high"].max(),
        "low": g["low"].min(), "close": g["close"].last(),
        "volume": g["volume"].sum(),
    }).dropna(subset=["close"]).reset_index()
    return out


def components(df, cfg=CFG):
    """Indicator columns every config shares — exact same math as analyze()."""
    out = df.copy()
    out["vwap"] = session_vwap(df)
    macd_line, sig_line, _ = macd(df, cfg)
    out["m"] = macd_line - sig_line
    out["up"], out["lo"] = mac_channel(df, cfg)
    if cfg.vol_mode == "prev":
        out["vref"] = df["volume"].shift(1)
    else:
        out["vref"] = df["volume"].rolling(cfg.vol_length).mean().shift(1)
    return out


def build_signals(cdf, vol_mult=1.0, hist_rising=False, fresh_only=False,
                  fade=False, direction="both"):
    """Add `signal` (raw confluence, +1/-1/0) and `esig` (entry-filtered)."""
    c, v = cdf["close"], cdf["volume"]
    has = cdf["vref"].notna()
    buy = (c > cdf["vwap"]) & (c > cdf["up"]) & (cdf["m"] > 0) & has & (v > vol_mult * cdf["vref"])
    sell = (c < cdf["vwap"]) & (c < cdf["lo"]) & (cdf["m"] < 0) & has & (v < cdf["vref"] / vol_mult)
    if hist_rising:
        dm = cdf["m"].diff()
        buy &= dm > 0
        sell &= dm < 0
    sig = np.where(buy, 1, np.where(sell, -1, 0))
    esig = sig.copy()
    if fresh_only:
        esig = np.where(sig != np.concatenate(([0], sig[:-1])), sig, 0)
    if fade:                       # trade AGAINST the confluence
        sig, esig = -sig, -esig
    if direction == "long":
        esig = np.where(esig > 0, esig, 0)
    elif direction == "short":
        esig = np.where(esig < 0, esig, 0)
    cdf["signal"], cdf["esig"] = sig, esig
    return cdf


# ---- simulation --------------------------------------------------------------
def simulate_symbol(sym, df, variant, p):
    """Run one exit variant over one symbol's signal-annotated bars -> trades."""
    trades = []
    estart, cutoff, sq_time = p["estart"], p["cutoff"], dtime(15, 15)
    times = df["datetime"]
    for _, day in df.groupby(times.dt.date, sort=False):
        o = day["open"].to_numpy()
        h = day["high"].to_numpy()
        lo = day["low"].to_numpy()
        c = day["close"].to_numpy()
        sig = day["signal"].to_numpy()
        esig = day["esig"].to_numpy()
        dt = day["datetime"].to_numpy()
        bar_t = day["datetime"].dt.time.to_numpy()
        n = len(day)
        sq = next((i for i in range(n) if bar_t[i] >= sq_time), n - 1)
        pos = None
        entries_today = 0
        max_pd = p.get("max_per_day", 0)

        def close_out(i, px, reason):
            nonlocal pos
            d, qty, epx = pos["dir"], pos["qty"], pos["px"]
            xpx = px * (1 - d * p["slip"])                      # adverse slippage
            gross = d * (xpx - epx) * qty
            costs = pos["ecost"] + fill_costs(xpx * qty, is_buy=(d < 0))
            trades.append({
                "symbol": sym, "variant": variant, "dir": "LONG" if d > 0 else "SHORT",
                "entry_time": str(pos["t"]), "exit_time": str(dt[i]),
                "entry_px": round(epx, 2), "exit_px": round(xpx, 2), "qty": qty,
                "gross": round(gross, 2), "costs": round(costs, 2),
                "net": round(gross - costs, 2), "exit_reason": reason,
            })
            pos = None

        for i in range(n):
            # 1) manage an open position against bar i
            if pos is not None:
                d = pos["dir"]
                if i >= sq:
                    close_out(i, o[i], "squareoff")
                elif variant == "flip" and pos.get("flip"):
                    close_out(i, o[i], "flip")
                elif variant == "sl_tp":
                    stop = pos["px"] * (1 - d * p["sl"])
                    tgt = pos["px"] * (1 + d * p["tp"])
                    if (d > 0 and lo[i] <= stop) or (d < 0 and h[i] >= stop):
                        close_out(i, stop, "stop")               # both hit -> stop first
                    elif (d > 0 and h[i] >= tgt) or (d < 0 and lo[i] <= tgt):
                        close_out(i, tgt, "target")
                elif variant == "trail":
                    pos["best"] = max(pos["best"], h[i]) if d > 0 else min(pos["best"], lo[i])
                    stop = pos["best"] * (1 - d * p["trail"])
                    if (d > 0 and lo[i] <= stop) or (d < 0 and h[i] >= stop):
                        close_out(i, stop, "trail")
                if pos is not None and variant == "flip" and sig[i] == -d:
                    pos["flip"] = True                           # exit at next bar's open
            # 2) enter from the PREVIOUS bar's entry signal at this bar's open
            if (pos is None and 0 < i < sq and esig[i - 1] != 0
                    and estart <= bar_t[i] <= cutoff
                    and (not max_pd or entries_today < max_pd)):
                d = int(esig[i - 1])
                epx = o[i] * (1 + d * p["slip"])
                qty = int(p["notional"] // epx)
                if qty > 0:
                    pos = {"dir": d, "px": epx, "qty": qty, "t": dt[i],
                           "best": epx, "ecost": fill_costs(epx * qty, is_buy=(d > 0))}
                    entries_today += 1
        if pos is not None:                                      # data ended early
            close_out(n - 1, c[n - 1], "eod_close")
    return trades


def summarize(trades_df, notional):
    if trades_df is None or len(trades_df) == 0:
        return {"trades": 0}
    net = trades_df["net"]
    wins, losses = net[net > 0], net[net <= 0]
    daily = trades_df.groupby(trades_df["exit_time"].str[:10])["net"].sum()
    equity = daily.cumsum()
    dd = (equity - equity.cummax()).min()
    tstat = float(net.mean() / net.std() * np.sqrt(len(net))) if len(net) > 1 and net.std() else 0.0
    return {
        "trades": len(trades_df),
        "win_rate_pct": round(100 * len(wins) / len(trades_df), 1),
        "profit_factor": round(wins.sum() / abs(losses.sum()), 2) if losses.sum() else None,
        "avg_net_per_trade": round(net.mean(), 1),
        "avg_net_pct": round(100 * net.mean() / notional, 3),
        "tstat": round(tstat, 2),
        "total_net": round(net.sum()),
        "total_costs": round(trades_df["costs"].sum()),
        "total_gross": round(trades_df["gross"].sum()),
        "max_drawdown": round(dd),
        "long_trades": int((trades_df["dir"] == "LONG").sum()),
        "short_trades": int((trades_df["dir"] == "SHORT").sum()),
        "by_year_net": {y: round(v) for y, v in
                        trades_df.groupby(trades_df["exit_time"].str[:4])["net"].sum().items()},
    }


def prepare_symbol(sym, timeframe, date_from=None, date_to=None,
                   vol_mult=1.0, hist_rising=False, fresh_only=False,
                   fade=False, direction="both"):
    """load -> resample -> indicators -> signals -> warm-up + date trims."""
    df = build_signals(components(resample(load_1m(sym), timeframe)),
                       vol_mult=vol_mult, hist_rising=hist_rising,
                       fresh_only=fresh_only, fade=fade, direction=direction)
    start = df["datetime"].min() + pd.Timedelta(WARMUP_DAYS, unit="D")
    if date_from:
        start = max(start, pd.Timestamp(date_from))
    df = df[df["datetime"] >= start]
    if date_to:
        df = df[df["datetime"] < pd.Timestamp(date_to)]
    return df.reset_index(drop=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--timeframe", type=int, default=15)
    ap.add_argument("--notional", type=float, default=100_000)
    ap.add_argument("--variants", default="eod,flip,sl_tp,trail")
    ap.add_argument("--symbols", default="")          # comma list; empty = all downloaded
    ap.add_argument("--entry-start", default="09:15")
    ap.add_argument("--cutoff", default="14:30")
    ap.add_argument("--sl", type=float, default=0.005)
    ap.add_argument("--tp", type=float, default=0.010)
    ap.add_argument("--trail", type=float, default=0.0075)
    ap.add_argument("--slip", type=float, default=0.0002)
    ap.add_argument("--vol-mult", type=float, default=1.0)
    ap.add_argument("--hist-rising", action="store_true")
    ap.add_argument("--fresh-only", action="store_true")
    ap.add_argument("--max-per-day", type=int, default=0)
    ap.add_argument("--direction", choices=["both", "long", "short"], default="both")
    ap.add_argument("--fade", action="store_true")
    ap.add_argument("--date-from", default="")
    ap.add_argument("--date-to", default="")
    ap.add_argument("--tag", default="")
    a = ap.parse_args()

    p = {"notional": a.notional,
         "estart": dtime(*map(int, a.entry_start.split(":"))),
         "cutoff": dtime(*map(int, a.cutoff.split(":"))),
         "max_per_day": a.max_per_day,
         "sl": a.sl, "tp": a.tp, "trail": a.trail, "slip": a.slip}
    variants = a.variants.split(",")
    syms = (a.symbols.split(",") if a.symbols
            else sorted(f.name[:-7] for f in DATA_DIR.glob("*.csv.gz")))
    RESULTS_DIR.mkdir(exist_ok=True)

    all_trades = []
    for k, sym in enumerate(syms, 1):
        try:
            df = prepare_symbol(sym, a.timeframe, a.date_from or None, a.date_to or None,
                                a.vol_mult, a.hist_rising, a.fresh_only,
                                a.fade, a.direction)
        except Exception as e:
            print(f"({k}/{len(syms)}) {sym}: SKIP ({e})", flush=True)
            continue
        for v in variants:
            all_trades.extend(simulate_symbol(sym, df, v, p))
        if k % 25 == 0 or k == len(syms):
            print(f"({k}/{len(syms)}) simulated through {sym}", flush=True)

    tdf = pd.DataFrame(all_trades)
    tag = a.tag or f"{a.timeframe}m"
    if not tdf.empty:
        tdf.to_csv(RESULTS_DIR / f"trades_{tag}.csv.gz", index=False, compression="gzip")
    summary = {"timeframe": a.timeframe, "config": vars(a), "indicator_cfg": vars(CFG),
               "symbols": len(syms),
               "variants": {v: summarize(tdf[tdf["variant"] == v] if not tdf.empty
                                         else None, a.notional) for v in variants}}
    (RESULTS_DIR / f"summary_{tag}.json").write_text(json.dumps(summary, indent=1))

    print(f"\n=== {tag} | {len(syms)} symbols | notional {a.notional:,.0f}/trade ===")
    cols = ["trades", "win_rate_pct", "profit_factor", "avg_net_per_trade",
            "tstat", "total_net", "total_costs", "max_drawdown"]
    print(f"{'variant':8} " + " ".join(f"{c:>16}" for c in cols))
    for v in variants:
        s = summary["variants"][v]
        print(f"{v:8} " + " ".join(f"{str(s.get(c, '-')):>16}" for c in cols))
    print(f"\nfull summary: {RESULTS_DIR / f'summary_{tag}.json'}")


if __name__ == "__main__":
    main()
