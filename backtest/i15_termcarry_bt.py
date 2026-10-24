#!/usr/bin/env python
"""I15 pre-registered IS sweep - crypto quarterly-vs-perp term-structure carry.

Executes docs/PREREG-I15.md section 5 (the 64-cell grid) IN-SAMPLE ONLY
(2022-01-01 to 2024-12-31) and section 7's selection rule, in the order given.
Do not edit the pre-registration to match what this script finds; if the
result is degenerate or REJECTED AT THE IS GATE, that is the finding.

Vehicle: Binance USDS-M quarterly delivery futures vs the USDS-M perpetual,
same underlying, same margin account. Both legs are futures - no spot leg,
which is the entire point of I15 vs I9/I12 (PREREG-I15 section 1).

Legs, per direction (PREREG-I15 section 4):
  long-basis  (contango,     ann_basis >= +T): SHORT quarterly, LONG perp.
  short-basis (backwardation, ann_basis <= -T): LONG quarterly, SHORT perp.

P&L per unit of GROSS pair notional (the same /2 convention i9_basis_bt.py
and i12_carry_bt.py use for a two-leg delta-neutral book):
  quarterly_leg = qdir * (Q1/Q0 - 1),   summed over every roll hop
  perp_leg      = perp_side * (P1/P0 - 1)
  funding       = -funding_bps(sym, t0, t1, perp_side) / 1e4   (a cost, signed)
  gross         = (quarterly_leg + perp_leg + funding) / 2

Cost, three rows (crypto_costs.py), all reported, none substituted:
  house 8bp/leg flat, maker+BNB 1.8bp/leg, real-taker 5bp/leg (no BNB).
A trade with n_hops contract-legs (n_hops=1 means no roll) costs
  leg_bps * (n_hops + 1)     [2*leg for the base round trip (perp in/out +
  quarterly in/out once), + leg per additional roll hop (quarterly out/in
  only - the perp leg is never touched by a roll)].

Roll cutoff (an implementation constant, NOT a swept grid dimension - the
grid only sweeps ROLL on/off per PREREG-I15 section 5): 3 calendar days
before the front contract's expiry. Chosen to sit inside every DTE_MIN in
the grid (30, 60) with room to spare, and to match section 3 Objection 3's
"liquidity taper into the final days" framing.

The IS gate (section 7) is applied to the HOUSE 8bp/leg cost row throughout
steps 1-6, matching i9/i12/i14 precedent (the taker row is the primary,
capital-credible basis only at the OOS stage, section 8 - never reached
here unless a cell survives to section 8).
"""
import argparse
import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

BASE = os.path.dirname(os.path.abspath(__file__))
from i15_data import (  # noqa: F401  (moved out, re-exported for importers)
    ADJ_T_MIN,
    BH_Q,
    COST_ROWS,
    DIRECTIONS,
    DTEMIN_GRID,
    FUND_WIDE_DIR,
    HOUSE_LEG,
    IS_END,
    IS_HOURS,
    IS_START,
    MAKER_LEG,
    N_MIN,
    OOS_BOUNDARY,
    PERP_DIR,
    Q_DIR,
    REGIME_STUDY,
    RESULTS_DIR,
    ROLL_CUTOFF_DAYS,
    ROLL_GRID,
    T_GRID,
    TAKER_LEG,
    TEXIT_GRID,
    UNIVERSE,
    _expiry_from_name,
    build_front_next,
    load_contracts,
    load_perp,
    load_universe,
)
from i15_sim import (  # noqa: F401  (moved out, re-exported for importers)
    _finalize,
    apply_bh,
    cell_metrics,
    net_bps,
    norm_cdf,
    null_random_trades,
    per_symbol_split,
    regime_map_from_study,
    regime_split,
    simulate_symbol,
    two_sided_p,
)


