"""I20-d (I16-Family-B arm B4) -- THE SINGLE PRE-REGISTERED OOS READ.

Locked rule: docs/PREREG-I20-B4.md section 5 (locked 2026-08-24 BEFORE this
read). This script is the ONE programmatic pass over entries >= 2025-01-01
through data end. No interim windows, no parameter moves. A fail is a fail.

Pipeline parity: feature build, eligibility mask, selection and pricing below
are copied VERBATIM from backtest/i16_famB_bt.py (whose output reproduced
results/i16_famB_is.json byte-for-byte earlier this session), with only two
edits: the IS-boundary asserts are replaced by OOS-boundary asserts, and
price_trades/compute_stats gain additive optional outputs (tier override /
flat-slip override / WR / raw values) that default to the exact IS behaviour.
Before any OOS number is formed, a mandatory PARITY CHECK re-derives the stored
IS cell (B4/M=10/N=100) through this same code path and hard-fails on any
mismatch -- so what scored +5.02/t3.52 in-sample is provably what scores OOS.

Locked decision rule (docs/PREREG-I20-B4.md s5), evaluated on raw values:
  REGISTER-as-I20-d iff ALL hold:
    c1  OOS net mean > +8 bps/trade
    c2  per-trade t >= 2.0
    c3  liquid-50 subset net mean > 0 at flat 3 bp/side slip
        -- evaluated under BOTH readings (locked-doc literal: top-50 of
        results/liquid_universe.json; owner shorthand: PIT top-50);
        PASS requires BOTH positive (the stricter reconciliation,
        declared here before the read)
    c4  drop-top-10 net stays > 0

Usage:
    python3.11 i16b4_oos_read.py                # parity + THE read + outputs
    python3.11 i16b4_oos_read.py --parity-only  # IS-window parity check ONLY;
                                                # touches zero OOS rows
"""
import argparse
import gzip
import json
import math
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import i6_costs as ic  # noqa: E402
from engine.costs import futures_rt  # noqa: E402

EQ_PATH = HERE / "data" / "eq_panel.parquet"
NIFTY_PATH = HERE / "data" / "nifty_panel.parquet"
IS_RESULTS = HERE / "results" / "i16_famB_is.json"
LIQ50_PATH = HERE / "results" / "liquid_universe.json"
OUT_JSON = HERE / "results" / "i20d_b4_oos_read.json"
OUT_MD = HERE / "results" / "i20d_b4_oos_read.md"
OUT_TRADES = HERE / "results" / "i20d_b4_oos_trades.json.gz"

OOS_START = pd.Timestamp("2025-01-01")
ARM, M, N = "B4", 10, 100          # the locked cell -- the ONLY cell scored
NOTIONAL = 100_000.0
YEARS = ["2025", "2026"]
FLAT_SLIP_BP = 3.0                 # bp/side, liquid-50 subsets (locked cond. 3)

# --------------------------------------------------------------- loading ---
def load_panel():
    """FULL-range panels (no truncation): features look BACKWARD, so 2025+
    signals need their pre-2025 trailing windows exactly as the live process
    would have had them. Day-level operations are independent per date, so
    including IS rows cannot alter any 2025+ feature value."""
    eq = pd.read_parquet(EQ_PATH)
    nf = pd.read_parquet(NIFTY_PATH)
    eq["date"] = pd.to_datetime(eq["date"])
    nf["date"] = pd.to_datetime(nf["date"])
    return eq, nf


