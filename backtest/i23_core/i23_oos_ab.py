"""I23-a OOS read — one pass per locked cell (locked_a.json)."""
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from i23_lib import RES, bh_baseline, load_daily, load_funding_daily
from i23_lib2 import AFAMILIES, random_null2, simulate2
from i23_oos import ANCHOR, END, OOS, oos_stats

SYMS = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]


def main():
    locked = json.loads((RES / "locked_a.json").read_text())
    data = {}
    for s in SYMS:
        full = load_daily(s)
        anch = full[full["datetime"] >= ANCHOR].reset_index(drop=True)
        sl = anch[anch["datetime"] >= OOS].reset_index(drop=True)
        data[s] = (full, anch, sl, load_funding_daily(s))

    out = {"letter": "a", "oos_window": f"{OOS.date()}..{END.date()}", "cells": []}
    for cell in locked["cells"]:
        fam, s, params = cell["family"], cell["symbol"], cell["params"]
        spec = AFAMILIES[fam]
        full, anch, sl, fd = data[s]
        pos_full = spec["fn"](full, params)
        pos = pos_full.iloc[len(full) - len(anch):].reset_index(drop=True)

        res16 = simulate2(anch, pos, funding_daily=fd)
        st = oos_stats(res16["r"], [f for f in res16["fills"]])
        r24 = simulate2(anch, pos, funding_daily=fd, cost_rt_bps=24.0)["r"]
        st24 = oos_stats(r24, [])
        bh = bh_baseline(sl)
        nul = random_null2(sl, st["n_trades"], funding_daily=fd)
        passed = (st["cagr"] > 0 and st["mar"] is not None and st["mar"] >= bh["mar"]
                  and st["t_stat"] >= 1.5 and st24["cagr"] > 0
                  and st["cagr"] > nul["q95"])
        print(f"{fam} {s} {params} init_pos={pos.iloc[(anch['datetime'] < OOS).sum()-1]}")
        print(f"  OOS: {st}  24bp={st24['cagr']:+.2%} B&H={bh} null={nul}")
        print(f"  -> {'SURVIVED' if passed else 'DEAD'}\n")
        out["cells"].append({"family": fam, "symbol": s, "params": params,
                             "is_cagr": cell["is_cagr"], "oos": st,
                             "oos_24bp_cagr": st24["cagr"], "bh_oos": bh,
                             "null_oos": nul,
                             "verdict": "SURVIVED" if passed else "DEAD"})

    with open(RES / "oos_read_a.json", "w") as f:
        json.dump(out, f, indent=2, default=str)


if __name__ == "__main__":
    main()
