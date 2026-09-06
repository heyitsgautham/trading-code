"""I16 Family A -- cash-intraday cross-sectional residual reversal, IS ONLY.

Executes docs/PREREG-I16.md Family A exactly as written: nothing more,
nothing less. See that document for the full mechanism claim, the grid,
the falsifiable predictions (P1/P2/P3), and the s7 selection gate. This
script does not touch Family B and does not read OOS (rows >= 2025-01-01
are filtered out at load time and asserted absent throughout).

Mechanism (PREREG s4, Family A): at formation time T1 (11:15 or 12:15),
compute each stock's residual return against its own NIFTY-beta-implied
move since the previous close. Rank cross-sectionally. Long the bottom
decile (moved down more than beta explains -- expect reversion up), short
the top decile for LS cells (moved up more than beta explains -- expect
reversion down). Exit everything at 15:15 the same day. 8 cells:
T1 {11:15,12:15} x book {LS,LONLY} x delivery-conditioner {off,on}.

Costing: i6_costs.slip_bps(pit_rank, price, TIERS_CASH) per side, plus
engine.costs.intraday_equity_fill(value, is_buy) charged on both the
entry and exit fill, at the house Rs1,00,000 notional convention (PREREG
s4's "Costing convention" bullet -- real-size effects are out of scope
for the IS gate).

    python3.11 i16_famA_bt.py            # run everything, write JSON + md
    python3.11 i16_famA_bt.py --check    # self-check only, no full run
"""
import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import i6_costs as ic  # noqa: E402
from engine.costs import intraday_equity_fill  # noqa: E402

DATA = HERE / "data"
RESULTS = HERE / "results"
OUT_JSON = RESULTS / "i16_famA_is.json"
OUT_MD = RESULTS / "i16_famA_is.md"

NOTIONAL = 100_000.0
IS_CUTOFF = pd.Timestamp("2025-01-01")  # ABSOLUTE RULE: date >= this is forbidden
T1S = ["1115", "1215"]
IS_YEARS = [2022, 2023, 2024]

# statutory round-trip fee at Rs1L, split so direction cannot matter (buy-fee +
# sell-fee either way -- only the STT sell leg differs and it is charged once
# regardless of which leg is the "sell")
_COST_LONG = intraday_equity_fill(NOTIONAL, True) + intraday_equity_fill(NOTIONAL, False)
_COST_SHORT = intraday_equity_fill(NOTIONAL, False) + intraday_equity_fill(NOTIONAL, True)


# ------------------------------------------------------------------ load ---
def load_frame():
    """Eq panel joined to the NIFTY companion, IS-only, with e_i for both T1s
    and the lagged cross-sectional delivery percentile already attached."""
    eq = pd.read_parquet(DATA / "eq_panel.parquet")
    eq["date"] = pd.to_datetime(eq["date"])
    eq = eq[eq["date"] < IS_CUTOFF].copy()
    assert eq["date"].max() < IS_CUTOFF, "IS filter failed"

    nifty = pd.read_parquet(DATA.parent / "data" / "nifty_panel.parquet")
    nifty["date"] = pd.to_datetime(nifty["date"])
    nifty = nifty[nifty["date"] < IS_CUTOFF].copy()
    nsmall = nifty[["date", "prev_close", "px_1115", "px_1215"]].rename(columns={
        "prev_close": "nifty_prev_close", "px_1115": "nifty_px_1115", "px_1215": "nifty_px_1215"})
    eq = eq.merge(nsmall, on="date", how="left")

    # ponytail: F&O-ban exclusion, both families per PREREG s4 -- the panel's
    # `banned` column IS that flag (i16_panel._attach_deliv_and_ban), so this
    # is just counting it, not computing anything new.
    n_banned_is = int(eq["banned"].sum())

    eq = eq.sort_values(["sym", "date"]).reset_index(drop=True)
    # deliv_per on day D is NOT knowable intraday on D (NSE publishes it after
    # D's close, see i16_panel.py header) -- a Family A decision at 11:15/12:15
    # on D can only see D-1's value. This is the plumbing fix the parent task
    # specified in place of the 41%-NaN deliv_pct60 column: a fresh, tight
    # (~3% NaN) lagged-then-cross-sectionally-ranked percentile.
    eq["deliv_lag1"] = eq.groupby("sym")["deliv_per"].shift(1)

    for t1 in T1S:
        eq[f"e_{t1}"] = (np.log(eq[f"px_{t1}"] / eq["prev_close"])
                          - eq["beta60"] * np.log(eq[f"nifty_px_{t1}"] / eq["nifty_prev_close"]))
        elig = (
            (eq["pit_rank"] < 100) & (~eq["banned"])
            & eq["prev_close"].notna() & eq[f"px_{t1}"].notna() & eq["px_1515"].notna()
            & eq["beta60"].notna() & eq[f"nifty_px_{t1}"].notna() & eq["nifty_prev_close"].notna()
            & eq[f"e_{t1}"].notna()
        )
        eq[f"elig_{t1}"] = elig
        dpct = pd.Series(np.nan, index=eq.index)
        dpct.loc[elig] = eq.loc[elig].groupby("date")["deliv_lag1"].rank(pct=True)
        eq[f"delivpct_{t1}"] = dpct

    return eq, n_banned_is


