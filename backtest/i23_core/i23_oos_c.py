"""I23-c OOS read — one pass for the locked XS-rotation cell (locked_cd.json)."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from i23_lib import RES, bh_baseline, load_daily, load_funding_daily, simulate
from i23_run_ab import load_funding_settlements  # noqa: F401 (unused, kept symmetrical)
from i23_oos import ANCHOR, END, OOS, oos_stats
from i23_run_cd import UNI, load_universe, rotation_positions

IS_START = pd.Timestamp("2022-01-01")


def main():
    locked = json.loads((RES / "locked_cd.json").read_text())
    cell = locked["cell"]
    F, K = int(cell["F"]), int(cell["K"])
    daily_full = {s: load_daily(s) for s in UNI if (RES.parents[1] / "data" /
                   "crypto_daily_majors" / f"{s}.csv.gz").exists()}

    tot_r, nf = None, 0
    pos_by_sym = {}
    tgt = rotation_positions(daily_full, F, K)
    for s, dfl in daily_full.items():
        anch = dfl[dfl["datetime"] >= ANCHOR].reset_index(drop=True)
        p = tgt[s].reindex(anch["datetime"]).fillna(0.0).reset_index(drop=True)
        res = simulate(anch, p, funding_daily=load_funding_daily(s))
        r = res["r"][res["r"].index >= OOS]
        tot_r = r if tot_r is None else tot_r.add(r, fill_value=0)
        nf += sum(1 for f in res["fills"] if pd.Timestamp(f[0]) >= OOS)
        pos_by_sym[s] = p

    st = oos_stats(tot_r, [])
    st["n_fills"] = nf

    eq24 = None
    for s, dfl in daily_full.items():
        anch = dfl[dfl["datetime"] >= ANCHOR].reset_index(drop=True)
        res = simulate(anch, pos_by_sym[s], funding_daily=load_funding_daily(s),
                       cost_rt_bps=24.0)
        r = res["r"][res["r"].index >= OOS]
        eq24 = r if eq24 is None else eq24.add(r, fill_value=0)
    st24 = oos_stats(eq24, [])

    bh_book = {}
    for s in ("BTCUSDT", "ETHUSDT"):
        sl = daily_full[s][daily_full[s]["datetime"] >= OOS].reset_index(drop=True)
        bh_book[s] = bh_baseline(sl)
    bh_mar = float(np.mean([bh_book[s]["mar"] for s in bh_book]))

    rng = np.random.default_rng(13)
    rb = tot_r.fillna(0).to_numpy()
    n = len(rb)
    cagrs = []
    for _ in range(200):
        held = 0.0
        rr = np.zeros(n)
        sw = set(rng.choice(np.arange(1, n), size=min(max(nf, 2), n - 1),
                            replace=False))
        for t in range(n):
            if t in sw:
                tgt_ = 1.0 - held
                rr[t] = tgt_ * rb[t] - 0.0008
                held = tgt_
            else:
                rr[t] = held * rb[t]
        e = np.prod(1 + rr)
        cagrs.append(e ** (365.25 / n) - 1 if e > 0 else -1.0)
    arr = np.array(cagrs)
    nul = {"median_cagr": round(float(np.median(arr)), 4),
           "q05": round(float(np.quantile(arr, .05)), 4),
           "q95": round(float(np.quantile(arr, .95)), 4)}

    passed = (st["cagr"] > 0 and st["mar"] is not None and st["mar"] >= bh_mar
              and st["t_stat"] >= 1.5 and st24["cagr"] > 0 and st["cagr"] > nul["q95"])
    print(f"I23-c cell F={F} K={K}")
    print(f"  OOS: {st}")
    print(f"  24bp CAGR={st24['cagr']:+.2%} B&H MAR(book)={bh_mar} null={nul}")
    print(f"  -> {'SURVIVED' if passed else 'DEAD'}")

    out = {"letter": "c", "cell": cell, "is": {k: locked[k] for k in
           ("cagr", "sharpe", "maxdd", "mar", "t_stat", "per_year")},
           "oos": st, "oos_24bp_cagr": st24["cagr"], "bh_oos": bh_book,
           "null_oos": nul, "verdict": "SURVIVED" if passed else "DEAD"}
    with open(RES / "oos_read_c.json", "w") as f:
        json.dump(out, f, indent=2, default=str)


if __name__ == "__main__":
    main()
