"""Daily pullback / oversold-bounce mean-reversion, liquid-50, futures execution.

Long primary (buy the dip), short mirror (fade the rip — expect negative per
RESEARCH-LOG lesson #4, reported anyway). Daily bars aggregated from the 1m
archive (ca_adjust, muhurat_filter). No repaint: every entry condition is
evaluated on a CLOSED daily bar i; the trade fills at bar i+1's OPEN.

Entries (daily bar i, closed):
  E1_N   N consecutive down closes ending at i, N in {2,3}          (S1_N mirror: up closes)
  E2     close[i] == min(close[i-4..i])   (5-day low close)         (S2 mirror: 5-day high close)
  E3     close[i]/close[i-2]-1 <= -2.5%   (2-day return)            (S3 mirror: >= +2.5%)
  E4     red candle (close<open) AND close in bottom 25% of the day's high-low range
         (assumption: "down day" = red candle, distinct from E1's close-over-close
         definition; no short mirror requested for E4)
Overlay (optional, both tested): none / close > SMA(200) for longs, close < SMA(200)
for shorts (mirrored trend gate).

Exits (mutually exclusive "primary" mechanism per arm):
  a  first up-close (down-close for shorts) -> exit at that close
  b  target +-T% intraday touch, T in {0.5%, 1.0%}
  c  close crosses SMA(5) -> exit at that close
Overlaid on every arm: hard stop -S% intraday touch, S in {2.5%, 4%}; time-stop
{2,5,10} trading days (forced exit at that day's close). Fill honesty: a gap
beyond a level fills at that day's OPEN; stop and target on the same day -> STOP
wins (conservative). 1 position/symbol; costs = engine.costs futures route,
3bp/side slippage, Rs1L notional.

Grid: 5 long entries x 4 short mirrors, x2 overlay, x(1+2+1) exit variant x2
stop x3 timestop = 432 base arms. Then the top 3 individual long entries (by
best-arm IS net bps, WR>=60 preferred) are pairwise AND-combined into up to 3
combo entries and run through the same exit/stop/timestop grid (overlay=none
only, to keep n reasonable) -> +72 arms.

Screening uses a fast custom summarizer (no bootstrap) to keep ~500 arms
tractable; the final shortlisted arms are re-simulated and passed through
engine.metrics.summarize for the polished per-year / IS-OOS table.

Usage: PYTHONPATH=. python3.11 mr_pullback_bt.py [--quick]
"""
import argparse
import json
import time as pytime

import numpy as np
import pandas as pd

from engine import metrics
from engine.costs import ROUTES
from engine.data import RESULTS_DIR, load_1m, universe

NOTIONAL = 100_000
SLIP = 0.0003
OOS_START = "2025-01-01"
CFG = {"notional": NOTIONAL, "window": {"is": ["2022-01-01", OOS_START],
                                         "oos": [OOS_START, "2026-12-31"]}}
FUTURES_RT = ROUTES["futures"]["fn"]

EXIT_GRID = [("a", None), ("b", 0.005), ("b", 0.01), ("c", None)]
STOPS = [0.025, 0.04]
TIMESTOPS = [2, 5, 10]

LONG_ENTRIES = ["E1_2", "E1_3", "E2", "E3", "E4"]
SHORT_ENTRIES = ["S1_2", "S1_3", "S2", "S3"]


def log(msg):
    print(f"[{pytime.strftime('%H:%M:%S')}] {msg}", flush=True)


def load_daily(sym):
    raw = load_1m(sym, ca_adjust=True, muhurat_filter=True, cache=True)
    raw = raw.copy()
    raw["date"] = raw["datetime"].dt.date
    g = raw.groupby("date", sort=True)
    daily = pd.DataFrame({
        "open": g["open"].first(), "high": g["high"].max(),
        "low": g["low"].min(), "close": g["close"].last(),
    }).reset_index()
    return daily


def rolling_all_true(bool_arr, w):
    s = pd.Series(bool_arr.astype(float)).rolling(w).min()
    return (s == 1.0).to_numpy()


