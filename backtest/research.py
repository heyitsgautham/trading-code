#!/usr/bin/env python3
"""Walk-forward research over the alert-system confluence strategy.

Honest protocol — parameters are chosen on IN-SAMPLE data only, and the final
verdict comes from OUT-OF-SAMPLE data the tuning never saw:

  IS  (in-sample):     data start (2022-02, post warm-up) -> 2025-01-01
  OOS (out-of-sample): 2025-01-01 -> today

  Stage A: 36 entry-filter configs (fresh-only x volume-multiplier x
           MACD-momentum x entry-window), all with the plain EOD exit, on IS.
  Stage B: top entry configs x 11 exit rules (eod / flip / stop-target grid /
           trailing grid), on IS.
  Stage C: best combos + untouched baseline re-run on OOS -> final report.

Run:  python research.py            # full universe (whatever is downloaded)
      python research.py --limit 8  # smoke test on 8 symbols
Writes backtest/results/research_report.json and prints stage tables.
"""
import argparse
import json
import time
from datetime import time as dtime
from itertools import product

import pandas as pd

from backtest import (
    DATA_DIR,
    RESULTS_DIR,
    WARMUP_DAYS,
    build_signals,
    components,
    load_1m,
    resample,
    simulate_symbol,
    summarize,
)

IS_END = "2025-01-01"          # tune before this date, judge after it
TIMEFRAME = 15
NOTIONAL = 100_000

ENTRY_GRID = [
    {"fresh": f, "vol_mult": vm, "hist": hr, "window": w}
    for f, vm, hr, w in product(
        (False, True), (1.0, 1.25, 1.5), (False, True),
        (("09:15", "14:30"), ("09:30", "13:00"), ("10:00", "14:30")))
]
BASELINE_ENTRY = ENTRY_GRID[0]   # no filters, full window = today's live scanner

EXIT_GRID = ([{"variant": "eod"}, {"variant": "flip"}]
             + [{"variant": "sl_tp", "sl": sl, "tp": tp}
                for sl, tp in ((0.004, 0.008), (0.005, 0.010), (0.006, 0.012),
                               (0.008, 0.016), (0.004, 0.012), (0.005, 0.015))]
             + [{"variant": "trail", "trail": t} for t in (0.005, 0.0075, 0.010)])

MIN_TRADES_IS = 400              # below this a config is statistical noise


def ekey(e):
    k = f"fresh={int(e['fresh'])} vmult={e['vol_mult']} hist={int(e['hist'])} win={e['window'][0]}-{e['window'][1]}"
    if e.get("max_per_day"):
        k += " 1pd" if e["max_per_day"] == 1 else f" {e['max_per_day']}pd"
    if e.get("direction", "both") != "both":
        k += f" {e['direction']}"
    if e.get("fade"):
        k += " FADE"
    return k


def xkey(x):
    v = x["variant"]
    if v == "sl_tp":
        return f"sl_tp {x['sl'] * 100:.1f}/{x['tp'] * 100:.1f}%"
    if v == "trail":
        return f"trail {x['trail'] * 100:.2f}%"
    return v


def params_for(entry, exit_cfg):
    return {"notional": NOTIONAL,
            "estart": dtime(*map(int, entry["window"][0].split(":"))),
            "cutoff": dtime(*map(int, entry["window"][1].split(":"))),
            "max_per_day": entry.get("max_per_day", 0),
            "sl": exit_cfg.get("sl", 0.005), "tp": exit_cfg.get("tp", 0.010),
            "trail": exit_cfg.get("trail", 0.0075), "slip": 0.0002}


class Acc:
    """Streaming per-config stats (no trade lists in memory)."""

    def __init__(self):
        self.n = self.s1 = self.s2 = self.wsum = self.lsum = 0.0
        self.wn = 0
        self.costs = self.gross = 0.0

    def add(self, trades):
        for t in trades:
            net = t["net"]
            self.n += 1
            self.s1 += net
            self.s2 += net * net
            if net > 0:
                self.wsum += net
                self.wn += 1
            else:
                self.lsum += net
            self.costs += t["costs"]
            self.gross += t["gross"]

    def stats(self):
        if self.n < 2:
            return {"trades": int(self.n)}
        mean = self.s1 / self.n
        var = max(self.s2 / self.n - mean * mean, 1e-9)
        sd = var ** 0.5
        return {"trades": int(self.n),
                "win_rate_pct": round(100 * self.wn / self.n, 1),
                "profit_factor": round(self.wsum / abs(self.lsum), 2) if self.lsum else None,
                "avg_net_per_trade": round(mean, 1),
                "tstat": round(mean / sd * self.n ** 0.5, 2),
                "total_net": round(self.s1),
                "total_gross": round(self.gross),
                "total_costs": round(self.costs)}


