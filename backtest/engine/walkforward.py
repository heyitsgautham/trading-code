"""Walk-forward harness: tune on N months, test on the next M, roll forward.

The only output that matters is the STITCHED OOS-ONLY equity curve — the
concatenation of every window's test trades under that window's train-selected
winner. Guards (per plan): grid-size warning (parameter-count overfit),
min-trades-per-window floor (carry the previous winner when train is thin).

Config (YAML):
  name: wf_something
  base: relative/path/to/base_config.yaml   # a normal engine config
  grid:                                     # dotted keys into the base config
    signal_params.adx_thr: [null, 20, 25]
    signal_params.confirm_bars: [0, 2]
  train_months: 12
  test_months: 3
  metric: avg_net_bps                       # picked on train-window trades
  min_trades_per_window: 30

Cost note: each grid point is executed ONCE over the full span; windows then
slice trades by entry_time. Valid because signals/fills don't depend on window
boundaries — selection only ever *reads* the train slice.
"""

import hashlib
import itertools
import json
import logging
import time
from datetime import datetime
from pathlib import Path

import pandas as pd
import yaml

from . import metrics, registry
from .data import RUNS_DIR
from .report import render_html
from .runner import execute, load_config
from .schema import validate_wf_config

GRID_WARN = 16
logger = logging.getLogger("engine.walkforward")


def _set_dotted(cfg, key, value):
    parts = key.split(".")
    d = cfg
    for p in parts[:-1]:
        d = d.setdefault(p, {})
    d[parts[-1]] = value


def _metric(trades, name):
    if len(trades) == 0:
        return float("-inf")
    if name == "avg_net_bps":
        return (
            float(trades["net_bps"].mean())
            if "net_bps" in trades
            else float(1e4 * trades["net"].mean() / (trades["entry_px"] * trades["qty"]).mean())
        )
    if name == "total_net":
        return float(trades["net"].sum())
    if name == "profit_factor":
        w = trades.loc[trades["net"] > 0, "net"].sum()
        l = -trades.loc[trades["net"] <= 0, "net"].sum()
        return float(w / l) if l > 0 else float("inf")
    raise ValueError(f"unknown metric {name}")


