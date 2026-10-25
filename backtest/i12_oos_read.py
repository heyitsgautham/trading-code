#!/usr/bin/env python
"""I12 - the single pre-registered OOS read. docs/PREREG-I12.md section 7.

Authorised 2026-08-20 after the IS gate passed
(backtest/results/i12_IS_GATE_STATE.md, "IS GATE DECISION, 2026-08-20":
VERDICT PASSED for the T=0.5 long-hold family). This script runs the TWO
LOCKED CELLS, exactly once, on the OOS split 2025-01-01..2026-07-31 (capped
at the funding archive's end):
  CELL-B (primary):   T=0.5 MAXH=4320 L=63 N=10
  CELL-C (secondary): T=0.5 MAXH=2160 L=63 N=25

Reuses i12_carry_bt.py's simulation machinery (load_all, build_universe,
run, metrics) and i12_validate.py's measurement machinery (build_equity,
curve_metrics, concentration, load_regime_map, regime_split,
leverage_arithmetic, cost_frac_flat/asym, with_cost) COMPLETELY UNCHANGED -
this script imports both modules and drives their existing functions with
OOS dates/cells instead of IS ones. It adds only the overlap diagnostics
(average concurrent positions, time-coverage effective-n, overlap-adjusted
t), which have no IS-side equivalent to reuse.

Do not re-run with different parameters. Do not add cells. Do not explore.
Only pandas/numpy. No scipy.
"""
import json
import os
import sys
import time

import numpy as np
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import i12_carry_bt as i12
import i12_validate as i12v

RESULTS_DIR = i12.RESULTS_DIR
OOS_START, OOS_END = i12.OOS_START, i12.OOS_END   # 2025-01-01 .. 2026-07-31
LIQUID_N = i12.LIQUID_N_DEFAULT                    # 250, matches the locked sweep exactly
COST_HOUSE = i12.COST_PER_LEG_DEFAULT

# THE TWO LOCKED CELLS - fixed on IS, not to be altered.
CELLS = [
    dict(name="CELL-B", label="primary", T=0.5, MAXH=4320, L=63, N=10),
    dict(name="CELL-C", label="secondary", T=0.5, MAXH=2160, L=63, N=25),
]

FEE_LEVELS_FLAT = i12v.FEE_LEVELS_FLAT
LEVERAGE_GRID = i12v.LEVERAGE_GRID


def overlap_diagnostics(tr, util, n_pairs, oos_hours, nominal_t):
    """Average concurrent positions (from measured capital utilisation),
    effective n by the time-coverage estimator (OOS_hours / avg_hold_h),
    and overlap-adjusted t = nominal_t * sqrt(min(eff_n, n)/n)."""
    if tr.empty or nominal_t is None:
        return dict(avg_concurrent_positions=None, avg_hold_h=None, oos_hours=round(oos_hours, 1),
                    eff_n_time_coverage=None, nominal_t=nominal_t, overlap_adj_t=None)
    avg_concurrent = float(np.mean(util)) * n_pairs
    avg_hold_h = float(tr["hold_h"].mean())
    n = len(tr)
    eff_n = oos_hours / avg_hold_h if avg_hold_h > 0 else None
    adj_t = nominal_t * float(np.sqrt(min(eff_n, n) / n)) if eff_n is not None else None
    return dict(
        avg_concurrent_positions=round(avg_concurrent, 2),
        avg_hold_h=round(avg_hold_h, 1),
        oos_hours=round(oos_hours, 1),
        eff_n_time_coverage=round(eff_n, 2) if eff_n is not None else None,
        n=n,
        nominal_t=nominal_t,
        overlap_adj_t=round(adj_t, 3) if adj_t is not None else None,
    )


