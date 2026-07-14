"""NIFTY + BANKNIFTY index-futures overnight LONG, dip/vol conditioned.

Thesis: index = cheapest costs + a known overnight up-drift (RESEARCH-LOG §2,
§5e — the durable long-side edge, decayed on liquid stock names by 2025-26).
Question here: does CONDITIONING entries on a dip/oversold/fear signal push
win-rate to >=60% while keeping net expectancy positive OOS, on the index
itself (spot used as a futures proxy -- no expired index-futures 1m data
exists per DATA-INVENTORY §3/§7)?

Mechanics
---------
Entry: buy at today's 15:25 1m bar OPEN. All entry-day indicators use only
data through the 15:24 bar (no repaint):
  - "today's close proxy" = the 15:24 1m bar's CLOSE (last print before the
    entry decision). Historical closes (T-1, T-2, ...) use the ACTUAL daily
    close from idx/{SYM}_daily.csv.gz (NSE official ~ last-30m VWAP, a
    slightly different convention than a raw last-trade 1m close -- this
    mixing is intentional: it's exactly what a live trader would see: solid
    history + a live intrabar read for "today").
  - C4 (INDIAVIX regime) intentionally does NOT use a same-day proxy: it
    compares VIX's actual close as of T-1 against its own SMA(10) through
    T-1. Simpler, and avoids needing a second live-proxy pipeline for a
    background regime filter (documented simplification).
  - VIX daily close is derived from idx_1m/INDIAVIX.parquet (last 1m bar of
    each trading day), NOT from idx/INDIAVIX_daily.csv.gz -- that file's
    `date` column was found mislabeled (each Friday's OHLC appears under the
    following Sunday/Monday date, confirmed by value-matching) and silently
    dropped ~1/5 of candidate days via a bad join. Routed around here rather
    than trusting the prebuilt daily CSV (data-quality note, not fixed at
    the source).
  - RSI(2) is a proper Wilder-smoothed oscillator (alpha=1/2) run over the
    full daily-close history, not a naive 2-point average -- one-step
    recurrence from AG/AL as of T-1 plus today's proxy close gives the
    "live" RSI(2) reading a trader would see intrabar.

Exit menu (evaluated on next trading day's 1m bars):
  a) immediate next open      -- 09:15 or 09:16 bar open (two variants)
  b) target T in {0.15,0.25,0.40}%, scanned 09:15..10:29, else exit at the
     10:30 bar's open
  c) hold to next day's 15:25 bar open (full extra session), stop only

Stop overlay (applies to b/c): threshold is off ENTRY price. If the exit-day
open itself already gaps <= -stop%, that gap IS the fill (worse than the
nominal stop level). Otherwise scan bar-by-bar low/high; same-bar target+stop
-> stop wins. Falls back to the scheduled exit price if nothing triggers.

Sizing: continuous (float) qty = NOTIONAL/entry_px -- NOT integer lot/share
quantization. Index price levels (24k-58k) make integer floor-quantization
(the convention used for stocks in overnight_bt.py/st_overnight_bt.py) lose
5-40% of the target notional depending on which multiple happens to fit,
which would distort bps-cost comparisons across NIFTY vs BANKNIFTY. Real
index futures trade in fixed lots anyway (no one deploys literal Rs1L) --
the Rs1L is a bps-normalization basis here, so continuous sizing is the
correct/cleanest choice for this study. Costs via engine/costs.py::futures_rt
(same formula, applied with reversed buy/sell roles for the short control).

Both indices modeled as futures (spot proxy, per house convention).
"""
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from engine.costs import futures_rt  # noqa: E402

DATA_1M = HERE / "data" / "idx_1m"
DATA_DAILY = HERE / "data" / "idx"
OUT_PATH = HERE / "results" / "idx_overnight_report.json"

NOTIONAL = 100_000.0
SLIP_PRIMARY = 0.0002
SLIP_HEADLINE = 0.0003
OOS_START = "2025-01-01"
WARMUP = 30          # trading days of daily-indicator history before first entry
RSI_N = 2
SMA_N = 5
VIX_SMA_N = 10

T_0915 = pd.Timestamp("09:15").time()
T_0916 = pd.Timestamp("09:16").time()
T_1029 = pd.Timestamp("10:29").time()
T_1030 = pd.Timestamp("10:30").time()
T_1524 = pd.Timestamp("15:24").time()
T_1525 = pd.Timestamp("15:25").time()
T_1530 = pd.Timestamp("15:30").time()

TARGETS = [0.0015, 0.0025, 0.0040]
STOPS = [0.005, 0.010]

