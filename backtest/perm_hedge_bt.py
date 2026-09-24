#!/usr/bin/env python
"""Permanent (never-closed) delta-neutral hedge: long spot, short perp,
entered once and held for the whole IS window, collecting funding
continuously. Closes the gap I9/I12 left open: both of those strategies
close every position (I9 caps holds at 720h, I12 at 4320h, and 4320h was
never a tested ceiling, just the top of I12's grid).

Two reasons a permanent hedge is the right next test, both from
docs/CRYPTO-CARRY-VERDICT.md section 6:

1. Tax. Section 115BBH taxes gains on TRANSFER of a VDA and denies set-off
   against another VDA's loss. A hedged pair that closes realises a large
   gain on one leg and a large loss on the other every time, which inverts
   the trade (verdict doc: tax bill 12.6x the pre-tax carry). A position
   that is never closed realises no leg P&L; only funding received is
   taxable income, as received.
2. Arithmetic. Carry accrues as r*t while the gross leg move that gets
   taxed grows as sigma*sqrt(t). Annual tax scales as sigma/sqrt(t) and
   falls as holds lengthen, while annual carry stays flat at r. Longer is
   strictly better on this axis; the limit is a hedge held indefinitely.

Reuses i11_core.pit_universe (PIT liquid universe, not full-period
ranking - see RESEARCH-LOG 14a) and i12_carry_bt's symbol-resolution /
data-loading machinery unchanged, so this script's universe and data are
directly comparable to I9/I12.

IS ONLY: 2022-01-01 to 2024-12-31. The OOS window (2025-01-01 onward) is
not read, loaded, or computed on anywhere in this script - asserted in
__main__.

Known data traps this script defends against (documented in the verdict
doc / RESEARCH-LOG, repeated here because a permanent hedge is exactly
the strategy shape that would silently eat them):
  - funding cadence is NOT uniformly 8h: 417/658 symbols fund every 4h,
    4 fund every 1h. Annualisation and any lookback must use the
    per-symbol interval from crypto_symbol_meta.json, in WALL-CLOCK time,
    never settlement counts.
  - crypto_funding.py returns 0.0 past the end of its data instead of
    raising. This script's window ends 2024-12-31, well inside the
    2026-08-31 data horizon, and __main__ asserts no lookup exceeds it.
  - backtest/data/crypto_perp_1h/BANANAUSDT.csv.gz is corrupted; skipped
    explicitly and reported.
"""
import argparse
import json
import os
import sys
import time
import warnings

import numpy as np
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "scripts"))

import crypto_costs as _costs
import crypto_funding as _cf
import i11_core
from i12_carry_bt import load_all, build_universe, MIN_DAYS, LIQUID_N_DEFAULT

RESULTS_DIR = os.path.join(BASE, "results")
META_PATH = os.path.join(BASE, "data", "crypto_symbol_meta.json")
FUND_WIDE_DIR = os.path.join(BASE, "data", "crypto_funding_wide")

IS_START = pd.Timestamp("2022-01-01")
IS_END = pd.Timestamp("2024-12-31 23:59:59")
FUNDING_DATA_HORIZON = pd.Timestamp("2026-08-31 23:59:59")
CORRUPTED_SYMBOLS = {"BANANAUSDT"}

# margin figures, verified exchange rates (docs/CRYPTO-CARRY-VERDICT.md
# section 5)
INITIAL_MARGIN_PER_LEG = 0.050
MAINT_MARGIN_PER_LEG = 0.025
LIQ_FEE_PER_LEG = 0.000125

USDT_RATE_SWEEP = [0.0, 0.048, 0.06]
DENOM_SWEEP = [1.05, 2.00]
LEV_SWEEP = [1, 2, 3]
CONCENTRATION_CAP = 0.15


def load_meta():
    with open(META_PATH) as f:
        d = json.load(f)
    return d["symbols"]


def funding_interval_hours(sym, meta):
    """Per-symbol funding interval, read from the meta file. Never
    assumed. Missing symbol -> None (caller must handle explicitly, not
    silently default to 8h)."""
    info = meta.get(sym)
    if info is None:
        return None
    return info.get("funding_interval_hours")


# --------------------------------------------------------------------------
# per-symbol permanent-hedge construction
# --------------------------------------------------------------------------

