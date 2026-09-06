"""I23-d / I23-e OOS reads — one pass each per the locked appendix rules
(corrects an over-strict IS-side MAR kill that was NOT in the prereg: §7(b)
compares OOS MAR to OOS B&H MAR, so the reads were still owed)."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from i23_lib import RES, bh_baseline, load_daily, load_funding_daily, simulate
from i23_oos import ANCHOR, END, OOS, oos_stats
from i23_run_cd import consensus_positions
from i23_run_e import pair_positions_with_cap, simulate_pair, spread_z

rng = np.random.default_rng(17)


def null_band(book_r, n_fills):
    rb = book_r.fillna(0).to_numpy()
    n = len(rb)
    out = []
    for _ in range(200):
        held = 0.0
        rr = np.zeros(n)
        sw = set(rng.choice(np.arange(1, n), size=min(max(int(n_fills), 2), n - 1),
                            replace=False))
        for t in range(n):
            if t in sw:
                tgt_ = 1.0 - held
                rr[t] = tgt_ * rb[t] - 0.0008
                held = tgt_
            else:
                rr[t] = held * rb[t]
        e = np.prod(1 + rr)
        out.append(e ** (365.25 / n) - 1 if e > 0 else -1.0)
    arr = np.array(out)
    return {"median_cagr": round(float(np.median(arr)), 4),
            "q05": round(float(np.quantile(arr, .05)), 4),
            "q95": round(float(np.quantile(arr, .95)), 4)}


def main():
    results = {}

    # ---- I23-d: consensus gate L=100, BTC+ETH long/cash book ----
    daily = {s: load_daily(s) for s in ("BTCUSDT", "ETHUSDT")}
    cpos = consensus_positions(daily, 100)
    tot, tot24, nf = None, None, 0
    for s in ("BTCUSDT", "ETHUSDT"):
        anch = daily[s][daily[s]["datetime"] >= ANCHOR].reset_index(drop=True)
        p = cpos[s].reindex(anch["datetime"]).fillna(0.0).reset_index(drop=True)
        res = simulate(anch, p, funding_daily=load_funding_daily(s))
        r = res["r"][res["r"].index >= OOS]
        tot = r if tot is None else tot.add(r, fill_value=0)
        res24 = simulate(anch, p, funding_daily=load_funding_daily(s), cost_rt_bps=24.0)
        r24 = res24["r"][res24["r"].index >= OOS]
        tot24 = r24 if tot24 is None else tot24.add(r24, fill_value=0)
        nf += sum(1 for f in res["fills"] if pd.Timestamp(f[0]) >= OOS)
    st_d = oos_stats(tot, [])
    st_d["n_fills"] = nf
    st24_d = oos_stats(tot24, [])
    bh_d = {s: bh_baseline(daily[s][daily[s]["datetime"] >= OOS].reset_index(drop=True))
            for s in daily}
    bh_mar_d = float(np.mean([bh_d[s]["mar"] for s in bh_d]))
    nul_d = null_band(tot, nf)
    passed_d = (st_d["cagr"] > 0 and st_d["mar"] is not None
                and st_d["mar"] >= bh_mar_d and st_d["t_stat"] >= 1.5
                and st24_d["cagr"] > 0 and st_d["cagr"] > nul_d["q95"])
    print(f"I23-d L=100 book")
    print(f"  OOS: {st_d}\n  24bp={st24_d['cagr']:+.2%} bh_mar={bh_mar_d} null={nul_d}")
    print(f"  -> {'SURVIVED' if passed_d else 'DEAD'}\n")
    results["d"] = {"cell": {"L": 100}, "oos": st_d, "oos_24bp_cagr": st24_d["cagr"],
                    "bh_oos": bh_d, "null_oos": nul_d,
                    "verdict": "SURVIVED" if passed_d else "DEAD"}

    # ---- I23-e: pair reversion PRIMARY (W=60, Z=2.0, MAXH=40) ----
    btc, eth = daily["BTCUSDT"], daily["ETHUSDT"]
    btc["logp"] = np.log(btc["close"])
    eth["logp"] = np.log(eth["close"])
    fdB, fdE = load_funding_daily("BTCUSDT"), load_funding_daily("ETHUSDT")
    zd = spread_z(btc, eth, 60)
    pos_full = pair_positions_with_cap(zd, 2.0, 40)

    def run_pair(cost_leg):
        aB = btc[btc["datetime"] >= ANCHOR].reset_index(drop=True)
        aE = eth[eth["datetime"] >= ANCHOR].reset_index(drop=True)
        p = pos_full.reindex(pd.to_datetime(aB["datetime"])).fillna(0).reset_index(drop=True)
        res = simulate_pair(aB, aE, p, fdB, fdE, cost_leg=cost_leg)
        r = res["r"][res["r"].index >= OOS]
        nf_e = sum(1 for f in res["fills"] if pd.Timestamp(f[0]) >= OOS)
        return res, r, nf_e

    res16, r16, nf_e = run_pair(8.0)
    st_e = oos_stats(r16, [])
    st_e["n_fills"] = nf_e
    _, r24e, _ = run_pair(12.0)
    st24_e = oos_stats(r24e, [])
    bh_e = {s: bh_baseline(daily[s][daily[s]["datetime"] >= OOS].reset_index(drop=True))
            for s in daily}
    bh_mar_e = float(np.mean([bh_e[s]["mar"] for s in bh_e]))
    nul_e = null_band(r16, max(4, st_e["n_fills"]))
    passed_e = (st_e["cagr"] > 0 and st_e["mar"] is not None
                and st_e["mar"] >= bh_mar_e and st_e["t_stat"] >= 1.5
                and st24_e["cagr"] > 0 and st_e["cagr"] > nul_e["q95"])
    print(f"I23-e pair W=60 Z=2.0 MAXH=40")
    print(f"  OOS: {st_e}\n  48bp-pair={st24_e['cagr']:+.2%} bh_mar={bh_mar_e} null={nul_e}")
    print(f"  -> {'SURVIVED' if passed_e else 'DEAD'}")
    results["e"] = {"cell": {"W": 60, "Z": 2.0, "MAXH": 40}, "oos": st_e,
                    "oos_48bp_cagr": st24_e["cagr"], "bh_oos": bh_e, "null_oos": nul_e,
                    "verdict": "SURVIVED" if passed_e else "DEAD"}

    with open(RES / "oos_read_de.json", "w") as f:
        json.dump(results, f, indent=2, default=str)


if __name__ == "__main__":
    main()