def build_signals(daily):
    c = daily["close"].to_numpy(float)
    o = daily["open"].to_numpy(float)
    h = daily["high"].to_numpy(float)
    lo = daily["low"].to_numpy(float)
    dates = daily["date"].astype(str).to_numpy()
    n = len(daily)

    prevc = np.roll(c, 1)
    prevc[0] = np.nan
    down = c < prevc
    up = c > prevc

    roll_min5 = pd.Series(c).rolling(5).min().to_numpy()
    roll_max5 = pd.Series(c).rolling(5).max().to_numpy()
    c2ago = np.roll(c, 2)
    c2ago[:2] = np.nan
    ret2 = c / c2ago - 1
    rng = h - lo
    with np.errstate(invalid="ignore", divide="ignore"):
        pos_in_range = np.where(rng > 0, (c - lo) / rng, np.nan)
    down_day = c < o

    entries = {
        "E1_2": rolling_all_true(down, 2),
        "E1_3": rolling_all_true(down, 3),
        "E2": c == roll_min5,
        "E3": ret2 <= -0.025,
        "E4": down_day & (pos_in_range <= 0.25),
        "S1_2": rolling_all_true(up, 2),
        "S1_3": rolling_all_true(up, 3),
        "S2": c == roll_max5,
        "S3": ret2 >= 0.025,
    }
    sma5 = pd.Series(c).rolling(5).mean().to_numpy()
    sma200 = pd.Series(c).rolling(200).mean().to_numpy()
    return {"o": o, "h": h, "l": lo, "c": c, "n": n, "dates": dates, "sma5": sma5,
            "entries": entries, "trend_up": c > sma200, "trend_down": c < sma200}


def apply_overlay(data, entry_name, overlay):
    arr = data["entries"][entry_name]
    if overlay == "none":
        return arr
    trend = data["trend_down"] if entry_name.startswith("S") else data["trend_up"]
    return arr & trend


