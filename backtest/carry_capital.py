#!/usr/bin/env python
"""Capital accounting layer for the locked I9/I12 delta-neutral carry trade
streams (see docs/RESEARCH-LOG.md sections 18 and 23).

Background: both strategies were killed by a "CAGR below cash" verdict,
computed on a capital denominator of (spot notional fully funded at 1.0x)
plus (a SEPARATELY funded perp leg), at ZERO assumed yield on any of that
capital. This module re-costs the already-locked trade streams under a
corrected, explicit capital model to test whether that verdict survives.

Two corrections, both swappable parameters below:
  (a) the spot leg can serve as collateral for the perp short (cross /
      portfolio margin on Binance), which can shrink the capital posted
      well below "both legs fully funded".
  (b) capital in a delta-neutral book earns a base yield while deployed
      AND while idle. This is NOT a bonus stacked on top of the carry - it
      is the OPPORTUNITY COST the carry has to beat, since the alternative
      to running the trade is leaving the capital in cash. The headline
      number this module reports is therefore EXCESS return over a
      do-nothing 100%-USDT baseline, never the raw total return.

Capital structure - `structure="spot_perp"` (I9/I12's actual trade shape):
  Total capital, in units where 1.0 = one leg's notional (gross pair
  notional = spot 1.0 + perp 1.0 = 2.0 units):
    capital = denominator_mult
  `denominator_mult=2.0` means the spot leg (1.0) AND the perp leg (1.0)
  are both fully funded with no margin efficiency at all - this is
  EXACTLY the I9/I12 published-CAGR assumption (RESEARCH-LOG section 18h),
  and the self-check below reproduces I12 CELL-B's OOS CAGR from it.
  `denominator_mult=1.0` is the opposite extreme: the spot coin itself
  covers the perp's margin under cross/portfolio margin, so ZERO
  incremental capital is posted for the perp leg. Values in (1.0, 2.0)
  interpolate a partial-margin regime: `denominator_mult - 1.0` is exactly
  the perp initial-margin fraction (1.05 == 5% IM, matching section 18h).

  Of that capital, `spot_frac_of_capital = 1.0 / denominator_mult` sits in
  the BASE ASSET (spot notional - you must own the coin to sell the future
  against it) and earns `base_asset_apr` (a Simple-Earn-style rate on the
  coin, a small fraction of a percent by default). The remainder,
  `margin_frac_of_capital`, sits as USDT margin and earns `usdt_apr`.

`structure="futures_only"` is a DIFFERENT, illustrative book with NO spot
leg (both legs are futures, e.g. short perp / long quarterly), so 100% of
capital is USDT-denominated margin, earning `usdt_apr` in full while ALSO
serving as margin - yield and carry accrue simultaneously, with none of
the spot-vs-cash tradeoff `spot_perp` has. This repo has no quarterly-
futures backtest data, so the carry component here reuses the SAME
funding-minus-cost trade stream as `spot_perp` (the funding-harvesting
mechanics do not depend on which instrument is long) minus an optional,
user-supplied `quarterly_basis_drag_apr` (default 0.0) standing in for the
quarterly-basis leg this repo has never backtested. Treat every
`futures_only` number as illustrative, not as a validated result.

THE HEADLINE: `total_pct_yr` (carry + yield) is not the number to read.
`baseline_pct_yr` (100% of capital left in USDT at `usdt_apr`, the
do-nothing alternative) and `excess_pct_yr = total_pct_yr - baseline_pct_yr`
are - excess is what the strategy earns over just holding cash.
"""
import glob
import json
import os
import sys

import numpy as np
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import crypto_costs as cc

TRADES_DIR = os.path.join(BASE, "results", "carry_trades_dump")

FEE_TIERS = {
    # (spot_leg_bps, perp_leg_bps), matches crypto_costs.py constants exactly
    "taker": (cc.SPOT_TAKER, cc.PERP_TAKER),
    "taker_bnb": (cc.SPOT_BNB, cc.PERP_TAKER_BNB),
    "maker": (cc.SPOT_MAKER, cc.PERP_MAKER),
    "maker_bnb": (cc.SPOT_BNB, cc.PERP_MAKER_BNB),
}

