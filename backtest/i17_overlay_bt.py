"""I17 -- I6's signal with a delivery/relative-volume participation overlay. IS ONLY.

See docs/PREREG-I17.md (locked 2026-08-23). Reuses i6_famB_bt.py's panel-join
pattern (cross-sectional percentile via groupby(date).rank(pct=True), then
groupby(sym).shift(1) for the delivery lag) and vehicle_bt.py's cost
convention only by reference -- I17 does NOT re-cost anything. I6's trades
carry a fully-costed net_bps already (Rs1L convention); I17 only reweights
them.

ABSOLUTE RULE: every I6 trade with entry_time >= 2025-01-01 is FORBIDDEN.
Filtered at load, in ONE place (load_trades() / load_panel()). The working
frame's max entry_time is asserted < 2025-01-01 immediately after merge, and
again right before every reported number is computed. Nothing downstream
ever sees OOS. The OOS split is a separate one-shot event, not read here.

Usage:
    python3.11 i17_overlay_bt.py            # full run, writes results/i17_overlay_is.{json,md}
    python3.11 i17_overlay_bt.py --selfcheck  # self-check only (lag assert + P0 + IS-only assert)
"""
import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
from i17_overlay_core import (  # noqa: F401  (moved out, re-exported for importers)
    EQ_PATH,
    I6_IS_N,
    I6_IS_NET_BPS,
    I6_IS_TSTAT,
    OOS_START,
    OUT_JSON,
    OUT_MD,
    SEED,
    T_1115,
    T_1215,
    TRADES_PATH,
    YEARS,
    attach_conditioners,
    build_cell,
    build_conditioners,
    cell_stats,
    clip,
    day_renormalize,
    drop_top10_stats,
    load_panel,
    load_trades,
    raw_weight_B,
    raw_weight_C,
    veto_mask_A,
    weighted_mean_t,
    weighted_pf,
)


# ============================================================= self-check ==
def selfcheck():
    tr = load_trades()
    eq = load_panel()
    eq = build_conditioners(eq)
    wk = attach_conditioners(tr, eq)

    assert wk["entry_time"].max() < OOS_START
    print(f"[selfcheck] IS-only OK: max entry_time = {wk['entry_time'].max()}")

    have_src = wk["D_src_date"].notna()
    assert (wk.loc[have_src, "D_src_date"] < wk.loc[have_src, "entry_date"]).all()
    print(f"[selfcheck] delivery-lag OK: {int(have_src.sum())}/{len(wk)} trades have a "
          f"D source date, all strictly before entry_date "
          f"(of these, {int(wk['D_fallback'].sum())} still fall back to w=1.0 because "
          f"deliv_per itself was NaN on the source session)")

    # weighted-formula sanity: at w=1 for all, must equal the ordinary t exactly
    x = wk["net_bps"].to_numpy()
    ones = np.ones(len(x))
    st = weighted_mean_t(x, ones)
    mean = x.mean()
    sd = x.std(ddof=1)
    ordinary_t = mean / (sd / math.sqrt(len(x)))
    assert abs(st["net_bps"] - round(mean, 3)) < 1e-6
    assert abs(st["tstat"] - round(ordinary_t, 3)) < 1e-6
    print(f"[selfcheck] weighted-formula reduces to ordinary t at w=1: "
          f"{st['net_bps']} bps / t {st['tstat']} (n={len(x)})")

    # P0
    day_counts = wk.groupby("entry_date").size()
    b_raw_cache = {0.3: raw_weight_B(wk["D"], 0.3), 0.6: raw_weight_B(wk["D"], 0.6)}
    sub_b0, w_b0 = build_cell(wk, day_counts, "B", 0.0, b_raw_cache)
    sub_a0, w_a0 = build_cell(wk, day_counts, "A", 0.0, b_raw_cache)
    st_b0 = weighted_mean_t(sub_b0["net_bps"].to_numpy(), w_b0)
    st_a0 = weighted_mean_t(sub_a0["net_bps"].to_numpy(), w_a0)
    print(f"[selfcheck] P0 arm B k=0: n={st_b0['n']} net={st_b0['net_bps']} t={st_b0['tstat']}")
    print(f"[selfcheck] P0 arm A q=0: n={st_a0['n']} net={st_a0['net_bps']} t={st_a0['tstat']}")
    print(f"[selfcheck] I6 registered IS: n={I6_IS_N} net={I6_IS_NET_BPS} t={I6_IS_TSTAT}")
    ok_b0 = abs(st_b0["net_bps"] - I6_IS_NET_BPS) <= 0.1
    ok_a0 = abs(st_a0["net_bps"] - I6_IS_NET_BPS) <= 0.1
    print(f"[selfcheck] P0 PASS: B0={ok_b0} A0={ok_a0}")
    assert ok_b0 and ok_a0, "P0 harness check failed"
    print("[selfcheck] ALL OK")


