"""Deep-dive on the round-2 winning family: pm window, div-only entry,
fixed asymmetric SL/TP. Per-year nets, leg split, slippage stress,
SL/TP plateau, square-off variant. Reuses itm_divergence_sweep engine.

Run from backtest/:  python3.11 itm_div_deep.py
"""

import itertools
from pathlib import Path

import pandas as pd

from itm_divergence_sweep import (prep_days, run_config, stats, WIN2)

ALL_YEARS = {2021, 2022, 2023, 2024, 2025, 2026}


def full_row(days, cfg, label):
    t = run_config(days, cfg, ALL_YEARS)
    if t.empty:
        return dict(label, trades=0)
    t["year"] = pd.to_datetime(t.day).dt.year
    is_t, oos_t = t[t.year <= 2024], t[t.year >= 2025]
    row = dict(label)
    for name, g in (("IS", is_t), ("OOS", oos_t)):
        s = stats(g)
        row[f"{name}_n"] = s.get("trades", 0)
        row[f"{name}_net"] = s.get("net_per_lot", 0)
        row[f"{name}_pf"] = s.get("pf", 0)
        row[f"{name}_t"] = s.get("t_stat", 0)
    for y in sorted(t.year.unique()):
        row[f"y{y % 100}"] = int(t[t.year == y].net.sum())
    row["ce_net"] = int(t[t.leg == "CE"].net.sum())
    row["pe_net"] = int(t[t.leg == "PE"].net.sum())
    return row


def main():
    print("preprocessing...", flush=True)
    days = prep_days()

    rows = []
    # plateau: sl x tp x div, pm window, no align (align flip barely matters)
    for sl, tp, div in itertools.product((20, 25, 30), (50, 60, 75, 90, None),
                                         (6.0, 8.0, 10.0)):
        ex = dict(mode="fixed", sl_pct=sl, **({"tp_pct": tp} if tp else {}))
        cfg = dict(div=div, move=0.0, exit=ex, windows=WIN2["pm"])
        rows.append(full_row(days, cfg, dict(sl=sl, tp=tp or 0, div=div,
                                             slip=0.05, sqoff=915)))
        print(rows[-1], flush=True)

    # slippage + square-off stress on the center config (sl25/tp75/div6-10)
    for slip, sqoff, div in itertools.product((0.25, 0.5), (915, 925),
                                              (6.0, 10.0)):
        ex = dict(mode="fixed", sl_pct=25, tp_pct=75)
        cfg = dict(div=div, move=0.0, exit=ex, windows=WIN2["pm"],
                   slip=slip, sqoff=sqoff)
        rows.append(full_row(days, cfg, dict(sl=25, tp=75, div=div,
                                             slip=slip, sqoff=sqoff)))
        print(rows[-1], flush=True)

    df = pd.DataFrame(rows)
    out = Path("results/itm_div_deep.csv")
    df.to_csv(out, index=False)
    cols = [c for c in df.columns if not c.startswith("y")]
    print("\n", df[cols].to_string(index=False))
    print(f"\nsaved {out}")


if __name__ == "__main__":
    main()