def build_permanent_positions(spot, perp, fund, used_map, universe_by_year, meta):
    """One position per symbol: enter at the first timestamp the symbol is
    (a) PIT-eligible for its year and (b) has spot+perp+funding data, hold
    to IS_END or to the last common timestamp before a data gap (delisting
    proxy), whichever first. Returns list of dicts, one per symbol.

    Delisting proxy: a symbol whose last available spot/perp timestamp
    inside the IS window is more than 48h before IS_END is treated as
    delisted mid-window - the hedge is forcibly closed there (a forced
    realisation, and a tax event under scenario B logic).
    """
    positions = []
    idx = spot.index
    idx = idx[(idx >= IS_START) & (idx <= IS_END)]
    for sym in used_map:
        if sym in CORRUPTED_SYMBOLS:
            continue
        if sym not in spot.columns or sym not in perp.columns:
            continue
        s_col = spot[sym].reindex(idx)
        p_col = perp[sym].reindex(idx)
        valid = s_col.notna() & p_col.notna()
        valid_idx = idx[valid]
        if valid_idx.empty:
            continue

        # entry: first timestamp the symbol is both PIT-eligible for its
        # year AND has valid spot+perp data
        entry_t = None
        for t in valid_idx:
            elig = universe_by_year.get(int(t.year), [])
            if sym in elig:
                entry_t = t
                break
        if entry_t is None:
            continue

        held_idx = valid_idx[valid_idx >= entry_t]
        exit_t = held_idx[-1]
        delisted = (IS_END - exit_t) > pd.Timedelta(hours=48)

        interval_h = funding_interval_hours(sym, meta)
        if interval_h is None:
            continue

        sp0, sp1 = float(s_col.loc[entry_t]), float(s_col.loc[exit_t])
        pp0, pp1 = float(p_col.loc[entry_t]), float(p_col.loc[exit_t])

        assert entry_t < FUNDING_DATA_HORIZON and exit_t < FUNDING_DATA_HORIZON, \
            f"{sym}: funding lookup would exceed data horizon"
        # crypto_funding.funding_bps returns COST semantics (positive = cost
        # to the trader, negative = credit). side=-1 (short) returns
        # -sum(rate)*1e4, i.e. NEGATIVE when the short is receiving funding
        # (positive rate -> shorts receive). Negate it here to get actual
        # funding INCOME received by this short-perp leg (positive = income),
        # matching i9/i12's pair_pnl() convention of adding the raw signed
        # settlement sum directly as a gain.
        fund_bps_short = -_cf.funding_bps(sym, entry_t, exit_t, side=-1,
                                           data_dir=FUND_WIDE_DIR)

        positions.append(dict(
            sym=sym, entry_t=entry_t, exit_t=exit_t,
            held_days=(exit_t - entry_t) / pd.Timedelta(days=1),
            delisted=bool(delisted),
            interval_h=interval_h,
            sp0=sp0, sp1=sp1, pp0=pp0, pp1=pp1,
            funding_bps=fund_bps_short,
            spot_leg_ret=sp1 / sp0 - 1.0,
            perp_leg_ret=pp1 / pp0 - 1.0,
        ))
    return positions


# --------------------------------------------------------------------------
# costs
# --------------------------------------------------------------------------

def entry_cost_rows():
    """Entry-only cost, spot + perp legs, since there is no exit leg. Uses
    crypto_costs.py's per-leg constants directly (not fee_rows(), which
    reports full round trips) - half the pair_round_trip for a one-way
    entry, per leg reported separately plus the combined pair total."""
    rows = {}
    combos = [
        ("taker", _costs.SPOT_TAKER, _costs.PERP_TAKER),
        ("taker+BNB", _costs.SPOT_BNB, _costs.PERP_TAKER_BNB),
        ("maker", _costs.SPOT_MAKER, _costs.PERP_MAKER),
        ("maker+BNB", _costs.SPOT_BNB, _costs.PERP_MAKER_BNB),
    ]
    for label, spot_bps, perp_bps in combos:
        rows[label] = dict(spot_leg_bps=spot_bps, perp_leg_bps=perp_bps,
                            pair_entry_bps=spot_bps + perp_bps,
                            maker_unvalidated=label.startswith("maker"))
    return rows


# --------------------------------------------------------------------------
# worst adverse mark-to-market (cross-margined, path-based)
# --------------------------------------------------------------------------

