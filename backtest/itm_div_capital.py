"""Capital-scaled returns for the expiry-day pm config (itm_div_final_trades).

Sizing: risk 2% per trade against the -25% premium SL.
  risk/lot = 0.25 * entry * 75; lots = floor(risk_budget / risk_per_lot)
  non-compounding: budget = 2% of starting capital (fixed)
  compounding:     budget = 2% of current equity
P&L = lots * per-lot net (net already includes costs+slip for one lot;
brokerage overscales slightly with lots -> conservative). No capital cap
needed: premium outlay ~8% of equity at these sizes.

Run from backtest/:  python3.11 itm_div_capital.py
"""

import pandas as pd

CAP = 5_000_000
RISK = 0.02
LOT = 75
SL_FRAC = 0.25

t = pd.read_csv("results/itm_div_final_trades.csv").reset_index(drop=True)
t["year"] = pd.to_datetime(t.day).dt.year
t["risk_lot"] = SL_FRAC * t.entry * LOT

for mode in ("noncomp", "comp"):
    eq, curve, lots_l = CAP, [], []
    for _, r in t.iterrows():
        budget = RISK * (CAP if mode == "noncomp" else eq)
        lots = int(budget // r.risk_lot)
        eq += lots * r.net
        lots_l.append(lots)
        curve.append(eq)
    t[f"lots_{mode}"] = lots_l
    t[f"eq_{mode}"] = curve
    t[f"pnl_{mode}"] = t[f"lots_{mode}"] * t.net

rows = []
for mode in ("noncomp", "comp"):
    eq_col, pnl = t[f"eq_{mode}"], t[f"pnl_{mode}"]
    start = CAP
    for y in sorted(t.year.unique()):
        g = t[t.year == y]
        end = g[f"eq_{mode}"].iloc[-1]
        peak = pd.concat([pd.Series([start]), g[f"eq_{mode}"]]).cummax()
        dd = ((pd.concat([pd.Series([start]), g[f"eq_{mode}"]]) - peak) / peak).min()
        rows.append(dict(
            mode=mode, year=y, trades=len(g),
            avg_lots=round(g[f"lots_{mode}"].mean(), 1),
            pnl=int(g[f"pnl_{mode}"].sum()),
            ret_on_start_cap_pct=round(g[f"pnl_{mode}"].sum() / CAP * 100, 2),
            ret_on_year_open_pct=round((end / start - 1) * 100, 2),
            eq_end=int(end), max_dd_pct=round(dd * 100, 2),
            best_trade=int(g[f"pnl_{mode}"].max()),
            worst_trade=int(g[f"pnl_{mode}"].min()),
        ))
        start = end
    # full-period summary
    peak = t[f"eq_{mode}"].cummax()
    dd_all = ((t[f"eq_{mode}"] - peak) / peak).min()
    end = t[f"eq_{mode}"].iloc[-1]
    yrs = 5.0  # 2021-07 .. 2026-07
    cagr = ((end / CAP) ** (1 / yrs) - 1) * 100
    rows.append(dict(
        mode=mode, year="TOTAL", trades=len(t),
        avg_lots=round(t[f"lots_{mode}"].mean(), 1),
        pnl=int(pnl.sum()),
        ret_on_start_cap_pct=round(pnl.sum() / CAP * 100, 2),
        ret_on_year_open_pct=round((end / CAP - 1) * 100, 2),
        eq_end=int(end), max_dd_pct=round(dd_all * 100, 2),
        best_trade=int(pnl.max()), worst_trade=int(pnl.min()),
    ))
    rows[-1]["cagr_pct"] = round(cagr, 2)

df = pd.DataFrame(rows)
df.to_csv("results/itm_div_capital_50L.csv", index=False)
t.to_csv("results/itm_div_capital_50L_trades.csv", index=False)
pd.set_option("display.width", 220)
print(df.to_string(index=False))
print("\nsaved results/itm_div_capital_50L.csv (+_trades.csv)")