# ------------------------------------------- verbatim from i16_famB_bt.py ---
def build_features(eq, nf):
    """F1..F5 per PREREG-I16 s4, all point-in-time at 15:15 on D.
    Copied VERBATIM from i16_famB_bt.build_features (only its trailing
    IS-boundary assert is absent here; see module docstring)."""
    eq = eq.sort_values(["sym", "date"]).reset_index(drop=True)
    nfx = nf[["date", "px_1515", "prev_close"]].rename(
        columns={"px_1515": "nifty_1515", "prev_close": "nifty_prevclose"})
    df = eq.merge(nfx, on="date", how="left")

    # F1: cross-sectional residual return vs NIFTY, using the panel's own
    # PIT beta60 (same construction Family A/B share per PREREG s4).
    df["F1"] = (np.log(df["px_1515"] / df["prev_close"])
                - df["beta60"] * np.log(df["nifty_1515"] / df["nifty_prevclose"]))

    # F2: cross-sectional deliv_per percentile, same-day, then LAGGED one
    # session per symbol.
    elig_pool = df["pit_rank"].notna() & (~df["banned"])
    df["F2_raw"] = np.nan
    df.loc[elig_pool, "F2_raw"] = (
        df.loc[elig_pool].groupby("date")["deliv_per"].rank(pct=True))
    df["F2"] = df.groupby("sym")["F2_raw"].shift(1)

    # F3: same-day cumulative volume through 15:15 over the trailing
    # 20-session median of the same measure, THROUGH D-1.
    roll_med = df.groupby("sym")["vol_1515"].transform(
        lambda s: s.rolling(20, min_periods=20).median().shift(1))
    df["F3"] = df["vol_1515"] / roll_med

    # F4: atr_pct (through D-1) -- diagnostic-only, and the B6 restriction.
    df["F4"] = df["atr_pct"]

    # F5: diagnostic-only distance-to-20d-high, never a selector.
    df["F5"] = (df["hi20"] - df["px_1515"]) / (df["F4"] * df["px_1515"])
    df["F5"] = df["F5"].replace([np.inf, -np.inf], np.nan)
    return df


def eligible_mask(df, N):
    return (
        df["pit_rank"].notna() & (df["pit_rank"] < N) & (~df["banned"])
        & df["F1"].notna() & df["F2"].notna() & df["F3"].notna()
        & df["F4"].notna() & df["F5"].notna()
        & df["px_1515"].notna() & df["next_open"].notna()
    )


def select_cell(df, arm, M, N):
    """Verbatim from i16_famB_bt.select_cell."""
    mask = eligible_mask(df, N)
    cols = ["sym", "date", "F1", "F2", "F3", "F4", "F5", "pit_rank", "px_1515", "next_open"]
    sub = df.loc[mask, cols].copy()

    if arm == "B0":
        return sub

    if arm == "B6":
        med = sub.groupby("date")["F4"].transform("median")
        sub = sub[sub["F4"] < med].copy()
        score = sub["F1"]
    elif arm == "B1":
        score = sub["F1"]
    elif arm == "B2":
        score = -sub["F1"]
    elif arm == "B3":
        score = sub["F2"]
    elif arm == "B4":
        score = sub["F3"]
    elif arm == "B5":
        def z(col):
            g = sub.groupby("date")[col]
            return (sub[col] - g.transform("mean")) / g.transform("std")
        score = z("F1") + z("F2") + z("F3")
    else:
        raise ValueError(f"unknown arm {arm}")

    sub = sub.assign(_score=score)
    sel = (sub.sort_values(["date", "_score"], ascending=[True, False])
              .groupby("date", group_keys=False).head(M))
    return sel.drop(columns=["_score"])


