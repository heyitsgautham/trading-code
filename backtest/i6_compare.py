"""I2/I4/I5 re-measured under I6's honest treatment, for one comparison table.

Read-only re-measurement of three ALREADY-PUBLISHED arms (I2/I4/I5) -- no
signal tuning, no new selection. Registry numbers for I2/I4/I5 were computed
with (a) a full-period ("static") liquidity ranking that leaks the future and
(b) a flat 3bp/side slippage assumption. This script re-costs their existing
all-210 trade dumps with the SAME treatment I6 uses:

  1. point-in-time universe          i6_costs.pit_ranks()
  2. liquidity-tiered futures slip   i6_costs.TIERS (reprice() backs out the
                                      dump's embedded 3bp and re-applies)
  3. portfolio sim at actual size    i6_alloc.simulate()/metrics()

Two universe widths are computed for each strategy so the "filter" effect and
the "universe width" effect are separable:
  - native width  (their registry definition): PIT top-50
  - I6's width:                                 PIT top-160

Before any re-costing, each source is checked against its OLD-treatment
published figure (static top-50, flat 3bp) as a sanity gate on the trade set
itself.

    python3.11 i6_compare.py

Writes backtest/results/i6_compare_i2i4i5.json.
"""
import gzip
import json
import os
import sys
from collections import defaultdict

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from i6_costs import static_ranks, pit_ranks, reprice, TIERS, TIERS_CASH   # noqa: E402
from i6_alloc import (build_calibration, split_df, simulate, metrics,      # noqa: E402
                       find_dd_match_risk, CAPITAL, RISK_PCT)
from smc_bt import stats, split, OOS_START                                 # noqa: E402

RESULTS_DIR = os.path.join(HERE, "results")
OUT_PATH = os.path.join(RESULTS_DIR, "i6_compare_i2i4i5.json")

YEARS = ["2022", "2023", "2024", "2025", "2026"]
I6_WIDTH = 160
DD_TARGET_PCT = 7.5

# Old-treatment published figures being reproduced (registry / task brief).
STRATS = {
    "I2": dict(src="results/ict_i2_conf_all210_w8_trades.json.gz", arm="baseline",
               native_width=50, is_n=509, is_net=31.6, oos_n=234, oos_net=32.6),
    "I4": dict(src="results/ict_i2_conf_all210_w8_trades.json.gz", arm="ifvg15_w8",
               native_width=50, is_n=252, is_net=34.7, oos_n=127, oos_net=53.1),
    "I5": dict(src="results/ict_3opt_trades_all210.json.gz", arm="C1dol_k5_d1.0+C2+C3",
               native_width=50, is_n=157, is_net=42.8, oos_n=84, oos_net=53.5),
}


# --------------------------------------------------------------------------
# loading helpers
# --------------------------------------------------------------------------
def resolve(p):
    return p if os.path.isabs(p) else os.path.join(HERE, p)


def load_arm(path, arm):
    d = json.load(gzip.open(resolve(path), "rt"))
    return d, list(d.keys())


def to_df(trades):
    """Mirrors i6_alloc.load(), minus the gzip read -- builds the same
    ent/ext datetime columns i6_alloc.simulate()/split_df() expect, from a
    trade list already in memory (post-reprice)."""
    df = pd.DataFrame(trades)
    df["ent"] = pd.to_datetime(df["entry_time"])
    df["ext"] = pd.to_datetime(df["exit_time"])
    return df.sort_values("ent").reset_index(drop=True)


def check_risk_pct(trades, name):
    missing = sum(1 for t in trades if "risk_pct" not in t)
    bad = sum(1 for t in trades if "risk_pct" in t and not (
        isinstance(t["risk_pct"], (int, float)) and t["risk_pct"] > 0
        and t["risk_pct"] == t["risk_pct"] and t["risk_pct"] < float("inf")))
    return dict(n=len(trades), missing=missing, non_finite_or_nonpositive=bad,
                ok=(missing == 0 and bad == 0))