DENOMINATOR_GRID = [1.00, 1.05, 1.10, 1.25, 2.00]
LEVERAGE_GRID = [1, 2, 3, 5]
BASE_ASSET_APR_DEFAULT = 0.003   # 0.3%, Simple-Earn-style rate on the coin
USDT_APR_GRID = [0.00, 0.02, 0.04, 0.06, 0.08]
USDT_APR_DEFAULT = 0.06


# --------------------------------------------------------------------------
# data loading
# --------------------------------------------------------------------------

def load_dump(tag):
    """tag e.g. 'i12_cellb_is', 'i9_locked_oos' - see dump_carry_trades.py."""
    p = os.path.join(TRADES_DIR, f"{tag}.json")
    d = json.load(open(p))
    tr = pd.DataFrame(d["trades"])
    if not tr.empty:
        tr["t0"] = pd.to_datetime(tr["t0"])
        tr["t1"] = pd.to_datetime(tr["t1"])
    return tr, d["meta"]


def list_dumps():
    return sorted(os.path.basename(p)[:-5] for p in glob.glob(os.path.join(TRADES_DIR, "*.json")))


# --------------------------------------------------------------------------
# core re-costing
# --------------------------------------------------------------------------

def _recost_trades(tr, fee_tier, tax_rate, tds_rate):
    """Return net_after_cost_frac (decimal, per unit of gross pair notional,
    same convention as the source module's 'net' field) after swapping in
    `fee_tier`'s round-trip cost and applying tax/TDS drag. gross_bps is
    unaffected by fee tier - only the cost/net columns are recomputed, and
    entry/exit timing (already fixed in the dumped stream) never changes."""
    spot_fee, perp_fee = FEE_TIERS[fee_tier]
    cost_bps_new = cc.pair_round_trip(spot_fee, perp_fee)  # bps of gross notional
    gross_frac = tr["gross_bps"].to_numpy() / 1e4
    net_frac = gross_frac - cost_bps_new / 1e4
    # tax: on POSITIVE net trades only, a flat rate on the gain
    tax_drag = np.where(net_frac > 0, net_frac * tax_rate, 0.0)
    # TDS: a flat per-disposal withholding, applied to every closed trade
    # regardless of sign, as a fraction of gross pair notional (same unit
    # as cost_bps_new) - a simplification of India's 1% TDS-on-proceeds
    # rule, disclosed rather than precisely modelled.
    net_after = net_frac - tax_drag - tds_rate
    return net_after, cost_bps_new


def _daily_equity(tr, net_after_frac, n_pairs, capital_frac, yield_pct_yr, start, end):
    """Approximate daily equity: yield accrues every day on the full
    capital (deployed or idle, per the capital model); carry accrues via
    PRO-RATA LINEAR spreading of each trade's net_after_frac contribution
    across its hold days (an approximation - the true intra-hold path is
    not reconstructed here; see dump_carry_trades.py's worst-excursion
    fields for the actual path-based risk read used in the liquidation
    check). Additive, matching the source modules' own equity convention
    (i12_validate.build_equity: port_ret = contrib/n_pairs, not compounded).
    """
    days = pd.date_range(start, end, freq="D")
    n_days = len(days)
    daily_carry = np.zeros(n_days)
    day_pos = {d: i for i, d in enumerate(days)}
    if not tr.empty:
        for t0, t1, net_i in zip(tr["t0"], tr["t1"], net_after_frac):
            i0 = day_pos.get(t0.normalize())
            i1 = day_pos.get(t1.normalize())
            if i0 is None or i1 is None:
                continue
            total_contrib = net_i / n_pairs / capital_frac
            if i1 == i0:
                daily_carry[i0] += total_contrib
            else:
                daily_carry[i0:i1] += total_contrib / (i1 - i0)
    daily_yield = np.full(n_days, (yield_pct_yr / 100.0) / 365.25)
    daily_ret = daily_carry + daily_yield
    equity = pd.Series(1.0 + np.cumsum(daily_ret), index=days)
    return equity, daily_ret