EXIT_VARIANTS = (
    ["a_open0915", "a_open0916"]
    + [f"b_t{int(t*10000):03d}_s{int(s*1000):02d}" for t in TARGETS for s in STOPS]
    + [f"c_s{int(s*1000):02d}" for s in STOPS]
)


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


# ---------------------------------------------------------------- data load --
def load_1m(sym):
    df = pd.read_parquet(DATA_1M / f"{sym}.parquet")
    df["dt"] = pd.to_datetime(df["timestamp"] + 19800, unit="s")
    df = df[(df["dt"].dt.time >= T_0915) & (df["dt"].dt.time <= T_1530)]
    df["date"] = df["dt"].dt.date
    df["time"] = df["dt"].dt.time
    return df.sort_values("dt").reset_index(drop=True)


def load_daily(sym):
    df = pd.read_csv(DATA_DAILY / f"{sym}_daily.csv.gz", parse_dates=["date"])
    df["date"] = df["date"].dt.date
    return df.sort_values("date").reset_index(drop=True)


def bars_by_day(df1m):
    return {d: g.reset_index(drop=True) for d, g in df1m.groupby("date")}


def bar_open_at(day_df, t):
    row = day_df[day_df["time"] == t]
    return None if row.empty else float(row["open"].iloc[0])


# ------------------------------------------------------------ daily signals --
def wilder_avg_gain_loss(close, n):
    diff = close.diff()
    gain = diff.clip(lower=0)
    loss = (-diff).clip(lower=0)
    ag = gain.ewm(alpha=1 / n, adjust=False).mean()
    al = loss.ewm(alpha=1 / n, adjust=False).mean()
    return ag, al


def scan_exit(day_df, entry_px, stop_pct, target_pct, end_time, fallback_time):
    """day_df = next trading day's 1m bars (from 09:15). Returns (exit_px, reason)
    or None if required bars are missing."""
    win = day_df[day_df["time"] <= end_time]
    if win.empty:
        return None
    open0 = float(win["open"].iloc[0])
    stop_level = entry_px * (1 - stop_pct)
    target_level = entry_px * (1 + target_pct) if target_pct else None

    if open0 <= stop_level:
        return open0, "gap_stop"

    lows = win["low"].to_numpy(dtype=float)
    highs = win["high"].to_numpy(dtype=float)
    stop_hits = np.flatnonzero(lows <= stop_level)
    stop_idx = int(stop_hits[0]) if stop_hits.size else None
    tgt_idx = None
    if target_level is not None:
        tgt_hits = np.flatnonzero(highs >= target_level)
        tgt_idx = int(tgt_hits[0]) if tgt_hits.size else None

    if stop_idx is not None and (tgt_idx is None or stop_idx <= tgt_idx):
        return stop_level, "stop"
    if tgt_idx is not None:
        return target_level, "target"

    fb = day_df[day_df["time"] == fallback_time]
    if fb.empty:
        return None
    return float(fb["open"].iloc[0]), "eod"


def vix_daily_from_1m():
    """VIX daily close derived from idx_1m/INDIAVIX.parquet (last 1m bar per
    trading day) -- see module docstring for why the prebuilt daily CSV is
    not used here."""
    df1m = load_1m("INDIAVIX")
    close = df1m.sort_values("dt").groupby("date")["close"].last()
    close = close.sort_index()
    sma10 = close.rolling(VIX_SMA_N).mean()
    fear = close > sma10
    calm = close < sma10
    dates = list(close.index)
    return {d: i for i, d in enumerate(dates)}, fear.reset_index(drop=True), calm.reset_index(drop=True)


