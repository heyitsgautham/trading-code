"""I23 IS-only sweep + §6 selection. Physically drops OOS rows (>=2025-01-01)
before any statistic; writes backtest/results/i23/is_sweep.csv + locked.json."""
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from i23_lib import (
    FAMILIES,
    RES,
    bh_baseline,
    load_daily,
    load_funding_daily,
    metrics,
    random_null,
    simulate,
)

IS_END = pd.Timestamp("2024-12-31")
SYMS = ["BTCUSDT", "ETHUSDT"]


def is_window(df):
    return df[df["datetime"] <= IS_END].reset_index(drop=True)


def main():
    RES.mkdir(parents=True, exist_ok=True)
    data, fund, bhs = {}, {}, {}
    for s in SYMS:
        full = load_daily(s)
        data[s] = is_window(full)
        fund[s] = load_funding_daily(s)
        bhs[s] = bh_baseline(data[s])
        print(f"{s} IS rows={len(data[s])} {data[s]['datetime'].iloc[0].date()}"
              f"..{data[s]['datetime'].iloc[-1].date()} B&H={bhs[s]}")

    rows = []
    for fam, spec in FAMILIES.items():
        for s in SYMS:
            df = data[s]
            for params in spec["grid"]:
                pos = spec["fn"](df, params)
                res = simulate(df, pos, funding_daily=fund[s])
                m = metrics(res, df["datetime"])
                tag = "PRIMARY" if params == spec["primary"] else ""
                rows.append({"family": fam, "symbol": s, **params, "tag": tag,
                             **m, "bh_cagr": bhs[s]["cagr"], "bh_mar": bhs[s]["mar"]})
                print(f"{fam} {s} {params} net CAGR={m['cagr']:+.2%} MAR={m['mar']} "
                      f"PF={m['pf']} n={m['n_trades']} t={m['t_stat']} "
                      f"DD={m['maxdd']:+.1%} exp={m['exposure']} {tag}")

    sdf = pd.DataFrame(rows)
    sdf.to_csv(RES / "is_sweep.csv", index=False)

    locked = {"bh": bhs, "cells": []}
    for fam, spec in FAMILIES.items():
        for s in SYMS:
            sub = sdf[(sdf.family == fam) & (sdf.symbol == s)]
            prim = sub[sub.tag == "PRIMARY"].iloc[0]
            if (prim.cagr > 0 and prim.mar > prim.bh_mar
                    and prim.n_trades >= 8):
                cell, how = prim, "primary"
            else:
                ok = sub[sub.n_trades >= 8]
                if ok.empty:
                    print(f"LOCK: {fam} {s} -> DEAD (no cell qualifies)")
                    continue
                cell = ok.sort_values("mar", ascending=False).iloc[0]
                how = "best-by-MAR"
                if not (cell.cagr > 0):
                    print(f"LOCK: {fam} {s} -> DEAD (best cell negative)")
                    continue
            null = random_null(data[s], int(cell.n_trades),
                               funding_daily=fund[s])
            print(f"LOCK: {fam} {s} cell={ {c: cell[c] for c in spec['primary']} } "
                  f"via {how} IS CAGR={cell.cagr:+.2%} null={null}")
            locked["cells"].append({
                "family": fam, "symbol": s, "how": how,
                "params": {k: v for k, v in spec["primary"].items()} if how == "primary"
                else {k: cell[k] for k in spec["primary"]},
                "is_cagr": float(cell.cagr), "is_mar": float(cell.mar),
                "is_n": int(cell.n_trades), "is_t": float(cell.t_stat),
                "null": null})

    with open(RES / "locked.json", "w") as f:
        json.dump(locked, f, indent=2, default=str)
    print(f"\n{len(locked['cells'])} locked cells -> {RES/'locked.json'}")


if __name__ == "__main__":
    main()