def _curve_stats(equity, daily_ret):
    peak = equity.cummax()
    dd = (equity - peak) / peak
    max_dd = float(dd.min())
    sd = daily_ret.std(ddof=1) if len(daily_ret) > 1 else 0.0
    sharpe = float(daily_ret.mean() / sd * np.sqrt(365.25)) if sd > 0 else None
    total_ret = float(equity.iloc[-1] - 1.0)
    return dict(
        max_dd_pct=round(max_dd * 100, 3),
        sharpe=round(sharpe, 3) if sharpe is not None else None,
        return_over_abs_maxdd=round(total_ret / abs(max_dd), 3) if max_dd != 0 else None,
    )


def reprice(tr, n_pairs, start, end, denominator_mult=2.00,
            base_asset_apr=BASE_ASSET_APR_DEFAULT, usdt_apr=USDT_APR_DEFAULT,
            utilisation=None, fee_tier="taker", leverage=1.0,
            tax_rate=0.0, tds_rate=0.0, structure="spot_perp",
            quarterly_basis_drag_apr=0.0):
    """Re-cost a locked trade stream under an explicit capital model.

    Returns a dict with gross/net bps per trade, carry/yield/total/baseline/
    excess %/yr, maxDD, Sharpe, and return/|maxDD|. See module docstring for
    the capital-structure derivation.
    """
    years = (pd.Timestamp(end) - pd.Timestamp(start)) / pd.Timedelta(365.25, unit="D")
    if tr.empty:
        return dict(n=0)

    net_after_frac, cost_bps_new = _recost_trades(tr, fee_tier, tax_rate, tds_rate)
    capital_frac = denominator_mult / (2.0 * leverage)   # relative to the
    # published baseline, which is exactly denominator_mult=2.0, leverage=1

    carry_frac_sum = float(net_after_frac.sum()) / n_pairs
    carry_pct_yr = carry_frac_sum / float(years) / capital_frac * 100.0

    if structure == "spot_perp":
        spot_frac = 1.0 / denominator_mult
        margin_frac = 1.0 - spot_frac
        yield_pct_yr = (spot_frac * base_asset_apr + margin_frac * usdt_apr) * 100.0
        drag_note = None
    elif structure == "futures_only":
        spot_frac, margin_frac = 0.0, 1.0
        yield_pct_yr = usdt_apr * 100.0
        drag_pct_yr = quarterly_basis_drag_apr * 100.0 / capital_frac
        carry_pct_yr -= drag_pct_yr
        drag_note = ("ILLUSTRATIVE: no quarterly-futures data in this repo; "
                      "quarterly_basis_drag_apr is a user-supplied placeholder, "
                      f"applied as {round(drag_pct_yr, 4)}%/yr drag.")
    else:
        raise ValueError(f"unknown structure {structure!r}")

    total_pct_yr = carry_pct_yr + yield_pct_yr
    baseline_pct_yr = usdt_apr * 100.0
    excess_pct_yr = total_pct_yr - baseline_pct_yr

    equity, daily_ret = _daily_equity(tr, net_after_frac, n_pairs, capital_frac,
                                       yield_pct_yr, start, end)
    curve = _curve_stats(equity, daily_ret)

    out = dict(
        n=int(len(tr)),
        structure=structure,
        denominator_mult=denominator_mult,
        spot_frac_of_capital=round(spot_frac, 4),
        margin_frac_of_capital=round(margin_frac, 4),
        fee_tier=fee_tier,
        leverage=leverage,
        base_asset_apr_pct=round(base_asset_apr * 100, 3),
        usdt_apr_pct=round(usdt_apr * 100, 3),
        utilisation=utilisation,
        gross_bps_per_trade=round(float(tr["gross_bps"].mean()), 2),
        net_bps_per_trade=round(float(net_after_frac.mean() * 1e4), 2),
        cost_bps_per_trade=round(cost_bps_new, 2),
        carry_pct_yr=round(carry_pct_yr, 4),
        base_yield_pct_yr=round(yield_pct_yr, 4),
        total_pct_yr=round(total_pct_yr, 4),
        baseline_pct_yr=round(baseline_pct_yr, 4),
        excess_pct_yr=round(excess_pct_yr, 4),
        max_dd_pct=curve["max_dd_pct"],
        sharpe=curve["sharpe"],
        return_over_abs_maxdd=curve["return_over_abs_maxdd"],
    )
    if drag_note:
        out["note"] = drag_note
    return out


