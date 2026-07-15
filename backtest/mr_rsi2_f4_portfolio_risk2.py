"""Portfolio replay of RSI(2)/RSI(3) mean-reversion arm F4 (mr_rsi2_final_bt.py,
report mr_rsi2_final_report.json) at capital C0 = Rs 50,00,000, risking 2% of
capital per trade -- same replay as mr_rsi2_f4_portfolio.py (which used 1%),
risk parameter doubled. Does NOT modify or re-run that 1% script; this is a
separate file, separate outputs.

Reuses build_f4_trades / verify_against_report / concurrent_notional_stats /
max_drawdown / cagr / lot_reality / year_table UNCHANGED from
mr_rsi2_f4_portfolio.py (all risk-independent -- they operate on an
already-sized trades frame or take C0 as an explicit arg). Only position
sizing (RISK_PCT=0.02) and the new margin-cap logic below are new in this
file. See mr_rsi2_f4_portfolio.py's own docstring for the full F4 spec
(signal/entry/exit/costs) -- unchanged here.

At 2% risk, non-compounding notional/trade doubles to Rs 20,00,000 (vs
Rs 10,00,000 at 1%). The 1% run's peak concurrency was 13 positions -> at 2%
risk that is Rs 2,60,00,000 peak gross concurrent notional (5.2x capital);
at the ~25% NRML futures margin approximation that is ~Rs 65,00,000 required
margin, i.e. MORE than the Rs 50,00,000 capital -- not fundable as-is.

This script therefore runs FOUR variants (2 sizing modes x 2 cap modes):
  - non_compounding_uncapped / compounding_uncapped: paper math, no cap,
    every signal that fills in the base F4 run is taken at full computed
    size regardless of concurrent exposure (same convention as the 1% run).
  - non_compounding_capped / compounding_capped: a NEW margin-realism cap --
    an entry is SKIPPED (FCFS, in entry_time/symbol order -- same order the
    base F4 run's trade list is sorted in) whenever taking it would push
    concurrent open notional above 4x capital (basis = C0 fixed for
    non-compounding, running equity for compounding -- same basis used for
    sizing the trade itself). Skipped trades are excluded entirely: no
    position, no P&L, no exposure. Skipped count is reported per variant.

Usage: python3.11 backtest/mr_rsi2_f4_portfolio_risk2.py
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

import mr_rsi2_f4_portfolio as base1
from engine.data import RESULTS_DIR

HERE = Path(__file__).resolve().parent

C0 = base1.C0                                  # Rs 50L, unchanged
RISK_PCT = 0.02                                 # 2% of capital per trade (1% run's RISK_PCT was 0.01)
F4_STOP_FRAC = base1.F4_STOP_FRAC               # 0.05, unchanged (F4 fixed -5% stop)
FUTURES_MARGIN_PCT = base1.FUTURES_MARGIN_PCT   # 0.25, unchanged
CAP_MULT = 4.0                                  # capped variant: concurrent open notional <= 4x capital


def portfolio_sim(trades, compounding, cap_mult=None):
    """Event-driven equity/notional walk. Same-day convention: a day's EXITS
    are realized (and their notional freed) before that day's ENTRIES are
    sized/checked against the cap -- identical convention to
    mr_rsi2_f4_portfolio.py's compounding branch, generalized here to also
    drive the non-compounding case (mathematically identical to that script's
    vectorized non-compounding branch when cap_mult=None -- verified below).

    If cap_mult is set: an entry is SKIPPED when open_notional + this trade's
    candidate notional would exceed cap_mult * basis, where basis = C0
    (non-compounding) or current running equity (compounding) -- the same
    basis used to size the trade. Skipped trades never open (no P&L, no
    exposure); their exit event is a no-op.
    """
    t = trades.copy()
    t["net_return"] = t["net_bps"] / 1e4
    t["entry_date"] = pd.to_datetime(t["entry_time"])
    t["exit_date"] = pd.to_datetime(t["exit_time"])

    events = []
    for idx in t.index:
        events.append((t.at[idx, "exit_date"], 0, idx, "exit"))
        events.append((t.at[idx, "entry_date"], 1, idx, "entry"))
    events.sort(key=lambda e: (e[0], e[1]))

    equity = C0
    open_notional = 0.0
    risk_amount, notional, pnl = {}, {}, {}
    skipped = []
    equity_path = []
    for date, _, idx, kind in events:
        if kind == "entry":
            basis = equity if compounding else C0
            cand_risk = basis * RISK_PCT
            cand_notional = cand_risk / F4_STOP_FRAC
            if cap_mult is not None and open_notional + cand_notional > cap_mult * basis:
                skipped.append(idx)
                continue
            risk_amount[idx] = cand_risk
            notional[idx] = cand_notional
            open_notional += cand_notional
        else:
            if idx not in notional:
                continue        # this trade's entry was skipped -- ignore its exit
            p = notional[idx] * t.at[idx, "net_return"]
            pnl[idx] = p
            equity += p
            open_notional -= notional[idx]
            equity_path.append((date, equity))

    executed = [i for i in t.index if i in notional]
    te = t.loc[executed].copy()
    te["risk_amount"] = te.index.map(risk_amount)
    te["notional"] = te.index.map(notional)
    te["pnl"] = te.index.map(pnl)
    equity_by_exit = pd.Series({d: e for d, e in equity_path})
    equity_by_exit = equity_by_exit.groupby(level=0).last().sort_index()
    return te, equity_by_exit, skipped


def worst_trade(t):
    if len(t) == 0:
        return None
    row = t.loc[t["pnl"].idxmin()]
    return {
        "symbol": row["symbol"],
        "entry_date": str(row["entry_date"].date()),
        "exit_date": str(row["exit_date"].date()),
        "net_bps": round(float(row["net_bps"]), 2),
        "notional_rs": round(float(row["notional"])),
        "pnl_rs": round(float(row["pnl"])),
    }


def build_variant(trades, calendar, compounding, cap_mult, lot_notional_series):
    t, equity_by_exit, skipped = portfolio_sim(trades, compounding, cap_mult)
    yt = base1.year_table(t, equity_by_exit, compounding)
    conc = base1.concurrent_notional_stats(t, "notional", calendar)
    dd = base1.max_drawdown(equity_by_exit, C0)
    total_pnl = float(t["pnl"].sum())
    cagr_val = base1.cagr(t, equity_by_exit, C0)
    under_lot_frac = (float((t["notional"] < lot_notional_series.loc[t.index]).mean())
                       if len(t) else None)
    wt = worst_trade(t)

    res = {
        "n_trades_executed": int(len(t)),
        "n_trades_skipped": int(len(skipped)),
        "per_year": yt,
        "total_pnl": round(total_pnl),
        "return_pct_of_C0": round(100 * total_pnl / C0, 3),
        "final_equity": round(C0 + total_pnl),
        "max_drawdown_rs": round(dd),
        "max_drawdown_pct_of_C0": round(100 * dd / C0, 3),
        "worst_trade": wt,
        "peak_concurrent_open_notional_rs": round(conc["peak"]),
        "peak_concurrent_open_notional_x_capital": round(conc["peak"] / C0, 2),
        "median_concurrent_open_notional_rs": round(conc["median"]),
        "p95_concurrent_open_notional_rs": round(conc["p95"]),
        "peak_margin_required_rs_at_25pct": round(conc["peak"] * FUTURES_MARGIN_PCT),
        "peak_margin_pct_of_C0": round(100 * conc["peak"] * FUTURES_MARGIN_PCT / C0, 2),
        "frac_trades_notional_below_one_lot": (round(under_lot_frac, 4)
                                                if under_lot_frac is not None else None),
    }
    if cagr_val is not None:
        cagr_pct, d0, d1 = cagr_val
        res["cagr_pct"] = round(cagr_pct, 3)
        res["cagr_span"] = [d0, d1]
    if not compounding:
        res["notional_per_trade_rs"] = round(C0 * RISK_PCT / F4_STOP_FRAC)
        res["risk_amount_per_trade_rs"] = round(C0 * RISK_PCT)
    return res, skipped, t


def main():
    trades, calendar = base1.build_f4_trades()
    base1.verify_against_report(trades)

    lot_notional_series = base1.lot_reality(trades)

    variants = (
        ("non_compounding_uncapped", False, None),
        ("compounding_uncapped", True, None),
        ("non_compounding_capped", False, CAP_MULT),
        ("compounding_capped", True, CAP_MULT),
    )
    results, skipped_trades_out = {}, {}
    for label, compounding, cap in variants:
        res, skipped_idx, t_exec = build_variant(trades, calendar, compounding, cap, lot_notional_series)
        results[label] = res
        if cap is not None:
            sk = trades.loc[skipped_idx, ["symbol", "entry_time", "exit_time"]].copy()
            sk["entry_time"] = sk["entry_time"].astype(str)
            sk["exit_time"] = sk["exit_time"].astype(str)
            skipped_trades_out[label] = sk.to_dict("records")

    # --- sanity check: non-compounding-uncapped total P&L should be ~2x the
    # 1% run's non-compounding total P&L (same trades, double notional). ---
    sanity = {}
    base_report_path = RESULTS_DIR / "mr_rsi2_f4_portfolio_50L.json"
    if base_report_path.exists():
        base_out = json.loads(base_report_path.read_text())
        base_pnl = base_out["results"]["non_compounding"]["total_pnl"]
        risk2_pnl = results["non_compounding_uncapped"]["total_pnl"]
        ratio = risk2_pnl / base_pnl if base_pnl else None
        sanity = {
            "base_1pct_non_compounding_total_pnl_rs": base_pnl,
            "risk2_non_compounding_uncapped_total_pnl_rs": risk2_pnl,
            "ratio": round(ratio, 4) if ratio is not None else None,
            "expected_ratio": 2.0,
            "match": (ratio is not None and abs(ratio - 2.0) < 0.01),
        }
        print(f"Sanity check: risk2 non-compounding-uncapped P&L / 1% run P&L = "
              f"{ratio:.4f} (expect ~2.0) -> {'OK' if sanity['match'] else 'MISMATCH'}")

    spec_block = {
        "arm": "F4_refined_alt",
        "arm_desc": base1.base.ARMS["F4_refined_alt"]["desc"],
        "signal": "RSI(3, Wilder/RMA smoothing, alpha=1/3) < 10 AND close > SMA200(close, simple, 200 obs) "
                  "AND INDIAVIX(daily close, resampled from idx_1m 1m spot) > SMA10(INDIAVIX close, simple)",
        "entry": "limit next day at prior_close*0.995; filled if day's low "
                 "(>=09:15, whole session) <= level; fill price = min(day_open, level) "
                 "(gap-through-at-open fill); +3bp slip on fill price",
        "atr14": "Wilder/RMA ATR(14) of daily True Range, frozen from the signal day (i-1, "
                 "day before entry) for the life of the trade",
        "exit_precedence": "stop (-5% fixed pct off entry, NOT ATR-based) checked first, "
                            "then target (entry + 0.75*ATR14) touch, then time-stop at 8 "
                            "trading days (session count, close exit); if both stop and "
                            "target trigger same day -> stop wins; gap-through level fills "
                            "at the open, else the exact level; -3bp slip on fill price; "
                            "exit checks begin the day AFTER entry (earliest exit = entry_day+1)",
        "listing_gate": "fut_oi.csv per-symbol first date present (min date per symbol), "
                         "hard floor -- entries before a symbol's first futures listing date are skipped",
        "position_rule": "max 1 open position per symbol (single in_pos flag per symbol's "
                          "day-loop); no cross-symbol position cap in the UNCAPPED variants",
        "universe": "liquid50 (backtest/results/liquid_universe.json, first 50)",
        "costs_route": "engine.costs.futures_rt roundtrip: brokerage min(Rs20, 0.03%)/order "
                        "each side + STT 0.02% sell-side + exch txn 0.00173% both sides + "
                        "SEBI fee 0.0001% both sides + stamp 0.002% buy-side + GST 18% on "
                        "(brokerage+txn+sebi); 3bp/side slip additionally applied to fill price",
        "stop_type_confirmed": "FIXED -5% percent stop (stype='pct', sval=5.0 in ARMS dict) -- "
                                "NOT ATR-based.",
    }

    out = {
        "generated_from": "backtest/mr_rsi2_final_bt.py ARMS['F4_refined_alt'], "
                           "backtest/results/mr_rsi2_final_report.json; sizing/cap logic "
                           "adapted from backtest/mr_rsi2_f4_portfolio.py (1% risk run)",
        "spec": spec_block,
        "capital_C0_rs": C0,
        "risk_pct_per_trade": RISK_PCT,
        "cap_mult_capped_variant": CAP_MULT,
        "futures_margin_pct_assumed": FUTURES_MARGIN_PCT,
        "sizing_formula": "notional_i = risk_amount_i / stop_dist_i; stop_dist_i is a FIXED "
                           "0.05 (5%) for every F4 trade so notional_i reduces to "
                           "risk_amount_i / 0.05 -- constant Rs 20,00,000 in non-compounding "
                           "mode (basis C0 fixed), 2% of running equity / 0.05 in compounding "
                           "mode.",
        "cap_logic": "CAPPED variants only: an entry is skipped (FCFS, entry_time/symbol "
                     "order) if open_notional + candidate_notional > CAP_MULT * basis, where "
                     "basis = C0 (non-compounding) or current equity (compounding), same "
                     "basis used to size the trade itself. Skipped trades are excluded "
                     "entirely (no position opened).",
        "verification": "trade list reproduced report's F4 IS n=171 WR=79.5% +95.49bps and "
                         "OOS n=71 WR=73.2% +50.54bps exactly before this sim ran (see console log) "
                         "-- identical trade list to the 1% run, only sizing/cap differ",
        "assumptions": base1_assumptions_note(),
        "results": results,
        "skipped_trades": skipped_trades_out,
        "sanity_check_vs_1pct_run": sanity,
        "lot_size_reality": {
            "median_lot_notional_rs": round(float(lot_notional_series.median())),
            "min_lot_notional_rs": round(float(lot_notional_series.min())),
            "max_lot_notional_rs": round(float(lot_notional_series.max())),
            "non_compounding_notional_per_trade_rs": round(C0 * RISK_PCT / F4_STOP_FRAC),
        },
    }

    out_json = RESULTS_DIR / "mr_rsi2_f4_portfolio_50L_risk2.json"
    out_json.write_text(json.dumps(out, indent=1, default=str))
    print(f"saved {out_json}")

    write_markdown(out, RESULTS_DIR / "mr_rsi2_f4_portfolio_50L_risk2.md")
    print(f"saved {RESULTS_DIR / 'mr_rsi2_f4_portfolio_50L_risk2.md'}")

    return out


def base1_assumptions_note():
    return [
        "Same net_return_i / notional-independence, gap-through-can-exceed-5%, "
        "exit-date year bucketing, lot_size() options-notional-approximation, and "
        "CAGR-over-actual-trade-span conventions as mr_rsi2_f4_portfolio.py's 1% run "
        "(see that file's docstring/assumptions for full detail) -- unchanged here.",
        "RISK_PCT doubled from 1% to 2% of capital per trade; non-compounding notional "
        "per trade doubles from Rs 10,00,000 to Rs 20,00,000 accordingly (same fixed "
        "5% stop, so risk_amount/stop_dist just scales linearly with RISK_PCT).",
        "NEW vs the 1% run: UNCAPPED variants still take every signal at full computed "
        "size regardless of concurrent exposure (same convention as the 1% run). CAPPED "
        "variants are a new addition: an entry is skipped (never opened, FCFS by "
        "entry_time/symbol order) whenever it would push concurrent open notional above "
        "4x capital -- motivated by the 1% run's peak-13-position concurrency implying "
        "~Rs2.6Cr peak gross notional (5.2x capital, ~65L margin at 25%) at 2% risk, "
        "which exceeds the Rs50L capital and is not fundable as-is.",
        "CAGR is now reported for ALL FOUR variants (the 1% run only reported it for "
        "the compounding case) -- for non-compounding variants this is the equity path's "
        "CAGR-equivalent annualization of a linear/simple P&L accumulation, not a true "
        "compounding return; reported for comparability across variants, not as a claim "
        "that non-compounding sizing compounds.",
        "Capped variants use an event-driven walk (same same-day exit-before-entry "
        "convention as the compounding branch) for BOTH compounding and non-compounding "
        "sizing, since the cap check itself requires tracking running open notional over "
        "time regardless of sizing mode; this is mathematically identical to the 1% "
        "script's vectorized non-compounding branch when no cap is applied.",
        "KNOWN CONVENTION MISMATCH (disclosed, not fixed): the cap is ENFORCED at entry "
        "using point-in-time open notional where a same-day EXIT frees capacity before "
        "that day's new ENTRIES are checked (realistic: exit fills release margin "
        "same-day). The reported PEAK concurrent notional is MEASURED by "
        "concurrent_notional_stats() on a calendar-day grid (unchanged from the 1% "
        "report, for comparability) that counts a position as 'open' through its full "
        "exit day. When an exit and a same-day new entry collide, enforcement correctly "
        "allows the entry (capacity was freed), but the day-level measurement still "
        "counts the exiting position as open that day too -- so the MEASURED peak can "
        "exceed the nominal cap by about one position's notional. Confirmed for "
        "non_compounding_capped: measured peak Rs 2,20,00,000 (4.4x C0) vs the 4.0x C0 "
        "(Rs 2,00,00,000) target -- exactly one position's Rs 20,00,000 notional over, "
        "a single same-day boundary case, not a repeated failure of the cap logic.",
    ]


def write_markdown(out, path):
    L = []
    L.append("# F4 portfolio replay — Rs 50,00,000 capital, 2% risk/trade\n")
    L.append("Source: `backtest/mr_rsi2_final_bt.py` ARMS['F4_refined_alt'], "
             "`backtest/results/mr_rsi2_final_report.json`. Sizing/cap logic adapted from "
             "`backtest/mr_rsi2_f4_portfolio.py` (the 1% risk run, unmodified, see "
             "`results/mr_rsi2_f4_portfolio_50L.md`).\n")
    L.append("**Change from the 1% run**: RISK_PCT 0.01 -> 0.02 (non-compounding notional/trade "
              "Rs 10,00,000 -> Rs 20,00,000). At 2% risk the 1% run's peak-13-position concurrency "
              "implies ~Rs 2,60,00,000 peak gross concurrent notional (5.2x capital; ~Rs 65,00,000 "
              "margin at the 25% NRML approximation, exceeding the Rs 50,00,000 capital). This file "
              "therefore adds a **capped** variant (concurrent open notional capped at 4x capital, "
              "FCFS skip when full) alongside the uncapped paper-math variant.\n")

    L.append("## Spec\n")
    for k, v in out["spec"].items():
        L.append(f"- **{k}**: {v}")
    L.append("")
    L.append(f"Sizing: `{out['sizing_formula']}`\n")
    L.append(f"Cap logic (capped variants only): `{out['cap_logic']}`\n")
    L.append(f"Verification: {out['verification']}\n")

    sc = out["sanity_check_vs_1pct_run"]
    if sc:
        L.append("## Sanity check vs 1% run\n")
        L.append(f"- 1% run non-compounding total P&L: Rs {sc['base_1pct_non_compounding_total_pnl_rs']:,}")
        L.append(f"- 2% run non-compounding-uncapped total P&L: Rs {sc['risk2_non_compounding_uncapped_total_pnl_rs']:,}")
        L.append(f"- Ratio: {sc['ratio']} (expected ~2.0) -> {'OK' if sc['match'] else 'MISMATCH'}")
        L.append("")

    titles = {
        "non_compounding_uncapped": "Non-Compounding — Uncapped (paper math)",
        "compounding_uncapped": "Compounding — Uncapped (paper math)",
        "non_compounding_capped": "Non-Compounding — Capped at 4x capital (fundable)",
        "compounding_capped": "Compounding — Capped at 4x capital (fundable)",
    }
    for mode, title in titles.items():
        r = out["results"][mode]
        L.append(f"## {title}\n")
        L.append("| Year | Trades | Gross notional traded (Rs) | Net P&L (Rs) | Return % | Year-end equity (Rs) |")
        L.append("|---|---|---|---|---|---|")
        for y, row in r["per_year"].items():
            eq = row["year_end_equity"] if row["year_end_equity"] is not None else "-"
            L.append(f"| {y} | {row['trades']} | {row['gross_notional_traded']:,} | "
                      f"{row['net_pnl']:,} | {row['return_pct']} | {eq if eq=='-' else f'{eq:,}'} |")
        L.append("")
        L.append(f"- Trades executed / skipped: {r['n_trades_executed']} / {r['n_trades_skipped']}")
        L.append(f"- Total P&L: Rs {r['total_pnl']:,} ({r['return_pct_of_C0']}% of C0)")
        L.append(f"- Final equity: Rs {r['final_equity']:,}")
        if "cagr_pct" in r:
            L.append(f"- CAGR: {r['cagr_pct']}% (span {r['cagr_span'][0]} to {r['cagr_span'][1]})")
        L.append(f"- Max drawdown: Rs {r['max_drawdown_rs']:,} ({r['max_drawdown_pct_of_C0']}% of C0)")
        wt = r["worst_trade"]
        if wt:
            L.append(f"- Worst trade: {wt['symbol']} entry {wt['entry_date']} exit {wt['exit_date']} "
                      f"({wt['net_bps']} bps net, notional Rs {wt['notional_rs']:,}) -> Rs {wt['pnl_rs']:,}")
        L.append(f"- Peak concurrent open notional: Rs {r['peak_concurrent_open_notional_rs']:,} "
                  f"({r['peak_concurrent_open_notional_x_capital']}x capital)")
        L.append(f"- Median / P95 concurrent open notional: "
                  f"Rs {r['median_concurrent_open_notional_rs']:,} / "
                  f"Rs {r['p95_concurrent_open_notional_rs']:,}")
        L.append(f"- Peak margin required (~25% futures margin): "
                  f"Rs {r['peak_margin_required_rs_at_25pct']:,} "
                  f"({r['peak_margin_pct_of_C0']}% of C0)")
        L.append(f"- Fraction of trades with notional below one futures lot: "
                  f"{100*r['frac_trades_notional_below_one_lot']:.1f}%")
        if "notional_per_trade_rs" in r:
            L.append(f"- Notional per trade (constant, executed trades): Rs {r['notional_per_trade_rs']:,} "
                      f"(risk_amount Rs {r['risk_amount_per_trade_rs']:,} / stop_dist 5%)")
        L.append("")

    L.append("## Lot-size reality\n")
    for k, v in out["lot_size_reality"].items():
        L.append(f"- **{k}**: {v:,}")
    L.append("")
    L.append("## Assumptions\n")
    for a in out["assumptions"]:
        L.append(f"- {a}")
    L.append("")
    path.write_text("\n".join(L))


if __name__ == "__main__":
    main()
