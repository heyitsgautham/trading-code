"""I23 OOS read — ONE pass over 2025-01-01..2026-08-22 for the §6-locked cells
only. Anchored at 2024-12-25 so indicator state and carried-in positions are
continuous; statistics computed strictly on post-boundary rows."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from i23_lib import (
    FAMILIES,
    RES,
    bh_baseline,
    load_daily,
    load_funding_daily,
    random_null,
    simulate,
)

ANCHOR = pd.Timestamp("2024-12-25")
OOS = pd.Timestamp("2025-01-01")
END = pd.Timestamp("2026-08-22")
SYMS = ["BTCUSDT", "ETHUSDT"]


def oos_stats(r, fills):
    r = r[r.index >= OOS]
    eq = (1 + r).cumprod()
    days = (r.index[-1] - r.index[0]).days
    yrs = days / 365.25
    end = eq.iloc[-1]
    cagr = end ** (1 / yrs) - 1 if end > 0 else -1.0
    mu, sd = r.mean(), r.std(ddof=1)
    sharpe = mu / sd * np.sqrt(365.25) if sd > 0 else 0.0
    dd = (eq / eq.cummax() - 1).min()
    mar = cagr / abs(dd) if dd < 0 else np.nan
    tstat = mu / sd * np.sqrt(len(r)) if sd > 0 else 0.0
    per_year = (1 + r).groupby(r.index.year).prod() - 1
    n_entries = sum(1 for f in fills if pd.Timestamp(f[0]) >= OOS)
    return {"cagr": round(float(cagr), 4), "sharpe": round(float(sharpe), 2),
            "maxdd": round(float(dd), 4),
            "mar": round(float(mar), 2) if mar == mar else None,
            "t_stat": round(float(tstat), 2), "n_trades": int(n_entries),
            "per_year": {int(k): round(float(v), 4) for k, v in per_year.items()}}


def main():
    locked = json.loads((RES / "locked.json").read_text())
    data, fund = {}, {}
    for s in SYMS:
        full = load_daily(s)
        fd = load_funding_daily(s)
        anch = full[full["datetime"] >= ANCHOR].reset_index(drop=True)
        data[s] = (full, anch)
        fund[s] = fd

    out = {"oos_window": f"{OOS.date()}..{END.date()}", "cells": []}
    fams = {}
    for cell in locked["cells"]:
        fam, s, params = cell["family"], cell["symbol"], cell["params"]
        spec = FAMILIES[fam]
        full, anch = data[s]
        pos_full = spec["fn"](full, params)
        pos = pos_full.iloc[len(full) - len(anch):].reset_index(drop=True)
        init_held = float(pos_full.iloc[(full["datetime"] < OOS).sum() - 1])

        def run(cost_rt):
            res = simulate(anch, pos, funding_daily=fund[s], cost_rt_bps=cost_rt)
            return res

        res16 = run(16.0)
        st = oos_stats(res16["r"], res16["fills"])
        st24 = oos_stats(run(24.0)["r"], [])
        st32 = oos_stats(run(32.0)["r"], [])

        _, anch_b = data[s]
        sl = anch_b[anch_b["datetime"] >= OOS].reset_index(drop=True)
        bh = bh_baseline(sl)
        nul = random_null(sl, st["n_trades"], funding_daily=None)

        passed = (st["cagr"] > 0 and st["mar"] is not None and st["mar"] >= bh["mar"]
                  and st["t_stat"] >= 1.5 and st24["cagr"] > 0
                  and st["cagr"] > nul["q95"])
        verdict = "SURVIVED" if passed else "DEAD"
        print(f"{fam} {s} params={params} init_held={init_held}")
        print(f"  OOS 16bp: {st}")
        print(f"  24bp CAGR={st24['cagr']:+.2%} 32bp={st32['cagr']:+.2%} "
              f"B&H={bh} null={nul}")
        print(f"  -> {verdict}\n")

        rec = {"family": fam, "symbol": s, "params": params, "how": cell["how"],
               "is_cagr": cell["is_cagr"], "oos": st, "oos_24bp_cagr": st24["cagr"],
               "oos_32bp_cagr": st32["cagr"], "bh_oos": bh, "null_oos": nul,
               "verdict": verdict}
        out["cells"].append(rec)
        fams.setdefault(fam, []).append(rec)

    print("=== FAMILY ROLLUP ===")
    for fam, recs in fams.items():
        btc = next((r for r in recs if r["symbol"] == "BTCUSDT"), None)
        eth = next((r for r in recs if r["symbol"] == "ETHUSDT"), None)
        ok = btc and eth and btc["verdict"] == "SURVIVED" and eth["oos"]["cagr"] > 0
        print(f"{fam}: {'PASS' if ok else 'FAIL'} "
              f"(BTC {btc['verdict'] if btc else '-'}, "
              f"ETH {eth['verdict'] if eth else '-'} net {eth['oos']['cagr']:+.2%})" if eth else "")

    with open(RES / "oos_read.json", "w") as f:
        json.dump(out, f, indent=2, default=str)


if __name__ == "__main__":
    main()