# --------------------------------------------------------------------------
# liquidation check (STEP 4) - uses the worst-excursion fields dumped by
# dump_carry_trades.py, not pure arithmetic scaling.
# --------------------------------------------------------------------------

def liquidation_check(tr, leverage_grid=LEVERAGE_GRID, maintenance_margin=0.005):
    """Per leverage level: would the worst observed adverse excursion in
    this trade stream have breached a maintenance-margin threshold?

    ASSUMPTION (disclosed, not validated against Binance's tiered MMR
    schedule): initial margin posted per unit of PERP leg notional is
    1/leverage; maintenance margin is a flat `maintenance_margin` fraction
    of perp notional (default 0.5%, in the range of Binance's low-tier
    USDT-M MMR for BTC/ETH-sized positions - large or illiquid positions
    carry materially higher tiers, so this is a best case, not a bound).
    Liquidation triggers if the worst single-leg adverse move on the SHORT
    PERP ('worst_perp_adverse_bps', ISOLATED-MARGIN view, no offset from
    the spot leg) exceeds (1/leverage - maintenance_margin).
    A second, more optimistic CROSS-MARGINED view uses
    'worst_basis_adverse_bps' (the two legs netted), which is what
    denominator_mult < 2.0 implicitly assumes is available as collateral.
    """
    if tr.empty:
        return dict(n=0)
    worst_perp = tr["worst_perp_adverse_bps"].to_numpy() / 1e4
    worst_basis = -tr["worst_basis_adverse_bps"].to_numpy() / 1e4  # make positive = adverse
    rows = {}
    for L in leverage_grid:
        threshold = 1.0 / L - maintenance_margin
        isolated_breach = worst_perp > threshold
        cross_breach = worst_basis > threshold
        rows[f"{L}x"] = dict(
            threshold_pct=round(threshold * 100, 3),
            isolated_margin_worst_pct=round(float(worst_perp.max()) * 100, 3),
            isolated_margin_n_breach=int(isolated_breach.sum()),
            isolated_margin_breach_frac=round(float(isolated_breach.mean()), 4),
            cross_margin_worst_pct=round(float(worst_basis.max()) * 100, 3),
            cross_margin_n_breach=int(cross_breach.sum()),
            cross_margin_breach_frac=round(float(cross_breach.mean()), 4),
        )
    return dict(maintenance_margin_assumption_pct=maintenance_margin * 100, by_leverage=rows)


# --------------------------------------------------------------------------
# self-check
# --------------------------------------------------------------------------

