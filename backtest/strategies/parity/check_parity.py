"""Phase-1 verify gate: engine runs must reproduce the old scripts' committed
numbers EXACTLY (at each target's recorded precision).

Targets:
  results/summary_baseline_15m.json   <- p1_fourcond_baseline_{eod,flip,sl_tp,trail}
  results/st_overnight_summary.json   <- p1_st_overnight_{a,b,c}
  results/overnight_summary.json      <- p1_overnight_{futures,futures_c,cash}

Recomputes each old script's own summary code over the engine's trade files
(replicating the old record-time rounding), then diffs field by field.
Float-sum targets (overnight_summary) allow <0.01 rupee for op-order ulps.

Run:  python3.11 strategies/parity/check_parity.py   (from backtest/)
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

BT = Path(__file__).resolve().parents[2]
RES = BT / "results"
RUNS = RES / "runs"

FAIL = []


def _run_trades(name):
    dirs = sorted(RUNS.glob(f"{name}_*"))
    if not dirs:
        FAIL.append(f"{name}: no engine run found")
        return None
    f = dirs[-1] / "trades.csv.gz"
    return pd.read_csv(f) if f.exists() else pd.DataFrame()


def check(tag, got, want):
    if got != want:
        FAIL.append(f"{tag}: engine={got!r} target={want!r}")
        print(f"  FAIL {tag}: engine={got!r} target={want!r}")
    else:
        print(f"  ok   {tag} = {want!r}")


def check_close(tag, got, want, tol):
    if abs(got - want) > tol:
        FAIL.append(f"{tag}: engine={got!r} target={want!r} (tol {tol})")
        print(f"  FAIL {tag}: engine={got!r} target={want!r} |Δ|={abs(got-want):.6f}")
    else:
        print(f"  ok   {tag} = {want!r} (|Δ|={abs(got-want):.2e})")


# ================= 1. baseline 15m (backtest.py summarize port) =============
def old_baseline_summary(t, notional=100_000):
    """backtest.py summarize() over record-rounded trades."""
    t = t.copy()
    for c in ("gross", "costs", "net"):
        t[c] = t[c].round(2)
    net = t["net"]
    wins, losses = net[net > 0], net[net <= 0]
    daily = t.groupby(t["exit_time"].str[:10])["net"].sum()
    equity = daily.cumsum()
    dd = (equity - equity.cummax()).min()
    tstat = float(net.mean() / net.std() * np.sqrt(len(net))) if len(net) > 1 and net.std() else 0.0
    return {
        "trades": len(t),
        "win_rate_pct": round(100 * len(wins) / len(t), 1),
        "profit_factor": round(wins.sum() / abs(losses.sum()), 2) if losses.sum() else None,
        "avg_net_per_trade": round(net.mean(), 1),
        "avg_net_pct": round(100 * net.mean() / notional, 3),
        "tstat": round(tstat, 2),
        "total_net": round(net.sum()),
        "total_costs": round(t["costs"].sum()),
        "total_gross": round(t["gross"].sum()),
        "max_drawdown": round(dd),
        "long_trades": int((t["dir"] == "LONG").sum()),
        "short_trades": int((t["dir"] == "SHORT").sum()),
        "by_year_net": {y: round(v) for y, v in
                        t.groupby(t["exit_time"].str[:4])["net"].sum().items()},
    }


def gate_baseline():
    target = json.loads((RES / "summary_baseline_15m.json").read_text())
    for variant in ("eod", "flip", "sl_tp", "trail"):
        print(f"\n-- baseline {variant} vs summary_baseline_15m.json --")
        t = _run_trades(f"p1_fourcond_baseline_{variant}")
        if t is None:
            continue
        got = old_baseline_summary(t)
        want = target["variants"][variant]
        for k, w in want.items():
            check(f"baseline.{variant}.{k}", got.get(k), w)


# ================= 2. st overnight (st_overnight_bt.py summarize port) ======
def old_st_summary(t):
    t = t.copy()
    t["gross_bps"] = t["gross_bps"].round(2)
    t["net_bps"] = t["net_bps"].round(2)
    t["net"] = t["net"].round(2)
    t["days"] = t["days"].round(2)
    t["exit_time"] = pd.to_datetime(t["exit_time"])
    wins = t[t["net"] > 0]
    losses = t[t["net"] <= 0]
    return {
        "trades": len(t),
        "win_rate_pct": round(100 * len(wins) / len(t), 1),
        "profit_factor": round(wins["net"].sum() / max(1e-9, -losses["net"].sum()), 2),
        "avg_gross_bps": round(t["gross_bps"].mean(), 1),
        "avg_net_bps": round(t["net_bps"].mean(), 1),
        "t_stat": round(t["net_bps"].mean() / (t["net_bps"].std() / np.sqrt(len(t))), 1),
        "total_net": round(t["net"].sum()),
        "avg_hold_days": round(t["days"].mean(), 2),
        "by_year_net_bps": {str(y): round(g["net_bps"].mean(), 1)
                            for y, g in t.groupby(t["exit_time"].dt.year)},
        "by_year_trades": {str(y): len(g)
                           for y, g in t.groupby(t["exit_time"].dt.year)},
    }


def gate_st_overnight():
    target = json.loads((RES / "st_overnight_summary.json").read_text())
    for run, arm in (("p1_st_overnight_a", "A_raw"), ("p1_st_overnight_b", "B_window"),
                     ("p1_st_overnight_c", "C_window_vol")):
        print(f"\n-- {run} vs st_overnight_summary.json {arm} --")
        t = _run_trades(run)
        if t is None:
            continue
        got = old_st_summary(t)
        want = target["arms"][arm]
        for k, w in want.items():
            g = got.get(k)
            if k == "total_net":
                check_close(f"st.{arm}.{k}", float(g), float(w), 1.0)  # sum of 2dp roundings
            else:
                check(f"st.{arm}.{k}", g, w)


# ================= 3. overnight_bt scenarios (raw float sums) ===============
def gate_overnight():
    target = json.loads((RES / "overnight_summary.json").read_text())
    for run, sc in (("p1_overnight_futures", "futures"),
                    ("p1_overnight_futures_c", "futures_c"),
                    ("p1_overnight_cash", "cash_btst")):
        print(f"\n-- {run} vs overnight_summary.json {sc} --")
        t = _run_trades(run)
        if t is None:
            continue
        full = float(t["net"].sum())
        oos = float(t.loc[t["exit_time"] >= "2025-01-01", "net"].sum())
        check_close(f"on.{sc}.full", full, target[sc]["full"], 0.01)
        check_close(f"on.{sc}.oos", oos, target[sc]["oos"], 0.01)


if __name__ == "__main__":
    gate_baseline()
    gate_st_overnight()
    gate_overnight()
    print("\n" + "=" * 70)
    if FAIL:
        print(f"PARITY GATE: FAIL ({len(FAIL)} mismatches)")
        for f in FAIL:
            print(" -", f)
        sys.exit(1)
    print("PARITY GATE: PASS — engine reproduces all old numbers")
