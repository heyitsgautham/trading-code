"""F4_refined_alt (RSI-F4, ARMS['F4_refined_alt'] in mr_rsi2_final_bt.py) run
on the FULL 210-stock universe instead of liquid50. Pure driver: reuses
mr_rsi2_final_bt's build_sym_data/run_arm/ARMS/CFG verbatim, no logic copied.

Adds a liquid-50 vs other-160 split (same idea as the SMC all-210 study,
docs/chats/2026-07-14-smc-all210-50L-sizing.md) since 3bp/side slip is
calibrated to liquid50 and is optimistic for the other 160, thinner names.

Usage: PYTHONPATH=backtest python3.11 mr_rsi2_f4_all210.py
"""
import json
import time as _time
from pathlib import Path

from engine import metrics
from engine.data import RESULTS_DIR, universe
from mr_rsi2_final_bt import (
    ARMS,
    CFG,
    build_sym_data,
    build_vix_regime,
    load_listing_gate,
    run_arm,
)

HERE = Path(__file__).resolve().parent
ARM_NAME = "F4_refined_alt"
SPEC = ARMS[ARM_NAME]


def per_year_table(block):
    py = block.get("per_year", {})
    return {y: {"trades": py[y].get("trades"), "avg_net_bps": py[y].get("avg_net_bps")}
            for y in sorted(py)}


def fmt_row(label, b):
    return (f"| {label} | {b.get('trades')} | {b.get('win_rate_pct')} | "
            f"{b.get('profit_factor')} | {b.get('avg_net_bps')} | {b.get('tstat')} |")


def key_numbers(summary):
    """Trim a metrics.summarize() block to headline/is/oos/per_year --
    drops equity curve + symbol breakdowns for a 'small companion JSON'."""
    return {k: summary[k] for k in ("headline", "is", "oos", "per_year") if k in summary}


def fmt_row2(c1, c2, b):
    return (f"| {c1} | {c2} | {b.get('trades')} | {b.get('win_rate_pct')} | "
            f"{b.get('profit_factor')} | {b.get('avg_net_bps')} | {b.get('tstat')} |")