# --------------------------------------------------------------------------
# A. old-treatment reproduction (sanity gate on the trade set)
# --------------------------------------------------------------------------
def repro_check(spec):
    raw, _ = load_arm(spec["src"], spec["arm"])
    trades = raw[spec["arm"]]
    ranks = static_ranks()
    # old treatment: static top-50 universe, flat 3bp/side (--tiers inf:3)
    kept, dropped = reprice(trades, ranks, base_bp=3.0, max_rank=50, tiers=[(10 ** 9, 3.0)])
    is_t, oos_t = split(kept)
    si, so = stats(is_t), stats(oos_t)

    def close(got, want, tol=0.10):
        return got is not None and abs(got - want) <= tol * abs(want)

    n_ok = si.get("n") == spec["is_n"] and so.get("n") == spec["oos_n"]
    net_ok = close(si.get("net_bps"), spec["is_net"]) and close(so.get("net_bps"), spec["oos_net"])
    return dict(
        passed=bool(n_ok and net_ok), n_exact_match=bool(n_ok), net_within_10pct=bool(net_ok),
        got=dict(is_n=si.get("n"), is_net_bps=si.get("net_bps"), is_tstat=si.get("tstat"),
                  oos_n=so.get("n"), oos_net_bps=so.get("net_bps"), oos_tstat=so.get("tstat")),
        expected=dict(is_n=spec["is_n"], is_net_bps=spec["is_net"],
                       oos_n=spec["oos_n"], oos_net_bps=spec["oos_net"]),
    )


# --------------------------------------------------------------------------
# B. trade-stream metrics under the honest treatment
# --------------------------------------------------------------------------
def drop_top_n_symbols(oos_trades, n):
    if not oos_trades:
        return dict(n=0, net_bps=None, tstat=None, dropped_syms=[])
    contrib = defaultdict(float)
    for t in oos_trades:
        contrib[t["sym"]] += t["net_bps"]
    top_syms = sorted(contrib, key=lambda s: -contrib[s])[:n]
    remaining = [t for t in oos_trades if t["sym"] not in set(top_syms)]
    st = stats(remaining)
    return dict(n=st.get("n", 0), net_bps=st.get("net_bps"), tstat=st.get("tstat"),
                dropped_syms=top_syms)


def trade_stream_metrics(trades, pit, width):
    honest, dropped = reprice(trades, pit, base_bp=3.0, max_rank=width, tiers=TIERS)
    cash, _ = reprice(trades, pit, base_bp=3.0, max_rank=width, tiers=TIERS_CASH)

    is_t, oos_t = split(honest)
    si, so = stats(is_t), stats(oos_t)
    _, oos_cash = split(cash)
    so_cash = stats(oos_cash)
    full_stats = stats(honest)

    per_year = {y: full_stats["per_year"].get(y, {}).get("net") for y in YEARS}
    all_pos = all(v is not None and v > 0 for v in per_year.values())

    return dict(
        n_kept=len(honest), n_dropped_by_universe=dropped,
        IS=dict(n=si.get("n"), net_bps=si.get("net_bps"), tstat=si.get("tstat")),
        OOS=dict(n=so.get("n"), net_bps=so.get("net_bps"), tstat=so.get("tstat")),
        per_year_net_bps=per_year, all_five_years_positive=all_pos,
        oos_drop_top3=drop_top_n_symbols(oos_t, 3),
        oos_drop_top10=drop_top_n_symbols(oos_t, 10),
        oos_cash_schedule=dict(n=so_cash.get("n"), net_bps=so_cash.get("net_bps"),
                                tstat=so_cash.get("tstat")),
        _honest_trades=honest,   # consumed by portfolio_metrics, stripped before dumping
    )


