"""Round 3: SL-necessity x VIX regime x expiry-day cuts on the pm div-only
family. Expiry rule: weekly expiry = Thu until 2025-08-31, Tue after
(NSE moved NIFTY weekly expiry Sep 2025); holiday shifts ignored (rare).

Run from backtest/:  python3.11 itm_div_round3.py
"""

import itertools
from datetime import date
from pathlib import Path

import pandas as pd

from itm_divergence_sweep import WIN2, prep_days, run_config, stats

SWITCH = date(2025, 9, 1)


def expiry_wd(d):
    return 3 if d < SWITCH else 1          # Thu / Tue


def main():
    print("preprocessing...", flush=True)
    days = prep_days()
    all_days = set(days)

    vix = pd.read_parquet("data/idx_1m/INDIAVIX.parquet")
    dt = pd.to_datetime(vix.timestamp + 19800, unit="s")
    vix_open = vix.assign(day=dt.dt.date).groupby("day").open.first()

    daysets = {
        "all": all_days,
        "expiry": {d for d in all_days if d.weekday() == expiry_wd(d)},
        "nonexp": {d for d in all_days if d.weekday() != expiry_wd(d)},
    }
    vixsets = {
        "any": all_days,
        "vix>=13": {d for d in all_days if vix_open.get(d, 0) >= 13},
        "vix>=15": {d for d in all_days if vix_open.get(d, 0) >= 15},
    }

    rows = []
    for sl, tp, ds, vs in itertools.product(
            (25, 100), (75, None), daysets, vixsets):
        ex = dict(mode="fixed", sl_pct=sl, **({"tp_pct": tp} if tp else {}))
        cfg = dict(div=8.0, move=0.0, exit=ex, windows=WIN2["pm"], slip=0.25,
                   dayset=daysets[ds] & vixsets[vs])
        r = dict(sl=sl, tp=tp or 0, days=ds, vix=vs)
        for name, yrs in (("IS", {2021, 2022, 2023, 2024}),
                          ("OOS", {2025, 2026})):
            t = run_config(days, cfg, yrs)
            s = stats(t)
            r[f"{name}_n"] = s.get("trades", 0)
            r[f"{name}_net"] = s.get("net_per_lot", 0)
            r[f"{name}_pf"] = s.get("pf", 0)
            r[f"{name}_t"] = s.get("t_stat", 0)
            r[f"{name}_posyr"] = f"{s.get('pos_years', 0)}/{s.get('n_years', 0)}"
        rows.append(r)
        print(r, flush=True)

    df = pd.DataFrame(rows).sort_values("IS_net", ascending=False)
    df.to_csv(Path("results/itm_div_round3.csv"), index=False)
    print("\n", df.to_string(index=False))
    print("\nsaved results/itm_div_round3.csv")


if __name__ == "__main__":
    main()