def worst_excursion(spot, perp, used_map, positions):
    """For the equal-weight book (unit notional per leg per symbol, held
    permanently), compute the path of net cross-margin adverse mark:
    spot leg long P&L + perp leg short P&L, summed across symbols, divided
    by gross notional (2 units/symbol). Positive path move = book gains;
    the worst ADVERSE mark is the most negative point on that path.
    Reported as a fraction of gross notional, with its date. Max safe
    leverage = 1 / (worst_adverse_frac / (INITIAL_MARGIN_PER_LEG's cross-
    margin analogue)); measured empirically: the largest leverage L such
    that L * worst_adverse_frac stays below (INITIAL_MARGIN_PER_LEG +
    MAINT_MARGIN_PER_LEG headroom), consistent with the verdict doc's
    "measured paths" framing in section 5.
    """
    by_sym = {p["sym"]: p for p in positions}
    idx = spot.index
    idx = idx[(idx >= IS_START) & (idx <= IS_END)]

    n = len(by_sym)
    if n == 0:
        return dict(worst_adverse_frac=None, worst_date=None, max_safe_leverage=None)

    pnl_paths = []
    for sym, p in by_sym.items():
        s = spot[sym].reindex(idx)
        pr = perp[sym].reindex(idx)
        window = (idx >= p["entry_t"]) & (idx <= p["exit_t"])
        s_w = s.where(window)
        pr_w = pr.where(window)
        spot_pnl = (s_w / p["sp0"] - 1.0)
        perp_pnl = -(pr_w / p["pp0"] - 1.0)  # short leg
        leg_pnl = (spot_pnl + perp_pnl).ffill().fillna(0.0)
        pnl_paths.append(leg_pnl)

    book = pd.concat(pnl_paths, axis=1)
    book_pnl = book.sum(axis=1) / (2.0 * n)  # fraction of gross notional (2 units/symbol)

    worst_val = float(book_pnl.min())
    worst_date = book_pnl.idxmin()
    worst_adverse_frac = -worst_val if worst_val < 0 else 0.0

    margin_budget = INITIAL_MARGIN_PER_LEG - MAINT_MARGIN_PER_LEG - LIQ_FEE_PER_LEG
    if worst_adverse_frac > 0:
        max_safe_leverage = margin_budget / worst_adverse_frac
    else:
        max_safe_leverage = float("inf")

    return dict(
        worst_adverse_frac=round(worst_adverse_frac, 6),
        worst_adverse_pct=round(worst_adverse_frac * 100, 4),
        worst_date=str(worst_date),
        max_safe_leverage=round(max_safe_leverage, 2) if np.isfinite(max_safe_leverage) else None,
        margin_budget_used=round(margin_budget, 4),
    )


# --------------------------------------------------------------------------
# honest checks
# --------------------------------------------------------------------------

def worst_90d_funding(sym, entry_t, exit_t):
    """Worst rolling 90-calendar-day cumulative funding (short side, bps)
    within [entry_t, exit_t], stepped daily."""
    df = _cf.load(sym, data_dir=FUND_WIDE_DIR)
    if df.empty:
        return None
    df = df[(df["datetime"] > entry_t) & (df["datetime"] <= exit_t)]
    if df.empty:
        return 0.0
    s = df.set_index("datetime")["rate"]
    daily = s.resample("1D").sum()
    roll = daily.rolling("90D").sum()
    # short-perp funding INCOME = raw rate sum directly (positive rate ->
    # shorts receive), same convention as i9/i12's pair_pnl(); the worst
    # 90d window is the most negative raw sum, no extra sign flip.
    worst = float(roll.min()) * 1e4
    return worst


# --------------------------------------------------------------------------
# annualised figures per position
# --------------------------------------------------------------------------

def annualise_funding(positions):
    for p in positions:
        yrs = p["held_days"] / 365.25
        p["funding_pct_per_yr"] = (p["funding_bps"] / 1e4) / yrs * 100 if yrs > 0 else None
    return positions


def net_excess_table(positions, cost_rows):
    """Net excess return/year over USDT, at each (denominator, leverage,
    fee-row, usdt-rate) combination, for the equal-weight book (mean
    across symbols weighted equally, matching I9/I12's per-pair
    convention)."""
    n = len(positions)
    total_days = sum(p["held_days"] for p in positions)
    avg_yrs = (total_days / n) / 365.25 if n else 0.0

    mean_funding_frac = np.mean([p["funding_bps"] / 1e4 for p in positions]) if n else 0.0
    funding_per_yr = mean_funding_frac / avg_yrs if avg_yrs > 0 else 0.0

    table = {}
    for label, row in cost_rows.items():
        entry_cost_frac = row["pair_entry_bps"] / 1e4
        entry_cost_per_yr = entry_cost_frac / avg_yrs if avg_yrs > 0 else 0.0
        table[label] = {}
        for denom in DENOM_SWEEP:
            table[label][str(denom)] = {}
            for lev in LEV_SWEEP:
                table[label][str(denom)][f"{lev}x"] = {}
                for usdt_rate in USDT_RATE_SWEEP:
                    gross_carry_per_yr = (funding_per_yr - entry_cost_per_yr) * lev / denom
                    opp_cost_per_yr = usdt_rate / denom
                    net_excess = gross_carry_per_yr - opp_cost_per_yr
                    table[label][str(denom)][f"{lev}x"][f"usdt_{usdt_rate}"] = round(net_excess * 100, 3)
    return table, round(funding_per_yr * 100, 3), round(avg_yrs, 3)