# --------------------------------------------------------------------------
# C. portfolio metrics, both sizing conventions, both splits
# --------------------------------------------------------------------------
def portfolio_metrics(honest_trades):
    df = to_df(honest_trades)
    calib = build_calibration(df)
    df_is = split_df(df, "IS").reset_index(drop=True)
    df_oos = split_df(df, "OOS").reset_index(drop=True)

    out = {}

    # (i) legacy convention: risk-parity off the stop, 2% risk (registry's own sizing)
    for split_name, dsplit in (("IS", df_is), ("OOS", df_oos)):
        res = simulate(dsplit, sizing="risk", sizing_param=None, rank="fcfs", rank_expr=None,
                        capital=CAPITAL, risk=RISK_PCT, compound=True,
                        per_sym_cap=1.0, gross_cap=4.0, calib=None)
        out[("legacy", split_name)] = dict(metrics(res, CAPITAL), risk_used=RISK_PCT)

    # (ii) I6 convention: equal notional, risk% dd-matched on IS to 7.5%, held for OOS
    sim_kw = dict(sizing="equal", sizing_param=None, rank="fcfs", rank_expr=None,
                  per_sym_cap=1.0, gross_cap=4.0, sym_window_cap=None, sym_window_days=None,
                  max_concurrent=None, calib=calib)
    risk_used = find_dd_match_risk(df_is, DD_TARGET_PCT, dict(sim_kw, compound=True),
                                    capital=CAPITAL)
    for split_name, dsplit in (("IS", df_is), ("OOS", df_oos)):
        res = simulate(dsplit, risk=risk_used, capital=CAPITAL, compound=True, **sim_kw)
        out[("i6conv", split_name)] = dict(metrics(res, CAPITAL), risk_used=risk_used)

    return out


# --------------------------------------------------------------------------
# report assembly / printing
# --------------------------------------------------------------------------
def fmt(x, nd=1):
    return "-" if x is None else f"{x:.{nd}f}"