def run_cell_oos(cell, spot, perp, fund, universe_by_year, regime_map, oos_hours):
    name, T, MAXH, L, N = cell["name"], cell["T"], cell["MAXH"], cell["L"], cell["N"]
    print(f"\n=== {name} ({cell['label']}) OOS: T={T} MAXH={MAXH} L={L} N={N} ===", flush=True)

    t0 = time.time()
    tr_real = i12.run(spot, perp, fund, L, T, MAXH, N, OOS_START, OOS_END,
                       universe_by_year, mode="real", cost_per_leg=COST_HOUSE, t_exit_bps=i12.T_EXIT)
    tr_nr = i12.run(spot, perp, fund, L, T, MAXH, N, OOS_START, OOS_END,
                     universe_by_year, mode="null_random", cost_per_leg=COST_HOUSE, t_exit_bps=i12.T_EXIT)
    tr_nf = i12.run(spot, perp, fund, L, T, MAXH, N, OOS_START, OOS_END,
                     universe_by_year, mode="null_flip", cost_per_leg=COST_HOUSE, t_exit_bps=i12.T_EXIT)
    print(f"  simulated real n={len(tr_real)} null_random n={len(tr_nr)} null_flip n={len(tr_nf)} "
          f"({time.time()-t0:.1f}s)", flush=True)

    # ---- headline trade stream (i12_carry_bt.metrics(), unchanged) ----
    m_real = i12.metrics(tr_real, N, OOS_START, OOS_END)
    m_nr = i12.metrics(tr_nr, N, OOS_START, OOS_END)
    m_nf = i12.metrics(tr_nf, N, OOS_START, OOS_END)

    # ---- equity curve / drawdown (i12_validate.build_equity/curve_metrics, unchanged) ----
    eq_real, util_real = i12v.build_equity(tr_real, spot, perp, fund, N, OOS_START, OOS_END)
    curve_real = i12v.curve_metrics(eq_real, util_real)
    agg_ret = float(tr_real["net"].sum() / N) if not tr_real.empty else 0.0
    recon_diff = abs((eq_real.iloc[-1] - 1.0) - agg_ret)
    print(f"  equity-curve reconciliation: day-by-day {eq_real.iloc[-1]-1.0:.6f} vs "
          f"aggregate net.sum()/N {agg_ret:.6f} (diff {recon_diff:.2e})", flush=True)

    # ---- fee sensitivity (i12_validate cost helpers, unchanged) ----
    fee_rows = {}
    for c in FEE_LEVELS_FLAT:
        cf = i12v.cost_frac_flat(c)
        tr_c = i12v.with_cost(tr_real, cf)
        eq_c, _ = i12v.build_equity(tr_c, spot, perp, fund, N, OOS_START, OOS_END)
        mc = i12v.curve_metrics(eq_c)
        fee_rows[f"flat_{c:g}bps"] = dict(
            net_bps_per_trade=round(float(tr_c["net"].mean() * 1e4), 2) if not tr_c.empty else None,
            cagr_pct=mc["cagr_pct"],
            total_return_pct=mc["total_return_pct"],
        )
    cf_asym = i12v.cost_frac_asym()
    tr_asym = i12v.with_cost(tr_real, cf_asym)
    eq_asym, _ = i12v.build_equity(tr_asym, spot, perp, fund, N, OOS_START, OOS_END)
    m_asym = i12v.curve_metrics(eq_asym)
    fee_rows["asymmetric_10spot_5perp_HONEST"] = dict(
        net_bps_per_trade=round(float(tr_asym["net"].mean() * 1e4), 2) if not tr_asym.empty else None,
        cagr_pct=m_asym["cagr_pct"],
        total_return_pct=m_asym["total_return_pct"],
        note="true Binance VIP0 taker structure: 10bps on the two spot legs, "
             "5bps on the two perp legs.",
    )
    mean_gross_bps = float(tr_real["gross"].mean() * 1e4) if not tr_real.empty else None
    breakeven_bps_per_leg = round(mean_gross_bps / 2.0, 3) if mean_gross_bps is not None else None

    # ---- concentration (i12_validate.concentration, unchanged) ----
    conc = i12v.concentration(tr_real)

    # ---- regime split (i12_validate.regime_split, unchanged) ----
    regime = i12v.regime_split(tr_real, regime_map)

    # ---- leverage arithmetic (i12_validate.leverage_arithmetic, unchanged) ----
    lev = i12v.leverage_arithmetic(eq_real)

    # ---- overlap diagnostics (new - no IS-side equivalent) ----
    overlap = overlap_diagnostics(tr_real, util_real, N, oos_hours, m_real.get("tstat"))

    return dict(
        cell=dict(name=name, label=cell["label"], T=T, MAXH=MAXH, L=L, N=N),
        headline=dict(
            real=m_real, null_random=m_nr, null_flip=m_nf,
            real_beats_null_random=(m_real.get("net_bps_per_trade") or -1e18) >
                                    (m_nr.get("net_bps_per_trade") or -1e18),
            real_beats_null_flip=(m_real.get("net_bps_per_trade") or -1e18) >
                                  (m_nf.get("net_bps_per_trade") or -1e18),
        ),
        equity_drawdown=dict(real=curve_real, reconciliation_diff=round(recon_diff, 8)),
        per_year=dict(bps=m_real.get("per_year_bps"), n=m_real.get("per_year_n")),
        fee_sensitivity=dict(
            fee_rows=fee_rows,
            mean_gross_bps_per_trade=round(mean_gross_bps, 2) if mean_gross_bps else None,
            breakeven_bps_per_leg=breakeven_bps_per_leg,
        ),
        concentration=conc,
        regime_split=regime,
        leverage=lev,
        overlap=overlap,
    )