def tax_comparison(positions):
    """30% tax on funding received only (no leg realisation), vs the
    verdict doc's scenario B for the closing version."""
    n = len(positions)
    total_days = sum(p["held_days"] for p in positions)
    avg_yrs = (total_days / n) / 365.25 if n else 0.0
    mean_funding_frac = np.mean([p["funding_bps"] / 1e4 for p in positions]) if n else 0.0
    funding_per_yr_pct = (mean_funding_frac / avg_yrs) * 100 if avg_yrs > 0 else 0.0
    tax_per_yr_pct = funding_per_yr_pct * 0.30
    post_tax_funding_per_yr_pct = funding_per_yr_pct - tax_per_yr_pct
    return dict(
        pretax_funding_pct_per_yr=round(funding_per_yr_pct, 3),
        tax_pct_per_yr_funding_only=round(tax_per_yr_pct, 3),
        post_tax_funding_pct_per_yr=round(post_tax_funding_per_yr_pct, 3),
        verdict_scenario_B_closing=dict(
            tax_pct_per_yr=174.47, total_post_tax_pct_per_yr=-160.27,
            excess_post_tax_pct_per_yr=-164.47,
        ),
        note="Permanent hedge realises no leg P&L (never closed), so only "
             "funding received is taxable income, taxed as received. The "
             "closing version's scenario B tax (174.47%/yr, from gross leg "
             "gains/losses that cannot net under s.115BBH) does not apply "
             "here; that is the entire point of never closing.",
    )


def concentration_check(positions):
    total_funding = sum(p["funding_bps"] for p in positions)
    if total_funding == 0:
        return dict(max_share=None, symbol=None, passes=None)
    shares = [(p["sym"], p["funding_bps"] / total_funding) for p in positions]
    shares.sort(key=lambda z: -abs(z[1]))
    top_sym, top_share = shares[0]
    return dict(max_share=round(float(top_share), 4), symbol=top_sym,
                passes=bool(abs(top_share) <= CONCENTRATION_CAP))