def each_symbol(syms, timeframe):
    """Yield (sym, components-frame) one at a time; symbol-major keeps RAM flat."""
    for k, sym in enumerate(syms, 1):
        try:
            cdf = components(resample(load_1m(sym), timeframe))
        except Exception as e:
            print(f"  {sym}: SKIP ({e})", flush=True)
            continue
        start = cdf["datetime"].min() + pd.Timedelta(WARMUP_DAYS, unit="D")
        yield k, sym, cdf[cdf["datetime"] >= start].reset_index(drop=True)


def run_configs(syms, combos, date_from, date_to, label, timeframe=TIMEFRAME,
                keep_trades=False):
    """combos: list of (entry, exit) dicts. Returns {key: Acc or trade list}."""
    out = {ekey(e) + " | " + xkey(x): ([] if keep_trades else Acc()) for e, x in combos}
    t0 = time.time()
    for k, sym, cdf in each_symbol(syms, timeframe):
        mask = pd.Series(True, index=cdf.index)
        if date_from:
            mask &= cdf["datetime"] >= pd.Timestamp(date_from)
        if date_to:
            mask &= cdf["datetime"] < pd.Timestamp(date_to)
        base = cdf[mask].reset_index(drop=True)
        done = {}
        for e, x in combos:
            sk = (e["fresh"], e["vol_mult"], e["hist"],
                  e.get("fade", False), e.get("direction", "both"))
            if sk not in done:
                done[sk] = build_signals(base.copy(), vol_mult=e["vol_mult"],
                                         hist_rising=e["hist"], fresh_only=e["fresh"],
                                         fade=e.get("fade", False),
                                         direction=e.get("direction", "both"))
            trades = simulate_symbol(sym, done[sk], x["variant"], params_for(e, x))
            key = ekey(e) + " | " + xkey(x)
            out[key].extend(trades) if keep_trades else out[key].add(trades)
        if k % 25 == 0 or k == len(syms):
            print(f"  [{label}] ({k}/{len(syms)}) {sym}  "
                  f"{time.time() - t0:.0f}s elapsed", flush=True)
    return out


def print_table(title, rows):
    print(f"\n--- {title} ---")
    cols = ["trades", "win_rate_pct", "profit_factor", "avg_net_per_trade",
            "tstat", "total_net", "total_gross", "total_costs"]
    print(f"{'config':58} " + " ".join(f"{c[:12]:>12}" for c in cols))
    for key, s in rows:
        print(f"{key:58} " + " ".join(f"{str(s.get(c, '-')):>12}" for c in cols))


ROUND2_ENTRIES = [
    {"fresh": False, "vol_mult": 1.0, "hist": False, "window": ("09:15", "14:30")},  # baseline
    {"fresh": True, "vol_mult": 1.5, "hist": False, "window": ("10:00", "14:30")},
    {"fresh": True, "vol_mult": 1.5, "hist": False, "window": ("10:00", "14:30"), "max_per_day": 1},
    {"fresh": True, "vol_mult": 2.0, "hist": False, "window": ("10:00", "14:30"), "max_per_day": 1},
    {"fresh": True, "vol_mult": 1.5, "hist": False, "window": ("10:00", "14:30"), "max_per_day": 1, "direction": "long"},
    {"fresh": True, "vol_mult": 1.5, "hist": False, "window": ("10:00", "14:30"), "max_per_day": 1, "direction": "short"},
    {"fresh": True, "vol_mult": 1.5, "hist": False, "window": ("10:00", "14:30"), "max_per_day": 1, "fade": True},
]
ROUND2_EXITS = [{"variant": "eod"},
                {"variant": "sl_tp", "sl": 0.008, "tp": 0.016},
                {"variant": "sl_tp", "sl": 0.010, "tp": 0.020},
                {"variant": "trail", "trail": 0.010}]