def main():
    print("=== I5 arm keys ===")
    _, i5_keys = load_arm(STRATS["I5"]["src"], STRATS["I5"]["arm"])
    print(f"  {STRATS['I5']['src']} keys: {i5_keys}")
    print(f"  used: {STRATS['I5']['arm']!r}")

    print("\n=== old-treatment reproduction (static top-50, flat 3bp/side) ===")
    repro = {}
    for name, spec in STRATS.items():
        r = repro_check(spec)
        repro[name] = r
        tag = "PASS" if r["passed"] else "FAIL"
        g, e = r["got"], r["expected"]
        print(f"  [{tag}] {name}  IS n={g['is_n']} (want {e['is_n']}) net={fmt(g['is_net_bps'])} "
              f"(want {e['is_net_bps']})  |  OOS n={g['oos_n']} (want {e['oos_n']}) "
              f"net={fmt(g['oos_net_bps'])} (want {e['oos_net_bps']})")
        if not r["passed"]:
            print(f"  *** {name} FAILED OLD-TREATMENT REPRODUCTION -- see JSON for detail ***")

    print("\n=== risk_pct availability ===")
    risk_pct_report = {}
    for name, spec in STRATS.items():
        raw, _ = load_arm(spec["src"], spec["arm"])
        chk = check_risk_pct(raw[spec["arm"]], name)
        risk_pct_report[name] = chk
        print(f"  {name}: n={chk['n']} missing={chk['missing']} bad={chk['non_finite_or_nonpositive']} "
              f"-> {'OK' if chk['ok'] else 'PROBLEM'}")

    print("\n=== computing honest-treatment trade streams + portfolio sims ===")
    pit = pit_ranks()
    results = {}
    for name, spec in STRATS.items():
        raw, _ = load_arm(spec["src"], spec["arm"])
        trades = raw[spec["arm"]]
        for width_label, width in (("native50", spec["native_width"]), ("PIT160", I6_WIDTH)):
            key = f"{name}|{width_label}"
            print(f"  {key} ...")
            ts = trade_stream_metrics(trades, pit, width)
            honest_trades = ts.pop("_honest_trades")
            pm = portfolio_metrics(honest_trades)
            results[key] = dict(strategy=name, width_label=width_label, width=width,
                                 trade_stream=ts, portfolio=pm)

    # ---------------- table A: trade-stream ----------------
    print("\n" + "=" * 100)
    print("TABLE A -- trade-stream metrics (honest treatment)")
    print("=" * 100)
    rows_a = []
    for key, r in results.items():
        ts = r["trade_stream"]
        rows_a.append(dict(
            strategy_width=key,
            IS_n=ts["IS"]["n"], IS_net_bps=ts["IS"]["net_bps"], IS_t=ts["IS"]["tstat"],
            OOS_n=ts["OOS"]["n"], OOS_net_bps=ts["OOS"]["net_bps"], OOS_t=ts["OOS"]["tstat"],
            y2022=ts["per_year_net_bps"]["2022"], y2023=ts["per_year_net_bps"]["2023"],
            y2024=ts["per_year_net_bps"]["2024"], y2025=ts["per_year_net_bps"]["2025"],
            y2026=ts["per_year_net_bps"]["2026"], all5_pos=ts["all_five_years_positive"],
            drop3_net=ts["oos_drop_top3"]["net_bps"], drop3_t=ts["oos_drop_top3"]["tstat"],
            drop10_net=ts["oos_drop_top10"]["net_bps"], drop10_t=ts["oos_drop_top10"]["tstat"],
            oos_cash_net=ts["oos_cash_schedule"]["net_bps"], oos_cash_t=ts["oos_cash_schedule"]["tstat"],
        ))
    dfa = pd.DataFrame(rows_a)
    pd.set_option("display.width", 240)
    print(dfa.to_string(index=False))

    # ---------------- table B: portfolio ----------------
    print("\n" + "=" * 100)
    print("TABLE B -- portfolio metrics, Rs50L")
    print("=" * 100)
    rows_b = []
    for key, r in results.items():
        for conv in ("legacy", "i6conv"):
            m_is = r["portfolio"][(conv, "IS")]
            m_oos = r["portfolio"][(conv, "OOS")]
            oos_ret_per_dd = (m_oos["ret_pct"] / abs(m_oos["max_dd_pct"])
                              if m_oos.get("max_dd_pct") else None)
            rows_b.append(dict(
                strategy_width=key, sizing=conv, risk_used=round(m_is.get("risk_used", 0), 4),
                IS_ret_pct=m_is["ret_pct"], IS_maxdd_pct=m_is["max_dd_pct"],
                IS_peak_notional_x=m_is["max_notional_x"], IS_worst_trade_pct=m_is["worst_trade_pct"],
                OOS_ret_pct=m_oos["ret_pct"], OOS_cagr_pct=m_oos["cagr_pct"],
                OOS_maxdd_pct=m_oos["max_dd_pct"], OOS_peak_notional_x=m_oos["max_notional_x"],
                OOS_worst_trade_pct=m_oos["worst_trade_pct"],
                OOS_ret_per_dd=round(oos_ret_per_dd, 2) if oos_ret_per_dd is not None else None,
            ))
    dfb = pd.DataFrame(rows_b)
    print(dfb.to_string(index=False))

    # ---------------- save JSON ----------------
    dump = dict(
        i5_arm_keys=i5_keys, i5_arm_used=STRATS["I5"]["arm"],
        old_treatment_reproduction=repro,
        risk_pct_availability=risk_pct_report,
        results={k: dict(strategy=v["strategy"], width_label=v["width_label"], width=v["width"],
                          trade_stream=v["trade_stream"],
                          portfolio={f"{c}|{s}": m for (c, s), m in v["portfolio"].items()})
                 for k, v in results.items()},
        table_a=rows_a, table_b=rows_b,
    )
    with open(OUT_PATH, "w") as f:
        json.dump(dump, f, indent=1, default=str)
    print(f"\n-> saved {OUT_PATH}")


if __name__ == "__main__":
    main()
