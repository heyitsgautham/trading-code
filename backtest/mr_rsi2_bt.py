"""Daily RSI(2) mean-reversion, NSE F&O liquid-50, futures execution.

Grid (long primary, short mirror — repo lesson: shorts usually lose OOS):
  entry:   RSI(2) of daily close < X  (X in 5/10/15/25), optional regime
           overlay close>SMA200 (mirror: close<SMA200 for shorts)
  exit:    a) RSI(2) > Y (Y 50/70) -> exit at that close
           b) first up/down close -> exit at that close
           c) fixed target +-T% (T 0.5/1.0/1.5), intraday touch on daily OHLC
  overlay (ALL arms): hard stop -S% (S 2.5/4), time-stop {5,10} trading days
  = 4 X * 2 regime * 2 dir = 16 entry variants x 6 exit-types x 2 S x 2 TS
  = 384 arms total.

No repaint: signal uses day t's fully-closed daily bar -> enter day t+1's
open. Exit checks start the day AFTER entry (a fresh position cannot be
stopped/targeted/closed out on its own entry day) — standard daily-bar
convention, avoids same-day entry+exit ambiguity.

Fill honesty: gap-through-level (open beyond stop or target) fills at the
open; a level only touched intraday fills at the level price; if stop AND
target both touch the same day, STOP wins (conservative). Costs (futures
route) + 3bp/side slippage applied to every fill before win/loss classing.

1 position per symbol per arm; a signal while in-position is discarded (not
queued) — enforced by checking position state as of the START of the day,
before that day's entry logic runs.

Ranking never uses OOS (house rule 2): all arm selection/sorting is IS-only;
OOS is reported for context. To keep the report small, expensive per-arm
stats (bootstrap PF CI, per-year table, equity curve) are computed only for
the ~13 arms that make the final cut; all 384 arms get a cheap IS/OOS block
(engine.metrics._block, no bootstrap) for ranking.

Usage: PYTHONPATH=backtest python3.11 mr_rsi2_bt.py
"""
import json
import time as _time

import numpy as np
import pandas as pd

from engine import metrics
from engine.costs import ROUTES
from engine.data import RESULTS_DIR, load_1m, universe
from engine.metrics import _block

futures_rt = ROUTES["futures"]["fn"]

NOTIONAL = 100_000
SLIP = 0.0003          # 3bp/side
X_VALS = [5, 10, 15, 25]
REGIMES = ["none", "sma200"]
Y_VALS = [50, 70]
T_VALS = [0.5, 1.0, 1.5]
S_VALS = [2.5, 4.0]
TS_VALS = [5, 10]
CFG = {"notional": NOTIONAL,
       "window": {"is": ["2022-01-01", "2025-01-01"],
                  "oos": ["2025-01-01", "2026-12-31"]}}
MIN_IS_TRADES = 30       # floor so a 2-trade 100%-WR arm can't top the ranking


def rsi(close, n):
    """Wilder RSI (RMA smoothing) — same formula as orb_bt.py / opt scripts."""
    d = close.diff()
    up = d.clip(lower=0)
    dn = -d.clip(upper=0)
    ru = up.ewm(alpha=1 / n, adjust=False).mean()
    rd = dn.ewm(alpha=1 / n, adjust=False).mean()
    rs = ru / rd
    return (100 - 100 / (1 + rs)).to_numpy()


def daily_bars(sym):
    raw = load_1m(sym, ca_adjust=True, muhurat_filter=True, cache=True)
    d = raw["datetime"].dt.date.rename("date")
    g = raw.groupby(d, sort=True)
    out = pd.DataFrame({
        "open": g["open"].first(), "high": g["high"].max(),
        "low": g["low"].min(), "close": g["close"].last(),
        "volume": g["volume"].sum(),
    }).reset_index()
    return out


# ---- exit-config grid (24 combos), built once ------------------------------
EXIT_TYPES = [("rsi_exit", y) for y in Y_VALS] + [("up_close", None)] + \
             [("target", t) for t in T_VALS]
