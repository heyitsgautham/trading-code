#!/usr/bin/env python3
"""I1 (RSI-F4 dip-buy) and I3 (ITM expiry-day pm momentum) under the same
honest-costing treatment i6 was measured under: point-in-time universe
(`i6_costs.pit_ranks()`) + liquidity-tiered futures slippage (`i6_costs.TIERS`)
+ portfolio sizing via `i6_alloc.py`.

Does NOT modify mr_rsi2_final_bt.py / i6_costs.py / i6_alloc.py / smc_bt.py --
imports their functions/constants and reuses them verbatim. Re-derives I1's
raw per-trade dump by calling mr_rsi2_final_bt's own signal/exit engine
(build_sym_data/run_arm on ARMS["F4_refined_alt"]) since no trade-level dump
was ever committed to disk for I1 -- only aggregated summary JSON was.

I3 is NOT re-run: it is a single-instrument (NIFTY weekly options) strategy,
so neither the point-in-time universe correction nor the equity/futures
tiered-slippage schedule applies (see verdict in the output). Its committed
trade dump (`results/itm_div_final_trades.csv`) is read as-is and given one
new *derived* column (bps of premium controlled) so it can be placed, with
heavy caveats, next to the futures rows' bps units.

Usage: PYTHONPATH=backtest python3.11 i6_compare_i1i3.py
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from engine.data import universe          # noqa: E402
from smc_bt import OOS_START               # noqa: E402  (house convention: import, never redefine)
import mr_rsi2_final_bt as i1              # noqa: E402  (I1's own engine, unmodified)
import i6_costs                            # noqa: E402
import i6_alloc                            # noqa: E402

RESULTS = HERE / "results"
OUT = RESULTS / "i6_compare_i1i3.json"

I1_SYM_UNIVERSE = "liquid50"
I1_ARM = "F4_refined_alt"


# ---------------------------------------------------------------------------
# Part 1a: reproduce I1's raw trade-level dump (never committed to disk) by
# calling mr_rsi2_final_bt's own engine, unmodified.
# ---------------------------------------------------------------------------
def build_i1_raw_trades():
    listing_gate = i1.load_listing_gate()
    syms = universe(I1_SYM_UNIVERSE)
    vix_above = i1.build_vix_regime()
    sym_data = i1.build_sym_data(syms, vix_above, listing_gate)
    spec = i1.ARMS[I1_ARM]
    raw = i1.run_arm(syms, sym_data, spec)  # slip=i1.SLIP=3bp/side, matches i6_costs base_bp default
    return raw, len(sym_data), len(syms)


def raw_to_i6_trades(raw_df):
    """mr_rsi2_final_bt trade dict -> i6_costs/i6_alloc field names.

    F4_refined_alt's stop is a fixed -5% (stype='pct', sval=5.0), so the
    risk fraction actually taken on every trade is a CONSTANT 0.05 -- this
    is not an approximation, it is the strategy's literal spec.
    """
    out = []
    for r in raw_df.itertuples(index=False):
        out.append(dict(
            sym=r.symbol, dir=1,
            entry_time=r.entry_time, exit_time=r.exit_time,
            entry=r.entry_px, exit=r.exit_px,
            costs=r.costs, gross=r.gross, net=r.net,
            net_bps=r.net / i6_costs.NOTIONAL * 1e4,
            risk_pct=0.05,
        ))
    return out


# ---------------------------------------------------------------------------
# Part 1b: sensitivity variant used ONLY to bound the limit-order-slippage
# caveat -- leaves the entry leg at its recorded (limit-touch) fill price and
# re-slips only the exit leg with the tiered schedule. Reuses i6_costs'
# pit_ranks/slip_bps/TIERS/NOTIONAL; does not reimplement them.
# ---------------------------------------------------------------------------
def reprice_exit_only(trades, ranks, base_bp=3.0, max_rank=None, tiers=i6_costs.TIERS):
    out, dropped = [], 0
    for t in trades:
        et = t["entry_time"]
        rk = ranks.get(et[:7], ranks.get(et[:4], ranks.get("*", {})))
        r = rk.get(t["sym"])
        if r is None or (max_rank is not None and r >= max_rank):
            dropped += 1
            continue
        d, b = t["dir"], base_bp * 1e-4
        raw_out = t["exit"] / (1 - d * b)
        bps = i6_costs.slip_bps(r, raw_out, tiers)
        s = bps * 1e-4
        new_exit = raw_out * (1 - d * s)
        entry = t["entry"]                      # entry leg left as originally filled -- no re-slip
        qty = i6_costs.NOTIONAL / entry
        gross = d * (new_exit - entry) * qty
        nt = dict(t, exit=new_exit)
        nt["gross"] = gross
        nt["net"] = gross - t["costs"]
        nt["net_bps"] = nt["net"] / i6_costs.NOTIONAL * 1e4
        nt["rank"], nt["slip_bp"] = r, round(bps, 2)
        out.append(nt)
    return out, dropped


# ---------------------------------------------------------------------------
# stats helpers
# ---------------------------------------------------------------------------
def block_stats(trades, lo=None, hi=None):
    sub = [t for t in trades if (lo is None or t["entry_time"] >= lo)
           and (hi is None or t["entry_time"] < hi)]
    n = len(sub)
    if n == 0:
        return dict(n=0, net_bps=None, t=None)
    bps = np.array([t["net_bps"] for t in sub], dtype=float)
    mean = float(bps.mean())
    sd = float(bps.std(ddof=1)) if n > 1 else 0.0
    t_stat = mean / (sd / np.sqrt(n)) if sd > 0 else None
    return dict(n=n, net_bps=round(mean, 2), t=round(t_stat, 2) if t_stat is not None else None)


def per_year(trades, years=("2022", "2023", "2024", "2025", "2026")):
    return {y: block_stats(trades, lo=f"{y}-01-01", hi=f"{int(y)+1}-01-01") for y in years}


def all_five_positive(py):
    vals = [v["net_bps"] for v in py.values() if v["n"] > 0]
    return len(vals) == 5 and all(v > 0 for v in vals)


# ---------------------------------------------------------------------------
# Part 1c: portfolio sizing via i6_alloc, unmodified
# ---------------------------------------------------------------------------
def to_alloc_df(trades):
    df = pd.DataFrame(trades)
    df["ent"] = pd.to_datetime(df["entry_time"])
    df["ext"] = pd.to_datetime(df["exit_time"])
    return df.sort_values("ent").reset_index(drop=True)


def portfolio_block(trades, label):
    df = to_alloc_df(trades)
    if df.empty:
        return {"note": "no trades"}
    calib = i6_alloc.build_calibration(df)
    is_df = i6_alloc.split_df(df, "IS").reset_index(drop=True)
    result = {}

    # --- sizing=risk, risk=0.02, IS/OOS/full x compound/fixed -----------------
    risk_block = {}
    for split in ("IS", "OOS", "full"):
        d = i6_alloc.split_df(df, split).reset_index(drop=True)
        if d.empty:
            continue
        risk_block[split] = {}
        for compound in (True, False):
            res = i6_alloc.simulate(d, sizing="risk", sizing_param=None, rank="fcfs",
                                     rank_expr=None, capital=i6_alloc.CAPITAL, risk=0.02,
                                     compound=compound, per_sym_cap=1.0, gross_cap=4.0,
                                     calib=None)
            m = i6_alloc.metrics(res, i6_alloc.CAPITAL)
            risk_block[split]["compound" if compound else "fixed"] = m
    result["sizing_risk_2pct"] = risk_block

    # --- sizing=equal, risk IS-calibrated to a 7.5% IS drawdown, held fixed ---
    if is_df.empty:
        result["sizing_equal_dd7.5_fixed"] = {"note": "no IS trades to calibrate on"}
        return result
    sim_kw = dict(sizing="equal", sizing_param=None, rank="fcfs", rank_expr=None,
                  per_sym_cap=1.0, gross_cap=4.0, calib=calib)
    risk_used = i6_alloc.find_dd_match_risk(is_df, 7.5, dict(sim_kw, compound=True),
                                             capital=i6_alloc.CAPITAL)
    equal_block = {"risk_used": round(risk_used, 4)}
    for split in ("IS", "OOS", "full"):
        d = i6_alloc.split_df(df, split).reset_index(drop=True)
        if d.empty:
            continue
        res = i6_alloc.simulate(d, risk=risk_used, capital=i6_alloc.CAPITAL, compound=True, **sim_kw)
        equal_block[split] = i6_alloc.metrics(res, i6_alloc.CAPITAL)
    result["sizing_equal_dd7.5_fixed"] = equal_block
    return result


# ---------------------------------------------------------------------------
# Part 2: I3 -- read the committed dump, verdict + derived bps-of-premium col
# ---------------------------------------------------------------------------
I3_LOT = 75
I3_TRADES_CSV = RESULTS / "itm_div_final_trades.csv"


def i3_analysis():
    df = pd.read_csv(I3_TRADES_CSV)
    df["bps_of_premium"] = df["net"] / (df["entry"] * I3_LOT) * 1e4

    def block(sub):
        n = len(sub)
        if n == 0:
            return dict(n=0)
        bps = sub["bps_of_premium"].to_numpy(dtype=float)
        net = sub["net"].to_numpy(dtype=float)
        mean_bps, sd_bps = float(bps.mean()), float(bps.std(ddof=1)) if n > 1 else 0.0
        t_bps = mean_bps / (sd_bps / np.sqrt(n)) if sd_bps > 0 else None
        return dict(n=n, net_rs_per_lot=round(float(net.mean()), 1),
                    bps_of_premium=round(mean_bps, 1),
                    t_bps_of_premium=round(t_bps, 2) if t_bps is not None else None)

    is_df = df[df["day"] < OOS_START]
    oos_df = df[df["day"] >= OOS_START]
    return {
        "source_file": str(I3_TRADES_CSV.relative_to(HERE)),
        "n_total": int(len(df)),
        "lot_size": I3_LOT,
        "IS": block(is_df), "OOS": block(oos_df), "ALL": block(df),
        "verdict": {
            "pit_universe_correction_applies": False,
            "pit_universe_reason": "Single instrument (NIFTY weekly ITM options) -- "
                "there is no cross-sectional universe to rank point-in-time; "
                "pit_ranks()/reprice() key off `sym` rank membership, which is "
                "undefined for a one-instrument strategy.",
            "equity_tiered_slippage_applies": False,
            "equity_tiered_slippage_reason": "i6_costs.TIERS (4/6/7/9/11/14bp) was measured "
                "from stock cash/futures participation rates (order value vs 1m traded "
                "value) and corrected for futures-vs-cash turnover ratios -- it has no "
                "meaning for an option premium fill. I3 already uses the option-appropriate "
                "cost model: engine.costs.options_premium_rt (STT/txn/brokerage on premium "
                "value) plus a premium-tick slippage stress (Rs0.25/side base, survives "
                "Rs1/side), which is the right unit for an option order book.",
            "comparable_column_proposal": "bps_of_premium = net / (entry_premium * lot_size) "
                "* 1e4 -- i.e. net P&L as bps of the actual capital deployed (premium paid) "
                "per lot, the options analogue of the futures rows' net_bps = net/notional. "
                "This is a UNIT CONVERSION on the already-committed, already-costed trade "
                "dump, not a re-run: no signal, execution, or cost-model change.",
            "headline_cell_recommendation": "Report I3's headline as N/A in the net_bps "
                "column with a footnote pointing to its own Rs/lot units; use "
                "bps_of_premium only as a supplementary, clearly-labeled column -- ITM "
                "option premium (200-300) moves 100s of bps on ordinary spot noise, so "
                "bps-of-premium numbers are on a structurally different variance scale "
                "than futures notional bps and are NOT a fair strength-of-edge ranking "
                "against I1/I2/I4/I5/I6.",
        },
    }


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def main():
    print("[1/4] rebuilding I1 raw trade dump from mr_rsi2_final_bt engine "
          f"(arm={I1_ARM}, universe={I1_SYM_UNIVERSE}) ...")
    raw, n_syms_loaded, n_syms_universe = build_i1_raw_trades()
    print(f"      {len(raw)} raw trades, {n_syms_loaded}/{n_syms_universe} symbols loaded")

    # sanity check vs the committed registry/report numbers (same code path)
    is_raw = raw[raw["entry_time"] < OOS_START]
    oos_raw = raw[raw["entry_time"] >= OOS_START]
    print(f"      sanity check: IS n={len(is_raw)} (registry: 171), "
          f"OOS n={len(oos_raw)} (registry: 71)")

    trades = raw_to_i6_trades(raw)
    ranks = i6_costs.pit_ranks()

    print("[2/4] repricing under honest treatment (PIT universe + tiered futures slip) ...")
    treat_a, drop_a = i6_costs.reprice(trades, ranks, base_bp=3.0, max_rank=None)
    treat_b, drop_b = i6_costs.reprice(trades, ranks, base_bp=3.0, max_rank=50)
    treat_c, drop_c = reprice_exit_only(trades, ranks, base_bp=3.0, max_rank=50)  # caveat bound
    print(f"      static-50 + PIT cost: kept {len(treat_a)}, dropped {drop_a} (no PIT rank)")
    print(f"      PIT-50 (rank<50):     kept {len(treat_b)}, dropped {drop_b}")
    print(f"      PIT-50, entry-frictionless bound: kept {len(treat_c)}, dropped {drop_c}")

    def summarize_treatment(trs):
        is_s = block_stats(trs, hi=OOS_START)
        oos_s = block_stats(trs, lo=OOS_START)
        py = per_year(trs)
        return dict(IS=is_s, OOS=oos_s, per_year=py, all_five_years_positive=all_five_positive(py))

    i1_out = {
        "arm": I1_ARM, "universe": I1_SYM_UNIVERSE,
        "raw_reproduction_sanity_check": {
            "IS_n": int(len(is_raw)), "registry_IS_n": 171,
            "OOS_n": int(len(oos_raw)), "registry_OOS_n": 71,
        },
        "baseline_flat_3bp_static_universe": summarize_treatment(trades),
        "honest_static50_membership_PIT_cost": summarize_treatment(treat_a),
        "honest_PIT50_membership_and_cost": summarize_treatment(treat_b),
        "limit_order_slippage_caveat": {
            "how_handled": "i1's own engine (mr_rsi2_final_bt.simulate) already adds the "
                "flat 3bp base slip to BOTH the limit-touch entry price and the exit price "
                "before any i6_costs treatment runs. i6_costs.reprice() then backs that flat "
                "3bp out of BOTH legs and re-applies the liquidity-tiered schedule to BOTH "
                "legs -- i.e. it treats the resting limit entry exactly like a market order, "
                "which is the same treatment every other I-series row (I2/I4/I5/I6, all "
                "market-entry) gets. This is the number reported above as the headline "
                "honest treatment, for cross-strategy consistency.",
            "why_it_may_be_wrong_for_I1_specifically": "A limit order resting at "
                "prior-close-0.5% either fills at that price or does not fill at all (the "
                "no-touch case is already excluded from the trade sample, i.e. this is a "
                "different sample-selection effect, not a costing one). It should not pay "
                "the same participation-based impact cost a market sweep pays on the ENTRY "
                "leg -- the tiered schedule is calibrated on market-order participation "
                "rates. The exit leg (stop/target/time-stop, filled via touch or at the next "
                "open) is closer to the market-order model the tiers were built for.",
            "bound_entry_frictionless_PIT50": summarize_treatment(treat_c),
            "reading": "Compare honest_PIT50_membership_and_cost.OOS (both legs tiered) "
                "against limit_order_slippage_caveat.bound_entry_frictionless_PIT50.OOS "
                "(entry leg free, exit leg tiered) -- the true number for I1 is somewhere "
                "between these two, and closer to the frictionless bound since I1 is "
                "genuinely limit-filled.",
        },
    }

    print("[3/4] portfolio sizing via i6_alloc (risk=2%, and equal/dd7.5%-IS-fixed) ...")
    i1_out["portfolio_50L"] = {
        "static50_membership_PIT_cost": portfolio_block(treat_a, "static50_PIT_cost"),
        "PIT50_membership_and_cost": portfolio_block(treat_b, "PIT50"),
    }

    print("[4/4] I3 comparability verdict + derived bps-of-premium column ...")
    i3_out = i3_analysis()

    out = {"I1": i1_out, "I3": i3_out}
    OUT.write_text(json.dumps(out, indent=1, default=str))
    print(f"\n-> saved {OUT}")

    print("\n=== I1 honest-treatment headline ===")
    for name, key in [("baseline (flat 3bp, static-50)", "baseline_flat_3bp_static_universe"),
                      ("static-50 membership + PIT cost", "honest_static50_membership_PIT_cost"),
                      ("PIT-50 membership + cost", "honest_PIT50_membership_and_cost")]:
        b = i1_out[key]
        print(f"{name:34s} IS  n={b['IS']['n']:<4} {b['IS']['net_bps']:>7} bps  t={b['IS']['t']}")
        print(f"{'':34s} OOS n={b['OOS']['n']:<4} {b['OOS']['net_bps']:>7} bps  t={b['OOS']['t']}  "
              f"all5pos={b['all_five_years_positive']}")

    print("\n=== I3 verdict ===")
    print(f"  PIT universe applies:  {i3_out['verdict']['pit_universe_correction_applies']}")
    print(f"  Tiered slip applies:   {i3_out['verdict']['equity_tiered_slippage_applies']}")
    print(f"  IS  bps_of_premium={i3_out['IS']['bps_of_premium']} t={i3_out['IS']['t_bps_of_premium']}")
    print(f"  OOS bps_of_premium={i3_out['OOS']['bps_of_premium']} t={i3_out['OOS']['t_bps_of_premium']}")


if __name__ == "__main__":
    main()