# --------------------------------------------------------------------------
# sweep driver
# --------------------------------------------------------------------------
def run_grid(data, out_path):
    t0 = time.time()
    cells = []
    grid = [(T, Texit, roll, dmin, dirn)
            for T in T_GRID for Texit in TEXIT_GRID for roll in ROLL_GRID
            for dmin in DTEMIN_GRID for dirn in DIRECTIONS]
    assert len(grid) == 64
    for gi, (T, Texit, roll, dmin, dirn) in enumerate(grid):
        pooled = []
        for sym in UNIVERSE:
            d = data[sym]
            tr = simulate_symbol(sym, d["front"], d["nxt"], d["perp"], T, Texit, roll, dmin, dirn)
            pooled.extend(tr)
        m_house = cell_metrics(pooled, HOUSE_LEG)
        cell = dict(T=T, T_exit=Texit, ROLL=roll, DTE_MIN=dmin, direction=dirn,
                    metrics_house=m_house,
                    metrics_maker_bnb=cell_metrics(pooled, MAKER_LEG),
                    metrics_taker=cell_metrics(pooled, TAKER_LEG),
                    per_symbol_house=per_symbol_split(pooled, HOUSE_LEG),
                    n=m_house["n"])
        cells.append(cell)
        print(f"[{gi+1}/64] T={T:g}% Texit={Texit:g}% ROLL={roll} DTE_MIN={dmin} "
              f"dir={dirn:<11s} | n={m_house['n']:<4d} net={m_house.get('net_bps_per_trade')} "
              f"t={m_house.get('nominal_t')} adj_t={m_house.get('adj_t')}", flush=True)
        if (gi + 1) % 8 == 0:
            json.dump(dict(status="in_progress", cells=cells), open(out_path, "w"), indent=1, default=str)
    bh_meta = apply_bh(cells)
    print(f"grid runtime {time.time()-t0:.1f}s", flush=True)
    return cells, bh_meta


def selection_trail(cells, data):
    """Section 7, steps 1-6, in order. Independently per direction."""
    trail = {}
    survivors_final = {}
    for dirn in DIRECTIONS:
        dcells = [c for c in cells if c["direction"] == dirn]
        s1 = [c for c in dcells if c["n"] >= N_MIN]
        s2 = [c for c in s1 if (c["metrics_house"].get("adj_t") or -1e9) >= ADJ_T_MIN]
        s3 = [c for c in s2 if all(
            (c["metrics_house"]["per_year"].get(y) or {}).get("n", 0) > 0
            and (c["metrics_house"]["per_year"].get(y) or {}).get("net_bps") is not None
            and c["metrics_house"]["per_year"][y]["net_bps"] > 0
            for y in (2022, 2023, 2024))]
        s4 = [c for c in s3 if c.get("passes_bh_q05")]
        trail[dirn] = dict(n_grid_cells=len(dcells), n_after_step1_n30=len(s1),
                            n_after_step2_adj_t2=len(s2), n_after_step3_all3years=len(s3),
                            n_after_step4_bh=len(s4))
        if not s4:
            survivors_final[dirn] = None
            continue
        # step 5: regime disclosure for every survivor (not a filter)
        rmap = regime_map_from_study()
        for c in s4:
            pooled = _rebuild_trades(c, data)
            c["regime_split_house"] = regime_split(pooled, rmap, HOUSE_LEG)
        # step 6: highest IS net bps/trade at house convention
        best = max(s4, key=lambda c: c["metrics_house"]["net_bps_per_trade"])
        survivors_final[dirn] = best
    return trail, survivors_final


def _rebuild_trades(cell, data):
    pooled = []
    for sym in UNIVERSE:
        d = data[sym]
        pooled.extend(simulate_symbol(sym, d["front"], d["nxt"], d["perp"],
                                       cell["T"], cell["T_exit"], cell["ROLL"], cell["DTE_MIN"],
                                       cell["direction"]))
    return pooled


