#!/usr/bin/env python3
"""I20-j: delivery%-percentile VETO on the I6 trade stream (IS only).

Prior evidence (RESEARCH-LOG 17): delivery-% overlays carry REAL, null-beating
information on I6 (veto A_0.4 IS +17.74 vs seeded-null +4.1; repairs 2022);
the tilt construction missed the t bar by 0.07. This is a FRESH binary
construction: keep an I6 trade only if its SIGNAL-DAY delivery% sits >= theta
of the symbol's own trailing-60-session distribution.

Method: reuse results/i6_events_all210_slip3_stt2026.json.gz (3,551 trades,
net stt2026 @3bp slip), join dper by (sym, entry_date) - entries are same-day
as signals. Null control: 600 within-year permutations of dpct across trades;
lift must exceed the 95th pct of null lifts. Monotonicity across quartiles.
PIT-160 subset reported separately. IS LOCKOUT: entries >= 2025-01-01.
"""
import gzip
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from engine.data import RESULTS_DIR

OOS_START = pd.Timestamp("2025-01-01")
THETAS = [0.2, 0.4, 0.6]
N_PERM = 600


def load_stream():
    with gzip.open(RESULTS_DIR / "i6_events_all210_slip3_stt2026.json.gz",
                   "rt") as f:
        return pd.DataFrame(json.load(f)["baseline"])


def main():
    tr = load_stream()
    tr["entry_dt"] = pd.to_datetime(tr["entry_time"])
    tr["date"] = tr["entry_dt"].dt.normalize()
    is_mask = tr["date"] < OOS_START
    tr_is = tr[is_mask].copy()
    assert len(tr_is) > 1000

    p = pd.read_parquet(HERE / "data" / "cache_1m" / "i20a_dper_panel.parquet")
    p = p.sort_values(["SYMBOL", "date"])
    grp = p.groupby("SYMBOL")["DELIV_PER"]
    p["dpct"] = grp.transform(lambda s: s.rolling(60, min_periods=30)
                              .rank(pct=True))
    dp = p.dropna(subset=["dpct"])[["SYMBOL", "date", "dpct"]]
    m = tr_is.merge(dp, left_on=["sym", "date"],
                    right_on=["SYMBOL", "date"], how="left")
    have = m.dropna(subset=["dpct"]).copy()

    # PIT-160 membership
    med = p.groupby([p["date"].dt.year, "SYMBOL"])["TTL_TRD_QNTY"].median() \
           .reset_index()
    pit = {y: set(g.nlargest(160, "TTL_TRD_QNTY")["SYMBOL"])
           for y, g in med.groupby("date")}
    have["pit160"] = [sym in pit.get(dt.year, set())
                      for sym, dt in zip(have["sym"], have["date"])]

    def stats(df):
        bps = df["net_bps"].to_numpy()
        se = bps.std(ddof=1) / np.sqrt(len(bps))
        losses = bps[bps <= 0].sum()
        pf = bps[bps > 0].sum() / abs(losses) if losses else float("inf")
        top10 = df.groupby("sym")["net_bps"].sum().nlargest(10).index
        return {"n": int(len(bps)), "mean": round(float(bps.mean()), 2),
                "t": round(float(bps.mean() / se), 2),
                "wr": round(float((bps > 0).mean()), 3),
                "pf": round(float(pf), 2),
                "by_year": {int(y): round(float(v["net_bps"].mean()), 2)
                            for y, v in df.groupby(df["date"].dt.year)},
                "exTop10": round(float(
                    df[~df["sym"].isin(top10)]["net_bps"].mean()), 2)}

    out = {"baseline_all": stats(have),
           "baseline_pit160": stats(have[have["pit160"]])}

    # monotonicity: mean net_bps by dpct quartile
    have["qtl"] = pd.qcut(have["dpct"], 4,
                          labels=["Q1", "Q2", "Q3", "Q4"])
    out["quartiles_all"] = {str(k): round(float(v["net_bps"].mean()), 2)
                            for k, v in have.groupby("qtl")}
    hp = have[have["pit160"]]
    out["quartiles_pit160"] = {str(k): round(float(v["net_bps"].mean()), 2)
                               for k, v in hp.groupby("qtl")}

    base_mean = out["baseline_all"]["mean"]
    base_pit = out["baseline_pit160"]["mean"]
    rng = np.random.default_rng(17)
    rows = []
    for theta in THETAS:
        keep = have[have["dpct"] >= theta]
        kp = keep[keep["pit160"]]
        obs_lift, obs_lift_p = float(keep["net_bps"].mean() - base_mean), None
        obs_lift_p = float(kp["net_bps"].mean() - base_pit)
        # permutation null on ALL-stream lift (within-year shuffle)
        nulls = []
        vals = have["dpct"].to_numpy()
        yrs = have["date"].dt.year.to_numpy()
        nb = have["net_bps"].to_numpy()
        for _ in range(N_PERM):
            pv = vals.copy()
            for y in np.unique(yrs):
                idx = np.where(yrs == y)[0]
                pv[idx] = rng.permutation(vals[idx])
            sel = nb[pv >= theta]
            nulls.append(sel.mean() - base_mean)
        p95 = float(np.percentile(nulls, 95))
        out[f"veto_{theta}"] = {
            "n": int(len(keep)), "mean": round(obs_lift + base_mean, 2),
            "t": stats(keep)["t"], "lift": round(obs_lift, 2),
            "null95_lift": round(p95, 2),
            "beats_null95": bool(obs_lift > p95),
            "n_pit": int(len(kp)), "mean_pit": round(obs_lift_p + base_pit, 2),
            "by_year": stats(keep)["by_year"]}
        rows.append(f"| veto>= {theta} | {len(keep)} | "
                    f"{obs_lift + base_mean:.2f} | {stats(keep)['t']} | "
                    f"{obs_lift:+.2f} | {p95:+.2f} | "
                    f"{obs_lift > p95} | {len(kp)} | "
                    f"{obs_lift_p + base_pit:.2f} |")
    md = ("# I20-j delivery%-veto on I6 stream (IS only)\n\n"
          f"baseline all: {json.dumps(out['baseline_all'])}\n\n"
          f"baseline pit160: {json.dumps(out['baseline_pit160'])}\n\n"
          f"quartiles all: {json.dumps(out['quartiles_all'])}\n\n"
          f"quartiles pit160: {json.dumps(out['quartiles_pit160'])}\n\n"
          "| arm | n | mean | t | lift | null95 | beatsNull | n_pit | mean_pit |\n"
          "|---|---|---|---|---|---|---|---|---|\n" + "\n".join(rows))
    (RESULTS_DIR / "i20j_dperveto_is.md").write_text(md)
    (RESULTS_DIR / "i20j_dperveto_is.json").write_text(json.dumps(out,
                                                                  indent=1))
    print(md)


if __name__ == "__main__":
    main()