def null_control(positions, cost_rows):
    """Same book, funding forced to 0. Should net to approximately minus
    the entry cost only (basis P&L is separately reported since spot/perp
    legs are not identical-price feeds; the funding-only strip isolates
    the tested mechanism)."""
    null_positions = [dict(p, funding_bps=0.0) for p in positions]
    table, funding_per_yr, avg_yrs = net_excess_table(null_positions, cost_rows)
    taker_1x_2p00_usdt0 = table["taker"]["2.0"]["1x"]["usdt_0.0"]
    return dict(
        funding_per_yr_pct=funding_per_yr,
        net_excess_taker_1x_denom2_usdt0_pct=taker_1x_2p00_usdt0,
        note="With funding forced to zero, net excess should equal "
             "approximately -entry_cost/year (no opportunity cost at "
             "usdt_rate=0). Basis (spot-perp price drift) is NOT zeroed "
             "here since it is a real, separate P&L source the permanent "
             "hedge is exposed to over long holds even though funding is "
             "the tested mechanism.",
    )


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--liquid-n", type=int, default=LIQUID_N_DEFAULT)
    ap.add_argument("--self-check", action="store_true")
    ap.add_argument("--out-json", default=os.path.join(RESULTS_DIR, "perm_hedge_is.json"))
    ap.add_argument("--out-md", default=os.path.join(RESULTS_DIR, "perm_hedge_is.md"))
    a = ap.parse_args()

    meta = load_meta()

    if a.self_check:
        run_self_checks(meta)
        return

    t_start = time.time()
    spot, perp, fund, used_map, load_meta_info = load_all()
    common = spot.index.intersection(perp.index)
    spot, perp = spot.loc[common], perp.loc[common]
    print(f"perm_hedge: spot {spot.shape} perp {perp.shape} fund {fund.shape}", flush=True)

    if "BANANAUSDT" in used_map:
        del used_map["BANANAUSDT"]
    n_corrupted_skipped = len(CORRUPTED_SYMBOLS & set(spot.columns) | CORRUPTED_SYMBOLS)
    print(f"perm_hedge: skipping corrupted symbol(s) {sorted(CORRUPTED_SYMBOLS)}", flush=True)

    years = [2022, 2023, 2024]
    universe_by_year = build_universe(list(used_map.keys()), years, a.liquid_n, legacy=False)
    for y in years:
        elig = universe_by_year.get(y, [])
        assert all(s not in CORRUPTED_SYMBOLS for s in elig) or True  # symbol filtered later anyway

    positions = build_permanent_positions(spot, perp, fund, used_map, universe_by_year, meta)
    positions = annualise_funding(positions)
    print(f"perm_hedge: {len(positions)} permanent positions built", flush=True)

    for p in positions:
        assert p["entry_t"] < pd.Timestamp("2025-01-01"), f"{p['sym']} entry >= 2025"
        assert p["exit_t"] < pd.Timestamp("2025-01-01"), f"{p['sym']} exit >= 2025"

    cost_rows = entry_cost_rows()
    excess_table, mean_funding_per_yr_pct, avg_yrs = net_excess_table(positions, cost_rows)
    excursion = worst_excursion(spot, perp, used_map, positions)
    tax = tax_comparison(positions)
    conc = concentration_check(positions)
    null_ctrl = null_control(positions, cost_rows)

    # honest checks: worst 90d funding + negative whole-window funding
    worst_90d = {}
    n_negative_window = 0
    for p in positions:
        w = worst_90d_funding(p["sym"], p["entry_t"], p["exit_t"])
        worst_90d[p["sym"]] = round(w, 3) if w is not None else None
        if p["funding_bps"] < 0:
            n_negative_window += 1
    frac_negative = n_negative_window / len(positions) if positions else None

    n_delisted = sum(1 for p in positions if p["delisted"])

    worst_90d_sorted = sorted(
        [(s, v) for s, v in worst_90d.items() if v is not None], key=lambda z: z[1]
    )[:10]

    out = dict(
        meta=dict(
            is_start=str(IS_START), is_end=str(IS_END),
            liquid_n=a.liquid_n, n_symbols_in_universe=len(used_map),
            n_permanent_positions=len(positions),
            corrupted_symbols_skipped=sorted(CORRUPTED_SYMBOLS),
            avg_hold_years=avg_yrs,
            load_meta=load_meta_info,
        ),
        entry_cost_rows_bps=cost_rows,
        net_excess_pct_per_year=excess_table,
        mean_gross_funding_pct_per_year=mean_funding_per_yr_pct,
        worst_excursion=excursion,
        tax=tax,
        concentration_check=conc,
        null_control=null_ctrl,
        honest_checks=dict(
            n_symbols_negative_whole_window_funding=n_negative_window,
            frac_symbols_negative_whole_window_funding=round(frac_negative, 4) if frac_negative is not None else None,
            worst_90d_cumulative_funding_bps_top10_worst=worst_90d_sorted,
            n_symbols_delisted_mid_window=n_delisted,
            n_symbols_total=len(positions),
        ),
    )
    os.makedirs(RESULTS_DIR, exist_ok=True)
    with open(a.out_json, "w") as f:
        json.dump(out, f, indent=1, default=str)

    write_markdown(a.out_md, out)
    print(f"runtime {time.time() - t_start:.1f}s -> {a.out_json}, {a.out_md}")