# ---------------------------------------------------------------- costing --
def cost_legs(df, entry_col, exit_col, d):
    """Vectorised-ish per-leg costing. Returns a DataFrame aligned to df's
    index with raw_gross_bps (no slip, no cost -- the s6 diagnostic),
    gross_bps (post-slip, pre-statutory -- house convention for "gross"),
    net_bps (post-slip, post-statutory -- the s7 gate figure)."""
    raw_entry = df[entry_col].to_numpy(float)
    raw_exit = df[exit_col].to_numpy(float)
    rank = df["pit_rank"].to_numpy(int)
    d = np.asarray(d, dtype=float)

    # ponytail: i6_costs.slip_bps has no vectorised form (a 6-tier `next()`
    # scan over TIERS_CASH) -- called per leg, per side, reusing it verbatim
    # rather than re-deriving the tier logic, on a frame small enough
    # (tens of thousands of legs) that the python-level loop costs seconds,
    # not minutes.
    slip_entry = np.array([ic.slip_bps(r, p, ic.TIERS_CASH) for r, p in zip(rank, raw_entry)])
    slip_exit = np.array([ic.slip_bps(r, p, ic.TIERS_CASH) for r, p in zip(rank, raw_exit)])

    entry_fill = raw_entry * (1 + d * slip_entry / 1e4)
    exit_fill = raw_exit * (1 - d * slip_exit / 1e4)
    qty = NOTIONAL / entry_fill
    gross = d * (exit_fill - entry_fill) * qty
    gross_bps = gross / NOTIONAL * 1e4

    cost = np.where(d > 0, _COST_LONG, _COST_SHORT)
    net_bps = (gross - cost) / NOTIONAL * 1e4

    raw_gross_bps = d * (raw_exit - raw_entry) / raw_entry * 1e4

    return pd.DataFrame({
        "gross_bps": gross_bps, "net_bps": net_bps, "raw_gross_bps": raw_gross_bps,
    }, index=df.index)


def build_legs(eq, t1, delivery_on):
    """One call -> (long_legs, short_legs) for a given (T1, delivery) combo.
    `book` (LS vs LONLY) does not change candidate selection, only which of
    these two frames end up in the P&L stream, so it is not an axis here."""
    pool = eq[eq[f"elig_{t1}"]]
    if delivery_on:
        pool = pool[pool[f"delivpct_{t1}"] <= 0.5]
    rnk = pool.groupby("date")[f"e_{t1}"].rank(pct=True)
    long_df = pool[rnk <= 0.10].copy()
    short_df = pool[rnk > 0.90].copy()

    long_df = long_df.join(cost_legs(long_df, f"px_{t1}", "px_1515", 1.0))
    long_df["dir"] = 1
    short_df = short_df.join(cost_legs(short_df, f"px_{t1}", "px_1515", -1.0))
    short_df["dir"] = -1

    keep = ["sym", "date", f"ts_{t1}", "ts_1515", "dir",
            "gross_bps", "net_bps", "raw_gross_bps"]
    return long_df[keep], short_df[keep]


