"""F4 exit re-engineering — flip risk:reward from inverted to favorable.

ENTRIES FROZEN: reuses F4_refined_alt verbatim from mr_rsi2_final_bt.py
(RSI(3)<10 & close>SMA200 & INDIAVIX>SMA10(VIX), limit fill next day at
signal-close -0.5%, fill=min(open,level) if low<=level, long-only, liquid-50,
F&O-listing-gated, futures costs + 3bp/side slip, 1L notional, signal-day
frozen ATR14). Only the EXIT rules are swept.

F4-original control shape (inverted RR): stop -5% (pct), target +0.75xATR14,
time-stop 8d -> stop_dist >> target_dist (~2.6:1 against the trade). This
script grids stop x profit-side x time-overlay to find exit shapes with
planned RR >= 1.5-2x while keeping net expectancy positive and OOS-robust.

Exit grid (~360 arms + F4-original control):
  stops: {0.75,1.0,1.5,2.0}xATR14 (signal-day frozen) | fixed {1.5%,2.5%}
  profit side:
    a) fixed target {1.5,2.0,2.5,3.0}xATR14
    b) chandelier trail: (highest-high-since-entry - {1.0,1.5,2.0}xATR14),
       replaces the initial stop once the trail level rises above entry,
       ratchets monotonically; trail level lagged one day (computed from
       HH through day i-1, checked against day i's low) -- same
       no-same-day-self-reference convention as the rest of the repo.
    c) breakeven ladder: grid stop -> moved to entry once HH (lagged)
       reaches entry+0.75xATR -> then trails at (HH lagged - 1xATR)
    d) RSI exit: exit at close when RSI(3) > {70,80}, grid stop for downside
  time overlays: max-hold {8,15,25}d (exit close) x early-cut on/off
    (exit day-3 close if close<entry)

Fill honesty (identical to mr_rsi2_final_bt.py): exit checks start
entry-day+1; gap-through level fills at the open; stop checked before
target/trail/rsi-exit same day; no repaint (signal on closed bar i-1,
earliest fill day i).

Selection: qualify on IS (<2025-01-01) only -- net bps>0 every IS year
(2022/23/24) AND realized RR (avg_win_bps/|avg_loss_bps|) >= 1.3 AND
n_IS >= 120. Rank by maximin IS-year net bps. OOS computed once, after
selection, not used to re-pick arms (one-shot).

Usage: PYTHONPATH=backtest python3.11 mr_rsi2_rr_bt.py
"""
import json
import sys
import time as _time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from mr_rsi2_final_bt import (                                   # noqa: E402
    ARMS as F4_ARMS, build_sym_data, build_vix_regime,
    load_listing_gate, simulate as f4_simulate, NOTIONAL, SLIP, CFG, OOS_START,
)
from engine.costs import ROUTES                                   # noqa: E402
from engine.data import RESULTS_DIR, universe                     # noqa: E402

futures_rt = ROUTES["futures"]["fn"]
F4_SPEC = F4_ARMS["F4_refined_alt"]
F4_SIG = F4_SPEC["sig"]
IS_YEARS = ["2022", "2023", "2024"]