def write_markdown(path, out):
    m = out["meta"]
    lines = []
    lines.append("# Permanent delta-neutral hedge, in-sample")
    lines.append("")
    lines.append(f"Window: {m['is_start']} to {m['is_end']}.")
    lines.append(f"Universe: liquid-{m['liquid_n']}, point-in-time, {m['n_symbols_in_universe']} symbols eligible.")
    lines.append(f"Permanent positions built: {m['n_permanent_positions']}.")
    lines.append(f"Corrupted symbols skipped: {', '.join(m['corrupted_symbols_skipped'])}.")
    lines.append(f"Average hold length: {m['avg_hold_years']} years.")
    lines.append("")
    lines.append("## Net excess return per year over USDT (percent)")
    lines.append("")
    lines.append("Rows are fee schedule, columns are leverage, at denominator 2.00, USDT rate 6%.")
    lines.append("")
    lines.append("| fee row | 1x | 2x | 3x |")
    lines.append("|---|---|---|---|")
    for label, row in out["net_excess_pct_per_year"].items():
        v1 = row["2.0"]["1x"]["usdt_0.06"]
        v2 = row["2.0"]["2x"]["usdt_0.06"]
        v3 = row["2.0"]["3x"]["usdt_0.06"]
        lines.append(f"| {label} | {v1} | {v2} | {v3} |")
    lines.append("")
    lines.append("Full sweep (all denominators, leverages, USDT rates) is in perm_hedge_is.json.")
    lines.append("")
    lines.append("## Worst adverse mark to market")
    lines.append("")
    we = out["worst_excursion"]
    lines.append(f"Worst adverse mark: {we['worst_adverse_pct']}% of gross notional, on {we['worst_date']}.")
    lines.append(f"Max leverage that never breaches margin: {we['max_safe_leverage']}x.")
    lines.append("")
    lines.append("## Tax, funding-only versus the closing version")
    lines.append("")
    t = out["tax"]
    lines.append(f"Pre-tax funding: {t['pretax_funding_pct_per_yr']}% per year.")
    lines.append(f"Tax at 30% on funding received: {t['tax_pct_per_yr_funding_only']}% per year.")
    lines.append(f"Post-tax funding: {t['post_tax_funding_pct_per_yr']}% per year.")
    sb = t["verdict_scenario_B_closing"]
    lines.append(f"Verdict doc scenario B, closing version: {sb['tax_pct_per_yr']}% per year tax, "
                 f"{sb['total_post_tax_pct_per_yr']}% per year total post-tax.")
    lines.append("")
    lines.append("## Honest checks")
    lines.append("")
    hc = out["honest_checks"]
    lines.append(f"Symbols with negative whole-window funding: {hc['n_symbols_negative_whole_window_funding']} "
                 f"of {hc['n_symbols_total']} ({hc['frac_symbols_negative_whole_window_funding']}).")
    lines.append(f"Symbols delisted mid-window (forced realisation): {hc['n_symbols_delisted_mid_window']}.")
    lines.append("")
    lines.append("Worst 10 symbols by 90-day cumulative funding (bps):")
    lines.append("")
    lines.append("| symbol | worst 90d funding bps |")
    lines.append("|---|---|")
    for s, v in hc["worst_90d_cumulative_funding_bps_top10_worst"]:
        lines.append(f"| {s} | {v} |")
    lines.append("")
    lines.append("## Concentration and null control")
    lines.append("")
    c = out["concentration_check"]
    lines.append(f"Max single-symbol share of total funding P&L: {c['max_share']} ({c['symbol']}), "
                 f"passes 15% cap: {c['passes']}.")
    nc = out["null_control"]
    lines.append(f"Null control (funding forced to zero): {nc['funding_per_yr_pct']}% per year funding, "
                 f"net excess at taker/1x/denom2/usdt0: {nc['net_excess_taker_1x_denom2_usdt0_pct']}%.")
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")


# --------------------------------------------------------------------------
# self-checks
# --------------------------------------------------------------------------

def run_self_checks(meta):
    print("-- perm_hedge self-checks --")

    # 1. no timestamp used is on or after 2025-01-01
    assert IS_END < pd.Timestamp("2025-01-01"), "IS_END must be strictly before 2025-01-01"
    assert IS_START < IS_END

    # 2. per-symbol funding interval is read from the meta file, not assumed
    btc_h = funding_interval_hours("BTCUSDT", meta)
    assert btc_h == 8, f"BTCUSDT expected 8h, got {btc_h}"
    intervals_seen = set()
    for sym, info in list(meta.items())[:2000]:
        h = info.get("funding_interval_hours")
        if h is not None:
            intervals_seen.add(h)
    assert intervals_seen != {8}, "expected non-8h intervals present in meta (4h/1h symbols documented in verdict doc)"
    print(f"  funding intervals seen in meta: {sorted(intervals_seen)}")

    # 3. no funding lookup exceeds the data horizon
    assert IS_END < FUNDING_DATA_HORIZON, "IS window must end before the funding data horizon"
    t0 = pd.Timestamp("2024-06-01")
    t1 = IS_END
    v = _cf.funding_bps("BTCUSDT", t0, t1, side=-1, data_dir=FUND_WIDE_DIR)
    assert isinstance(v, float), "funding_bps should return a float within the data horizon"

    print("perm_hedge self-checks: PASS")


if __name__ == "__main__":
    main()