# --------------------------------------------------------------- overlaps --
def count_overlaps(legs):
    """Per PREREG s7.5: report this regardless. Family A holds are opened
    and closed the SAME calendar day (T1 -> 15:15), and at most one leg per
    (sym, date) exists in any single cell's candidate pool by construction
    (a symbol is either in the day's long decile, short decile, or neither),
    so no two legs for the same symbol can occupy overlapping time windows
    across different days. This function checks that claim on the actual
    trade stream rather than asserting it from the construction alone."""
    entry_col = [c for c in legs.columns if c.startswith("ts_") and c != "ts_1515"][0]
    n = 0
    for _, g in legs.sort_values(entry_col).groupby("sym"):
        prev_exit = None
        for _, row in g.iterrows():
            if prev_exit is not None and row[entry_col] < prev_exit:
                n += 1
            prev_exit = row["ts_1515"]
    return n


# ---------------------------------------------------------------- stats ----
def tstat(x):
    x = np.asarray(x, dtype=float)
    n = len(x)
    if n < 2:
        return n, float("nan"), float("nan")
    m, sd = x.mean(), x.std(ddof=1)
    t = m / (sd / math.sqrt(n)) if sd > 0 else float("nan")
    return n, m, t


def per_year_positive(legs, years=IS_YEARS):
    out = {}
    for y in years:
        sub = legs[legs["date"].dt.year == y]["net_bps"]
        out[y] = (len(sub), float(sub.mean()) if len(sub) else float("nan"))
    return out


def drop_top10(legs):
    contrib = legs.groupby("sym")["net_bps"].sum().sort_values(ascending=False)
    top10 = set(contrib.index[:10])
    kept = legs[~legs["sym"].isin(top10)]
    n, m, t = tstat(kept["net_bps"])
    return list(top10), n, m, t


# ---------------------------------------------------------------- cells ----
def cell_stats(legs, is_ls):
    n, gmean, gt = tstat(legs["gross_bps"])
    _, nmean, nt = tstat(legs["net_bps"])
    n0, zmean, zt = tstat(legs["raw_gross_bps"])
    yrs = per_year_positive(legs)
    top10, n_d, m_d, t_d = drop_top10(legs)
    overlaps = count_overlaps(legs)
    out = {
        "n": n, "gross_bps": gmean, "net_bps": nmean, "t": nt,
        "years": yrs, "drop_top10": {"n": n_d, "net_bps": m_d, "t": t_d, "symbols": top10},
        "overlaps": overlaps,
        "zero_cost": {"n": n0, "bps": zmean, "t": zt},
    }
    if is_ls:
        long_legs = legs[legs["dir"] == 1]
        short_legs = legs[legs["dir"] == -1]
        gl = float(long_legs["gross_bps"].mean())
        gs = float(short_legs["gross_bps"].mean())
        nl = float(long_legs["net_bps"].mean())
        ns = float(short_legs["net_bps"].mean())
        out["gross_spread"] = gl + gs   # (r_long - r_short); short leg's own
        out["net_spread"] = nl + ns     # gross/net_bps is already d=-1-signed
        out["n_long"], out["n_short"] = len(long_legs), len(short_legs)
    return out


def gate_eligible(stats):
    net_pos = stats["net_bps"] > 0
    t_ok = stats["t"] >= 3.0
    years_ok = all(v[1] > 0 for v in stats["years"].values() if v[0] > 0) \
        and all(v[0] > 0 for v in stats["years"].values())
    drop_ok = stats["drop_top10"]["net_bps"] > 0
    return {"net>0": net_pos, "t>=3": t_ok, "all3yrs+": years_ok, "drop10+": drop_ok,
            "ELIGIBLE": net_pos and t_ok and years_ok and drop_ok}


