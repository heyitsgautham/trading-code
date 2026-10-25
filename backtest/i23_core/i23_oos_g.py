"""I23-g OOS read — one pass for the locked lead-lag cell."""
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from i23_lib import RES, bh_baseline, load_daily, load_funding_daily
from i23_lib2 import random_null2, simulate2
from i23_oos import ANCHOR, OOS, oos_stats
from i23_run_g import btc_signal, qqq_daily

ANCHOR_QQ = ANCHOR - pd.Timedelta(5, unit="D")


def main():
    locked = json.loads((RES / "locked_g.json").read_text())
    lookback = 3 if "qq3d" in locked["cell"]["name"] else 1

    btc = load_daily("BTCUSDT")
    fd = load_funding_daily("BTCUSDT")
    qq = qqq_daily()
    sig = btc_signal(qq, lookback)
    dt = pd.to_datetime(btc["datetime"])
    s_for_day = sig.reindex(dt - pd.Timedelta(1, unit="D"))
    pos_full = pd.Series((s_for_day > 0).astype(float).to_numpy(),
                         index=btc.index).fillna(0.0)

    anch = btc[btc["datetime"] >= ANCHOR].reset_index(drop=True)
    p = pos_full.iloc[len(btc) - len(anch):].reset_index(drop=True)
    res = simulate2(anch, p, funding_daily=fd)
    st = oos_stats(res["r"], [f for f in res["fills"]])
    res24 = simulate2(anch, p, funding_daily=fd, cost_rt_bps=24.0)
    st24 = oos_stats(res24["r"], [])
    sl = btc[btc["datetime"] >= OOS].reset_index(drop=True)
    bh = bh_baseline(sl)
    nul = random_null2(sl, st["n_trades"], funding_daily=None)

    passed = (st["cagr"] > 0 and st["mar"] is not None and st["mar"] >= bh["mar"]
              and st["t_stat"] >= 1.5 and st24["cagr"] > 0 and st["cagr"] > nul["q95"])
    print(f"I23-g {locked['cell']['name']}")
    print(f"  OOS: {st}\n  24bp={st24['cagr']:+.2%} B&H={bh} null={nul}")
    print(f"  -> {'SURVIVED' if passed else 'DEAD'}")

    out = {"letter": "g", "cell": locked["cell"], "is": {k: locked[k] for k in
           ("cagr", "sharpe", "maxdd", "mar", "pf", "n_trades", "t_stat", "per_year")},
           "oos": st, "oos_24bp_cagr": st24["cagr"], "bh_oos": bh, "null_oos": nul,
           "verdict": "SURVIVED" if passed else "DEAD"}
    with open(RES / "oos_read_g.json", "w") as f:
        json.dump(out, f, indent=2, default=str)


if __name__ == "__main__":
    main()