def build_index_table(sym, vix_pos, vix_fear, vix_calm):
    """One row per candidate entry day for `sym`: entry price, all condition
    flags, and raw exit price for every exit variant (long side, unslipped)."""
    log(f"{sym}: loading 1m + daily")
    df1m = load_1m(sym)
    bbd = bars_by_day(df1m)
    days_sorted = sorted(bbd)

    daily = load_daily(sym)
    close = daily["close"]
    ag, al = wilder_avg_gain_loss(close, RSI_N)
    sma5_hist = close.rolling(SMA_N - 1).sum()  # sum of trailing (SMA_N-1) TRUE closes, +proxy later
    date_pos = {d: i for i, d in enumerate(daily["date"])}

    rows = []
    for i, d in enumerate(days_sorted[:-1]):
        pos = date_pos.get(d)
        if pos is None or pos < WARMUP:
            continue
        nd = days_sorted[i + 1]
        day_df, next_df = bbd[d], bbd[nd]

        entry_px = bar_open_at(day_df, T_1525)
        proxy_close = None
        row1524 = day_df[day_df["time"] == T_1524]
        if not row1524.empty:
            proxy_close = float(row1524["close"].iloc[0])
        if entry_px is None or proxy_close is None:
            continue

        prev_close = float(close.iloc[pos - 1])
        gain_t = max(proxy_close - prev_close, 0.0)
        loss_t = max(prev_close - proxy_close, 0.0)
        ag_t = float(ag.iloc[pos - 1]) * (1 - 1 / RSI_N) + gain_t * (1 / RSI_N)
        al_t = float(al.iloc[pos - 1]) * (1 - 1 / RSI_N) + loss_t * (1 / RSI_N)
        rsi_t = 100.0 if al_t == 0 else (0.0 if ag_t == 0 else 100 - 100 / (1 + ag_t / al_t))
        sma5_t = (float(sma5_hist.iloc[pos - 1]) + proxy_close) / SMA_N

        vpos = vix_pos.get(d)
        if vpos is None or vpos < VIX_SMA_N:
            continue
        v_fear = bool(vix_fear.iloc[vpos - 1]) if vpos >= 1 else False
        v_calm = bool(vix_calm.iloc[vpos - 1]) if vpos >= 1 else False

        rec = {
            "symbol": sym, "entry_date": d, "next_date": nd, "entry_px": entry_px,
            "cond_down": proxy_close < prev_close,
            "cond_rsi10": rsi_t < 10,
            "cond_rsi20": rsi_t < 20,
            "cond_below_sma5": proxy_close < sma5_t,
            "cond_vix_fear": v_fear,
            "cond_vix_calm": v_calm,
        }
        rec["exit_a_open0915"] = bar_open_at(next_df, T_0915)
        rec["exit_a_open0916"] = bar_open_at(next_df, T_0916)
        for t in TARGETS:
            for s in STOPS:
                key = f"b_t{int(t*10000):03d}_s{int(s*1000):02d}"
                res = scan_exit(next_df, entry_px, s, t, T_1029, T_1030)
                rec[f"exit_{key}"] = res[0] if res else None
        for s in STOPS:
            key = f"c_s{int(s*1000):02d}"
            res = scan_exit(next_df, entry_px, s, None, T_1524, T_1525)
            rec[f"exit_{key}"] = res[0] if res else None
        rows.append(rec)

    log(f"{sym}: {len(rows)} candidate entry days")
    return pd.DataFrame(rows)


# --------------------------------------------------------------- cost/metrics --
def trade_net_bps(entry_px, exit_px, slip, side):
    if entry_px is None or exit_px is None or pd.isna(entry_px) or pd.isna(exit_px):
        return None
    qty = NOTIONAL / entry_px
    if side == "long":
        eff_entry, eff_exit = entry_px * (1 + slip), exit_px * (1 - slip)
        buy_val, sell_val = eff_entry * qty, eff_exit * qty
        gross = sell_val - buy_val
    else:
        eff_entry, eff_exit = entry_px * (1 - slip), exit_px * (1 + slip)
        sell_val, buy_val = eff_entry * qty, eff_exit * qty
        gross = sell_val - buy_val
    cost = futures_rt(buy_val, sell_val)
    net = gross - cost
    return 1e4 * net / (entry_px * qty)


def _tstat(x):
    x = np.asarray(x, dtype=float)
    if len(x) < 2 or x.std() == 0:
        return 0.0
    return float(x.mean() / x.std() * np.sqrt(len(x)))


def _pf(x):
    x = np.asarray(x, dtype=float)
    wins, losses = x[x > 0].sum(), -x[x <= 0].sum()
    return round(float(wins / losses), 3) if losses > 0 else None


def block(net_bps_series):
    x = pd.Series(net_bps_series).reset_index(drop=True)
    if len(x) == 0:
        return {"n": 0}
    return {
        "n": int(len(x)),
        "win_rate_pct": round(100 * float((x > 0).mean()), 1),
        "avg_net_bps": round(float(x.mean()), 2),
        "profit_factor": _pf(x),
        "t_stat": round(_tstat(x), 2),
    }


def summarize_arm(df, exit_col, slip, side="long"):
    net = df.apply(lambda r: trade_net_bps(r["entry_px"], r[exit_col], slip, side), axis=1)
    valid = net.notna()
    df2 = df[valid].copy()
    net = net[valid]
    if len(net) == 0:
        return {"pooled": {"n": 0}}
    dates = pd.to_datetime(df2["entry_date"])
    is_mask = dates < OOS_START
    out = {
        "pooled": block(net),
        "IS": block(net[is_mask]),
        "OOS": block(net[~is_mask]),
        "by_year": {str(y): block(g) for y, g in net.groupby(dates.dt.year)},
    }
    for sym, g in df2.groupby("symbol"):
        sub_net = net[df2["symbol"] == sym]
        sub_dates = df2.loc[df2["symbol"] == sym, "entry_date"]
        sub_is = pd.to_datetime(sub_dates) < OOS_START
        out[sym] = {
            "pooled": block(sub_net),
            "IS": block(sub_net[sub_is]),
            "OOS": block(sub_net[~sub_is]),
        }
    return out