# ------------------------------------------------------------------- P1/P2 --
def extremity_table(eq):
    """PREREG P1/P2. Delivery-off, N=100 pool -- the raw mechanism, not any
    grid cell. Contrarian trade (direction = -sign(e_i)) on the top 5/10/20%
    of |e_i| each day, gross bps (post-slip, pre-statutory)."""
    table = {}
    for t1 in T1S:
        pool = eq[eq[f"elig_{t1}"]].copy()
        pool["abs_rank_pct"] = pool.groupby("date")[f"e_{t1}"].transform(
            lambda s: s.abs().rank(pct=True))
        table[t1] = {}
        for frac in (0.05, 0.10, 0.20):
            b = pool[pool["abs_rank_pct"] > (1 - frac)].copy()
            d = -np.sign(b[f"e_{t1}"])
            b = b.join(cost_legs(b, f"px_{t1}", "px_1515", d))
            n, m, t = tstat(b["gross_bps"])
            table[t1][frac] = {"n": n, "gross_bps": m, "t": t}
    return table


# --------------------------------------------------------------- self-check --
def selfcheck(eq):
    checks = []
    c = _COST_LONG
    assert abs(c / NOTIONAL * 1e4 - 7.0645) < 0.01, f"cost repro failed: {c/NOTIONAL*1e4:.4f}"
    assert abs(_COST_SHORT - _COST_LONG) < 1e-9, "direction should not change round-trip statutory cost"
    checks.append(f"PASS intraday_equity_fill round trip @ Rs1L = {c/NOTIONAL*1e4:.4f} bps (~7.06 expected)")

    assert eq["date"].max() < IS_CUTOFF, "row past 2024-12-31 in the frame"
    checks.append(f"PASS max date in frame = {eq['date'].max().date()} (< 2025-01-01)")

    assert ic.slip_bps(0, 1000.0, ic.TIERS_CASH) == 5.0
    assert ic.slip_bps(99, 1000.0, ic.TIERS_CASH) == 12.0
    checks.append("PASS TIERS_CASH tier boundaries (rank0=5bp, rank99=12bp)")

    print("=== self-check ===")
    for line in checks:
        print(" ", line)
    print("all self-checks passed\n")


