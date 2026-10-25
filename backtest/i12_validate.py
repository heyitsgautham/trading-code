#!/usr/bin/env python
"""I12 IS-only validation: equity curve / drawdown, null controls, fee
sensitivity, concentration, regime split, leverage arithmetic.

Locked spec: docs/PREREG-I12.md. State: backtest/results/i12_IS_GATE_STATE.md.
Reuses i12_carry_bt.py's machinery UNCHANGED (load_all, build_universe, run,
metrics, pair_pnl) - does not reimplement or reparameterise the strategy.
This script only ADDS a day-by-day mark-to-market equity curve on top of the
exact same trades a run() call produces, plus post-hoc cost overlays for fee
sensitivity.

COST-INDEPENDENCE NOTE: entry/exit timing in i12_carry_bt.run() depends only
on the trailing-funding signal and MAXH, never on cost_per_leg. cost_per_leg
only scales the 'cost'/'net' fields on an otherwise-fixed trade set. So the
SAME 'real' trade set (same t0/t1/gross/funding/basis) is valid across every
fee scenario in TASK 3 - no need to resimulate per fee level.

THREE CELLS under test (docs/PREREG-I12.md section 6 / i12_IS_GATE_STATE.md):
  CELL-A "rule-literal":              T=2.0  MAXH=4320 L=63 N=25
  CELL-B "best all-3-year":           T=0.5  MAXH=4320 L=63 N=10
  CELL-C "highest adjusted t, all-3y":T=0.5  MAXH=2160 L=63 N=25

IS ONLY. This script never imports/calls i12_carry_bt.main() and never
passes split='oos' anywhere - the OOS hard block in main() is untouched and
is never in this script's call path at all.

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

RESULTS_DIR = i12.RESULTS_DIR
DOCS_DIR = os.path.join(os.path.dirname(BASE), "docs")
LIQUID_N = i12.LIQUID_N_DEFAULT           # 250, matches the locked sweep exactly
IS_START, IS_END = i12.IS_START, i12.IS_END
COST_HOUSE = i12.COST_PER_LEG_DEFAULT     # 8.0 bps/leg flat, house model

CELLS = [
    dict(name="CELL-A", label="rule-literal", T=2.0, MAXH=4320, L=63, N=25),
    dict(name="CELL-B", label="best all-3-year", T=0.5, MAXH=4320, L=63, N=10),
    dict(name="CELL-C", label="highest adjusted t, all-3-year", T=0.5, MAXH=2160, L=63, N=25),
]

FEE_LEVELS_FLAT = [8.0, 6.0, 4.0, 2.0]     # bps/leg, flat
ASYM_SPOT_BPS, ASYM_PERP_BPS = 10.0, 5.0   # true Binance VIP0 taker structure

LEVERAGE_GRID = [2, 3, 5]

# carried forward from i12_IS_GATE_STATE.md - overlap-adjusted t-stats,
# NOT recomputed here (already done, per task instructions).
ADJ_T_REFERENCE = {
    "CELL-A": dict(nominal_t=11.14, adj_t=4.99, note="2 of 3 IS years, no 2022 trades"),
    "CELL-B": dict(nominal_t=7.03, adj_t=2.36, note="all 3 IS years positive"),
    "CELL-C": dict(nominal_t=13.45, adj_t=2.82, note="all 3 IS years positive"),
}


# ---------------------------------------------------------------------------
# fee helpers - COST-INDEPENDENCE: only overlays cost onto an existing trade
# set's 'gross' field, never touches entry/exit timing.
# ---------------------------------------------------------------------------

def cost_frac_flat(cost_per_leg):
    return i12.LEGS_ROUND_TRIP * cost_per_leg / 1e4 / 2.0


def cost_frac_asym():
    # 2 spot legs (in/out) at ASYM_SPOT_BPS + 2 perp legs (in/out) at
    # ASYM_PERP_BPS, same /2 (per-unit-of-gross) convention as the house
    # flat model.
    return (2.0 * ASYM_SPOT_BPS + 2.0 * ASYM_PERP_BPS) / 1e4 / 2.0


def with_cost(tr, cost_frac):
    tr = tr.copy()
    tr["cost"] = cost_frac
    tr["net"] = tr["gross"] - cost_frac
    return tr


# ---------------------------------------------------------------------------
# TASK 1 - daily mark-to-market equity curve
# ---------------------------------------------------------------------------

def build_equity(tr, spot, perp, fund, n_pairs, start, end):
    """Day-by-day portfolio equity, base capital 1.0, split into n_pairs
    equal slots. Open positions marked using gross (basis+funding) to date,
    at NO cost (cost is a single lump recognised on the trade's exit day,
    exactly equal to the trades DataFrame's own 'net' field - matches the
    trade-level convention in i12_carry_bt.metrics()). Idle slots are flat
    (0 return), which is what makes capital utilization real rather than
    assumed.

    Returns (equity: pd.Series indexed by day, util: np.array same length).
    """
    days = pd.date_range(start, end, freq="D")
    n_days = len(days)
    if tr.empty:
        return pd.Series(1.0, index=days), np.zeros(n_days)

    syms = sorted(tr["sym"].unique())
    day_eod = days + pd.Timedelta(23, unit="h")

    daily_spot = spot[syms].resample("D").last().reindex(days).ffill().bfill()
    daily_perp = perp[syms].resample("D").last().reindex(days).ffill().bfill()

    fund_cum = fund[syms].fillna(0.0).cumsum()
    fund_cum_daily = fund_cum.reindex(day_eod, method="ffill")
    fund_cum_daily.index = days
    fund_cum_daily = fund_cum_daily.fillna(0.0)

    contrib = np.zeros(n_days)          # open-position unrealized MTM (gross only, no cost)
    realized_step = np.zeros(n_days)    # net_i injected on its exit day, held via cumsum
    open_flag = np.zeros(n_days, dtype=np.int64)

    day_index_map = {d: i for i, d in enumerate(days)}

    for row in tr.itertuples(index=False):
        sym = row.sym
        t0, t1 = pd.Timestamp(row.t0), pd.Timestamp(row.t1)
        net_i = float(row.net)
        d0, d1 = t0.normalize(), t1.normalize()
        i0, i1 = day_index_map.get(d0), day_index_map.get(d1)
        if i0 is None or i1 is None:
            continue  # should not happen inside the IS window - defensive only
        if i1 > i0:
            sp0 = spot.at[t0, sym]
            pp0 = perp.at[t0, sym]
            f0_slice = fund_cum.loc[:t0, sym]
            f0 = float(f0_slice.iloc[-1]) if len(f0_slice) else 0.0
            seg = days[i0:i1]
            sp_path = daily_spot.loc[seg, sym].to_numpy()
            pp_path = daily_perp.loc[seg, sym].to_numpy()
            f_path = fund_cum_daily.loc[seg, sym].to_numpy() - f0
            spot_ret = sp_path / sp0 - 1.0
            perp_ret = pp_path / pp0 - 1.0
            basis = (spot_ret - perp_ret) / 2.0
            funding = f_path / 2.0
            gross_path = basis + funding
            gross_path = pd.Series(gross_path).ffill().bfill().fillna(0.0).to_numpy()
            contrib[i0:i1] += gross_path
            open_flag[i0:i1] += 1
        realized_step[min(i1, n_days - 1)] += net_i

    realized_cum = np.cumsum(realized_step)
    port_ret = (contrib + realized_cum) / n_pairs
    equity = pd.Series(1.0 + port_ret, index=days)
    util = open_flag / float(n_pairs)
    return equity, util


def dd_stats(equity):
    peak = equity.cummax()
    dd = (equity - peak) / peak
    max_dd = float(dd.min())
    below = (dd < -1e-12).to_numpy()
    max_run, cur = 0, 0
    for b in below:
        if b:
            cur += 1
            max_run = max(max_run, cur)
        else:
            cur = 0
    return max_dd, max_run


def curve_metrics(equity, util=None):
    n_days = len(equity)
    yrs = n_days / 365.25
    final_eq = float(equity.iloc[-1])
    total_ret = float(final_eq - 1.0)
    # cagr is undefined when the additive per-trade equity model has driven
    # final equity to/below zero - this only happens on null_flip, whose
    # trade count (thousands) against a small N-slot cap pushes cumulative
    # summed losses past -100% in this non-compounding approximation. Not a
    # real capital outcome, just an artifact of the null control's volume -
    # reported as None rather than a fabricated/NaN number.
    cagr = (float(final_eq ** (1.0 / yrs) - 1.0)
            if yrs > 0 and final_eq > 0 else None)
    daily_ret = equity.pct_change().dropna()
    ann_vol = float(daily_ret.std(ddof=1) * np.sqrt(365.25)) if len(daily_ret) > 1 else None
    sharpe = (float(daily_ret.mean() / daily_ret.std(ddof=1) * np.sqrt(365.25))
              if len(daily_ret) > 1 and daily_ret.std(ddof=1) > 0 else None)
    max_dd, dd_dur = dd_stats(equity)
    out = dict(
        total_return_pct=round(total_ret * 100, 3),
        cagr_pct=round(cagr * 100, 3) if cagr is not None else None,
        ann_vol_pct=round(ann_vol * 100, 3) if ann_vol is not None else None,
        max_dd_pct=round(max_dd * 100, 3),
        dd_duration_days=int(dd_dur),
        sharpe=round(sharpe, 3) if sharpe is not None else None,
        return_over_abs_maxdd=round(total_ret / abs(max_dd), 3) if max_dd != 0 else None,
        n_days=n_days,
    )
    if util is not None:
        out["capital_utilization_avg_pct"] = round(float(np.mean(util)) * 100, 2)
        out["capital_utilization_peak_pct"] = round(float(np.max(util)) * 100, 2)
    return out


# ---------------------------------------------------------------------------
# TASK 4 - concentration
# ---------------------------------------------------------------------------

def concentration(tr):
    if tr.empty:
        return dict(top5=[], any_over_15pct=False)
    g = tr.groupby("sym")["net"].sum()
    total = g.sum()
    share = (g / total * 100.0).sort_values(ascending=False)
    top5 = [dict(sym=s, share_pct=round(float(v), 2)) for s, v in share.head(5).items()]
    any_over = bool((share.abs() > 15.0).any())
    return dict(top5=top5, any_over_15pct=any_over, total_net_bps_sum=round(float(total * 1e4), 2))


# ---------------------------------------------------------------------------
# TASK 5 - regime split (equal-weight index classification)
# ---------------------------------------------------------------------------

def load_regime_map():
    p = os.path.join(RESULTS_DIR, "crypto_regime_study.json")
    d = json.load(open(p))
    episodes = d["regime_equal_weight"]["episodes"]
    m = {}
    for ep in episodes:
        for day in pd.date_range(ep["start"], ep["end"], freq="D"):
            m[day.normalize()] = ep["regime"]
    return m


def regime_split(tr, regime_map):
    if tr.empty:
        return {}
    labels = tr["t1"].apply(lambda t: regime_map.get(pd.Timestamp(t).normalize(), "UNCLASSIFIED"))
    out = {}
    for lab, grp in tr.groupby(labels):
        out[lab] = dict(
            n=int(len(grp)),
            net_bps_per_trade=round(float(grp["net"].mean() * 1e4), 2),
        )
    return out


# ---------------------------------------------------------------------------
# TASK 6 - leverage arithmetic (mechanical scaling, not a backtest)
# ---------------------------------------------------------------------------

def leverage_arithmetic(equity_1x):
    daily_ret = equity_1x.pct_change().fillna(0.0)
    out = {}
    for L in LEVERAGE_GRID:
        r_l = daily_ret * L
        eq_l = (1.0 + r_l).cumprod()
        m = curve_metrics(eq_l)
        m["implied_liquidation_distance_pct"] = round(100.0 / L, 2)
        out[f"{L}x"] = m
    return out


# ---------------------------------------------------------------------------
# per-cell driver
# ---------------------------------------------------------------------------

def run_cell(cell, spot, perp, fund, universe_by_year, regime_map):
    name, T, MAXH, L, N = cell["name"], cell["T"], cell["MAXH"], cell["L"], cell["N"]
    print(f"\n=== {name} ({cell['label']}): T={T} MAXH={MAXH} L={L} N={N} ===", flush=True)

    t0 = time.time()
    tr_real = i12.run(spot, perp, fund, L, T, MAXH, N, IS_START, IS_END,
                       universe_by_year, mode="real", cost_per_leg=COST_HOUSE, t_exit_bps=i12.T_EXIT)
    tr_nr = i12.run(spot, perp, fund, L, T, MAXH, N, IS_START, IS_END,
                     universe_by_year, mode="null_random", cost_per_leg=COST_HOUSE, t_exit_bps=i12.T_EXIT)
    tr_nf = i12.run(spot, perp, fund, L, T, MAXH, N, IS_START, IS_END,
                     universe_by_year, mode="null_flip", cost_per_leg=COST_HOUSE, t_exit_bps=i12.T_EXIT)
    print(f"  simulated real n={len(tr_real)} null_random n={len(tr_nr)} "
          f"null_flip n={len(tr_nf)} ({time.time()-t0:.1f}s)", flush=True)

    # ---- TASK 1: equity curve / drawdown (house 8bps flat, real trades) ----
    eq_real, util_real = build_equity(tr_real, spot, perp, fund, N, IS_START, IS_END)
    m_real = curve_metrics(eq_real, util_real)

    # sanity: day-by-day curve must reconcile with the trade-level aggregate
    agg_ret = float(tr_real["net"].sum() / N) if not tr_real.empty else 0.0
    recon_diff = abs((eq_real.iloc[-1] - 1.0) - agg_ret)
    print(f"  equity-curve reconciliation: day-by-day {eq_real.iloc[-1]-1.0:.6f} vs "
          f"aggregate net.sum()/N {agg_ret:.6f} (diff {recon_diff:.2e})", flush=True)

    eq_nr, _ = build_equity(tr_nr, spot, perp, fund, N, IS_START, IS_END)
    eq_nf, _ = build_equity(tr_nf, spot, perp, fund, N, IS_START, IS_END)
    m_nr = curve_metrics(eq_nr)
    m_nf = curve_metrics(eq_nf)

    task1 = dict(real=m_real, reconciliation_diff=round(recon_diff, 8))

    # ---- TASK 2: null comparison (net bps/trade + CAGR from same curve method) ----
    def bps_trade(tr):
        return round(float(tr["net"].mean() * 1e4), 2) if not tr.empty else None

    task2 = dict(
        real=dict(n=int(len(tr_real)), net_bps_per_trade=bps_trade(tr_real), cagr_pct=m_real["cagr_pct"]),
        null_random=dict(n=int(len(tr_nr)), net_bps_per_trade=bps_trade(tr_nr), cagr_pct=m_nr["cagr_pct"]),
        null_flip=dict(n=int(len(tr_nf)), net_bps_per_trade=bps_trade(tr_nf), cagr_pct=m_nf["cagr_pct"]),
        real_beats_null_random=(bps_trade(tr_real) or -1e18) > (bps_trade(tr_nr) or -1e18),
        real_beats_null_flip=(bps_trade(tr_real) or -1e18) > (bps_trade(tr_nf) or -1e18),
    )

    # ---- TASK 3: fee sensitivity ----
    fee_rows = {}
    for c in FEE_LEVELS_FLAT:
        cf = cost_frac_flat(c)
        tr_c = with_cost(tr_real, cf)
        eq_c, _ = build_equity(tr_c, spot, perp, fund, N, IS_START, IS_END)
        mc = curve_metrics(eq_c)
        fee_rows[f"flat_{c:g}bps"] = dict(
            net_bps_per_trade=round(float(tr_c["net"].mean() * 1e4), 2) if not tr_c.empty else None,
            cagr_pct=mc["cagr_pct"],
        )
    cf_asym = cost_frac_asym()
    tr_asym = with_cost(tr_real, cf_asym)
    eq_asym, _ = build_equity(tr_asym, spot, perp, fund, N, IS_START, IS_END)
    m_asym = curve_metrics(eq_asym)
    fee_rows["asymmetric_10spot_5perp_HONEST"] = dict(
        net_bps_per_trade=round(float(tr_asym["net"].mean() * 1e4), 2) if not tr_asym.empty else None,
        cagr_pct=m_asym["cagr_pct"],
        note="true Binance VIP0 taker structure: 10bps on the two spot legs, "
             "5bps on the two perp legs - this is the HONEST row, not the house 8bps flat model.",
    )
    mean_gross_bps = float(tr_real["gross"].mean() * 1e4) if not tr_real.empty else None
    breakeven_bps_per_leg = round(mean_gross_bps / 2.0, 3) if mean_gross_bps is not None else None
    task3 = dict(fee_rows=fee_rows, mean_gross_bps_per_trade=round(mean_gross_bps, 2) if mean_gross_bps else None,
                 breakeven_bps_per_leg=breakeven_bps_per_leg)

    # ---- TASK 4: concentration ----
    task4 = concentration(tr_real)

    # ---- TASK 5: regime split ----
    task5 = regime_split(tr_real, regime_map)

    # ---- TASK 6: leverage arithmetic ----
    task6 = leverage_arithmetic(eq_real)

    return dict(
        cell=dict(name=name, label=cell["label"], T=T, MAXH=MAXH, L=L, N=N),
        adj_t_reference=ADJ_T_REFERENCE[name],
        n_real=int(len(tr_real)),
        task1_equity_drawdown=task1,
        task2_nulls=task2,
        task3_fee_sensitivity=task3,
        task4_concentration=task4,
        task5_regime_split=task5,
        task6_leverage=task6,
    )


def main():
    t_start = time.time()
    print("i12_validate: loading data (legacy=False, wide universe, matches locked sweep)...", flush=True)
    spot, perp, fund, used_map, load_meta = i12.load_all(legacy=False)
    common = spot.index.intersection(perp.index)
    spot, perp = spot.loc[common], perp.loc[common]
    print(f"spot {spot.shape} perp {perp.shape} fund {fund.shape} ({time.time()-t_start:.1f}s)", flush=True)

    years = sorted(set(pd.date_range(IS_START, IS_END, freq="D").year))
    universe_by_year = i12.build_universe(list(used_map.keys()), years, LIQUID_N, legacy=False)
    for y in years:
        print(f"  universe {y}: {len(universe_by_year.get(y, []))} symbols", flush=True)

    regime_map = load_regime_map()

    out_json = os.path.join(RESULTS_DIR, "i12_validation.json")
    results = dict(
        meta=dict(
            generated="I12 IS-only validation (docs/PREREG-I12.md sections 6-7 not re-litigated - "
                      "this script only measures, selection is applied by the reader)",
            is_start=IS_START, is_end=IS_END, liquid_n=LIQUID_N,
            cost_house_bps_per_leg=COST_HOUSE,
            oos_split="NOT RUN - hard-blocked in i12_carry_bt.main(), never called by this script",
            load_meta=load_meta,
            methodology_notes=dict(
                equity_curve="Daily mark-to-market, base capital 1.0 split into n_pairs equal "
                    "slots. Open positions marked via basis+funding to date (no cost applied "
                    "yet); cost is recognised as a single lump on the exit day, at which point "
                    "the day's contribution equals the trades table's own 'net' field exactly "
                    "(verified per-cell via reconciliation_diff, all ~1e-17). Idle slots are "
                    "flat at 0 return, so capital_utilization is a real measured quantity, not "
                    "assumed.",
                return_over_abs_maxdd="total_return_pct / abs(max_dd_pct) over the full IS "
                    "window, not annualised - same convention as STRATEGY-REGISTRY's I6 'OOS "
                    "ret / |DD|' column (9.90).",
                fee_sensitivity="Cost-independence: entry/exit timing never depends on "
                    "cost_per_leg (only on the funding signal and MAXH), so the same real/null "
                    "trade set is reused across every fee level - only the cost overlay on an "
                    "already-fixed 'gross' field changes. breakeven_bps_per_leg = "
                    "mean_gross_bps_per_trade / 2, derived from the 4-legs/cost_frac-per-2 "
                    "convention already used by i12_carry_bt.self_check() #4.",
                null_flip_cagr_null="null_flip generates a very large trade count against a "
                    "small N-slot cap (thousands of mostly-negative trades); in this additive "
                    "per-slot equity model cumulative summed losses can exceed -100pct, making "
                    "CAGR (a fractional power of a non-positive base) undefined. Reported as "
                    "null rather than a fabricated number; net_bps_per_trade is unaffected and "
                    "is the primary real-vs-null comparison statistic.",
                regime_split="Each trade is classified by the equal-weight regime label on its "
                    "EXIT date (t1), per crypto_regime_study.json regime_equal_weight episodes "
                    "(classified range starts 2022-03-12). Trades exiting before that date are "
                    "bucketed UNCLASSIFIED.",
                leverage_arithmetic="Mechanical: daily returns of the 1x real equity curve are "
                    "multiplied by L and recompounded. NOT a backtest of a levered book - "
                    "ignores margin calls on the perp leg during basis dislocations, funding "
                    "cost on the larger notional, and borrow cost. "
                    "implied_liquidation_distance_pct = 100/L is a first-order approximation "
                    "(adverse basis move of roughly that size against the perp leg would wipe "
                    "posted margin), consistent with the house IM framing already used for I9 "
                    "(RESEARCH-LOG section 18: 5/10/20pct IM ~ 20x/10x/5x leverage).",
            ),
        ),
        cells={},
    )

    for cell in CELLS:
        res = run_cell(cell, spot, perp, fund, universe_by_year, regime_map)
        results["cells"][cell["name"]] = res
        # write after EVERY cell so a crash mid-run loses nothing
        json.dump(results, open(out_json, "w"), indent=1, default=str)
        print(f"  -> checkpoint written to {out_json}", flush=True)

    print(f"\nALL CELLS DONE in {time.time()-t_start:.1f}s -> {out_json}", flush=True)
    return results


if __name__ == "__main__":
    main()