def main():
    t_start = time.time()
    print("i12_oos_read: SINGLE PRE-REGISTERED OOS READ, PREREG-I12 section 7", flush=True)
    print("loading data (legacy=False, wide universe, matches locked sweep)...", flush=True)
    spot, perp, fund, used_map, load_meta = i12.load_all(legacy=False)
    common = spot.index.intersection(perp.index)
    spot, perp = spot.loc[common], perp.loc[common]
    print(f"spot {spot.shape} perp {perp.shape} fund {fund.shape} ({time.time()-t_start:.1f}s)", flush=True)

    years = sorted(set(pd.date_range(OOS_START, OOS_END, freq="D").year))
    universe_by_year = i12.build_universe(list(used_map.keys()), years, LIQUID_N, legacy=False)
    for y in years:
        print(f"  universe {y}: {len(universe_by_year.get(y, []))} symbols", flush=True)

    regime_map = i12v.load_regime_map()

    oos_hours = (pd.Timestamp(OOS_END) - pd.Timestamp(OOS_START)) / pd.Timedelta(1, unit="h")

    out_json = os.path.join(RESULTS_DIR, "i12_oos_read.json")
    results = dict(
        meta=dict(
            generated="I12 SINGLE PRE-REGISTERED OOS READ, authorised 2026-08-20 per "
                       "PREREG-I12 section 7 after the IS gate passed "
                       "(i12_IS_GATE_STATE.md). Run once. No re-runs, no variants, "
                       "no exploration.",
            oos_start=OOS_START, oos_end=OOS_END, oos_hours=round(oos_hours, 1),
            liquid_n=LIQUID_N, cost_house_bps_per_leg=COST_HOUSE,
            load_meta=load_meta,
        ),
        cells={},
    )
    for cell in CELLS:
        res = run_cell_oos(cell, spot, perp, fund, universe_by_year, regime_map, oos_hours)
        results["cells"][cell["name"]] = res
        json.dump(results, open(out_json, "w"), indent=1, default=str)
        print(f"  -> checkpoint written to {out_json}", flush=True)

    print(f"\nALL CELLS DONE in {time.time()-t_start:.1f}s -> {out_json}", flush=True)
    return results


if __name__ == "__main__":
    main()