# -------------------------------------------------------------------- main --
def run():
    eq, n_banned_is = load_frame()
    selfcheck(eq)

    cells = {}
    for t1 in T1S:
        long_off, short_off = build_legs(eq, t1, delivery_on=False)
        long_on, short_on = build_legs(eq, t1, delivery_on=True)
        combos = {
            "off": (long_off, short_off),
            "on": (long_on, short_on),
        }
        for dtag, (long_legs, short_legs) in combos.items():
            key_lonly = f"T1={t1}|book=LONLY|deliv={dtag}"
            key_ls = f"T1={t1}|book=LS|deliv={dtag}"
            cells[key_lonly] = cell_stats(long_legs.assign(dir=1), is_ls=False)
            ls_legs = pd.concat([long_legs, short_legs], ignore_index=False)
            cells[key_ls] = cell_stats(ls_legs, is_ls=True)
            assert cells[key_lonly]["overlaps"] == 0, f"{key_lonly}: same-day-hold claim violated"
            assert cells[key_ls]["overlaps"] == 0, f"{key_ls}: same-day-hold claim violated"

    gate = {k: gate_eligible(v) for k, v in cells.items()}
    eligible_cells = [k for k, v in gate.items() if v["ELIGIBLE"]]
    winner = None
    if eligible_cells:
        winner = max(eligible_cells, key=lambda k: (cells[k]["t"], cells[k]["net_bps"]))

    p1p2 = extremity_table(eq)
    ls_cells = {k: v for k, v in cells.items() if "book=LS" in k}
    best_ls_spread_cell = max(ls_cells, key=lambda k: ls_cells[k]["gross_spread"])
    p3_value = ls_cells[best_ls_spread_cell]["gross_spread"]
    p3_pass = p3_value >= 40.0

    p1_pass = {}
    for t1 in T1S:
        vals = [p1p2[t1][f][ "gross_bps"] for f in (0.05, 0.10, 0.20)]
        p1_pass[t1] = vals[0] > vals[1] > vals[2]
    p2_pass = all(
        p1p2["1215"][f]["gross_bps"] < p1p2["1115"][f]["gross_bps"]
        for f in (0.05, 0.10, 0.20)
    )

    # PREREG s7: "P1 and P3 for Family A" -- P2 is reported (task item 3) but
    # is NOT one of the two gating predictions named in s7, so it does not
    # enter family_gate_passed. "P1 holds" is read conservatively here as
    # monotone at BOTH formation times (s6 states the prediction once, for
    # the family, not per-T1; requiring both is the stricter reading).
    family_gate_passed = bool(eligible_cells) and all(p1_pass.values()) and p3_pass

    out = {
        "meta": {
            "is_cutoff": str(IS_CUTOFF.date()),
            "n_banned_rows_is": n_banned_is,
            "notional": NOTIONAL,
            "cost_route": "intraday_equity_fill",
            "slip_tiers": "TIERS_CASH",
        },
        "cells": cells,
        "gate": gate,
        "eligible_cells": eligible_cells,
        "winner": winner,
        "P1_extremity_table": p1p2,
        "P1_monotone_per_T1": p1_pass,
        "P2_1215_lt_1115": p2_pass,
        "P3_best_LS_gross_spread": {"cell": best_ls_spread_cell, "value": p3_value, "pass_ge_40bps": p3_pass},
        "family_A_IS_gate_passed": family_gate_passed,
    }

    RESULTS.mkdir(exist_ok=True)
    OUT_JSON.write_text(json.dumps(out, indent=2, default=str))
    print(f"wrote {OUT_JSON}")

    md = render_markdown(out)
    OUT_MD.write_text(md)
    print(f"wrote {OUT_MD}")
    return out, md


