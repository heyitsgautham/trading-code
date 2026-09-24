#!/usr/bin/env python
"""STEP 3/4 driver: full combination sweep of carry_capital.reprice() over
(denominator x usdt_apr x fee tier x leverage) for the four locked trade
streams (I12 CELL-B and I9 locked cell, IS and OOS), plus the STEP 4
liquidation check. Writes:
  backtest/results/carry_capital_sweep.json  - full combination grid
  backtest/results/carry_capital_sweep.md    - markdown summary, sorted on
                                                EXCESS return (the headline
                                                metric per the capital-
                                                accounting correction: total
                                                return is not the number to
                                                read, excess over the
                                                do-nothing USDT baseline is)

Primary structure swept in full is `spot_perp` (the actual I9/I12 trade
shape). `futures_only` is run only at the published-baseline denominator
(2.0) and default leverage/fee, as an illustrative comparison - this repo
has no quarterly-futures backtest data (see carry_capital.py docstring).
"""
import json
import os
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import carry_capital as ccap

RESULTS_DIR = os.path.join(BASE, "results")

STREAMS = [
    ("I12 CELL-B", "is", "i12_cellb_is"),
    ("I12 CELL-B", "oos", "i12_cellb_oos"),
    ("I9 locked", "is", "i9_locked_is"),
    ("I9 locked", "oos", "i9_locked_oos"),
]

FEE_TIERS = list(ccap.FEE_TIERS.keys())


def run_sweep():
    t0 = time.time()
    out = dict(meta=dict(
        note="Re-costing of already-locked I9/I12 trade streams under an "
             "explicit capital model. NOT a re-selection: entry/exit timing "
             "is fixed from dump_carry_trades.py's regenerated streams; only "
             "capital denominator, yield assumption, fee tier, leverage, and "
             "tax/TDS drag vary here. excess_pct_yr (total return minus the "
             "do-nothing 100%-USDT baseline) is the metric that matters.",
        denominator_grid=ccap.DENOMINATOR_GRID,
        usdt_apr_grid=ccap.USDT_APR_GRID,
        base_asset_apr_default=ccap.BASE_ASSET_APR_DEFAULT,
        leverage_grid=ccap.LEVERAGE_GRID,
        fee_tiers=FEE_TIERS,
    ), spot_perp=[], futures_only=[], liquidation={})

    for label, split, tag in STREAMS:
        tr, meta = ccap.load_dump(tag)
        n_pairs, start, end = meta["n_pairs"], meta["start"], meta["end"]
        for denom in ccap.DENOMINATOR_GRID:
            for usdt_apr in ccap.USDT_APR_GRID:
                for fee_tier in FEE_TIERS:
                    for lev in ccap.LEVERAGE_GRID:
                        r = ccap.reprice(tr, n_pairs, start, end,
                                          denominator_mult=denom,
                                          base_asset_apr=ccap.BASE_ASSET_APR_DEFAULT,
                                          usdt_apr=usdt_apr, fee_tier=fee_tier,
                                          leverage=lev, structure="spot_perp")
                        r.update(stream=label, split=split, tag=tag)
                        out["spot_perp"].append(r)
        # illustrative futures_only rows, baseline denom/fee/leverage only,
        # swept over usdt_apr to show the invariance finding
        for usdt_apr in ccap.USDT_APR_GRID:
            r = ccap.reprice(tr, n_pairs, start, end, denominator_mult=2.00,
                              base_asset_apr=ccap.BASE_ASSET_APR_DEFAULT,
                              usdt_apr=usdt_apr, fee_tier="taker", leverage=1.0,
                              structure="futures_only")
            r.update(stream=label, split=split, tag=tag)
            out["futures_only"].append(r)
        out["liquidation"][f"{tag}"] = dict(
            stream=label, split=split,
            **ccap.liquidation_check(tr, ccap.LEVERAGE_GRID, maintenance_margin=0.005))

    json.dump(out, open(os.path.join(RESULTS_DIR, "carry_capital_sweep.json"), "w"),
               indent=1, default=str)
    print(f"sweep done in {time.time()-t0:.1f}s, "
          f"{len(out['spot_perp'])} spot_perp rows + {len(out['futures_only'])} "
          f"futures_only rows -> carry_capital_sweep.json")
    return out


