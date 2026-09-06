"""I23-a / I23-b IS-only sweeps + Appendix-A selection. Stats restricted to
2022-01-01..2024-12-31 (strict); signals causal on full history."""
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from i23_lib import RES, bh_baseline, load_daily, load_funding_daily
from i23_lib2 import AFAMILIES, BFAMILIES, metrics2, random_null2, simulate2

IS_START = pd.Timestamp("2022-01-01")
IS_END = pd.Timestamp("2024-12-31")
SYMS_A = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]
SYMS_B = ["BTCUSDT", "ETHUSDT"]


def load_funding_settlements(sym):
    f = pd.read_csv(RES.parents[1] / "data" / "crypto_funding_wide" / f"{sym}.csv.gz",
                    parse_dates=["datetime"])
    return f


def strict_is(df):
    return df[(df["datetime"] >= IS_START) & (df["datetime"] <= IS_END)].reset_index(drop=True)


def qualifies(m):
    py = m["per_year"]
    yrs = [py.get(y) for y in (2022, 2023, 2024)]
    pos_years = sum(1 for v in yrs if v is not None and v > 0)
    return m["cagr"] > 0 and m["n_trades"] >= 8 and pos_years >= 2


def sweep(tag, fams, syms, fund_mode):
    rows = []
    data, funds, bhs = {}, {}, {}
    for s in syms:
        full = load_daily(s)
        data[s] = (full, strict_is(full))
        funds[s] = load_funding_daily(s)
        bhs[s] = bh_baseline(data[s][1])
        print(f"{tag} {s} strict-IS rows={len(data[s][1])} B&H={bhs[s]}")
    for fam, spec in fams.items():
        for s in syms:
            full, dfl = data[s]
            for params in spec["grid"]:
                pos_full = spec["fn"](full, params,
                                      fund=load_funding_settlements(s)) \
                    if fund_mode else spec["fn"](full, params)
                pos = pos_full.iloc[len(full) - len(dfl):].reset_index(drop=True)
                res = simulate2(dfl, pos, funding_daily=funds[s])
                m = metrics2(res)
                tg = "PRIMARY" if params == spec["primary"] else ""
                rows.append({"letter": tag, "family": fam, "symbol": s, **params,
                             "tag": tg, **m, "bh_cagr": bhs[s]["cagr"],
                             "bh_mar": bhs[s]["mar"]})
                print(f"{fam} {s} {params} CAGR={m['cagr']:+.1%} MAR={m['mar']} "
                      f"PF={m['pf']} n={m['n_trades']} (L{m['n_long']}/S{m['n_short']} "
                      f"netL={m['net_long']:+.2f} netS={m['net_short']:+.2f}) "
                      f"t={m['t_stat']} DD={m['maxdd']:+.0%} timeEx={m['time_exit_pct']} {tg}")
    sdf = pd.DataFrame(rows)
    sdf.to_csv(RES / f"is_sweep_{tag}.csv", index=False)

    locked = {"bh_is": bhs, "cells": []}
    for fam, spec in fams.items():
        for s in syms:
            sub = sdf[(sdf.family == fam) & (sdf.symbol == s)]
            prim = sub[sub.tag == "PRIMARY"].iloc[0]
            if qualifies(prim):
                cell, how = prim, "primary"
            else:
                ok = sub[sub.apply(qualifies, axis=1)]
                if ok.empty:
                    print(f"LOCK-{tag}: {fam} {s} -> DEAD (nothing qualifies)")
                    continue
                cell = ok.sort_values("mar", ascending=False).iloc[0]
                how = "best-by-MAR"
            params = {k: cell[k] for k in spec["primary"]}
            null = random_null2(data[s][1], int(cell.n_trades), funding_daily=funds[s])
            print(f"LOCK-{tag}: {fam} {s} {params} via {how} "
                  f"CAGR={cell.cagr:+.1%} null={null}")
            locked["cells"].append({"family": fam, "symbol": s, "how": how,
                                    "params": {k: float(v) for k, v in params.items()},
                                    "is_cagr": float(cell.cagr), "is_mar": float(cell.mar),
                                    "is_t": float(cell.t_stat), "is_n": int(cell.n_trades),
                                    "null": null})
    with open(RES / f"locked_{tag}.json", "w") as f:
        json.dump(locked, f, indent=2, default=str)
    print(f"{len(locked['cells'])} locked -> locked_{tag}.json\n")


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "ab"
    if "a" in which:
        sweep("a", AFAMILIES, SYMS_A, fund_mode=False)
    if "b" in which:
        sweep("b", BFAMILIES, SYMS_B, fund_mode=True)