def render_markdown(out):
    lines = []
    a = lines.append
    p3 = out["P3_best_LS_gross_spread"]
    a("# I16 Family A -- IS-only cross-sectional reversal (2026-08-23)")
    a("")
    a(f"**P3 (kill-switch): best LS cell gross spread = {p3['value']:.1f} bps "
      f"({p3['cell']}). Threshold: >=40 bps.**")
    a(f"**Verdict: {'ARITHMETIC PASS' if p3['pass_ge_40bps'] else 'DEAD ON ARITHMETIC'} "
      f"-- Family A {'clears' if p3['pass_ge_40bps'] else 'does not clear'} two legs of cash cost on its best cell.**")
    a("")
    a("## Cell results (IS 2022-2024, N=100 PIT universe, cash-intraday costing)")
    a("")
    a("| cell | n | gross bps/leg | net bps/leg | t | gross spread | net spread |")
    a("|---|---:|---:|---:|---:|---:|---:|")
    for k, v in out["cells"].items():
        gs = f"{v['gross_spread']:.1f}" if "gross_spread" in v else "-"
        ns = f"{v['net_spread']:.1f}" if "net_spread" in v else "-"
        a(f"| {k} | {v['n']} | {v['gross_bps']:.2f} | {v['net_bps']:.2f} | {v['t']:.2f} | {gs} | {ns} |")
    a("")
    a("## P1 -- gross reversal by extremity of |e_i| (delivery off, N=100)")
    a("")
    a("| bucket | T1=11:15 n | T1=11:15 gross bps | T1=12:15 n | T1=12:15 gross bps |")
    a("|---|---:|---:|---:|---:|")
    for f in (0.05, 0.10, 0.20):
        r1, r2 = out["P1_extremity_table"]["1115"][f], out["P1_extremity_table"]["1215"][f]
        a(f"| top {int(f*100)}% | {r1['n']} | {r1['gross_bps']:.2f} | {r2['n']} | {r2['gross_bps']:.2f} |")
    a("")
    a(f"Monotone (5%>10%>20%): 11:15={out['P1_monotone_per_T1']['1115']}, "
      f"12:15={out['P1_monotone_per_T1']['1215']}.")
    a("")
    a("## P2 -- 12:15 vs 11:15")
    a(f"12:15 gross reversal smaller than 11:15's at all three bucket sizes: {out['P2_1215_lt_1115']}.")
    a("")
    a("## s7 eligibility gate")
    a("")
    a("| cell | net>0 | t>=3 | all3yrs+ | drop10+ | ELIGIBLE |")
    a("|---|---|---|---|---|---|")
    for k, g in out["gate"].items():
        a(f"| {k} | {g['net>0']} | {g['t>=3']} | {g['all3yrs+']} | {g['drop10+']} | {g['ELIGIBLE']} |")
    a("")
    a(f"Eligible cells: {out['eligible_cells'] or 'NONE'}. "
      f"Tie-break winner: {out['winner'] or 'N/A'}.")
    a(f"**Family A IS gate: {'PASSED' if out['family_A_IS_gate_passed'] else 'REJECTED AT THE IS GATE'}** "
      f"(>=1 eligible cell AND P1 (both T1) AND P3; P2 reported per task item 3, not a s7 gating "
      f"condition).")
    a("")
    a("## Overlap")
    max_ov = max(v["overlaps"] for v in out["cells"].values())
    a(f"Family A holds are intra-session (T1 -> 15:15, same calendar day) and non-overlapping "
      f"across days by construction. Measured count_overlaps() across all 8 cells: max={max_ov}. "
      f"No overlap adjustment applies.")
    a("")
    a("## Diagnostic (NOT part of the gate): zero-cost, zero-slippage")
    a("")
    a("| cell | n | bps (zero cost/slip) | t |")
    a("|---|---:|---:|---:|")
    for k, v in out["cells"].items():
        z = v["zero_cost"]
        a(f"| {k} | {z['n']} | {z['bps']:.2f} | {z['t']:.2f} |")
    a("")
    any_zero_pos = any(v["zero_cost"]["bps"] > 0 for v in out["cells"].values())
    any_net_pos = any(v["net_bps"] > 0 for v in out["cells"].values())
    any_zero_sig_neg = any(v["zero_cost"]["bps"] < 0 and abs(v["zero_cost"]["t"]) >= 2
                            for v in out["cells"].values())
    if any_zero_pos and not any_net_pos:
        a("Verdict: **real effect, unpayable** -- gross reversal exists before costs but "
          "no cell nets positive after slippage + statutory cost.")
    elif any_zero_pos:
        a("Verdict: a positive zero-cost effect exists, and at least one cell also nets positive.")
    elif any_zero_sig_neg:
        a("Verdict: **opposite effect, not merely absent** -- even at zero cost and zero "
          "slippage, every cell is negative and several are significant (|t|>=2). PREREG "
          "hypothesised reversal (mean-reversion); the panel shows intraday CONTINUATION "
          "instead -- names that already ran idiosyncratically hard by T1 keep running the "
          "same direction into 15:15, and the magnitude scales with |e_i| (see P1). This is a "
          "sharper falsification than 'no signal': the mechanism claim is wrong in direction, "
          "not just too small to pay for.")
    else:
        a("Verdict: **no effect** -- the reversal is not positive even before any cost or slippage.")
    a("")
    a(f"F&O-ban rows excluded (IS): {out['meta']['n_banned_rows_is']}.")
    return "\n".join(lines)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="self-check only, no full run")
    args = ap.parse_args()
    if args.check:
        eq, _ = load_frame()
        selfcheck(eq)
    else:
        run()