def price_trades(sel, dirn=1, tiers=None, flat_slip_bp=None):
    """Verbatim from i16_famB_bt.price_trades, plus two ADDITIVE overrides
    used only by the locked stress/subset reports (defaults == IS behaviour):
      tiers         -> use this tier schedule instead of ic.TIERS
      flat_slip_bp  -> replace the schedule with a uniform bp/side slip"""
    if len(sel) == 0:
        return pd.DataFrame(columns=["sym", "date", "net_bps", "year"])
    rank = sel["pit_rank"].to_numpy().astype(int)
    entry_raw = sel["px_1515"].to_numpy(dtype=float)
    exit_raw = sel["next_open"].to_numpy(dtype=float)

    if flat_slip_bp is not None:
        slip = np.full(len(sel), float(flat_slip_bp)) * 1e-4
    else:
        t = ic.TIERS if tiers is None else tiers
        slip = np.array([ic.slip_bps(r, p, t) for r, p in zip(rank, entry_raw)]) * 1e-4
    entry = entry_raw * (1 + dirn * slip)
    exit_ = exit_raw * (1 - dirn * slip)

    qty = NOTIONAL / entry
    if dirn > 0:
        bv, sv = entry * qty, exit_ * qty
    else:
        bv, sv = exit_ * qty, entry * qty
    gross = dirn * (exit_ - entry) * qty
    cost = np.array([futures_rt(b, s) for b, s in zip(bv, sv)])
    net_bps = (gross - cost) / NOTIONAL * 1e4

    out = sel[["sym", "date"]].copy()
    out["net_bps"] = net_bps
    out["year"] = out["date"].dt.year.astype(str)
    return out


def compute_stats(trdf, years=None):
    """Verbatim from i16_famB_bt.compute_stats, plus WR and RAW (unrounded)
    mean/t for threshold evaluation against the locked rule. `years`
    defaults to the OOS list; the parity check passes the IS list so its
    per_year dict is key-for-key comparable with the stored cell."""
    years = YEARS if years is None else years
    n = len(trdf)
    if n < 2:
        return dict(n=n, net_bps=None, tstat=None, pf=None, wr=None, per_year={}, raw={})
    nb = trdf["net_bps"].to_numpy()
    mean = float(nb.mean())
    sd = float(nb.std(ddof=1))
    t = mean / (sd / math.sqrt(n)) if sd > 0 else 0.0
    wins, losses = nb[nb > 0], nb[nb <= 0]
    pf = float(wins.sum() / abs(losses.sum())) if len(losses) and losses.sum() != 0 else None
    wr = float((nb > 0).mean())

    per_year = {}
    for y in years:
        sub = trdf.loc[trdf["year"] == y, "net_bps"]
        if len(sub) > 1 and sub.std(ddof=1) > 0:
            yt = float(sub.mean() / (sub.std(ddof=1) / math.sqrt(len(sub))))
        elif len(sub) >= 1:
            yt = 0.0
        else:
            yt = None
        per_year[y] = dict(n=int(len(sub)),
                           net_bps=round(float(sub.mean()), 2) if len(sub) else None,
                           tstat=round(yt, 2) if yt is not None else None)
    return dict(n=n, net_bps=round(mean, 2), tstat=round(t, 2),
                pf=round(pf, 2) if pf is not None else None, wr=round(wr, 4),
                per_year=per_year, raw=dict(mean=mean, t=t))


def drop_top_n_symbols(trdf, n=10, years=None):
    """Verbatim from i16_famB_bt.drop_top_n_symbols (uses compute_stats, which
    here additionally carries wr/raw -- extra keys do not affect comparisons)."""
    if len(trdf) == 0:
        return dict(n=0, net_bps=None, tstat=None, dropped_syms=[], wr=None, raw={})
    contrib = trdf.groupby("sym")["net_bps"].sum().sort_values(ascending=False)
    top_syms = list(contrib.head(n).index)
    remaining = trdf[~trdf["sym"].isin(set(top_syms))]
    s = compute_stats(remaining, years=years)
    s["dropped_syms"] = top_syms
    return s


# ------------------------------------------------------------ locked-rule ---
def breakeven_slip_bp(sel):
    """Uniform per-side slip (bp) replacing the tier schedule at which the OOS
    mean nets to zero; statutory cost unchanged. Bisection, [0, 200]."""
    def f(bp):
        return float(price_trades(sel, flat_slip_bp=bp)["net_bps"].mean())
    if f(0.0) <= 0:
        return None
    lo, hi = 0.0, 200.0
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if f(mid) > 0:
            lo = mid
        else:
            hi = mid
    return round(lo, 2)