# ================================================================ pipeline =
def run():
    tr = load_trades()
    eq = load_panel()
    eq = build_conditioners(eq)
    wk = attach_conditioners(tr, eq)
    assert wk["entry_time"].max() < OOS_START, "post-2024 row reached run()"

    day_counts = wk.groupby("entry_date").size()
    b_raw_cache = {0.3: raw_weight_B(wk["D"], 0.3), 0.6: raw_weight_B(wk["D"], 0.6)}

    # ---- P0 ----
    sub_b0, w_b0 = build_cell(wk, day_counts, "B", 0.0, b_raw_cache)
    sub_a0, w_a0 = build_cell(wk, day_counts, "A", 0.0, b_raw_cache)
    st_b0 = weighted_mean_t(sub_b0["net_bps"].to_numpy(), w_b0)
    st_a0 = weighted_mean_t(sub_a0["net_bps"].to_numpy(), w_a0)
    p0 = dict(
        b0=st_b0, a0=st_a0, i6_ref=dict(n=I6_IS_N, net_bps=I6_IS_NET_BPS, tstat=I6_IS_TSTAT),
        passed=bool(abs(st_b0["net_bps"] - I6_IS_NET_BPS) <= 0.1
                    and abs(st_a0["net_bps"] - I6_IS_NET_BPS) <= 0.1))
    if not p0["passed"]:
        result = dict(p0=p0, STOP="P0 harness check failed -- halting per mandate")
        write_outputs(result)
        return result

    # ---- fallback counts ----
    fallback = dict(
        D_fallback_n=int(wk["D_fallback"].sum()),
        V_fallback_n=int(wk["V_fallback"].sum()),
        n_total=len(wk),
    )

    # ---- s4 diagnostic: delivery quintiles on I6's IS trades (unweighted) ----
    have_d = wk.loc[~wk["D_fallback"]].copy()
    have_d["quintile"] = pd.cut(have_d["D"], bins=[-0.001, .2, .4, .6, .8, 1.001],
                                 labels=[1, 2, 3, 4, 5])
    quintiles = {}
    for q in [1, 2, 3, 4, 5]:
        qsub = have_d[have_d["quintile"] == q]
        x = qsub["net_bps"].to_numpy()
        n = len(x)
        if n >= 2:
            mean = float(x.mean())
            sd = float(x.std(ddof=1))
            t = mean / (sd / math.sqrt(n)) if sd > 0 else 0.0
        else:
            mean, t = (float(x[0]) if n else None), None
        quintiles[q] = dict(n=n, net_bps=round(mean, 2) if mean is not None else None,
                             tstat=round(t, 2) if t is not None else None)
    corr_d_pitrank = float(have_d["D"].corr(have_d["rank"].astype(float)))
    diagnostic = dict(quintiles=quintiles, corr_D_pit_rank=round(corr_d_pitrank, 4),
                       n_used=len(have_d), n_excluded_D_fallback=int(wk["D_fallback"].sum()))

    # P1: sign check -- low-delivery quintile 1 must out-earn high-delivery quintile 5
    q1, q5 = quintiles[1]["net_bps"], quintiles[5]["net_bps"]
    p1_pass = q1 is not None and q5 is not None and q1 > q5
    p1 = dict(q1_net_bps=q1, q5_net_bps=q5, passed=bool(p1_pass))

    # ---- build all 8 weighted cells (A2 + B2 + C2 + N2) + I6 reference ----
    grid = [("A", 0.2), ("A", 0.4), ("B", 0.3), ("B", 0.6),
            ("C", 0.3), ("C", 0.6), ("N", 0.3), ("N", 0.6)]
    cells = {}
    for arm, param in grid:
        sub, w = build_cell(wk, day_counts, arm, param, b_raw_cache)
        sub = sub.assign(_w=w)
        st = cell_stats(sub)
        drop10 = drop_top10_stats(sub)
        cells[f"{arm}_{param}"] = dict(arm=arm, param=param, n_selected=len(sub),
                                        stats=st, drop_top10=drop10)

    i6_ref_full = cell_stats(sub_b0.assign(_w=w_b0))
    i6_ref_full["drop_top10"] = drop_top10_stats(sub_b0.assign(_w=w_b0))

    selectable = ["A_0.2", "A_0.4", "B_0.3", "B_0.6", "C_0.3", "C_0.6"]
    n_cells = ["N_0.3", "N_0.6"]

    # ---- P2: tilt (B/C) beats veto (A) on IS t ----
    best_a_t = max(cells[c]["stats"]["tstat"] for c in ("A_0.2", "A_0.4"))
    best_bc_t = max(cells[c]["stats"]["tstat"] for c in ("B_0.3", "B_0.6", "C_0.3", "C_0.6"))
    p2 = dict(best_a_t=best_a_t, best_bc_t=best_bc_t, passed=bool(best_bc_t > best_a_t))

    # ---- P3: dose-response, same direction & larger magnitude at higher k/q ----
    p3 = {}
    for arm, params in (("A", (0.2, 0.4)), ("B", (0.3, 0.6)), ("C", (0.3, 0.6))):
        lo = cells[f"{arm}_{params[0]}"]["stats"]["net_bps"] - i6_ref_full["net_bps"]
        hi = cells[f"{arm}_{params[1]}"]["stats"]["net_bps"] - i6_ref_full["net_bps"]
        same_sign = (lo == 0) or (np.sign(lo) == np.sign(hi))
        larger = abs(hi) >= abs(lo)
        p3[arm] = dict(delta_lo=round(float(lo), 3), delta_hi=round(float(hi), 3),
                        passed=bool(same_sign and larger))

    # ---- P4: best selectable arm beats BOTH N cells by >= 1.5bps ----
    best_sel_name = max(selectable, key=lambda c: cells[c]["stats"]["tstat"])
    best_sel_net = cells[best_sel_name]["stats"]["net_bps"]
    n_nets = {c: cells[c]["stats"]["net_bps"] for c in n_cells}
    p4 = dict(best_cell=best_sel_name, best_net_bps=best_sel_net, n_cells_net=n_nets,
              margin=[round(best_sel_net - n_nets[c], 3) for c in n_cells],
              passed=bool(all(best_sel_net - n_nets[c] >= 1.5 for c in n_cells)))

    # ---- s6 eligibility table ----
    elig = {}
    for c in selectable:
        st = cells[c]["stats"]
        drop = cells[c]["drop_top10"]
        cond1 = st["net_bps"] is not None and st["net_bps"] > I6_IS_NET_BPS
        cond2 = st["tstat"] is not None and st["tstat"] >= 3.3
        cond3 = all(st["per_year"].get(y, {}).get("net_bps") is not None
                    and st["per_year"][y]["net_bps"] > 0 for y in YEARS)
        cond4 = drop["net_bps"] is not None and drop["net_bps"] > 0
        cond5 = all(st["net_bps"] - n_nets[nc] >= 1.5 for nc in n_cells)
        elig[c] = dict(cond1_beats_i6=cond1, cond2_t_ge_3_3=cond2, cond3_all_years_pos=cond3,
                        cond4_drop_top10_pos=cond4, cond5_beats_both_N=cond5,
                        eligible=bool(cond1 and cond2 and cond3 and cond4 and cond5))

    mechanism_ok = p1["passed"] and p4["passed"]
    eligible_cells = [c for c in selectable if elig[c]["eligible"]] if mechanism_ok else []
    gate_passed = bool(mechanism_ok and len(eligible_cells) > 0 and p0["passed"])

    winner = None
    if gate_passed:
        arm_order = {"A": 0, "B": 1, "C": 2}
        ranked = sorted(eligible_cells,
                         key=lambda c: (-cells[c]["stats"]["tstat"],
                                        -cells[c]["stats"]["net_bps"],
                                        arm_order[cells[c]["arm"]]))
        winner = ranked[0]

    result = dict(
        p0=p0,
        fallback=fallback,
        diagnostic=diagnostic,
        p1=p1,
        cells=cells,
        i6_reference=i6_ref_full,
        selectable_note=(
            "PREREG s4 states 'ten cells' / 'eight selectable cells', but the "
            "s3 Arms table defines only 6 non-N (arm,param) combinations: "
            "A x {0.2,0.4}, B x {0.3,0.6}, C x {0.3,0.6}. The outer task brief "
            "also says '8 selectable cells'. Treating this as a count "
            "inconsistency in the locked doc (10 = 6 arm cells + 2 N + I6 ref "
            "+ diagnostic, all loosely called 'cells'; PREREG's own next "
            "sentence confirms only A/B/C/N are weighting arms). Implemented "
            "the 6 literal (arm,param) combinations from s3 as the selectable "
            "set, per 'if you think the spec is wrong, say so and follow it "
            "anyway' -- flagged here rather than inventing 2 extra cells."),
        p2=p2, p3=p3, p4=p4,
        eligibility=elig,
        gate_passed=gate_passed,
        winner=winner,
        mechanism_ok=mechanism_ok,
    )
    return result