EXIT_SPECS = []           # (type, param, S, TS, tag)
for etype, eparam in EXIT_TYPES:
    etag = f"rsiExit{eparam}" if etype == "rsi_exit" else \
        ("upClose" if etype == "up_close" else f"tgt{eparam}")
    for S in S_VALS:
        for TS in TS_VALS:
            EXIT_SPECS.append((etype, eparam, S, TS, f"{etag}_S{S}_TS{TS}"))
N_CFG = len(EXIT_SPECS)   # 24


def record_trade(bucket, sym, direction, entry_date, entry_px, exit_date, exit_px, qty):
    if direction == 1:
        buy_val, sell_val = entry_px * qty, exit_px * qty
    else:
        buy_val, sell_val = exit_px * qty, entry_px * qty
    gross = direction * (exit_px - entry_px) * qty
    cost = futures_rt(buy_val, sell_val)
    bucket.append({
        "symbol": sym, "dir": "LONG" if direction == 1 else "SHORT",
        "entry_time": str(entry_date), "exit_time": str(exit_date),
        "entry_px": entry_px, "exit_px": exit_px, "qty": qty,
        "gross": gross, "costs": cost, "net": gross - cost,
    })


def simulate_entry_variant(sym, dates, open_, high, low, close, rsi2, entry_signal,
                            direction, arm_tags, arm_trades):
    """One (symbol, entry-variant) day-loop managing all 24 exit-configs in
    parallel state — shares the OHLC walk instead of re-looping per exit-cfg."""
    n = len(close)
    pos_px = [None] * N_CFG
    pos_i = [None] * N_CFG
    pos_qty = [None] * N_CFG
    for i in range(1, n):
        sig_prev = entry_signal[i - 1]
        for ci in range(N_CFG):
            was_open = pos_px[ci] is not None
            if was_open:
                etype, eparam, S, TS, _tag = EXIT_SPECS[ci]
                entry_px = pos_px[ci]
                entry_i = pos_i[ci]
                stop_px = entry_px * (1 - direction * S / 100.0)
                stop_hit = (low[i] <= stop_px) if direction == 1 else (high[i] >= stop_px)
                target_hit = False
                target_px = None
                if etype == "target":
                    target_px = entry_px * (1 + direction * eparam / 100.0)
                    target_hit = (high[i] >= target_px) if direction == 1 else (low[i] <= target_px)
                exit_raw = None
                if stop_hit:
                    gapped = (open_[i] <= stop_px) if direction == 1 else (open_[i] >= stop_px)
                    exit_raw = open_[i] if gapped else stop_px
                elif target_hit:
                    gapped = (open_[i] >= target_px) if direction == 1 else (open_[i] <= target_px)
                    exit_raw = open_[i] if gapped else target_px
                else:
                    if etype == "rsi_exit":
                        if (direction == 1 and rsi2[i] > eparam) or \
                           (direction == -1 and rsi2[i] < (100 - eparam)):
                            exit_raw = close[i]
                    elif etype == "up_close":
                        if (direction == 1 and close[i] > close[i - 1]) or \
                           (direction == -1 and close[i] < close[i - 1]):
                            exit_raw = close[i]
                    if exit_raw is None and (i - entry_i + 1) >= TS:
                        exit_raw = close[i]
                if exit_raw is not None:
                    exit_fill = exit_raw * (1 - direction * SLIP)
                    record_trade(arm_trades[arm_tags[ci]], sym, direction,
                                 dates[entry_i], entry_px, dates[i], exit_fill, pos_qty[ci])
                    pos_px[ci] = None
            if (not was_open) and sig_prev:
                raw_open = open_[i]
                entry_fill = raw_open * (1 + direction * SLIP)
                qty = int(NOTIONAL // entry_fill)
                if qty > 0:
                    pos_px[ci] = entry_fill
                    pos_i[ci] = i
                    pos_qty[ci] = qty
    # force-close anything still open at the last available bar
    for ci in range(N_CFG):
        if pos_px[ci] is not None:
            exit_fill = close[-1] * (1 - direction * SLIP)
            record_trade(arm_trades[arm_tags[ci]], sym, direction,
                         dates[pos_i[ci]], pos_px[ci], dates[-1], exit_fill, pos_qty[ci])


def build_entry_variants():
    """[(direction, X, regime, entry_tag)] — signal arrays filled in per symbol."""
    variants = []
    for X in X_VALS:
        for regime in REGIMES:
            variants.append((1, X, regime, f"LONG_X{X}_{regime}"))
    for X in X_VALS:
        for regime in REGIMES:
            variants.append((-1, X, regime, f"SHORT_X{X}_{regime}"))
    return variants


def arm_meta_desc(entry_tag, direction, X, regime, exit_spec):
    etype, eparam, S, TS, _ = exit_spec
    e = f"RSI2{'<' if direction == 1 else '>'}{X if direction == 1 else 100 - X}"
    if regime == "sma200":
        e += " & close>SMA200" if direction == 1 else " & close<SMA200"
    if etype == "rsi_exit":
        y = eparam if direction == 1 else 100 - eparam
        x = f"RSI2{'>' if direction == 1 else '<'}{y}"
    elif etype == "up_close":
        x = "first up close" if direction == 1 else "first down close"
    else:
        x = f"target {'+' if direction == 1 else '-'}{eparam}%"
    return f"{'LONG' if direction == 1 else 'SHORT'} {e} | exit {x} | stop {S}% | timestop {TS}d"


def main():
    t0 = _time.time()
    syms = universe("liquid50")
    variants = build_entry_variants()

    arm_tags = {}     # arm_tag -> desc string
    arm_trades = {}   # arm_tag -> list of trade dicts
    for direction, X, regime, entry_tag in variants:
        for exit_spec in EXIT_SPECS:
            tag = f"{entry_tag}|{exit_spec[4]}"
            arm_tags[tag] = arm_meta_desc(entry_tag, direction, X, regime, exit_spec)
            arm_trades[tag] = []

    print(f"RSI(2) mean-reversion: {len(syms)} symbols, {len(variants)} entry variants "
          f"x {N_CFG} exit-configs = {len(arm_tags)} arms\n")

    for k, sym in enumerate(syms, 1):
        try:
            d = daily_bars(sym)
        except FileNotFoundError:
            continue
        if len(d) < 60:
            continue
        close = d["close"].to_numpy()
        open_ = d["open"].to_numpy()
        high = d["high"].to_numpy()
        low = d["low"].to_numpy()
        dates = d["date"].to_numpy()
        rsi2 = rsi(d["close"], 2)
        sma200 = d["close"].rolling(200, min_periods=200).mean().to_numpy()
        regime_long = close > sma200
        regime_short = close < sma200

        for direction, X, regime, entry_tag in variants:
            if direction == 1:
                sig = rsi2 < X
                if regime == "sma200":
                    sig = sig & regime_long
            else:
                sig = rsi2 > (100 - X)
                if regime == "sma200":
                    sig = sig & regime_short
            arm_tags_ci = [f"{entry_tag}|{spec[4]}" for spec in EXIT_SPECS]
            simulate_entry_variant(sym, dates, open_, high, low, close, rsi2, sig,
                                    direction, arm_tags_ci, arm_trades)
        if k % 10 == 0 or k == len(syms):
            print(f"  ({k}/{len(syms)}) {sym}  [{_time.time()-t0:.0f}s]")

    print(f"\nsimulation done in {_time.time()-t0:.0f}s, ranking {len(arm_tags)} arms...")

    # cheap IS/OOS block (no bootstrap/equity/per-symbol) for ranking every arm
    oos_start = CFG["window"]["oos"][0]
    light = {}
    for tag, trades in arm_trades.items():
        if not trades:
            light[tag] = {"is": {"trades": 0}, "oos": {"trades": 0}}
            continue
        t = pd.DataFrame(trades)
        t["net_bps"] = 1e4 * t["net"] / (t["entry_px"] * t["qty"])
        light[tag] = {"is": _block(t[t["entry_time"] < oos_start], NOTIONAL),
                      "oos": _block(t[t["entry_time"] >= oos_start], NOTIONAL)}

    eligible = [tag for tag, v in light.items() if v["is"].get("trades", 0) >= MIN_IS_TRADES]

    def is_bps(tag):
        return light[tag]["is"].get("avg_net_bps") or -1e9

    def is_wr(tag):
        return light[tag]["is"].get("win_rate_pct") or 0

    top10 = sorted(eligible, key=lambda tg: (0 if is_wr(tg) >= 60 else 1, -is_bps(tg)))[:10]
    best3 = sorted(eligible, key=lambda tg: -is_bps(tg))[:3]
    top3_wr60 = [tg for tg in top10 if is_wr(tg) >= 60][:3]

    selected = list(dict.fromkeys(top10 + best3 + top3_wr60))
    full = {tag: metrics.summarize(pd.DataFrame(arm_trades[tag]), CFG) for tag in selected}

    report = {
        "strategy": "daily RSI(2) mean-reversion, futures execution",
        "universe": "liquid50", "notional": NOTIONAL, "slippage_bp": 3.0,
        "costs": "futures", "window": CFG["window"],
        "n_arms": len(arm_tags), "min_is_trades_for_ranking": MIN_IS_TRADES,
        "assumptions": [
            "exit checks start the day AFTER entry (fresh position not exit-eligible same day)",
            "time-stop counts entry day as day 1 of holding",
            "stop/target computed off the actual filled (slipped) entry price",
            "short regime overlay mirrored as close<SMA200 (long uses close>SMA200)",
            "both stop and target touched same day -> stop assumed first (conservative)",
        ],
        "top10_by_is": {tg: {"desc": arm_tags[tg], "is": light[tg]["is"], "oos": light[tg]["oos"]}
                        for tg in top10},
        "best3_by_is_net_regardless_of_wr": {
            tg: {"desc": arm_tags[tg], "is": light[tg]["is"], "oos": light[tg]["oos"]}
            for tg in best3},
        "top3_wr60_per_year": {tg: {"desc": arm_tags[tg], "per_year": full[tg].get("per_year", {})}
                               for tg in top3_wr60},
        "full_stats_selected_arms": {tg: full[tg] for tg in selected},
    }
    out = RESULTS_DIR / "mr_rsi2_report.json"
    out.write_text(json.dumps(report, indent=1, default=str))
    print(f"saved: {out}  (total {_time.time()-t0:.0f}s)")

    # ---- console tables ----
    def row(tg):
        isb, oob = light[tg]["is"], light[tg]["oos"]
        return [arm_tags[tg], isb.get("trades", 0), isb.get("win_rate_pct"),
                isb.get("avg_net_bps"), isb.get("profit_factor"), isb.get("tstat"),
                oob.get("trades", 0), oob.get("win_rate_pct"), oob.get("avg_net_bps"),
                oob.get("profit_factor"), oob.get("tstat")]

    hdr = ["arm", "n_IS", "WR_IS", "bps_IS", "PF_IS", "t_IS",
           "n_OOS", "WR_OOS", "bps_OOS", "PF_OOS", "t_OOS"]
    print("\n=== TOP 10 BY IS (WR>=60 first, then IS net bps) ===")
    for tg in top10:
        print(row(tg))
    print("\n=== BEST 3 BY IS NET (regardless of WR) ===")
    for tg in best3:
        print(row(tg))
    print("\n=== PER-YEAR (top 3 WR>=60% arms) ===")
    for tg in top3_wr60:
        print(arm_tags[tg])
        for y, blk in full[tg].get("per_year", {}).items():
            print(f"  {y}: n={blk.get('trades')} avg_net_bps={blk.get('avg_net_bps')}")


if __name__ == "__main__":
    main()