def simulate(sym, data, entry_arr, direction, exit_type, T, S, timestop):
    o, h, lo, c, sma5, dates = data["o"], data["h"], data["l"], data["c"], data["sma5"], data["dates"]
    n = data["n"]
    trades = []
    day = 0
    while day < n - 1:
        if not entry_arr[day]:
            day += 1
            continue
        j0 = day + 1
        entry_raw = o[j0]
        if direction == 1:
            entry_fill = entry_raw * (1 + SLIP)
            stop_px = entry_fill * (1 - S)
            target_px = entry_fill * (1 + T) if exit_type == "b" else None
        else:
            entry_fill = entry_raw * (1 - SLIP)
            stop_px = entry_fill * (1 + S)
            target_px = entry_fill * (1 - T) if exit_type == "b" else None

        j1 = min(j0 + timestop, n)
        exit_idx, exit_raw = None, None
        for k in range(j0, j1):
            if k > j0:
                gap_stop = (o[k] <= stop_px) if direction == 1 else (o[k] >= stop_px)
                gap_tgt = target_px is not None and (
                    (o[k] >= target_px) if direction == 1 else (o[k] <= target_px))
                if gap_stop:
                    exit_idx, exit_raw = k, o[k]
                    break
                if gap_tgt:
                    exit_idx, exit_raw = k, o[k]
                    break
            hit_stop = (lo[k] <= stop_px) if direction == 1 else (h[k] >= stop_px)
            hit_tgt = target_px is not None and (
                (h[k] >= target_px) if direction == 1 else (lo[k] <= target_px))
            if hit_stop:
                exit_idx, exit_raw = k, stop_px
                break
            if hit_tgt:
                exit_idx, exit_raw = k, target_px
                break
            if exit_type == "a":
                pc = c[k - 1]
                if (direction == 1 and c[k] > pc) or (direction == -1 and c[k] < pc):
                    exit_idx, exit_raw = k, c[k]
                    break
            elif exit_type == "c":
                if (direction == 1 and c[k] > sma5[k]) or (direction == -1 and c[k] < sma5[k]):
                    exit_idx, exit_raw = k, c[k]
                    break
        if exit_idx is None:
            exit_idx = j1 - 1
            exit_raw = c[exit_idx]

        exit_fill = exit_raw * (1 - SLIP) if direction == 1 else exit_raw * (1 + SLIP)
        qty = int(NOTIONAL // entry_fill)
        if qty > 0:
            if direction == 1:
                buy_val, sell_val = entry_fill * qty, exit_fill * qty
            else:
                buy_val, sell_val = exit_fill * qty, entry_fill * qty
            gross = sell_val - buy_val
            cost = FUTURES_RT(buy_val, sell_val)
            net = gross - cost
            trades.append({
                "symbol": sym, "dir": "LONG" if direction == 1 else "SHORT",
                "entry_time": dates[j0], "exit_time": dates[exit_idx],
                "entry_px": round(entry_fill, 4), "exit_px": round(exit_fill, 4),
                "qty": qty, "gross": round(gross, 2), "costs": round(cost, 2),
                "net": round(net, 2), "net_bps": round(1e4 * net / (entry_fill * qty), 3),
            })
        day = exit_idx + 1
    return trades


def quick_summary(trades):
    if not trades:
        return None
    t = pd.DataFrame(trades)
    n = len(t)

    def block(sub):
        if sub.empty:
            return {"n": 0, "wr": None, "net_bps": None, "pf": None, "t": None}
        wins = sub.loc[sub.net > 0, "net"].sum()
        losses = -sub.loc[sub.net <= 0, "net"].sum()
        pf = wins / losses if losses > 0 else None
        std = sub["net_bps"].std()
        tt = float(sub["net_bps"].mean() / std * np.sqrt(len(sub))) if len(sub) > 1 and std else 0.0
        return {"n": len(sub), "wr": round(100 * (sub.net > 0).mean(), 1),
                "net_bps": round(sub["net_bps"].mean(), 2),
                "pf": round(pf, 3) if pf is not None else None, "t": round(tt, 2)}

    is_mask = t["entry_time"] < OOS_START
    return {"n": n, **{f"all_{k}": v for k, v in block(t).items()},
            "is": block(t[is_mask]), "oos": block(t[~is_mask])}


def run_arm(spec, symdata, entry_lookup, direction, exit_type, T, S, timestop):
    """entry_lookup: {sym: bool_array}. Returns (spec, summary) or None."""
    trades = []
    for sym, data in symdata.items():
        arr = entry_lookup.get(sym)
        if arr is None or not arr.any():
            continue
        trades += simulate(sym, data, arr, direction, exit_type, T, S, timestop)
    s = quick_summary(trades)
    return (spec, s) if s else None


def spec_str(entry_label, overlay, exit_type, T, S, timestop):
    ex = f"{exit_type}" + (f"_T{T*100:.1f}" if T else "")
    return f"{entry_label}|ov={overlay}|exit={ex}|S={S*100:.1f}|TS={timestop}"


def exit_grid():
    for exit_type, T in EXIT_GRID:
        for S in STOPS:
            for TS in TIMESTOPS:
                yield exit_type, T, S, TS


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true", help="5 symbols, smoke test")
    a = ap.parse_args()

    syms = universe("liquid50")
    if a.quick:
        syms = syms[:5]
    log(f"loading daily bars: {len(syms)} symbols (liquid-50)")
    symdata = {}
    for sym in syms:
        try:
            symdata[sym] = build_signals(load_daily(sym))
        except FileNotFoundError:
            continue
    log(f"loaded {len(symdata)} symbols")

    results = {}  # spec -> summary

    # ---- stage 1: base entries (long + short), all overlays, full exit grid --
    base_entries = [(e, 1) for e in LONG_ENTRIES] + [(e, -1) for e in SHORT_ENTRIES]
    n_arms = len(base_entries) * 2 * len(EXIT_GRID) * len(STOPS) * len(TIMESTOPS)
    log(f"stage 1: {len(base_entries)} entries x 2 overlays x 24 exit-grid = {n_arms} arms")
    done = 0
    for entry_name, direction in base_entries:
        for overlay in ("none", "sma200"):
            entry_lookup = {sym: apply_overlay(d, entry_name, overlay) for sym, d in symdata.items()}
            for exit_type, T, S, TS in exit_grid():
                spec = spec_str(entry_name, overlay, exit_type, T, S, TS)
                r = run_arm(spec, symdata, entry_lookup, direction, exit_type, T, S, TS)
                if r:
                    results[r[0]] = r[1]
                done += 1
        log(f"  stage1: {entry_name} done ({done}/{n_arms} arm-slots)")

    # ---- pick top 3 long entries by best-arm IS net bps (WR>=60 preferred) ---
    def entry_peak(entry_name):
        cands = [v for s, v in results.items() if s.startswith(entry_name + "|")
                  and v["is"]["n"] >= 30]
        if not cands:
            return -1e9
        wr60 = [v for v in cands if (v["is"]["wr"] or 0) >= 60]
        pool = wr60 if wr60 else cands
        return max(v["is"]["net_bps"] for v in pool)

    long_ranked = sorted(LONG_ENTRIES, key=entry_peak, reverse=True)
    top3 = long_ranked[:3]
    combos = [(top3[0], top3[1]), (top3[0], top3[2]), (top3[1], top3[2])]
    log(f"stage 2 combos (top long entries by IS peak: {long_ranked}): {combos}")

    n_combo_arms = len(combos) * len(EXIT_GRID) * len(STOPS) * len(TIMESTOPS)
    log(f"stage 2: {len(combos)} combos x 24 exit-grid = {n_combo_arms} arms (overlay=none)")
    for e1, e2 in combos:
        label = f"{e1}+{e2}"
        entry_lookup = {sym: d["entries"][e1] & d["entries"][e2] for sym, d in symdata.items()}
        for exit_type, T, S, TS in exit_grid():
            spec = spec_str(label, "none", exit_type, T, S, TS)
            r = run_arm(spec, symdata, entry_lookup, 1, exit_type, T, S, TS)
            if r:
                results[r[0]] = r[1]
    log(f"total arms with trades: {len(results)}")

    # ---- rank for deliverable -------------------------------------------
    MIN_N = 30
    eligible = {s: v for s, v in results.items() if v["is"]["n"] >= MIN_N}

    def rank_key(item):
        _, v = item
        wr = v["is"]["wr"] or 0
        return (-(1 if wr >= 60 else 0), -(v["is"]["net_bps"] or -1e9))

    top10 = sorted(eligible.items(), key=rank_key)[:10]
    best3_net = sorted(eligible.items(), key=lambda kv: -(kv[1]["is"]["net_bps"] or -1e9))[:3]
    wr60_arms = sorted(
        [(s, v) for s, v in eligible.items() if (v["is"]["wr"] or 0) >= 60],
        key=lambda kv: -(kv[1]["is"]["net_bps"] or -1e9))
    top3_wr60 = wr60_arms[:3]

    # ---- re-simulate the shortlisted arms for the polished per-year table ---
    def parse_spec_and_resim(spec):
        entry_label, rest = spec.split("|ov=")
        overlay, rest = rest.split("|exit=")
        exitpart, rest = rest.split("|S=")
        Spart, TSpart = rest.split("|TS=")
        S = float(Spart) / 100
        TS = int(TSpart)
        if "_T" in exitpart:
            exit_type, Tpart = exitpart.split("_T")
            T = float(Tpart) / 100
        else:
            exit_type, T = exitpart, None
        if "+" in entry_label:
            e1, e2 = entry_label.split("+")
            entry_lookup = {sym: d["entries"][e1] & d["entries"][e2] for sym, d in symdata.items()}
            direction = 1
        else:
            entry_lookup = {sym: apply_overlay(d, entry_label, overlay) for sym, d in symdata.items()}
            direction = -1 if entry_label.startswith("S") else 1
        trades = []
        for sym, data in symdata.items():
            arr = entry_lookup.get(sym)
            if arr is None or not arr.any():
                continue
            trades += simulate(sym, data, arr, direction, exit_type, T, S, TS)
        return pd.DataFrame(trades)

    shortlist_specs = sorted(set([s for s, _ in top10] + [s for s, _ in best3_net] + [s for s, _ in top3_wr60]))
    log(f"re-simulating {len(shortlist_specs)} shortlisted arms for full metrics")
    full_metrics = {}
    for spec in shortlist_specs:
        tr = parse_spec_and_resim(spec)
        full_metrics[spec] = metrics.summarize(tr, CFG) if len(tr) else None

    verdict_any = any((v["is"]["wr"] or 0) >= 60 and (v["oos"]["net_bps"] or -1) > 0
                       for v in eligible.values())

    report = {
        "strategy": "daily pullback/oversold-bounce mean-reversion, liquid-50, futures",
        "notional": NOTIONAL, "slippage_bp": SLIP * 1e4, "min_n_is": MIN_N,
        "window": CFG["window"],
        "n_arms_total": len(results), "n_arms_eligible": len(eligible),
        "combo_entries": combos,
        "top10_is_wr60_priority": [{"spec": s, **v} for s, v in top10],
        "best3_by_is_net": [{"spec": s, **v} for s, v in best3_net],
        "top3_wr60_by_is_net": [{"spec": s, **v} for s, v in top3_wr60],
        "full_metrics_shortlist": full_metrics,
        "verdict_any_wr60_and_oos_positive": verdict_any,
    }
    out = RESULTS_DIR / "mr_pullback_report.json"
    out.write_text(json.dumps(report, indent=1, default=str))
    log(f"saved: {out}")

    # ---- console summary ---------------------------------------------------
    def fmt_row(s, v):
        return (f"{s:<55} n={v['is']['n']:>4}/{v['oos']['n']:>4}  "
                f"WR={v['is']['wr']:>5}/{v['oos']['wr']!s:<5}  "
                f"net={v['is']['net_bps']:>+7.2f}/{str(v['oos']['net_bps']):<8}  "
                f"PF={str(v['is']['pf']):<6}/{str(v['oos']['pf']):<6}  "
                f"t={v['is']['t']:>+6}/{str(v['oos']['t']):<6}")

    print("\n=== TOP 10 (IS WR>=60% priority, then IS net bps) — IS/OOS side by side ===")
    for s, v in top10:
        print(fmt_row(s, v))
    print("\n=== BEST 3 BY IS NET BPS (regardless of WR) ===")
    for s, v in best3_net:
        print(fmt_row(s, v))
    print(f"\n=== TOP {len(top3_wr60)} WR>=60% ARMS: per-year net bps ===")
    for s, _ in top3_wr60:
        fm = full_metrics.get(s)
        py = fm.get("per_year", {}) if fm else {}
        print(s)
        for y, blk in sorted(py.items()):
            print(f"   {y}: n={blk.get('trades')} net_bps={blk.get('avg_net_bps')}")
    print(f"\nVERDICT: any arm WR>=60% AND OOS net>0? {verdict_any}")


if __name__ == "__main__":
    main()