CONDITIONS = {
    "C0_unconditional": lambda d: pd.Series(True, index=d.index),
    "C1_downday": lambda d: d["cond_down"],
    "C2_rsi10": lambda d: d["cond_rsi10"],
    "C2_rsi20": lambda d: d["cond_rsi20"],
    "C3_below_sma5": lambda d: d["cond_below_sma5"],
    "C4_vix_fear": lambda d: d["cond_vix_fear"],
    "C4_vix_calm": lambda d: d["cond_vix_calm"],
    "C1_C2rsi10": lambda d: d["cond_down"] & d["cond_rsi10"],
    "C1_C3": lambda d: d["cond_down"] & d["cond_below_sma5"],
    "C2rsi10_C4fear": lambda d: d["cond_rsi10"] & d["cond_vix_fear"],
    "C2rsi20_C4fear": lambda d: d["cond_rsi20"] & d["cond_vix_fear"],
    "C3_C4fear": lambda d: d["cond_below_sma5"] & d["cond_vix_fear"],
    "C1_C4fear": lambda d: d["cond_down"] & d["cond_vix_fear"],
    "C1_C2rsi20_C3": lambda d: d["cond_down"] & d["cond_rsi20"] & d["cond_below_sma5"],
    "C2rsi10_C4calm": lambda d: d["cond_rsi10"] & d["cond_vix_calm"],
}

MIN_N_FOR_RANKING = 50


def main():
    t0 = time.time()
    vix_pos, vix_fear, vix_calm = vix_daily_from_1m()
    tables = {sym: build_index_table(sym, vix_pos, vix_fear, vix_calm) for sym in ("NIFTY", "BANKNIFTY")}
    pooled_all = pd.concat(tables.values(), ignore_index=True)

    log("scoring condition x exit grid (2bp slip)")
    arms = {}
    for cname, mask_fn in CONDITIONS.items():
        mask = mask_fn(pooled_all)
        sub = pooled_all[mask]
        for ev in EXIT_VARIANTS:
            arms[f"{cname}|{ev}"] = summarize_arm(sub, f"exit_{ev}", SLIP_PRIMARY, "long")

    # short control: unconditional, exit at immediate next open
    short_ctrl = summarize_arm(pooled_all, "exit_a_open0915", SLIP_PRIMARY, "short")

    # rank by IS: win_rate>=60 priority, then IS avg_net_bps, min-n filter
    ranked = []
    for key, v in arms.items():
        isb = v.get("IS", {})
        if isb.get("n", 0) < MIN_N_FOR_RANKING:
            continue
        ranked.append((key, isb.get("win_rate_pct", 0) >= 60, isb.get("avg_net_bps", -1e9), isb))
    ranked.sort(key=lambda r: (r[1], r[2]), reverse=True)
    top10 = [r[0] for r in ranked[:10]]

    # headline 3bp slip + per-year for top10 (and top3 explicitly requested)
    headline_3bp = {}
    for key in top10:
        cname, ev = key.split("|")
        mask = CONDITIONS[cname](pooled_all)
        sub = pooled_all[mask]
        headline_3bp[key] = summarize_arm(sub, f"exit_{ev}", SLIP_HEADLINE, "long")

    report = {
        "meta": {
            "notional": NOTIONAL, "slip_primary": SLIP_PRIMARY, "slip_headline": SLIP_HEADLINE,
            "oos_start": OOS_START, "warmup_days": WARMUP,
            "n_conditions": len(CONDITIONS), "n_exit_variants": len(EXIT_VARIANTS),
            "min_n_for_ranking": MIN_N_FOR_RANKING,
            "runtime_sec": None,
        },
        "top10_is_ranked": top10,
        "arms": arms,
        "arms_3bp_slip": headline_3bp,
        "short_control_unconditional_open0915": short_ctrl,
    }
    report["meta"]["runtime_sec"] = round(time.time() - t0, 1)
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(report, indent=1, default=str))
    log(f"wrote {OUT_PATH} in {report['meta']['runtime_sec']}s")

    print("\nTOP 10 ARMS (IS win_rate>=60 priority, then IS avg_net_bps):")
    for key in top10:
        v = arms[key]
        print(f"  {key:<35} IS: {v['IS']}  OOS: {v['OOS']}")


if __name__ == "__main__":
    main()