def _self_check():
    print("-- carry_capital self-checks --")
    tr, meta = load_dump("i12_cellb_oos")
    n_pairs = meta["n_pairs"]
    start, end = meta["start"], meta["end"]
    published_cagr = meta["published_metrics"]["simple_cagr_pct"]

    # 1. zero-yield + denominator 2.0, house fee tier reproduces the
    # published I12 CELL-B OOS CAGR (~2.07%) - this IS the published
    # convention exactly (fee_tier is a taker-equivalent; house model is
    # 8bps/leg flat, close to but not identical to real taker - report the
    # discrepancy rather than hide it).
    r = reprice(tr, n_pairs, start, end, denominator_mult=2.00,
                base_asset_apr=0.0, usdt_apr=0.0, fee_tier="taker",
                leverage=1.0, structure="spot_perp")
    print(f"  1. denom=2.0 zero-yield taker-fee total = {r['total_pct_yr']}%/yr "
          f"vs published simple_cagr_pct = {published_cagr}%/yr "
          f"(house 8bp/leg vs real taker fee tiers differ slightly)")
    # published used the HOUSE 8bps/leg model (16bps RT); recompute the
    # exact same cost to reproduce it precisely instead of a fee-tier proxy.
    net_house = tr["gross_bps"].to_numpy() / 1e4 - (4 * 8.0) / 2.0 / 1e4
    tot_house = net_house.sum() / n_pairs
    years = (pd.Timestamp(end) - pd.Timestamp(start)) / pd.Timedelta(365.25, unit="D")
    cagr_house = tot_house / float(years) * 100.0
    assert abs(cagr_house - published_cagr) < 0.05, (cagr_house, published_cagr)
    print(f"     house-fee exact reproduction: {round(cagr_house, 4)}% "
          f"vs published {published_cagr}%: PASS")

    # 2. doubling leverage doubles the carry component, not the base-yield
    # component.
    r1 = reprice(tr, n_pairs, start, end, denominator_mult=1.10,
                 base_asset_apr=0.003, usdt_apr=0.06, fee_tier="taker",
                 leverage=1.0, structure="spot_perp")
    r2 = reprice(tr, n_pairs, start, end, denominator_mult=1.10,
                 base_asset_apr=0.003, usdt_apr=0.06, fee_tier="taker",
                 leverage=2.0, structure="spot_perp")
    assert abs(r2["carry_pct_yr"] - 2 * r1["carry_pct_yr"]) < 1e-6, (r1, r2)
    assert abs(r2["base_yield_pct_yr"] - r1["base_yield_pct_yr"]) < 1e-9, (r1, r2)
    print(f"  2. leverage 1x->2x: carry {r1['carry_pct_yr']}% -> {r2['carry_pct_yr']}% "
          f"(doubled), yield {r1['base_yield_pct_yr']}% -> {r2['base_yield_pct_yr']}% "
          f"(unchanged): PASS")

    # 3. at usdt_apr == base_asset_apr, spot_perp and futures_only yield
    # terms agree.
    r_sp = reprice(tr, n_pairs, start, end, denominator_mult=1.25,
                   base_asset_apr=0.05, usdt_apr=0.05, structure="spot_perp")
    r_fo = reprice(tr, n_pairs, start, end, denominator_mult=1.25,
                   base_asset_apr=0.05, usdt_apr=0.05, structure="futures_only")
    assert abs(r_sp["base_yield_pct_yr"] - r_fo["base_yield_pct_yr"]) < 1e-9, (r_sp, r_fo)
    print(f"  3. base_asset_apr==usdt_apr: spot_perp yield {r_sp['base_yield_pct_yr']}% "
          f"== futures_only yield {r_fo['base_yield_pct_yr']}%: PASS")

    # 4. excess return invariant to usdt_apr for futures_only, strictly
    # decreasing in usdt_apr for spot_perp.
    excess_fo = [reprice(tr, n_pairs, start, end, denominator_mult=1.25,
                          base_asset_apr=0.003, usdt_apr=u,
                          structure="futures_only")["excess_pct_yr"]
                 for u in (0.0, 0.03, 0.06, 0.09)]
    assert max(excess_fo) - min(excess_fo) < 1e-6, excess_fo
    excess_sp = [reprice(tr, n_pairs, start, end, denominator_mult=1.25,
                          base_asset_apr=0.003, usdt_apr=u,
                          structure="spot_perp")["excess_pct_yr"]
                 for u in (0.0, 0.03, 0.06, 0.09)]
    assert all(excess_sp[i] > excess_sp[i + 1] for i in range(len(excess_sp) - 1)), excess_sp
    print(f"  4. futures_only excess vs usdt_apr: {excess_fo} (flat): PASS")
    print(f"     spot_perp excess vs usdt_apr:    {excess_sp} (strictly decreasing): PASS")

    print("ALL SELF-CHECKS PASS")


if __name__ == "__main__":
    _self_check()