def run_wf(wf_path, force=False, log=None):
    log = log or logger.info
    wf = yaml.safe_load(Path(wf_path).read_text())
    validate_wf_config(wf)
    name = wf["name"]
    base_path = (Path(wf_path).resolve().parent / wf["base"]).resolve()
    base = load_config(base_path)  # selection only reads train slices;
    # test slices are forward-only
    grid_spec = wf["grid"]
    train_m, test_m = int(wf["train_months"]), int(wf["test_months"])
    metric_name = wf.get("metric", "avg_net_bps")
    floor = int(wf.get("min_trades_per_window", 30))

    keys = list(grid_spec)
    combos = list(itertools.product(*(grid_spec[k] for k in keys)))
    if len(combos) > GRID_WARN:
        log(
            f"WARNING: grid has {len(combos)} points — parameter-count overfit "
            f"risk (guard threshold {GRID_WARN}). Every extra knob is a way to "
            "fit the past."
        )

    h = hashlib.sha256(
        json.dumps({"wf": wf, "base": base}, sort_keys=True, default=str).encode()
    ).hexdigest()
    prior = registry.find(h)
    if prior and not force:
        log(f"ALREADY TESTED: run #{prior[0]} '{prior[2]}' at {prior[1]} -> {prior[3]}")
        return None

    t0 = time.time()
    # one full-span execution per grid point
    variants = {}
    for combo in combos:
        cfg = json.loads(json.dumps(base))  # deep copy
        label = []
        for k, v in zip(keys, combo):
            _set_dotted(cfg, k, v)
            label.append(f"{k.split('.')[-1]}={v}")
        label = ",".join(label)
        log(f"[grid] {label}")
        trades, stamp = execute(cfg, base_path.parent, log=lambda m: None)
        if not trades.empty:
            trades["entry_ts"] = pd.to_datetime(trades["entry_time"])
        variants[label] = trades
        log(f"[grid] {label}: {len(trades):,} trades")

    # roll windows over the base IS start -> data end
    start = pd.Timestamp(str(base["window"]["is"][0]))
    end = max((t["entry_ts"].max() for t in variants.values() if len(t)), default=start)
    windows, t = [], start
    while t + pd.DateOffset(months=train_m) < end:
        tr0, tr1 = t, t + pd.DateOffset(months=train_m)
        te1 = tr1 + pd.DateOffset(months=test_m)
        windows.append((tr0, tr1, min(te1, end + pd.Timedelta(1, unit="D"))))
        t = t + pd.DateOffset(months=test_m)

    stitched, rows, prev_winner = [], [], None
    for tr0, tr1, te1 in windows:
        scores = {}
        for label, tr in variants.items():
            if tr.empty:
                continue
            sl = tr[(tr["entry_ts"] >= tr0) & (tr["entry_ts"] < tr1)]
            if len(sl) >= floor:
                scores[label] = _metric(sl, metric_name)
        if scores:
            winner = max(scores, key=scores.get)
            prev_winner = winner
            carried = False
        elif prev_winner:  # thin window: carry previous winner
            winner, carried = prev_winner, True
        else:
            continue
        test = variants[winner]
        test = test[(test["entry_ts"] >= tr1) & (test["entry_ts"] < te1)].copy()
        test["wf_window"] = f"{tr1.date()}..{te1.date()}"
        test["wf_winner"] = winner
        stitched.append(test)
        rows.append(
            {
                "train": f"{tr0.date()}..{tr1.date()}",
                "test": f"{tr1.date()}..{te1.date()}",
                "winner": winner,
                "carried": carried,
                "train_metric": round(scores.get(winner, float("nan")), 2) if scores else None,
                "test_n": len(test),
                "test_net_bps": round(float(test["net_bps"].mean()), 2) if len(test) else None,
            }
        )

    stitched = pd.concat(stitched).drop(columns=["entry_ts"]) if stitched else pd.DataFrame()
    summary = metrics.summarize(stitched, base)
    summary["windows"] = rows
    tm = [r["train_metric"] for r in rows if r["train_metric"] is not None]
    tn = [r["test_net_bps"] for r in rows if r["test_net_bps"] is not None]
    summary["wf_gap"] = {
        "mean_train_metric": round(sum(tm) / len(tm), 2) if tm else None,
        "mean_test_net_bps": round(sum(tn) / len(tn), 2) if tn else None,
    }

    run_dir = RUNS_DIR / f"{name}_{h[:8]}"
    run_dir.mkdir(parents=True, exist_ok=True)
    if not stitched.empty:
        stitched.to_csv(run_dir / "trades.csv.gz", index=False, compression="gzip")
    report = {
        "name": name,
        "config_hash": h,
        "config": {**base, "wf": wf, "notes": wf.get("notes", "")},
        "summary": summary,
        "validated": False,
        "data_stamp": {"windows": len(rows), "grid": len(combos)},
        "ts": datetime.now().isoformat(timespec="seconds"),
        "runtime_s": round(time.time() - t0, 1),
    }
    (run_dir / "report.json").write_text(json.dumps(report, indent=1, default=str))
    (run_dir / "report.html").write_text(render_html(report))

    head = summary["headline"]
    registry.insert(
        {
            "ts": report["ts"],
            "name": name,
            "config_hash": h,
            "config_json": json.dumps({"wf": wf}, default=str),
            "universe": str(base["universe"]),
            "timeframe": base["timeframe"],
            "exit_type": f"wf:{base['exit']['type']}",
            "costs_route": base["costs"]["route"],
            "slippage_bp": base["slippage_bp"],
            "purpose": "walk_forward",
            "trades": head.get("trades", 0),
            "net_bps": head.get("avg_net_bps"),
            "pf": head.get("profit_factor"),
            "tstat": head.get("tstat"),
            "total_net": head.get("total_net"),
            "max_dd": head.get("max_drawdown"),
            "win_rate": head.get("win_rate_pct"),
            "oos_net_bps": summary.get("oos", {}).get("avg_net_bps"),
            "validated": 0,
            "run_dir": str(run_dir),
            "data_stamp": json.dumps(report["data_stamp"]),
        }
    )

    log(f"\n== {name} (walk-forward) ==")
    log(
        f"stitched OOS-only curve: trades={head.get('trades', 0):,} "
        f"net={head.get('avg_net_bps')}bps PF={head.get('profit_factor')} "
        f"t={head.get('tstat')}"
    )
    log(
        f"wf gap: mean train metric {summary['wf_gap']['mean_train_metric']} "
        f"-> mean forward-test {summary['wf_gap']['mean_test_net_bps']} net bps"
    )
    for r in rows:
        log(
            f"  {r['test']}  winner={r['winner']}{' (carried)' if r['carried'] else ''}"
            f"  train={r['train_metric']}  test={r['test_net_bps']} ({r['test_n']} tr)"
        )
    log(f"report: {run_dir / 'report.html'}")
    return report