def round2(syms, tf, top_n):
    """Curated selectivity/direction/fade grid, IS rank -> OOS verdict."""
    report = {"universe": len(syms), "is_end": IS_END, "timeframe": tf, "round": 2}
    combos = [(e, x) for e in ROUND2_ENTRIES for x in ROUND2_EXITS]
    print(f"\n=== Round 2 [{tf}m]: {len(combos)} combos (IS) ===", flush=True)
    acc = run_configs(syms, combos, None, IS_END, f"R2-{tf}m", tf)
    stats = {k: v.stats() for k, v in acc.items()}
    ranked = sorted(((s["tstat"], k) for k, s in stats.items()
                     if s.get("trades", 0) >= 200 and "tstat" in s), reverse=True)
    print_table(f"Round 2 [{tf}m] IS — ranked by t-stat",
                [(k, stats[k]) for _, k in ranked[:14]])
    report["is_stats"] = stats

    finals = [(e, x) for e, x in combos
              if ekey(e) + " | " + xkey(x) in {k for _, k in ranked[:top_n]}]
    finals.append((ROUND2_ENTRIES[0], {"variant": "eod"}))       # baseline for reference
    print(f"\n=== Round 2 [{tf}m]: {len(finals)} configs on OOS ===", flush=True)
    trC = run_configs(syms, finals, IS_END, None, f"R2-{tf}m-OOS", tf, keep_trades=True)
    statsC = {}
    for key, trades in trC.items():
        tdf = pd.DataFrame(trades)
        statsC[key] = summarize(tdf if not tdf.empty else None, NOTIONAL)
    print_table(f"Round 2 [{tf}m] OOS — the honest numbers", sorted(statsC.items()))
    report["oos_stats"] = statsC
    out = RESULTS_DIR / f"research_round2_{tf}m.json"
    out.write_text(json.dumps(report, indent=1))
    print(f"report: {out}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--top", type=int, default=3)
    ap.add_argument("--timeframe", type=int, default=TIMEFRAME)
    ap.add_argument("--round2", action="store_true")
    a = ap.parse_args()
    tf = a.timeframe
    syms = sorted(f.name[:-7] for f in DATA_DIR.glob("*.csv.gz"))
    if a.limit:
        syms = syms[:a.limit]
    print(f"research universe: {len(syms)} symbols | {tf}m | IS < {IS_END} <= OOS",
          flush=True)
    if a.round2:
        round2(syms, tf, a.top * 2)
        return
    report = {"universe": len(syms), "is_end": IS_END, "timeframe": tf}

    # Stage A — entry filters, EOD exit, in-sample
    print(f"\n=== Stage A: {len(ENTRY_GRID)} entry configs x eod (IS) ===", flush=True)
    combosA = [(e, {"variant": "eod"}) for e in ENTRY_GRID]
    accA = run_configs(syms, combosA, None, IS_END, "A", tf)
    statsA = {k: v.stats() for k, v in accA.items()}
    ranked = sorted((s["tstat"], k) for k, s in statsA.items()
                    if s.get("trades", 0) >= MIN_TRADES_IS and "tstat" in s)
    ranked.reverse()
    print_table("Stage A (IS) — all entry configs, eod exit, ranked by t-stat",
                [(k, statsA[k]) for _, k in ranked[:12]])
    top_entries = []
    for _, k in ranked[:a.top]:
        idx = [ekey(e) + " | eod" for e in ENTRY_GRID].index(k)
        top_entries.append(ENTRY_GRID[idx])
    report["stageA"] = {"stats": statsA, "top": [ekey(e) for e in top_entries]}

    # Stage B — exit grid on top entries, in-sample
    print(f"\n=== Stage B: top {len(top_entries)} entries x {len(EXIT_GRID)} exits (IS) ===",
          flush=True)
    combosB = [(e, x) for e in top_entries for x in EXIT_GRID]
    accB = run_configs(syms, combosB, None, IS_END, "B", tf)
    statsB = {k: v.stats() for k, v in accB.items()}
    rankedB = sorted(((s["tstat"], k) for k, s in statsB.items()
                      if s.get("trades", 0) >= MIN_TRADES_IS and "tstat" in s),
                     reverse=True)
    print_table("Stage B (IS) — entry x exit, ranked by t-stat",
                [(k, statsB[k]) for _, k in rankedB[:12]])
    report["stageB"] = {"stats": statsB, "top": [k for _, k in rankedB[:a.top]]}

    # Stage C — winners + baseline on OUT-OF-SAMPLE
    finals = []
    for _, k in rankedB[:a.top]:
        for e in top_entries:
            for x in EXIT_GRID:
                if ekey(e) + " | " + xkey(x) == k:
                    finals.append((e, x))
    finals.append((BASELINE_ENTRY, {"variant": "eod"}))          # untouched baseline
    print(f"\n=== Stage C: {len(finals)} configs on OOS (>= {IS_END}) ===", flush=True)
    trC = run_configs(syms, finals, IS_END, None, "C", tf, keep_trades=True)
    statsC = {}
    for key, trades in trC.items():
        tdf = pd.DataFrame(trades)
        statsC[key] = summarize(tdf if not tdf.empty else None, NOTIONAL)
        if not tdf.empty:
            safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in key)
            tdf.to_csv(RESULTS_DIR / f"oos_{tf}m_{safe}.csv.gz", index=False,
                       compression="gzip")
    print_table("Stage C (OOS) — the honest numbers", sorted(statsC.items()))
    report["stageC"] = statsC

    RESULTS_DIR.mkdir(exist_ok=True)
    out = RESULTS_DIR / f"research_report_{tf}m.json"
    out.write_text(json.dumps(report, indent=1))
    print(f"\nreport: {out}", flush=True)


if __name__ == "__main__":
    main()
