"""Portfolio replay of RSI(2)/RSI(3) mean-reversion arm F4 (mr_rsi2_final_bt.py,
report mr_rsi2_final_report.json) at capital C0 = Rs 50,00,000, risking 1% of
capital per trade (fixed-risk vs compounding-risk sizing).

Reuses F4's exact trade generation verbatim (mr_rsi2_final_bt.build_sym_data /
run_arm / ARMS["F4_refined_alt"], default slip=3bp/side, listing-gate ON,
liquid50 universe) -- no re-derivation of entry/exit logic. This script only
adds position sizing + capital-level portfolio bookkeeping on top of the
trade list mr_rsi2_final_bt.py already produces, then asserts the trade list
reproduces the published F4 IS/OOS stats before doing anything else.

F4 spec (from mr_rsi2_final_bt.py ARMS["F4_refined_alt"] + docstring):
  signal (close of day i-1): RSI(3, Wilder/RMA) < 10 & close > SMA200(close,
    simple) & INDIAVIX close > SMA10(INDIAVIX close)
  entry (day i, limit): level = prior close * 0.995; filled if day i's low
    (>=09:15) <= level, fill price = min(day-i open, level) i.e. gap-through
    fills at the open; entry_px includes +3bp slip
  exit precedence (checked starting day i+1, i.e. exit checks run on the
    iteration AFTER entry_i): stop (-5% fixed pct, NOT ATR) checked first,
    then target (+0.75x ATR14, ATR frozen from the signal day i-1), then
    time-stop at 8 trading days (close exit); stop-and-target-same-day ->
    stop wins; gap-through level fills at the open, else the level itself;
    exit_px includes -3bp slip
  1-pos/symbol: yes (single in_pos flag per symbol's day-loop -- see `was_open`
    guard in simulate())
  listing gate: fut_oi.csv per-symbol first-appearance date (hard floor on
    entry eligibility)
  costs: engine.costs.futures_rt roundtrip (brokerage min(20,0.03%)/order,
    STT 0.02% sell-side, exch txn 0.00173%, SEBI 0.0001%, stamp 0.002% buy
    side, GST 18% on brokerage+txn+sebi) -- ALREADY netted into each trade's
    net/net_bps before this script ever sees the trade list; this script does
    not recompute costs at the new position size (see NOTIONAL-INDEPENDENCE
    ASSUMPTION below).

Usage: python3.11 backtest/mr_rsi2_f4_portfolio.py
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

import mr_rsi2_final_bt as base
from engine import metrics
from engine.data import RESULTS_DIR, universe
from engine.options import lot_size

HERE = Path(__file__).resolve().parent

C0 = 50_00_000.0            # Rs 50L
RISK_PCT = 0.01              # 1% of capital per trade
F4_STOP_FRAC = 0.05          # F4 stop is FIXED -5% pct (not ATR-based -- confirmed
                              # via ARMS["F4_refined_alt"]: stype="pct", sval=5.0)
FUTURES_MARGIN_PCT = 0.25    # ~25% SPAN+exposure margin approximation (given)

REPORT_CHECKS = [
    ("IS n", 171), ("IS WR", 79.5), ("IS bps", 95.49),
    ("OOS n", 71), ("OOS WR", 73.2), ("OOS bps", 50.54),
]


def build_f4_trades():
    listing_gate = base.load_listing_gate()
    syms50 = universe("liquid50")
    vix_above = base.build_vix_regime()
    sym_data = base.build_sym_data(syms50, vix_above, listing_gate)
    spec = base.ARMS["F4_refined_alt"]
    t = base.run_arm(syms50, sym_data, spec)       # default slip=3bp, gate=True
    t = base.add_bps(t)
    calendar = sorted(set().union(*(set(sd["dates"].tolist()) for sd in sym_data.values())))
    return t.sort_values(["entry_time", "symbol"]).reset_index(drop=True), calendar


def verify_against_report(trades):
    summary = metrics.summarize(trades, base.CFG)
    is_b, oos_b = summary["is"], summary["oos"]
    got = [is_b["trades"], is_b["win_rate_pct"], is_b["avg_net_bps"],
           oos_b["trades"], oos_b["win_rate_pct"], oos_b["avg_net_bps"]]
    print("Verifying F4 trade list against mr_rsi2_final_report.json ...")
    ok = True
    for (name, want), g in zip(REPORT_CHECKS, got):
        match = abs(g - want) < 0.1 if isinstance(want, float) else g == want
        print(f"  {name:8s} got={g!r:>8} want={want!r:>8}  {'OK' if match else 'MISMATCH'}")
        ok = ok and match
    assert ok, "F4 trade list does not reproduce mr_rsi2_final_report.json stats -- STOP"
    print("  -> reproduced exactly. Proceeding.\n")
    return summary


def concurrent_notional_stats(t, notional_col, calendar):
    """Peak/percentile concurrent open notional over the FULL liquid-50
    trading calendar (same basis as mr_rsi2_final_bt.py's S4
    concurrency_stats -- zero-exposure days count, so median/p95 are not
    conditioned on 'a trade being open somewhere')."""
    cal = pd.DatetimeIndex(sorted(pd.Timestamp(d) for d in calendar))
    n = len(cal)
    diff = np.zeros(n + 1)
    for _, r in t.iterrows():
        i0 = cal.searchsorted(r["entry_date"], side="left")
        i1 = cal.searchsorted(r["exit_date"], side="right")
        if i0 < n:
            diff[i0] += r[notional_col]
        if i1 < n:
            diff[i1] -= r[notional_col]
    conc = np.cumsum(diff[:n])
    return {"peak": float(conc.max()), "median": float(np.median(conc)),
            "p90": float(np.percentile(conc, 90)), "p95": float(np.percentile(conc, 95))}


def max_drawdown(equity_series, c0):
    """equity_series: pd.Series indexed by date, one value per realized-equity
    change (exit event). Same convention as engine/metrics.py's daily DD.
    C0 is prepended as the t0 baseline so a losing first trade is correctly
    counted as a drawdown from the starting capital."""
    if len(equity_series) == 0:
        return 0.0
    s = pd.concat([pd.Series([c0]), equity_series])
    running_max = s.cummax()
    dd = (s - running_max)
    return float(dd.min())


def portfolio_sim(trades, compounding):
    t = trades.copy()
    t["net_return"] = t["net_bps"] / 1e4     # net_return_i: net-of-cost return per notional
    t["entry_date"] = pd.to_datetime(t["entry_time"])
    t["exit_date"] = pd.to_datetime(t["exit_time"])

    if not compounding:
        t["risk_amount"] = C0 * RISK_PCT
        t["notional"] = t["risk_amount"] / F4_STOP_FRAC
        t["pnl"] = t["notional"] * t["net_return"]
        equity_by_exit = (t.groupby("exit_date")["pnl"].sum().sort_index().cumsum() + C0)
        return t, equity_by_exit

    # compounding: event-driven equity walk. Same-day convention: a day's
    # EXITS are realized before that day's ENTRIES are sized (so a same-day
    # entry sees that day's freshly-realized equity) -- documented assumption,
    # see deliverable notes.
    events = []
    for idx in t.index:
        events.append((t.at[idx, "exit_date"], 0, idx, "exit"))
        events.append((t.at[idx, "entry_date"], 1, idx, "entry"))
    events.sort(key=lambda e: (e[0], e[1]))

    equity = C0
    risk_amount, notional, pnl = {}, {}, {}
    equity_path = []
    for date, _, idx, kind in events:
        if kind == "entry":
            risk_amount[idx] = equity * RISK_PCT
            notional[idx] = risk_amount[idx] / F4_STOP_FRAC
        else:
            p = notional[idx] * t.at[idx, "net_return"]
            pnl[idx] = p
            equity += p
            equity_path.append((date, equity))

    t["risk_amount"] = t.index.map(risk_amount)
    t["notional"] = t.index.map(notional)
    t["pnl"] = t.index.map(pnl)
    equity_by_exit = pd.Series({d: e for d, e in equity_path})
    equity_by_exit = equity_by_exit.groupby(level=0).last().sort_index()
    return t, equity_by_exit


def year_table(t, equity_by_exit, compounding):
    t = t.copy()
    t["year"] = t["exit_date"].dt.year
    out = {}
    equity = C0
    for y in range(2022, 2027):
        g = t[t["year"] == y]
        n = len(g)
        gross_notional = float((g["notional"] * 2).sum())   # round-trip turnover
        net_pnl = float(g["pnl"].sum())
        if compounding:
            year_start_equity = equity
            ret_pct = 100.0 * net_pnl / year_start_equity if year_start_equity else None
            equity = year_start_equity + net_pnl
            year_end_equity = equity
        else:
            ret_pct = 100.0 * net_pnl / C0
            year_end_equity = None
        out[str(y)] = {
            "trades": n, "gross_notional_traded": round(gross_notional),
            "net_pnl": round(net_pnl), "return_pct": round(ret_pct, 3) if ret_pct is not None else None,
            "year_end_equity": round(year_end_equity) if year_end_equity is not None else None,
        }
    return out


def cagr(t, equity_by_exit, c0):
    """Actual date span capital was deployed: first ENTRY to last EXIT."""
    if len(equity_by_exit) < 1:
        return None
    d0 = t["entry_date"].min()
    d1 = t["exit_date"].max()
    years = (d1 - d0).days / 365.25
    if years <= 0:
        return None
    end = equity_by_exit.iloc[-1]
    return float((end / c0) ** (1 / years) - 1) * 100.0, str(d0.date()), str(d1.date())


def lot_reality(t):
    lot_qty = t["entry_px"].apply(lot_size)
    lot_notional = lot_qty * t["entry_px"]
    return lot_notional


def main():
    trades, calendar = build_f4_trades()
    verify_against_report(trades)

    results = {}
    lot_notional_series = None
    for mode, compounding in (("non_compounding", False), ("compounding", True)):
        t, equity_by_exit = portfolio_sim(trades, compounding)
        if lot_notional_series is None:
            lot_notional_series = lot_reality(t)
        yt = year_table(t, equity_by_exit, compounding)

        conc = concurrent_notional_stats(t, "notional", calendar)
        dd = max_drawdown(equity_by_exit, C0)
        total_pnl = float(t["pnl"].sum())
        cagr_val = cagr(t, equity_by_exit, C0) if compounding else None
        under_lot_frac = float((t["notional"] < lot_notional_series).mean())

        results[mode] = {
            "per_year": yt,
            "total_pnl": round(total_pnl),
            "final_equity": round(C0 + total_pnl) if not compounding else round(equity_by_exit.iloc[-1]),
            "max_drawdown_rs": round(dd),
            "max_drawdown_pct_of_C0": round(100 * dd / C0, 3),
            "peak_concurrent_open_notional_rs": round(conc["peak"]),
            "peak_concurrent_open_notional_x_capital": round(conc["peak"] / C0, 2),
            "median_concurrent_open_notional_rs": round(conc["median"]),
            "p95_concurrent_open_notional_rs": round(conc["p95"]),
            "peak_margin_required_rs_at_25pct": round(conc["peak"] * FUTURES_MARGIN_PCT),
            "peak_margin_pct_of_C0": round(100 * conc["peak"] * FUTURES_MARGIN_PCT / C0, 2),
            "frac_trades_notional_below_one_lot": round(under_lot_frac, 4),
        }
        if compounding:
            cagr_pct, d0, d1 = cagr_val
            results[mode]["cagr_pct"] = round(cagr_pct, 3)
            results[mode]["cagr_span"] = [d0, d1]
        else:
            results[mode]["notional_per_trade_rs"] = round(t["notional"].iloc[0])
            results[mode]["risk_amount_per_trade_rs"] = round(t["risk_amount"].iloc[0])

    lot_stats = {
        "median_lot_notional_rs": round(float(lot_notional_series.median())),
        "min_lot_notional_rs": round(float(lot_notional_series.min())),
        "max_lot_notional_rs": round(float(lot_notional_series.max())),
        "non_compounding_notional_per_trade_rs": round(C0 * RISK_PCT / F4_STOP_FRAC),
    }

    spec_block = {
        "arm": "F4_refined_alt",
        "arm_desc": base.ARMS["F4_refined_alt"]["desc"],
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
                          "day-loop); no cross-symbol position cap",
        "universe": "liquid50 (backtest/results/liquid_universe.json, first 50)",
        "costs_route": "engine.costs.futures_rt roundtrip: brokerage min(Rs20, 0.03%)/order "
                        "each side + STT 0.02% sell-side + exch txn 0.00173% both sides + "
                        "SEBI fee 0.0001% both sides + stamp 0.002% buy-side + GST 18% on "
                        "(brokerage+txn+sebi); 3bp/side slip additionally applied to fill price",
        "stop_type_confirmed": "FIXED -5% percent stop (stype='pct', sval=5.0 in ARMS dict) -- "
                                "NOT ATR-based. (F3, the other refined arm, uses a 2xATR stop; "
                                "F4 does not.)",
    }

    out = {
        "generated_from": "backtest/mr_rsi2_final_bt.py ARMS['F4_refined_alt'], "
                           "backtest/results/mr_rsi2_final_report.json",
        "spec": spec_block,
        "capital_C0_rs": C0,
        "risk_pct_per_trade": RISK_PCT,
        "futures_margin_pct_assumed": FUTURES_MARGIN_PCT,
        "sizing_formula": "notional_i = risk_amount_i / stop_dist_i; stop_dist_i is a FIXED "
                           "0.05 (5%) for every F4 trade (fixed-pct stop, not ATR) so "
                           "notional_i reduces to risk_amount_i / 0.05 for every trade -- "
                           "constant Rs 10,00,000 in non-compounding mode.",
        "verification": "trade list reproduced report's F4 IS n=171 WR=79.5% +95.49bps and "
                         "OOS n=71 WR=73.2% +50.54bps exactly before this sim ran (see console log)",
        "assumptions": [
            "net_return_i (net_bps/1e4, cost-and-slip-inclusive) computed by mr_rsi2_final_bt.py "
            "at its fixed Rs1L backtest notional is applied UNCHANGED to the portfolio's "
            "much larger position sizes (per-notional / percent-return re-scaling). This is "
            "very slightly optimistic at large notional: the futures brokerage leg is "
            "min(Rs20, 0.03%*value) per order, which is CAPPED (charged less than 0.03%) at "
            "Rs1L notional but NOT capped at the portfolio's actual Rs several-lakh-to-crore "
            "position sizes -- true costs at full size are marginally higher than what's "
            "embedded in net_return_i. Not re-simulated per the task's explicit instruction "
            "to keep net_return_i as-is ('per-notional, Rs-neutral').",
            "Gap-through losses on the -5% stop can exceed the planned 5% risk in a single "
            "trade (kept, per instructions) -- this is a real portfolio risk, not a sizing bug.",
            "Per-year bucketing uses EXIT date's calendar year (same convention as "
            "engine/metrics.py's per_year table in the base report), not entry date.",
            "Compounding same-day convention: on any date with both an exit and a new entry, "
            "the exit's P&L is realized into equity BEFORE that day's entries are sized. "
            "No trade both enters and exits on the same day (engine structurally forbids it "
            "-- earliest exit check is entry_day+1), so this only affects cross-symbol "
            "same-day collisions, not any single trade's own math.",
            "No position cap and no margin-driven trade skipping -- every signal that fills "
            "in the base F4 run is taken at full computed size regardless of concurrent "
            "exposure or available margin (task explicitly asked for exposure stats 'reported "
            "honestly' instead of a cap).",
            "lot_size() is engine/options.py's OPTIONS lot-notional approximation "
            "(~Rs17.5L notional/lot, rounded to nearest 25), reused here per the task's "
            "explicit instruction ('engine lot_size() approx is fine') as a stand-in for "
            "typical liquid-50 stock-FUTURES lot notional -- there is no historical futures "
            "lot-size table in the archive either.",
            "CAGR computed over the actual trade date span (first entry to last exit), not "
            "the full 2022-2026 calendar window.",
            "Concurrent-open-notional median/p90/p95 are computed over the FULL liquid-50 "
            "trading calendar (zero-exposure days included), same basis as the base report's "
            "S4 concurrency_stats -- confirmed the peak matches S4 exactly (13 concurrent "
            "positions x Rs10L flat notional = Rs1.3Cr in non-compounding mode).",
        ],
        "results": results,
        "lot_size_reality": lot_stats,
    }

    out_json = RESULTS_DIR / "mr_rsi2_f4_portfolio_50L.json"
    out_json.write_text(json.dumps(out, indent=1, default=str))
    print(f"saved {out_json}")

    write_markdown(out, RESULTS_DIR / "mr_rsi2_f4_portfolio_50L.md")
    print(f"saved {RESULTS_DIR / 'mr_rsi2_f4_portfolio_50L.md'}")

    return out


def write_markdown(out, path):
    L = []
    L.append("# F4 portfolio replay — Rs 50,00,000 capital, 1% risk/trade\n")
    L.append(f"Source: `backtest/mr_rsi2_final_bt.py` ARMS['F4_refined_alt'], "
             f"`backtest/results/mr_rsi2_final_report.json`.\n")
    L.append("## Spec\n")
    for k, v in out["spec"].items():
        L.append(f"- **{k}**: {v}")
    L.append("")
    L.append(f"Sizing: `{out['sizing_formula']}`\n")
    L.append(f"Verification: {out['verification']}\n")

    for mode in ("non_compounding", "compounding"):
        r = out["results"][mode]
        L.append(f"## {mode.replace('_', '-').title()}\n")
        L.append("| Year | Trades | Gross notional traded (Rs) | Net P&L (Rs) | Return % | Year-end equity (Rs) |")
        L.append("|---|---|---|---|---|---|")
        for y, row in r["per_year"].items():
            eq = row["year_end_equity"] if row["year_end_equity"] is not None else "-"
            L.append(f"| {y} | {row['trades']} | {row['gross_notional_traded']:,} | "
                      f"{row['net_pnl']:,} | {row['return_pct']} | {eq if eq=='-' else f'{eq:,}'} |")
        L.append("")
        L.append(f"- Total P&L: Rs {r['total_pnl']:,}")
        L.append(f"- Final equity: Rs {r['final_equity']:,}")
        if "cagr_pct" in r:
            L.append(f"- CAGR: {r['cagr_pct']}% (span {r['cagr_span'][0]} to {r['cagr_span'][1]})")
        L.append(f"- Max drawdown: Rs {r['max_drawdown_rs']:,} ({r['max_drawdown_pct_of_C0']}% of C0)")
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
            L.append(f"- Notional per trade (constant): Rs {r['notional_per_trade_rs']:,} "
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