# ---- generalized exit simulator (entry block copied verbatim from F4) ------
def simulate_exit(sym, sd, spec, slip=SLIP, gate=True):
    dates, open_, high, low, close = sd["dates"], sd["open"], sd["high"], sd["low"], sd["close"]
    atr = sd["atr"]
    rsi3 = sd["rsi3"]
    sig = F4_SIG(sd)
    stop_type, stop_val = spec["stop_type"], spec["stop_val"]
    profit_type = spec["profit_type"]
    max_hold, early_cut = spec["max_hold"], spec["early_cut"]
    min_entry_date = sd["min_entry_date"] if gate else None

    n = len(close)
    trades = []
    in_pos = False
    entry_i = entry_px = qty = eatr = None
    current_stop = hh = None
    breakeven_triggered = False
    stop_dist0 = target_dist0 = None

    for i in range(1, n):
        was_open = in_pos
        if in_pos:
            hold_days = i - entry_i + 1
            exit_raw = None

            if profit_type == "target_atr":
                target_px = entry_px + spec["target_val"] * eatr
                stop_hit = low[i] <= current_stop
                target_hit = high[i] >= target_px
                if stop_hit:
                    exit_raw = open_[i] if open_[i] <= current_stop else current_stop
                elif target_hit:
                    exit_raw = open_[i] if open_[i] >= target_px else target_px
                elif early_cut and hold_days == 3 and close[i] < entry_px:
                    exit_raw = close[i]
                elif hold_days >= max_hold:
                    exit_raw = close[i]

            elif profit_type == "trail_chandelier":
                trail_level = hh - spec["trail_val"] * eatr
                if trail_level > entry_px:
                    current_stop = max(current_stop, trail_level)
                stop_hit = low[i] <= current_stop
                if stop_hit:
                    exit_raw = open_[i] if open_[i] <= current_stop else current_stop
                elif early_cut and hold_days == 3 and close[i] < entry_px:
                    exit_raw = close[i]
                elif hold_days >= max_hold:
                    exit_raw = close[i]

            elif profit_type == "breakeven_ladder":
                if not breakeven_triggered and hh >= entry_px + 0.75 * eatr:
                    breakeven_triggered = True
                if breakeven_triggered:
                    trail_level = hh - 1.0 * eatr
                    current_stop = max(current_stop, entry_px, trail_level)
                stop_hit = low[i] <= current_stop
                if stop_hit:
                    exit_raw = open_[i] if open_[i] <= current_stop else current_stop
                elif early_cut and hold_days == 3 and close[i] < entry_px:
                    exit_raw = close[i]
                elif hold_days >= max_hold:
                    exit_raw = close[i]

            else:  # rsi_exit
                stop_hit = low[i] <= current_stop
                rsi_hit = rsi3[i] > spec["rsi_thresh"]
                if stop_hit:
                    exit_raw = open_[i] if open_[i] <= current_stop else current_stop
                elif rsi_hit:
                    exit_raw = close[i]
                elif early_cut and hold_days == 3 and close[i] < entry_px:
                    exit_raw = close[i]
                elif hold_days >= max_hold:
                    exit_raw = close[i]

            if exit_raw is not None:
                exit_fill = exit_raw * (1 - slip)
                gross = (exit_fill - entry_px) * qty
                cost = futures_rt(entry_px * qty, exit_fill * qty)
                trades.append({
                    "symbol": sym, "dir": "LONG", "entry_time": str(dates[entry_i]),
                    "exit_time": str(dates[i]), "entry_px": entry_px, "exit_px": exit_fill,
                    "qty": qty, "gross": gross, "costs": cost, "net": gross - cost,
                    "stop_dist": stop_dist0, "target_dist": target_dist0})
                in_pos = False
            elif profit_type in ("trail_chandelier", "breakeven_ladder"):
                hh = max(hh, high[i])       # lagged HH: available from day i+1

        if (not was_open) and sig[i - 1]:
            if min_entry_date is not None and str(dates[i]) < min_entry_date:
                continue
            level = close[i - 1] * 0.995
            l = low[i]
            if not (isinstance(l, float) and np.isnan(l)) and l <= level:
                raw_entry = min(open_[i], level)
                fill = raw_entry * (1 + slip)
                q = int(NOTIONAL // fill)
                if q > 0:
                    in_pos, entry_i, entry_px, qty, eatr = True, i, fill, q, atr[i - 1]
                    current_stop = (entry_px * (1 - stop_val / 100.0) if stop_type == "pct"
                                     else entry_px - stop_val * eatr)
                    hh = high[i]
                    breakeven_triggered = False
                    if profit_type == "target_atr":
                        stop_dist0 = entry_px - current_stop
                        target_dist0 = spec["target_val"] * eatr
                    else:
                        stop_dist0 = target_dist0 = None
    if in_pos:
        exit_fill = close[-1] * (1 - slip)
        gross = (exit_fill - entry_px) * qty
        cost = futures_rt(entry_px * qty, exit_fill * qty)
        trades.append({
            "symbol": sym, "dir": "LONG", "entry_time": str(dates[entry_i]),
            "exit_time": str(dates[-1]), "entry_px": entry_px, "exit_px": exit_fill,
            "qty": qty, "gross": gross, "costs": cost, "net": gross - cost,
            "stop_dist": stop_dist0, "target_dist": target_dist0})
    return trades


def run_arm(syms, sym_data, spec, slip=SLIP, gate=True):
    trades = []
    for sym in syms:
        sd = sym_data.get(sym)
        if sd is None:
            continue
        trades.extend(simulate_exit(sym, sd, spec, slip=slip, gate=gate))
    return pd.DataFrame(trades)


# F4-original exit shape expressed in this script's spec format (stop -5% pct,
# target 0.75xATR, ts8, no early cut) -- routed through simulate_exit so the
# control row gets stop_dist/target_dist too; cross-checked against
# f4_simulate() (byte-identical trades expected -- see smoke test).
CONTROL_SPEC = dict(stop_type="pct", stop_val=5.0, profit_type="target_atr",
                     target_val=0.75, max_hold=8, early_cut=False)


# ---- grid ---------------------------------------------------------------
STOPS = [("atr", 0.75), ("atr", 1.0), ("atr", 1.5), ("atr", 2.0),
         ("pct", 1.5), ("pct", 2.5)]
TARGETS_ATR = [1.5, 2.0, 2.5, 3.0]
TRAIL_MULTS = [1.0, 1.5, 2.0]
RSI_THRESH = [70, 80]
MAX_HOLDS = [8, 15, 25]
EARLY_CUTS = [False, True]


def build_grid():
    specs = {}
    for stype, sval in STOPS:
        stag = f"{stype}{sval}"
        for tval in TARGETS_ATR:
            for mh in MAX_HOLDS:
                for ec in EARLY_CUTS:
                    name = f"stop_{stag}|tgt{tval}xATR|ts{mh}|ec{int(ec)}"
                    specs[name] = dict(stop_type=stype, stop_val=sval, profit_type="target_atr",
                                        target_val=tval, max_hold=mh, early_cut=ec)
        for trail in TRAIL_MULTS:
            for mh in MAX_HOLDS:
                for ec in EARLY_CUTS:
                    name = f"stop_{stag}|trail{trail}xATR|ts{mh}|ec{int(ec)}"
                    specs[name] = dict(stop_type=stype, stop_val=sval, profit_type="trail_chandelier",
                                        trail_val=trail, max_hold=mh, early_cut=ec)
        for mh in MAX_HOLDS:
            for ec in EARLY_CUTS:
                name = f"stop_{stag}|beladder|ts{mh}|ec{int(ec)}"
                specs[name] = dict(stop_type=stype, stop_val=sval, profit_type="breakeven_ladder",
                                    max_hold=mh, early_cut=ec)
        for rt in RSI_THRESH:
            for mh in MAX_HOLDS:
                for ec in EARLY_CUTS:
                    name = f"stop_{stag}|rsi{rt}|ts{mh}|ec{int(ec)}"
                    specs[name] = dict(stop_type=stype, stop_val=sval, profit_type="rsi_exit",
                                        rsi_thresh=rt, max_hold=mh, early_cut=ec)
    return specs


# ---- stats ----------------------------------------------------------------
def with_bps(t):
    if len(t):
        t = t.copy()
        t["net_bps"] = 1e4 * t["net"] / (t["entry_px"] * t["qty"])
    return t


def block(t):
    if len(t) == 0:
        return {"trades": 0, "win_rate_pct": None, "profit_factor": None, "avg_net_bps": None,
                "avg_win_bps": None, "avg_loss_bps": None, "realized_rr": None,
                "avg_net_per_trade": None, "total_net": None, "tstat": None, "worst_trade_bps": None}
    net, bps = t["net"], t["net_bps"]
    wins_bps, losses_bps = bps[net > 0], bps[net <= 0]
    avg_win = float(wins_bps.mean()) if len(wins_bps) else None
    avg_loss = float(losses_bps.mean()) if len(losses_bps) else None
    realized_rr = (avg_win / abs(avg_loss)) if (avg_win is not None and avg_loss) else None
    wins_sum, losses_sum = net[net > 0].sum(), -net[net <= 0].sum()
    pf = float(wins_sum / losses_sum) if losses_sum > 0 else None
    tstat = float(net.mean() / net.std() * np.sqrt(len(net))) if len(net) > 1 and net.std() else 0.0
    return {
        "trades": int(len(t)),
        "win_rate_pct": round(100 * float((net > 0).mean()), 1),
        "profit_factor": round(pf, 3) if pf is not None else None,
        "avg_net_bps": round(float(bps.mean()), 2),
        "avg_win_bps": round(avg_win, 2) if avg_win is not None else None,
        "avg_loss_bps": round(avg_loss, 2) if avg_loss is not None else None,
        "realized_rr": round(realized_rr, 2) if realized_rr is not None else None,
        "avg_net_per_trade": round(float(net.mean()), 1),
        "total_net": round(float(net.sum())),
        "tstat": round(tstat, 2),
        "worst_trade_bps": round(float(bps.min()), 2),
    }


def per_year(t):
    return {y: block(g) for y, g in t.groupby(t["exit_time"].str[:4])}


def planned_rr_of(t):
    if len(t) == 0 or "stop_dist" not in t.columns:
        return None
    m = t.dropna(subset=["stop_dist", "target_dist"])
    if len(m) == 0 or (m["stop_dist"] <= 0).all():
        return None
    r = m["target_dist"] / m["stop_dist"]
    r = r[np.isfinite(r)]
    return round(float(r.mean()), 2) if len(r) else None


def evaluate(name, spec, trades_df):
    t = with_bps(trades_df)
    is_t = t[t["entry_time"] < OOS_START] if len(t) else t
    oos_t = t[t["entry_time"] >= OOS_START] if len(t) else t
    is_py = per_year(is_t) if len(is_t) else {}
    is_b, oos_b = block(is_t), block(oos_t)
    prr = planned_rr_of(t)
    all_py = per_year(t) if len(t) else {}          # full-history (2022-2026) view for reporting

    is_years_ok = all(is_py.get(y, {}).get("trades", 0) > 0
                       and is_py[y]["avg_net_bps"] is not None
                       and is_py[y]["avg_net_bps"] > 0 for y in IS_YEARS)
    rr_ok = is_b["realized_rr"] is not None and is_b["realized_rr"] >= 1.3
    n_ok = is_b["trades"] >= 120
    qualify = is_years_ok and rr_ok and n_ok
    maximin = (min(is_py[y]["avg_net_bps"] for y in IS_YEARS)
               if all(y in is_py and is_py[y]["trades"] > 0 for y in IS_YEARS) else -1e9)

    return {"name": name, "spec": spec, "planned_rr": prr, "is": is_b, "oos": oos_b,
            "is_per_year": is_py, "all_per_year": all_py, "qualify": qualify,
            "maximin_is_year_bps": maximin}


def main():
    t0 = _time.time()
    listing_gate = load_listing_gate()
    syms50 = universe("liquid50")
    vix_above = build_vix_regime()
    sym_data = build_sym_data(syms50, vix_above, listing_gate)
    print(f"[{_time.time()-t0:.0f}s] loaded {len(sym_data)}/{len(syms50)} symbols")

    grid = build_grid()
    print(f"[{_time.time()-t0:.0f}s] grid built: {len(grid)} arms")

    results = []
    for i, (name, spec) in enumerate(grid.items(), 1):
        trades_df = run_arm(syms50, sym_data, spec)
        results.append(evaluate(name, spec, trades_df))
        if i % 60 == 0:
            print(f"[{_time.time()-t0:.0f}s] {i}/{len(grid)} arms done")

    control_trades = run_arm(syms50, sym_data, CONTROL_SPEC)
    control = evaluate("F4_original_control", CONTROL_SPEC, control_trades)
    print(f"[{_time.time()-t0:.0f}s] all {len(grid)} arms + control simulated "
          f"({sum(r['is']['trades'] + r['oos']['trades'] for r in results)} total trades)")

    qualifying = [r for r in results if r["qualify"]]
    qualifying.sort(key=lambda r: -r["maximin_is_year_bps"])
    top10 = qualifying[:10]
    top5_names = [r["name"] for r in qualifying[:5]]
    print(f"[{_time.time()-t0:.0f}s] {len(qualifying)}/{len(grid)} arms qualify on IS; "
          f"top5 -> one-shot OOS: {top5_names}")

    report = {
        "strategy": "F4 exit re-engineering (entries frozen)",
        "window": CFG["window"], "notional": NOTIONAL, "base_slippage_bp": 3.0,
        "costs": "futures", "universe": "liquid50", "n_arms": len(grid),
        "qualification": "net bps>0 every IS year (2022/23/24) AND realized_rr>=1.3 AND n_IS>=120",
        "ranking": "maximin IS-year net bps, descending",
        "control_F4_original": control,
        "n_qualifying": len(qualifying),
        "top5_selected_for_oos": top5_names,
        "top10_is_qualifying": top10,
        "all_arms": results,
    }
    out = RESULTS_DIR / "mr_rsi2_rr_report.json"
    out.write_text(json.dumps(report, indent=1, default=str))
    print(f"[{_time.time()-t0:.0f}s] saved {out}")

    print("\n=== CONTROL: F4_original ===")
    print(f"IS  n={control['is']['trades']} WR={control['is']['win_rate_pct']} "
          f"bps={control['is']['avg_net_bps']} RR={control['is']['realized_rr']} "
          f"planned_RR={control['planned_rr']} PF={control['is']['profit_factor']} t={control['is']['tstat']}")
    print(f"OOS n={control['oos']['trades']} WR={control['oos']['win_rate_pct']} "
          f"bps={control['oos']['avg_net_bps']} RR={control['oos']['realized_rr']} "
          f"PF={control['oos']['profit_factor']} t={control['oos']['tstat']}")

    print("\n=== TOP 10 IS-QUALIFYING ARMS ===")
    for r in top10:
        print(f"{r['name']:45s} plannedRR={r['planned_rr']} | "
              f"IS n={r['is']['trades']} WR={r['is']['win_rate_pct']} bps={r['is']['avg_net_bps']} "
              f"RR={r['is']['realized_rr']} PF={r['is']['profit_factor']} t={r['is']['tstat']} | "
              f"OOS n={r['oos']['trades']} WR={r['oos']['win_rate_pct']} bps={r['oos']['avg_net_bps']} "
              f"RR={r['oos']['realized_rr']} PF={r['oos']['profit_factor']} t={r['oos']['tstat']}")

    print(f"\ntotal runtime {_time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