def parity_check(df):
    """Re-derive the stored IS cell (B4/M=10/N=100) from THIS code path and
    require an exact match against results/i16_famB_is.json. Hard gate."""
    stored = json.loads(IS_RESULTS.read_text())
    ref = next(c for c in stored["cells"]
               if c["arm"] == ARM and c["M"] == M and c["N"] == N)
    df_is = df[df["date"] < OOS_START].reset_index(drop=True)
    assert df_is["date"].max() < OOS_START, "parity window leaked into OOS"
    tr = price_trades(select_cell(df_is, ARM, M, N))
    st = compute_stats(tr, years=["2022", "2023", "2024"])
    dp = drop_top_n_symbols(tr, 10, years=["2022", "2023", "2024"])
    checks = {
        "n": st["n"] == ref["stats"]["n"],
        "net_bps": st["net_bps"] == ref["stats"]["net_bps"],
        "tstat": st["tstat"] == ref["stats"]["tstat"],
        "pf": st["pf"] == ref["stats"]["pf"],
        "per_year": st["per_year"] == ref["stats"]["per_year"],
        "drop_top10_net": dp["net_bps"] == ref["drop_top10"]["net_bps"],
        "drop_top10_syms": dp["dropped_syms"] == ref["drop_top10"]["dropped_syms"],
    }
    detail = dict(
        recomputed=dict(n=st["n"], net_bps=st["net_bps"], tstat=st["tstat"],
                        pf=st["pf"], per_year=st["per_year"],
                        drop_top10_net=dp["net_bps"]),
        stored=dict(n=ref["stats"]["n"], net_bps=ref["stats"]["net_bps"],
                    tstat=ref["stats"]["tstat"], pf=ref["stats"]["pf"],
                    per_year=ref["stats"]["per_year"],
                    drop_top10_net=ref["drop_top10"]["net_bps"]),
        checks=checks)
    return all(checks.values()), detail