def main():
    t0 = _time.time()
    listing_gate = load_listing_gate()
    syms210 = universe("all210")
    syms50 = set(universe("liquid50"))
    vix_above = build_vix_regime()
    sym_data = build_sym_data(syms210, vix_above, listing_gate)
    print(f"[{_time.time()-t0:.0f}s] loaded {len(sym_data)}/{len(syms210)} symbols")

    trades = run_arm(syms210, sym_data, SPEC)
    print(f"[{_time.time()-t0:.0f}s] {ARM_NAME} simulated: {len(trades)} trades (all-210)")

    trades_50 = trades[trades["symbol"].isin(syms50)] if len(trades) else trades
    trades_160 = trades[~trades["symbol"].isin(syms50)] if len(trades) else trades

    summary_all210 = metrics.summarize(trades, CFG)
    summary_liquid50 = metrics.summarize(trades_50, CFG)
    summary_other160 = metrics.summarize(trades_160, CFG)

    report = {
        "strategy": f"RSI(2) mean-reversion family — {ARM_NAME}, all-210 universe",
        "arm": ARM_NAME, "arm_desc": SPEC["desc"],
        "source": "backtest/mr_rsi2_final_bt.py (ARMS, build_sym_data, run_arm, CFG reused)",
        "window": CFG["window"], "notional": CFG["notional"], "base_slippage_bp": 3.0,
        "costs": "futures",
        "listing_gate": "per-symbol first-appearance date in data/fut_oi.csv, applied to ALL entries",
        "universe": {"all210": len(syms210), "loaded": len(sym_data),
                     "liquid50": len(syms50), "other160": len(syms210) - len(syms50)},
        "all210": key_numbers(summary_all210),
        "liquid50_subset": key_numbers(summary_liquid50),
        "other160_subset": key_numbers(summary_other160),
        "caveat": "3bp/side slip is calibrated to the liquid-50 (docs/RESEARCH-LOG.md house rule 4); "
                  "applying it unchanged to the other-160 thinner names is optimistic — no per-symbol "
                  "liquidity/slip scaling was done here.",
    }
    out_json = RESULTS_DIR / "mr_rsi2_f4_all210.json"
    out_json.write_text(json.dumps(report, indent=1, default=str))
    print(f"[{_time.time()-t0:.0f}s] saved {out_json}")

    # ---- sanity check against known liquid50 numbers (final_report.json) ----
    is50, oos50 = summary_liquid50.get("is", {}), summary_liquid50.get("oos", {})
    print("\nliquid50-subset sanity check vs mr_rsi2_final_report.json "
          "(expect IS n=171 +95.49bps t=4.25 / OOS n=71 +50.54bps t=1.59):")
    print(f"  IS  n={is50.get('trades')} bps={is50.get('avg_net_bps')} t={is50.get('tstat')}")
    print(f"  OOS n={oos50.get('trades')} bps={oos50.get('avg_net_bps')} t={oos50.get('tstat')}")

    # ---- markdown report ----
    lines = []
    lines.append(f"# RSI-F4 ({ARM_NAME}) — full 210-stock universe run")
    lines.append("")
    lines.append("Source: `backtest/mr_rsi2_final_bt.py` `ARMS['F4_refined_alt']` "
                  "(imported, not copied) driven over `universe(\"all210\")` instead of "
                  "the default liquid50. Driver: `backtest/mr_rsi2_f4_all210.py`.")
    lines.append("")
    lines.append("## Spec (unchanged from mr_rsi2_final_bt.py)")
    lines.append("")
    lines.append(f"- **arm_desc**: {SPEC['desc']}")
    lines.append(f"- **window**: IS {CFG['window']['is'][0]} -> {CFG['window']['is'][1]}, "
                  f"OOS {CFG['window']['oos'][0]} -> {CFG['window']['oos'][1]}")
    lines.append("- **costs**: futures route (engine/costs.py), 3bp/side slip, Rs1L backtest notional")
    lines.append("- **listing_gate**: fut_oi.csv per-symbol first-appearance date, applied to all entries")
    lines.append(f"- **universe**: all210 (`universe(\"all210\")`, {len(syms210)} symbols, "
                  f"{len(sym_data)} loaded with >=210 daily bars)")
    lines.append("")
    lines.append("## Pooled all-210 — IS / OOS / per-year")
    lines.append("")
    lines.append("| Split | n | WR% | PF | net bps/trade | t-stat |")
    lines.append("|---|---|---|---|---|---|")
    lines.append(fmt_row("IS", summary_all210.get("is", {})))
    lines.append(fmt_row("OOS", summary_all210.get("oos", {})))
    lines.append(fmt_row("Pooled (headline)", summary_all210.get("headline", {})))
    lines.append("")
    lines.append("| Year | n | net bps/trade |")
    lines.append("|---|---|---|")
    for y, v in per_year_table(summary_all210).items():
        lines.append(f"| {y} | {v['trades']} | {v['avg_net_bps']} |")
    lines.append("")
    lines.append("## Universe split: liquid-50 subset vs other-160")
    lines.append("")
    lines.append(f"liquid-50 = `backtest/results/liquid_universe.json` first 50 "
                  f"({len(syms50)} symbols present in this run's universe); "
                  f"other-160 = remaining {len(syms210) - len(syms50)} all-210 symbols.")
    lines.append("")
    lines.append("| Universe | Split | n | WR% | PF | net bps/trade | t-stat |")
    lines.append("|---|---|---|---|---|---|---|")
    lines.append(fmt_row2("liquid50", "IS", summary_liquid50.get("is", {})))
    lines.append(fmt_row2("liquid50", "OOS", summary_liquid50.get("oos", {})))
    lines.append(fmt_row2("liquid50", "Pooled", summary_liquid50.get("headline", {})))
    lines.append(fmt_row2("other160", "IS", summary_other160.get("is", {})))
    lines.append(fmt_row2("other160", "OOS", summary_other160.get("oos", {})))
    lines.append(fmt_row2("other160", "Pooled", summary_other160.get("headline", {})))
    lines.append("")
    lines.append("## Sanity check")
    lines.append("")
    lines.append("liquid50 subset of this all-210 run vs the known `mr_rsi2_final_report.json` "
                  "numbers (IS n=171 +95.49bps t=4.25, OOS n=71 +50.54bps t=1.59):")
    lines.append("")
    lines.append(f"- IS: n={is50.get('trades')}, bps={is50.get('avg_net_bps')}, "
                  f"t={is50.get('tstat')} -- "
                  f"{'MATCH' if is50.get('trades') == 171 and is50.get('avg_net_bps') == 95.49 else 'MISMATCH'}")
    lines.append(f"- OOS: n={oos50.get('trades')}, bps={oos50.get('avg_net_bps')}, "
                  f"t={oos50.get('tstat')} -- "
                  f"{'MATCH' if oos50.get('trades') == 71 and oos50.get('avg_net_bps') == 50.54 else 'MISMATCH'}")
    lines.append("")
    lines.append("## Caveats")
    lines.append("")
    lines.append("- **3bp/side slip on the other-160 is optimistic.** Slip is calibrated to the "
                  "liquid-50 (house rule 4, docs/RESEARCH-LOG.md); the other 160 names are thinner "
                  "and would realistically need wider slip / would not fill limit orders as cleanly. "
                  "The other-160 and pooled all-210 numbers above should be read as an upper bound, "
                  "not a tradeable edge.")
    lines.append("- No liquid-30 or sensitivity (S1-S4) sweeps re-run here -- this is the base F4 "
                  "arm only, all-210 universe, matching mr_rsi2_final_bt.py's base config.")
    lines.append(f"- Runtime: {_time.time()-t0:.0f}s total.")
    lines.append("")

    out_md = RESULTS_DIR / "mr_rsi2_f4_all210.md"
    out_md.write_text("\n".join(lines))
    print(f"[{_time.time()-t0:.0f}s] saved {out_md}")
    print(f"\ntotal runtime {_time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