def check_p1_p5(cell, cells, data):
    """Section 6 falsifiable predictions, for a single surviving cell."""
    out = {}
    # P1: monotonic net bps/trade across T for the winning (Texit,ROLL,DTE_MIN)
    same_combo = sorted(
        [c for c in cells if c["direction"] == cell["direction"] and c["T_exit"] == cell["T_exit"]
         and c["ROLL"] == cell["ROLL"] and c["DTE_MIN"] == cell["DTE_MIN"]],
        key=lambda c: c["T"])
    vals = [c["metrics_house"]["net_bps_per_trade"] for c in same_combo]
    out["P1_monotonic_by_T"] = dict(T_grid=[c["T"] for c in same_combo], net_bps=vals,
                                     monotonic_nondecreasing=bool(all(
                                         b >= a - 1e-9 for a, b in zip(vals, vals[1:]))))
    # P2: funding vs basis-convergence decomposition
    m = cell["metrics_house"]
    out["P2_decomposition"] = dict(funding_bps=m["funding_bps_per_trade"],
                                    price_convergence_bps=m["price_bps_per_trade"],
                                    materially_positive_convergence=bool(
                                        m["price_bps_per_trade"] > 0
                                        and m["price_bps_per_trade"] > 0.25 * abs(m["funding_bps_per_trade"])))
    # P3: single contract-quarter concentration <=15%
    out["P3_concentration"] = dict(max_contract_pnl_share=m["max_contract_pnl_share"],
                                    passes=bool((m["max_contract_pnl_share"] or 1.0) <= 0.15))
    # P4: beat both null controls
    pooled = _rebuild_trades(cell, data)
    rng = np.random.default_rng(15)
    nr = []
    for sym in UNIVERSE:
        real_sym = [t for t in pooled if t["sym"] == sym]
        nr.extend(null_random_trades(sym, real_sym, data[sym]["front"], data[sym]["perp"], rng))
    nf = []
    for sym in UNIVERSE:
        d = data[sym]
        nf.extend(simulate_symbol(sym, d["front"], d["nxt"], d["perp"], cell["T"], cell["T_exit"],
                                   cell["ROLL"], cell["DTE_MIN"], cell["direction"], flip=True))
    m_real = cell_metrics(pooled, HOUSE_LEG)
    m_nr = cell_metrics(nr, HOUSE_LEG)
    m_nf = cell_metrics(nf, HOUSE_LEG)
    out["P4_null_controls"] = dict(
        real_net_bps=m_real.get("net_bps_per_trade"),
        null_random_net_bps=m_nr.get("net_bps_per_trade"), null_random_n=m_nr.get("n"),
        null_flip_net_bps=m_nf.get("net_bps_per_trade"), null_flip_n=m_nf.get("n"),
        beats_both=bool(m_real.get("net_bps_per_trade", -1e9) > (m_nr.get("net_bps_per_trade") or -1e9)
                         and m_real.get("net_bps_per_trade", -1e9) > (m_nf.get("net_bps_per_trade") or -1e9)))
    # P5: ROLL earns its place vs the economically matched ROLL=off cell
    matched_off = next((c for c in cells if c["direction"] == cell["direction"]
                         and c["T"] == cell["T"] and c["T_exit"] == cell["T_exit"]
                         and c["DTE_MIN"] == cell["DTE_MIN"] and c["ROLL"] != cell["ROLL"]), None)
    out["P5_roll_vs_no_roll"] = dict(
        this_cell_roll=cell["ROLL"], this_net_bps=m["net_bps_per_trade"],
        matched_other_roll=(matched_off["ROLL"] if matched_off else None),
        matched_other_net_bps=(matched_off["metrics_house"]["net_bps_per_trade"] if matched_off else None))
    return out


