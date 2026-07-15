"""Decompose the round-2 winner (pm, div-only, fixed sl25/tp75): weekday,
leg, year, entry-hour cuts. Hunting the mechanism (expiry-day gamma?).

Run from backtest/:  python3.11 itm_div_decompose.py
"""

import pandas as pd

from itm_divergence_sweep import prep_days, run_config, WIN2

days = prep_days()
cfg = dict(div=8.0, move=0.0, exit=dict(mode="fixed", sl_pct=25, tp_pct=75),
           windows=WIN2["pm"], slip=0.25)
t = run_config(days, cfg, {2021, 2022, 2023, 2024, 2025, 2026})
d = pd.to_datetime(t.day)
t["year"], t["wd"] = d.dt.year, d.dt.day_name().str[:3]
t["is_oos"] = d.dt.year.map(lambda y: "IS" if y <= 2024 else "OOS")

t.to_csv("results/itm_div_center_trades.csv", index=False)


def agg(g):
    return pd.Series(dict(n=len(g), net_per_lot=round(g.net.mean(), 1),
                          total=int(g.net.sum()),
                          win_pct=round((g.net > 0).mean() * 100, 1)))


print("== weekday x IS/OOS ==")
print(t.groupby(["wd", "is_oos"]).apply(agg, include_groups=False).unstack())
print("\n== weekday x year (total net) ==")
print(t.pivot_table(index="wd", columns="year", values="net", aggfunc="sum")
      .round(0).fillna(0).astype(int))
print("\n== leg x IS/OOS ==")
print(t.groupby(["leg", "is_oos"]).apply(agg, include_groups=False).unstack())
print("\n== exit reason ==")
print(t.groupby("reason").apply(agg, include_groups=False))
print("\n== entries per day distribution ==")
print(t.groupby("day").size().describe().round(2))
