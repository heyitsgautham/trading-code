#!/usr/bin/env python3
"""I20-h2: honest inference + beta-null for block-print continuation (IS only)."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from engine.data import RESULTS_DIR
from i20g2_inference import build_universe_daily, block_boot


def main():
    tr = pd.read_json(RESULTS_DIR / "i20h_blocks_is_trades.json.gz",
                      compression="gzip")
    tr["entry_date"] = pd.to_datetime(tr["entry_date"])
    tr["exit_date"] = pd.to_datetime(tr["exit_date"])
    ew = build_universe_daily(sorted(tr["symbol"].unique()))
    ew_cum = (1 + ew.fillna(0)).cumprod()

    def bench_bps(row):
        es = ew_cum.index[ew_cum.index.searchsorted(row["entry_date"])]
        xi = max(ew_cum.index.searchsorted(row["exit_date"]) - 1, 0)
        xs = ew_cum.index[xi]
        if xs <= es:
            return 0.0
        return float((ew_cum.loc[xs] / ew_cum.loc[es] - 1) * 1e4)

    rows, blocks = [], {}
    for arm, gdf in tr.groupby("arm"):
        bps = gdf["net_bps"].to_numpy()
        se = bps.std(ddof=1) / np.sqrt(len(bps))
        H = int(arm.split("_h")[1])
        bench = np.array([bench_bps(r) for _, r in gdf.iterrows()])
        excess = bps - bench
        se_ex = excess.std(ddof=1) / np.sqrt(len(excess))
        vbd = gdf.assign(d=gdf["entry_date"].dt.date) \
                 .groupby("d")["net_bps"].mean()
        vbd_ex = (gdf.assign(exc=gdf["net_bps"] - bench)
                     .groupby(gdf["entry_date"].dt.date)["exc"].mean())
        day_t = float(vbd.mean() / vbd.std(ddof=1) * np.sqrt(len(vbd)))
        day_t_ex = float(vbd_ex.mean() / vbd_ex.std(ddof=1)
                         * np.sqrt(len(vbd_ex)))
        blocks[arm] = {
            "n": int(len(bps)), "mean": round(float(bps.mean()), 1),
            "t": round(float(bps.mean() / se), 2),
            "t_ovl": round(float(bps.mean() / se / np.sqrt(H + 1)), 2),
            "day_t": round(day_t, 2),
            "day_blk_ci": list(block_boot(vbd.to_dict())),
            "bench_mean": round(float(bench.mean()), 1),
            "excess_mean": round(float(excess.mean()), 1),
            "excess_t": round(float(excess.mean() / se_ex), 2),
            "ex_day_t": round(day_t_ex, 2),
            "ex_day_blk_ci": list(block_boot(vbd_ex.to_dict()))}
        m = blocks[arm]
        rows.append(
            f"| {arm} | {m['n']} | {m['mean']} | {m['t_ovl']} | "
            f"{m['day_t']} | {m['day_blk_ci'][0]},{m['day_blk_ci'][1]} | "
            f"{m['bench_mean']} | {m['excess_mean']} | {m['excess_t']} | "
            f"{m['ex_day_t']} | {m['ex_day_blk_ci'][0]},"
            f"{m['ex_day_blk_ci'][1]} |")
    md = ("# I20-h2 honest inference + beta-null (IS)\n\n"
          "| arm | n | mean | t_ovl | dayT | blkCI | bench | excess | exT | "
          "exDayT | exBlkCI |\n|---|---|---|---|---|---|---|---|---|---|---|\n"
          + "\n".join(rows))
    (RESULTS_DIR / "i20h2_inference.md").write_text(md)
    (RESULTS_DIR / "i20h2_inference.json").write_text(json.dumps(blocks,
                                                                 indent=1))
    print(md)


if __name__ == "__main__":
    main()