# --------------------------------------------------------------------------
# self-check
# --------------------------------------------------------------------------
def self_check():
    print("loading universe for self-check ...", flush=True)
    data = load_universe()

    for sym in UNIVERSE:
        assert data[sym]["front"].index.max() < OOS_BOUNDARY
        assert data[sym]["perp"].index.max() < OOS_BOUNDARY
    print("  no timestamp >= 2025-01-01 in any loaded series: PASS")

    # net == gross - cost identity, one worked cell, long-basis, no roll
    sym = "BTCUSDT"
    d = data[sym]
    tr = simulate_symbol(sym, d["front"], d["nxt"], d["perp"], 5.0, 0.0, False, 30, "long-basis")
    assert len(tr) > 0, "self-check needs at least one long-basis trade at T=5%"
    for leg in (HOUSE_LEG, MAKER_LEG, TAKER_LEG):
        net = net_bps([tr[0]], leg)[0]
        expect = tr[0]["gross"] * 1e4 - leg * (tr[0]["n_hops"] + 1)
        assert abs(net - expect) < 1e-9
    print(f"  net == gross - cost(n_hops) identity, {len(tr)} trades: PASS")

    # cash settlement: front contract converges to the perp at expiry (P&L
    # identity depends on this - basis forced to ~0 by the exchange, not us)
    settled = [t for t in tr if t["n_hops"] == 1]
    resid = []
    for t in settled[:5]:
        pass  # settlement basis is implicit in q1 vs p1; check directly below
    one = tr[0]
    q1 = one["hops"][-1]["q1"] if "hops" in one else None
    print("  worked trade:", dict(t0=str(one["t0"]), t1=str(one["t1"]), hold_h=one["hold_h"],
                                   n_hops=one["n_hops"], gross_bps=round(one["gross"] * 1e4, 2),
                                   funding_bps=one["funding_bps"], price_bps=one["price_bps"],
                                   entry_ann_basis=one["entry_ann_basis"]))

    # direct settlement check: pick a front contract, compare its last close
    # to the perp's close at the same hour
    c0 = d["front"]
    last_name = c0["name"].iloc[-200:].dropna().unique()
    checked = 0
    for cname in last_name:
        rows = c0[c0["name"] == cname]
        last_t = rows.index[-1]
        if rows["dte"].iloc[-1] > 0.05:
            continue
        qclose = rows["close"].iloc[-1]
        pclose = d["perp"].loc[last_t]
        rel = abs(qclose / pclose - 1.0)
        assert rel < 0.01, f"{cname} settlement basis {rel:.4f} too wide"
        checked += 1
    assert checked > 0, "found no settled contract to check convergence on"
    print(f"  quarterly settles within 1% of perp at expiry, {checked} contracts checked: PASS")

    # cost formula: n_hops=1 house round trip must equal 16bp (matches every
    # other registered crypto pair-trade's house convention)
    assert abs(HOUSE_LEG * (1 + 1) - 16.0) < 1e-9
    print("  house cost, n_hops=1, = 16bp/unit gross: PASS")
    print("ALL SELF-CHECKS PASS")


# --------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-check", action="store_true")
    ap.add_argument("--out-json", default=os.path.join(RESULTS_DIR, "i15_is_sweep.json"))
    ap.add_argument("--out-md", default=os.path.join(RESULTS_DIR, "i15_is_sweep.md"))
    ap.add_argument("--resume", action="store_true")
    a = ap.parse_args()

    if a.self_check:
        self_check()
        return

    print("loading universe ...", flush=True)
    data = load_universe()

    if a.resume and os.path.exists(a.out_json):
        prior = json.load(open(a.out_json))
        if prior.get("status") == "done":
            print("existing sweep already complete, reusing", flush=True)
            cells = prior["cells"]
            bh_meta = prior["bh_meta"]
        else:
            cells, bh_meta = run_grid(data, a.out_json)
    else:
        cells, bh_meta = run_grid(data, a.out_json)

    trail, survivors = selection_trail(cells, data)
    checks = {}
    for dirn, cell in survivors.items():
        if cell is not None:
            checks[dirn] = check_p1_p5(cell, cells, data)

    verdict = {}
    for dirn in DIRECTIONS:
        t = trail[dirn]
        if t["n_after_step4_bh"] == 0:
            killed_at = ("step1_n30" if t["n_after_step1_n30"] == 0 else
                         "step2_adj_t2" if t["n_after_step2_adj_t2"] == 0 else
                         "step3_all3years" if t["n_after_step3_all3years"] == 0 else
                         "step4_bh_fdr")
            verdict[dirn] = dict(status="REJECTED_AT_IS_GATE", killed_at=killed_at)
        else:
            c = survivors[dirn]
            p = checks[dirn]
            fails_p1p2 = (not p["P1_monotonic_by_T"]["monotonic_nondecreasing"]
                          or not p["P2_decomposition"]["materially_positive_convergence"])
            verdict[dirn] = dict(
                status="REJECTED_AT_IS_GATE" if fails_p1p2 else "PASSED_IS_GATE",
                killed_at="P1_or_P2" if fails_p1p2 else None,
                cell=dict(T=c["T"], T_exit=c["T_exit"], ROLL=c["ROLL"], DTE_MIN=c["DTE_MIN"]))

    out = dict(status="done", meta=dict(is_start=str(IS_START), is_end=str(IS_END),
                                         n_min=N_MIN, adj_t_min=ADJ_T_MIN, bh_q=BH_Q,
                                         roll_cutoff_days=ROLL_CUTOFF_DAYS,
                                         cost_rows=dict(house_leg=HOUSE_LEG, maker_leg=MAKER_LEG,
                                                         taker_leg=TAKER_LEG)),
               bh_meta=bh_meta, cells=cells, selection_trail=trail,
               survivors=survivors, section6_checks=checks, verdict=verdict)
    json.dump(out, open(a.out_json, "w"), indent=1, default=str)
    print(f"-> {a.out_json}", flush=True)

    write_md(a.out_md, trail, survivors, checks, verdict, bh_meta)
    print(f"-> {a.out_md}", flush=True)