# ================================================================= report ==
def write_outputs(result):
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(result, indent=2, default=str))
    OUT_MD.write_text(render_markdown(result))
    return OUT_JSON, OUT_MD


def render_markdown(r):
    L = []
    L.append("# I17 -- IS-only overlay results")
    L.append("")
    if "STOP" in r:
        L.append(f"**STOP: {r['STOP']}**")
        L.append(json.dumps(r["p0"], indent=2))
        return "\n".join(L)

    p0 = r["p0"]
    L.append("## P0 harness check")
    L.append(f"- Arm B k=0: n={p0['b0']['n']} net={p0['b0']['net_bps']} t={p0['b0']['tstat']}")
    L.append(f"- Arm A q=0: n={p0['a0']['n']} net={p0['a0']['net_bps']} t={p0['a0']['tstat']}")
    L.append(f"- I6 registered: n={p0['i6_ref']['n']} net={p0['i6_ref']['net_bps']} t={p0['i6_ref']['tstat']}")
    L.append(f"- **{'PASS' if p0['passed'] else 'FAIL'}**")
    L.append("")
    L.append("## Diagnostic -- delivery quintiles inside I6's IS trades")
    for q, v in r["diagnostic"]["quintiles"].items():
        L.append(f"- Q{q}: n={v['n']} net={v['net_bps']} t={v['tstat']}")
    L.append(f"- corr(D, pit_rank) = {r['diagnostic']['corr_D_pit_rank']}")
    L.append(f"- n used = {r['diagnostic']['n_used']}, D-fallback excluded = {r['diagnostic']['n_excluded_D_fallback']}")
    L.append("")
    L.append(f"## P1 (mechanism sign): **{'PASS' if r['p1']['passed'] else 'FAIL'}** "
              f"(Q1={r['p1']['q1_net_bps']} vs Q5={r['p1']['q5_net_bps']})")
    L.append("")
    L.append("## Cell table")
    for name, c in r["cells"].items():
        st = c["stats"]
        L.append(f"- {name}: n={st['n']} net={st['net_bps']} t={st['tstat']} pf={st['pf']} "
                 f"drop10={c['drop_top10']['net_bps']}")
    L.append(f"- I6 ref: net={r['i6_reference']['net_bps']} t={r['i6_reference']['tstat']}")
    L.append("")
    L.append(f"## P2 (tilt beats veto): **{'PASS' if r['p2']['passed'] else 'FAIL'}**")
    L.append("## P3 (dose-response): " + ", ".join(
        f"{a}={'PASS' if v['passed'] else 'FAIL'}" for a, v in r["p3"].items()))
    L.append(f"## P4 (beats null): **{'PASS' if r['p4']['passed'] else 'FAIL'}**")
    L.append("")
    L.append(f"## Gate: **{'PASSED' if r['gate_passed'] else 'REJECTED AT THE IS GATE'}**")
    if r["winner"]:
        L.append(f"Winner: {r['winner']}")
    return "\n".join(L)


# ==================================================================== cli ==
if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selfcheck", action="store_true")
    args = ap.parse_args()
    if args.selfcheck:
        selfcheck()
        sys.exit(0)
    res = run()
    j, m = write_outputs(res)
    print(f"wrote {j}")
    print(f"wrote {m}")