def write_markdown(out):
    lines = []
    lines.append("# Carry capital sweep")
    lines.append("")
    lines.append("Re-costing of the locked I9/I12 trade streams.")
    lines.append("Excess %/yr over a do-nothing 100% USDT baseline is the metric that matters, not total %/yr.")
    lines.append("")

    for label, split, tag in STREAMS:
        rows = [r for r in out["spot_perp"] if r["tag"] == tag]
        rows_sorted = sorted(rows, key=lambda r: -r["excess_pct_yr"])
        lines.append(f"## {label} ({split.upper()})")
        lines.append("")
        lines.append("Top 10 configurations by excess %/yr (spot_perp structure).")
        lines.append("")
        lines.append("| denom | usdt apr% | fee tier | lev | carry %/yr | yield %/yr | total %/yr | baseline %/yr | excess %/yr | maxDD% | Sharpe |")
        lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
        for r in rows_sorted[:10]:
            lines.append("| %.2f | %.1f | %s | %sx | %.2f | %.2f | %.2f | %.2f | %.2f | %.2f | %s |" % (
                r["denominator_mult"], r["usdt_apr_pct"], r["fee_tier"], r["leverage"],
                r["carry_pct_yr"], r["base_yield_pct_yr"], r["total_pct_yr"],
                r["baseline_pct_yr"], r["excess_pct_yr"], r["max_dd_pct"],
                r["sharpe"] if r["sharpe"] is not None else "n/a"))
        lines.append("")
        lines.append("Bottom 5 by excess %/yr (worst configurations).")
        lines.append("")
        lines.append("| denom | usdt apr% | fee tier | lev | excess %/yr |")
        lines.append("|---|---|---|---|---|")
        for r in rows_sorted[-5:]:
            lines.append("| %.2f | %.1f | %s | %sx | %.2f |" % (
                r["denominator_mult"], r["usdt_apr_pct"], r["fee_tier"], r["leverage"],
                r["excess_pct_yr"]))
        lines.append("")

        fo_rows = [r for r in out["futures_only"] if r["tag"] == tag]
        lines.append("futures_only structure (illustrative, denom=2.0, taker fee, 1x), by usdt apr.")
        lines.append("")
        lines.append("| usdt apr% | carry %/yr | yield %/yr | total %/yr | excess %/yr |")
        lines.append("|---|---|---|---|---|")
        for r in sorted(fo_rows, key=lambda r: r["usdt_apr_pct"]):
            lines.append("| %.1f | %.2f | %.2f | %.2f | %.2f |" % (
                r["usdt_apr_pct"], r["carry_pct_yr"], r["base_yield_pct_yr"],
                r["total_pct_yr"], r["excess_pct_yr"]))
        lines.append("")

        liq = out["liquidation"][tag]
        lines.append("Liquidation check (maintenance margin assumption = %.2f%% of perp notional)." %
                      liq["maintenance_margin_assumption_pct"])
        lines.append("")
        lines.append("| leverage | threshold% | isolated worst% | isolated breach n | cross worst% | cross breach n |")
        lines.append("|---|---|---|---|---|---|")
        for lev, row in liq["by_leverage"].items():
            lines.append("| %s | %.2f | %.2f | %d | %.2f | %d |" % (
                lev, row["threshold_pct"], row["isolated_margin_worst_pct"],
                row["isolated_margin_n_breach"], row["cross_margin_worst_pct"],
                row["cross_margin_n_breach"]))
        lines.append("")

    p = os.path.join(RESULTS_DIR, "carry_capital_sweep.md")
    open(p, "w").write("\n".join(lines))
    print(f"markdown -> {p}")


if __name__ == "__main__":
    out = run_sweep()
    write_markdown(out)