# ------------------------------------------------------------------- main ---
def main(parity_only=False):
    eq, nf = load_panel()
    df = build_features(eq, nf)

    ok, detail = parity_check(df)
    print(f"PARITY vs results/i16_famB_is.json (B4/M=10/N=100): "
          f"{'EXACT MATCH' if ok else 'MISMATCH -- ABORT'}")
    if not ok:
        print(json.dumps(detail["checks"], indent=2))
        sys.exit(2)
    if parity_only:
        print("parity-only mode: OOS untouched, exiting")
        return

    # ---------------- THE READ: entries >= 2025-01-01 through data end -----
    oos_rows = int((df["date"] >= OOS_START).sum())
    sel_all = select_cell(df, ARM, M, N)                 # per-day independent
    sel = sel_all[sel_all["date"] >= OOS_START].copy()
    tr = price_trades(sel, dirn=1)

    # locked assertion: nothing before the boundary survived scoring
    assert len(tr) > 0, "no OOS trades scored"
    assert tr["date"].min() >= OOS_START, \
        f"OOS boundary violated: min entry {tr['date'].min()}"
    tr = tr.reset_index(drop=True)

    st = compute_stats(tr)
    dp = drop_top_n_symbols(tr, 10)

    # liquid-50 subsets, BOTH readings, repriced at flat 3bp/side (statutory
    # unchanged) -- cond 3 passes only if BOTH are positive
    liq50_doc = set(json.loads(LIQ50_PATH.read_text())[:50])
    in_doc = sel["sym"].isin(liq50_doc)
    in_pit = sel["pit_rank"] < 50
    sub_doc = price_trades(sel[in_doc], flat_slip_bp=FLAT_SLIP_BP)
    sub_pit = price_trades(sel[in_pit], flat_slip_bp=FLAT_SLIP_BP)
    st_doc, st_pit = compute_stats(sub_doc), compute_stats(sub_pit)

    cash = compute_stats(price_trades(sel, tiers=ic.TIERS_CASH))
    be = breakeven_slip_bp(sel)

    c1 = st["raw"]["mean"] > 8.0
    c2 = st["raw"]["t"] >= 2.0
    c3 = (st_doc["raw"].get("mean", -9e9) > 0) and (st_pit["raw"].get("mean", -9e9) > 0) \
        if len(sub_doc) and len(sub_pit) else False
    c4 = dp["raw"]["mean"] > 0
    overall = bool(c1 and c2 and c3 and c4)

    quirks = []
    last_date = df["date"].max()
    quirks.append(f"data ends {last_date.date()}: 2026 is a PARTIAL year "
                  f"(~half the sessions); per-year 2026 carries reduced power")
    base = (df["F1"].notna() & df["F2"].notna() & df["F3"].notna()
            & df["F4"].notna() & df["F5"].notna()
            & df["px_1515"].notna() & df["next_open"].notna()
            & (df["date"] >= OOS_START))
    banned_out = int((base & df["banned"]).sum())
    quirks.append(f"ban-list removals among would-be-eligible OOS rows: {banned_out}")
    days_short = int((sel.groupby('date').size() < M).sum())
    if days_short:
        quirks.append(f"{days_short} of {sel['date'].nunique()} OOS days had "
                      f"<{M} eligible names (selection took what existed)")
    agree = (st_doc["raw"].get("mean") is not None and st_pit["raw"].get("mean") is not None
             and (st_doc["raw"]["mean"] > 0) == (st_pit["raw"]["mean"] > 0))
    if not agree:
        quirks.append("LIQUID-50 READINGS DISAGREE IN SIGN (file-top-50 vs PIT-top-50)")

    result = dict(
        label="I20-d",
        lineage="I16-Family-B arm B4 (top-10 by relative volume, overnight, stock futures)",
        locked_rule="docs/PREREG-I20-B4.md section 5 (locked 2026-08-24, pre-read)",
        executed_at=datetime.now(timezone.utc).isoformat(),
        one_pass=True,
        selection=dict(arm=ARM, M=M, N=N),
        data=dict(panel=str(EQ_PATH.name),
                  panel_range=[str(eq['date'].min().date()), str(eq['date'].max().date())],
                  oos_side_rows=oos_rows,
                  oos_days_scored=int(sel['date'].nunique()),
                  oos_syms_traded=int(tr['sym'].nunique())),
        parity_check=dict(passed=ok, detail=detail),
        oos=dict(
            n=st["n"],
            entry_min=str(tr["date"].min().date()),
            entry_max=str(tr["date"].max().date()),
            net_mean_bps=st["net_bps"], tstat=st["tstat"], wr=st["wr"], pf=st["pf"],
            per_year=st["per_year"],
            drop_top10=dict(n=dp["n"], net_bps=dp["net_bps"], tstat=dp["tstat"],
                            pf=dp.get("pf"), wr=dp.get("wr"),
                            dropped_syms=dp["dropped_syms"], per_year=dp["per_year"]),
            liquid50_flat3bp=dict(
                doc_literal_top50_of_liquid_universe_json=
                    dict(n=st_doc["n"], net_mean=st_doc["net_bps"], t=st_doc["tstat"],
                         wr=st_doc["wr"], pf=st_doc["pf"]),
                pit_top50=dict(n=st_pit["n"], net_mean=st_pit["net_bps"],
                               t=st_pit["tstat"], wr=st_pit["wr"], pf=st_pit["pf"]),
                sign_agree=bool(agree)),
            tiers_cash_stress=dict(net_mean=cash["net_bps"], t=cash["tstat"],
                                   wr=cash["wr"], pf=cash["pf"]),
            breakeven_flat_slip_bp=be,
        ),
        conditions=dict(
            c1_mean_gt_8bps=dict(value=round(st["raw"]["mean"], 3),
                                 threshold="> 8.0", **{"pass": bool(c1)}),
            c2_t_ge_2=dict(value=round(st["raw"]["t"], 3),
                           threshold=">= 2.0", **{"pass": bool(c2)}),
            c3_liquid50_gt0_at_3bp=dict(
                doc_literal=round(st_doc["raw"]["mean"], 3) if st_doc["n"] else None,
                pit_top50=round(st_pit["raw"]["mean"], 3) if st_pit["n"] else None,
                threshold="both > 0", **{"pass": bool(c3)}),
            c4_drop_top10_gt0=dict(value=round(dp["raw"]["mean"], 3),
                                   threshold="> 0", **{"pass": bool(c4)}),
        ),
        verdict=dict(overall_pass=overall,
                     text=("REGISTER AS I20-d" if overall else
                           "DEAD/consumed -- rule failed, OOS spent, holdout closed")),
        quirks=quirks,
        trades_file=str(OUT_TRADES.relative_to(HERE)),
    )

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(result, indent=2, default=str))

    recs = tr.copy()
    recs["in_liq50_doc"] = in_doc.to_numpy()
    recs["in_pit50"] = in_pit.to_numpy()
    recs["date"] = recs["date"].dt.strftime("%Y-%m-%d")
    with gzip.open(OUT_TRADES, "wt") as fh:
        fh.write(recs.to_json(orient="records"))

    write_md(result)

    print(f"wrote {OUT_JSON}")
    print(f"wrote {OUT_MD}")
    print(f"wrote {OUT_TRADES}")
    print(json.dumps(result["conditions"], indent=2, default=str))
    print(f"OVERALL: {result['verdict']['text']}")