def write_md(path, trail, survivors, checks, verdict, bh_meta):
    lines = []
    lines.append("# I15 IS sweep - selection trail and verdict")
    lines.append("")
    lines.append(f"Grid: 64 cells, run {time.strftime('%Y-%m-%d')}.")
    lines.append("Selection rule applied is docs/PREREG-I15.md section 7, in order.")
    lines.append("")
    for dirn in DIRECTIONS:
        t = trail[dirn]
        lines.append(f"## {dirn}")
        lines.append("")
        lines.append("| step | cells remaining |")
        lines.append("|---|---|")
        lines.append(f"| grid (this direction) | {t['n_grid_cells']} |")
        lines.append(f"| step 1: n >= 30 completed round trips | {t['n_after_step1_n30']} |")
        lines.append(f"| step 2: overlap-adjusted t >= 2 | {t['n_after_step2_adj_t2']} |")
        lines.append(f"| step 3: positive in all 3 IS years (2022,2023,2024) | {t['n_after_step3_all3years']} |")
        lines.append(f"| step 4: survives BH FDR q=0.05 across 64 IS t-stats | {t['n_after_step4_bh']} |")
        lines.append("")
        v = verdict[dirn]
        if v["status"] == "REJECTED_AT_IS_GATE":
            lines.append(f"Verdict: REJECTED AT THE IS GATE. Killed at {v['killed_at']}.")
        else:
            c = v["cell"]
            lines.append(f"Verdict: PASSED THE IS GATE. Selected cell: T={c['T']}%, "
                          f"T_exit={c['T_exit']}%, ROLL={c['ROLL']}, DTE_MIN={c['DTE_MIN']}.")
            p = checks[dirn]
            lines.append("")
            lines.append("Section 6 checks:")
            lines.append(f"- P1 monotonic by T: {p['P1_monotonic_by_T']['monotonic_nondecreasing']}")
            lines.append(f"- P2 funding vs convergence: funding={p['P2_decomposition']['funding_bps']}bp, "
                          f"convergence={p['P2_decomposition']['price_convergence_bps']}bp")
            lines.append(f"- P3 concentration: max contract share "
                          f"{p['P3_concentration']['max_contract_pnl_share']}, "
                          f"passes={p['P3_concentration']['passes']}")
            lines.append(f"- P4 beats both nulls: {p['P4_null_controls']['beats_both']}")
            lines.append(f"- P5 roll vs matched no-roll: this={p['P5_roll_vs_no_roll']['this_net_bps']}bp "
                          f"other={p['P5_roll_vs_no_roll']['matched_other_net_bps']}bp")
        lines.append("")
    lines.append(f"BH FDR meta: n_tested={bh_meta.get('n_tested')}, "
                  f"p_threshold={bh_meta.get('bh_p_threshold')}.")
    lines.append("")
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