def write_md(result):
    """Render the report from the ALREADY-WRITTEN result dict. Exists so the
    single scoring pass never needs a re-run for presentation fixes."""
    ok = result["parity_check"]["passed"]
    overall = result["verdict"]["overall_pass"]
    st = {"net_bps": result["oos"]["net_mean_bps"], "tstat": result["oos"]["tstat"],
          "wr": result["oos"]["wr"], "pf": result["oos"]["pf"], "n": result["oos"]["n"],
          "per_year": result["oos"]["per_year"]}
    detail = result["parity_check"]["detail"]
    be = result["oos"]["breakeven_flat_slip_bp"]
    quirks = result["quirks"]
    L = []
    L.append("# I20-d (I16-Family-B arm B4) -- THE single OOS read")
    L.append("")
    L.append(f"Executed: {result['executed_at']}  |  ONE programmatic pass, "
             f"{result['data']['oos_days_scored']} trading days, "
             f"entries {result['oos']['entry_min']} .. {result['oos']['entry_max']}.")
    L.append(f"Locked rule: {result['locked_rule']}")
    L.append(f"Parity: {'PASS -- stored IS cell B4/M=10/N=100 re-derived exactly' if ok else 'FAIL'}"
             f" (n {detail['recomputed']['n']}, net {detail['recomputed']['net_bps']}, "
             f"t {detail['recomputed']['tstat']}).")
    L.append("")
    L.append("## Headline (net of TIERS slippage + futures_rt statutory, Rs1L)")
    L.append("| n | net mean | t | WR | PF |")
    L.append("|---|---|---|---|---|")
    L.append(f"| {st['n']} | {st['net_bps']} bps | {st['tstat']} | "
             f"{100*st['wr']:.2f}% | {st['pf']} |")
    L.append("")
    py = st["per_year"]
    L.append("| year | n | net mean | t |")
    L.append("|---|---|---|---|")
    for y in YEARS:
        L.append(f"| {y}{' (PARTIAL)' if y=='2026' else ''} | {py[y]['n']} | "
                 f"{py[y]['net_bps']} | {py[y]['tstat']} |")
    L.append("")
    L.append("## Locked conditions")
    L.append("| condition | threshold | value | verdict |")
    L.append("|---|---|---|---|")
    cd = result["conditions"]
    L.append(f"| c1 net mean | > +8 bps | {cd['c1_mean_gt_8bps']['value']} | "
             f"**{'PASS' if cd['c1_mean_gt_8bps']['pass'] else 'FAIL'}** |")
    L.append(f"| c2 per-trade t | >= 2.0 | {cd['c2_t_ge_2']['value']} | "
             f"**{'PASS' if cd['c2_t_ge_2']['pass'] else 'FAIL'}** |")
    L.append(f"| c3 liquid-50 @3bp | both readings > 0 | file-top50 "
             f"{cd['c3_liquid50_gt0_at_3bp']['doc_literal']} / PIT-top50 "
             f"{cd['c3_liquid50_gt0_at_3bp']['pit_top50']} | "
             f"**{'PASS' if cd['c3_liquid50_gt0_at_3bp']['pass'] else 'FAIL'}** |")
    L.append(f"| c4 drop-top-10 | > 0 | {cd['c4_drop_top10_gt0']['value']} | "
             f"**{'PASS' if cd['c4_drop_top10_gt0']['pass'] else 'FAIL'}** |")
    L.append("")
    L.append(f"**OVERALL: {'REGISTER AS I20-d' if overall else 'DEAD -- rule FAILED'}**")
    L.append("")
    d10 = result["oos"]["drop_top10"]
    L.append("## Drop-top-10 detail")
    L.append(f"- dropped: {', '.join(d10['dropped_syms'])}")
    L.append(f"- remaining: n={d10['n']}, net {d10['net_bps']} bps, t {d10['tstat']}, "
             f"WR {100*d10['wr']:.2f}%, PF {d10['pf']}")
    L.append("- per-year (remaining): " +
             ", ".join(f"{y} {d10['per_year'][y]['net_bps']}" for y in YEARS))
    L.append("")
    l5 = result["oos"]["liquid50_flat3bp"]
    L.append("## Liquid-50 subsets (flat 3 bp/side, statutory unchanged)")
    L.append("| reading | n | net mean | t | WR | PF |")
    L.append("|---|---|---|---|---|---|")
    a, b = l5["doc_literal_top50_of_liquid_universe_json"], l5["pit_top50"]
    L.append(f"| top-50 of liquid_universe.json (locked-doc literal) | {a['n']} | "
             f"{a['net_mean']} | {a['t']} | {100*a['wr']:.2f}% | {a['pf']} |")
    L.append(f"| PIT top-50 (owner shorthand) | {b['n']} | {b['net_mean']} | "
             f"{b['t']} | {100*b['wr']:.2f}% | {b['pf']} |")
    L.append("")
    cs = result["oos"]["tiers_cash_stress"]
    L.append("## Stress / context (reported, never gating)")
    L.append(f"- TIERS_CASH stress: net {cs['net_mean']} bps, t {cs['t']}, "
             f"WR {100*cs['wr']:.2f}%, PF {cs['pf']}")
    L.append(f"- break-even flat slip: {be} bp/side (vs 4-14 bp/side schedule charged)")
    L.append("- basis context: NOT computable from cash bars alone (DATA-INVENTORY s3);"
             " the +8 bps bar was chosen partly to embed the measured ~-7 bps/trade"
             " class of futures-basis drag (VEHICLE-DECISION).")
    L.append("")
    L.append("## Quirks")
    for q in quirks:
        L.append(f"- {q}")
    L.append("")
    OUT_MD.write_text("\n".join(L) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--parity-only", action="store_true")
    p.add_argument("--render-md", action="store_true",
                   help="re-render OUT_MD from the already-written OUT_JSON "
                        "(zero recomputation -- keeps the single-pass guarantee)")
    a = p.parse_args()
    if a.render_md:
        write_md(json.loads(OUT_JSON.read_text()))
        print(f"re-rendered {OUT_MD} from {OUT_JSON}")
    else:
        main(parity_only=a.parity_only)
