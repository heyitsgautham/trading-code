"""I17 -- I6's signal with a delivery/relative-volume participation overlay. IS ONLY.

See docs/PREREG-I17.md (locked 2026-08-23). Reuses i6_famB_bt.py's panel-join
pattern (cross-sectional percentile via groupby(date).rank(pct=True), then
groupby(sym).shift(1) for the delivery lag) and vehicle_bt.py's cost
convention only by reference -- I17 does NOT re-cost anything. I6's trades
carry a fully-costed net_bps already (Rs1L convention); I17 only reweights
them.

ABSOLUTE RULE: every I6 trade with entry_time >= 2025-01-01 is FORBIDDEN.
Filtered at load, in ONE place (load_trades() / load_panel()). The working
frame's max entry_time is asserted < 2025-01-01 immediately after merge, and
again right before every reported number is computed. Nothing downstream
ever sees OOS. The OOS split is a separate one-shot event, not read here.

Usage:
    python3.11 i17_overlay_bt.py            # full run, writes results/i17_overlay_is.{json,md}
    python3.11 i17_overlay_bt.py --selfcheck  # self-check only (lag assert + P0 + IS-only assert)
"""
import argparse
import datetime as dt
import gzip
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
TRADES_PATH = HERE / "results" / "i6_pit160_trades_stt2026.json.gz"
EQ_PATH = HERE / "data" / "eq_panel.parquet"
OUT_JSON = HERE / "results" / "i17_overlay_is.json"
OUT_MD = HERE / "results" / "i17_overlay_is.md"

OOS_START = pd.Timestamp("2025-01-01")
YEARS = ["2022", "2023", "2024"]
SEED = 0
T_1115 = dt.time(11, 15)
T_1215 = dt.time(12, 15)

# I6's registered IS reference (RESEARCH-LOG / STRATEGY-REGISTRY), the P0 target.
I6_IS_NET_BPS = 12.8
I6_IS_TSTAT = 3.27
I6_IS_N = 1886


# ================================================================== load ===
def load_trades():
    """I6's fixed baseline trade stream, IS-filtered in this one spot."""
    with gzip.open(TRADES_PATH) as f:
        data = json.load(f)
    tr = pd.DataFrame(data["baseline"])
    tr["entry_time"] = pd.to_datetime(tr["entry_time"])
    tr["exit_time"] = pd.to_datetime(tr["exit_time"])
    tr["entry_date"] = tr["entry_time"].dt.normalize()
    tr = tr[tr["entry_time"] < OOS_START].reset_index(drop=True)
    assert tr["entry_time"].max() < OOS_START, "IS filter failed on trades"
    assert (tr["dir"] == 1).all(), "unexpected short trade in I6 baseline -- overlay assumes long-only"
    return tr


def load_panel():
    """Delivery/volume conditioner panel, IS-filtered in this one spot too
    (defensive -- I17's own OOS boundary is enforced on the merged working
    frame, but nothing 2025+ should even be resident)."""
    eq = pd.read_parquet(EQ_PATH)
    eq["date"] = pd.to_datetime(eq["date"])
    eq = eq[eq["date"] < OOS_START].reset_index(drop=True)
    eq = eq.sort_values(["sym", "date"]).reset_index(drop=True)
    assert eq["date"].max() < OOS_START, "IS filter failed on eq panel"
    return eq


# ============================================================ conditioners =
def build_conditioners(eq):
    """D and V, PREREG s3, exactly:

    D: same-day cross-sectional percentile of deliv_per within the eligible
    PIT-160 universe (pit_rank<160, not banned), THEN lagged one session per
    symbol -- a decision on day X sees D computed from day X-1's cross
    section, never day X's (deliv_per for day X is only published after X
    closes). D_src_date is carried along so the lag can be asserted.

    V: same-day cumulative-volume ratio (vol_1115 or vol_1215 over the
    symbol's trailing-20-session median of the SAME cutoff measure, shifted
    one session so the trailing window never includes today), cross-
    sectional percentile within the same eligible universe, SAME DAY (no lag
    -- the cutoff itself is what keeps this point-in-time: vol_1115 is known
    at 11:15, which is on or before every trade that uses it).
    """
    elig = eq["pit_rank"].notna() & (eq["pit_rank"] < 160) & (~eq["banned"])

    eq["D_raw"] = np.nan
    eq.loc[elig, "D_raw"] = eq.loc[elig].groupby("date")["deliv_per"].rank(pct=True)
    eq["D"] = eq.groupby("sym")["D_raw"].shift(1)
    eq["D_src_date"] = eq.groupby("sym")["date"].shift(1)

    for cutoff in ("1115", "1215"):
        vol_col = f"vol_{cutoff}"
        roll_med = eq.groupby("sym")[vol_col].transform(
            lambda s: s.rolling(20, min_periods=20).median().shift(1))
        eq[f"ratio_{cutoff}"] = eq[vol_col] / roll_med
        eq[f"V_{cutoff}"] = np.nan
        eq.loc[elig, f"V_{cutoff}"] = (
            eq.loc[elig].groupby("date")[f"ratio_{cutoff}"].rank(pct=True))

    assert eq["date"].max() < OOS_START, "conditioners built past the IS boundary"
    return eq


def attach_conditioners(tr, eq):
    """Merge D/V onto each trade by (sym, entry_date); pick V_1115 / V_1215
    / fallback per PREREG's strict look-ahead rule based on entry_time."""
    cols = ["sym", "date", "D", "D_src_date", "V_1115", "V_1215"]
    m = tr.merge(eq[cols], left_on=["sym", "entry_date"], right_on=["sym", "date"],
                 how="left", suffixes=("", "_panel"))
    assert len(m) == len(tr), "merge changed row count -- duplicate panel keys?"

    et = m["entry_time"].dt.time
    at_or_before_1115 = et <= T_1115
    at_or_before_1215 = (~at_or_before_1115) & (et <= T_1215)
    late = ~(at_or_before_1115 | at_or_before_1215)

    V = pd.Series(np.nan, index=m.index)
    V.loc[at_or_before_1115] = m.loc[at_or_before_1115, "V_1115"]
    V.loc[at_or_before_1215] = m.loc[at_or_before_1215, "V_1215"]
    # late entries: V unavailable by definition (PREREG s3), NOT computed from
    # vol_1515 (that would be look-ahead past the entry decision).
    m["V"] = V
    m["V_fallback"] = late | V.isna()
    m["D_fallback"] = m["D"].isna()

    # ---- mandatory lag assertion (ABSOLUTE RULE + task brief) ----
    have_d = m["D_src_date"].notna()
    assert (m.loc[have_d, "D_src_date"] < m.loc[have_d, "entry_date"]).all(), (
        "delivery lag violated: a trade's D source date is not strictly "
        "before its entry date")
    assert m["entry_time"].max() < OOS_START, "post-2024 row in working frame"
    return m


# ============================================================== weighting ==
def clip(w):
    return np.clip(w, 0.1, 2.0)


def day_renormalize(df, weight_col, day_counts):
    """Within each calendar day, rescale weight_col to sum to that day's I6
    ORIGINAL trade count (day_counts, computed once off the full unfiltered
    IS trade stream) -- not the surviving count for arms that drop trades.
    This is what keeps daily gross book notional identical to I6's own book
    per PREREG s3's normalisation paragraph: a veto arm's survivors take up
    the vetoed trades' slack rather than shrinking the day's total notional.

    ponytail: PREREG says weights are floored/capped "before normalisation"
    then rescaled to sum to "the day's trade count" without spelling out
    whether that count is I6's original per-day n or the arm's surviving
    per-day n. Chose ORIGINAL, because it's the only reading that satisfies
    the very next clause ("daily gross book notional is identical to I6's")
    for a veto arm that drops trades -- the surviving-count reading would
    let arm A shrink book notional on any day it vetoes something, which
    the same sentence rules out. Side effect, observed in i17_overlay_is.json:
    on days A_0.4 vetoes all-but-one trade, that survivor's post-renorm
    weight can reach ~6x (verified: max 6.0 in this run) -- real concentration,
    not a bug, and it is what "keep the day's notional" means at a q=0.4 veto
    rate. A day where ALL trades are vetoed contributes zero notional (90
    such days at q=0.4, 40 at q=0.2) -- that capital is simply undeployed,
    not redistributed to other days.
    """
    out = df.copy()
    grp_sum = out.groupby("entry_date")[weight_col].transform("sum")
    dc = out["entry_date"].map(day_counts).astype(float)
    scale = dc / grp_sum
    out[weight_col] = out[weight_col] * scale
    return out


def raw_weight_B(D, k):
    # ponytail: PREREG s3 only specifies a weight-1.0 fallback for missing V,
    # not for missing D. 118/1886 IS trades have D_fallback=True (deliv_per
    # itself NaN on the source session -- see build_conditioners docstring).
    # Applying the SAME weight-1.0 fallback to those here, symmetric with V's
    # explicit rule, is the smallest, most literal extension of the spec
    # that doesn't invent new machinery. Ceiling: if this ever needs to
    # differ from V's fallback treatment, this is the line to change.
    w = 1 + k * (0.5 - D) * 2
    return w.fillna(1.0)


def raw_weight_C(D, V, k):
    # ponytail: same D-fallback extension as raw_weight_B above.
    w = 1 + k * ((0.5 - D) + (V - 0.5))
    return w.where(D.notna() & V.notna(), 1.0)


def veto_mask_A(D, q):
    """Drop trades whose D is in the top q of the cross-section, i.e.
    D > 1-q. D_fallback (D unknown) trades cannot be judged against the
    threshold -- they survive (weight 1.0), same fallback convention as
    everywhere else in this script.  q=0 must drop nothing (P0)."""
    if q <= 0:
        return pd.Series(False, index=D.index)
    return D > (1 - q)


def build_cell(wk, day_counts, arm, param, b_raw_cache):
    """Returns (df_used, weight_array) for one grid cell, weight already
    floored/capped/day-renormalized. df_used may be a subset of wk (arm A)."""
    if arm == "A":
        q = param
        drop = veto_mask_A(wk["D"], q)
        sub = wk.loc[~drop].copy()
        w = pd.Series(1.0, index=sub.index)
    elif arm == "B":
        k = param
        sub = wk.copy()
        w = raw_weight_B(sub["D"], k)
    elif arm == "C":
        k = param
        sub = wk.copy()
        w = raw_weight_C(sub["D"], sub["V"], k)
    elif arm == "N":
        # ponytail: PREREG says N is "a seeded permutation of arm B's weight
        # vector across trades" but doesn't fix whether that's the raw
        # formula output or the post-floor/cap one, or whether floor/cap
        # runs again after permuting. Permuting the RAW vector then running
        # it through the identical clip -> day-renormalize pipeline every
        # other arm gets is the reading that makes N a same-dispersion,
        # same-processing shuffle of B -- the exact "zero-information
        # control" PREREG s3 says it should be. Global permutation (not
        # per-day) is deliberate: it scrambles which trade gets which
        # weight regardless of date, which is what "across trades" means
        # here and what makes B's real day-dependent structure the only
        # thing the null destroys.
        k = param  # which arm-B k this null is derived from
        sub = wk.copy()
        b_raw = b_raw_cache[k]  # raw (pre-clip) arm B weight vector, ORIGINAL trade order
        w = pd.Series(np.random.RandomState(SEED).permutation(b_raw.to_numpy()), index=sub.index)
    else:
        raise ValueError(arm)

    w = clip(w)
    sub = sub.assign(_w=w)
    sub = day_renormalize(sub, "_w", day_counts)
    return sub, sub["_w"].to_numpy()


# ================================================================= stats ===
def weighted_mean_t(x, w):
    """Notional-weighted mean net bps and its t-stat.

    SE formula: treat weights as 'importance'/reliability weights (not
    frequency counts) -- Var(weighted mean) = sigma^2 * sum(w_i^2) / W^2,
    with sigma^2 estimated by the bias-corrected weighted variance
    sum(w_i*(x_i-m)^2) / (W - sum(w_i^2)/W). At all weights == 1 this
    denominator collapses to (n - n/n) = n-1, i.e. exactly ddof=1, so the
    whole formula reduces to the ordinary one-sample t-test. Verified
    numerically in the self-check below.
    """
    x = np.asarray(x, dtype=float)
    w = np.asarray(w, dtype=float)
    n = len(x)
    if n < 2:
        return dict(n=n, net_bps=None, tstat=None)
    W = w.sum()
    m = (w * x).sum() / W
    denom = W - (w ** 2).sum() / W
    if denom <= 0:
        return dict(n=n, net_bps=round(float(m), 3), tstat=None)
    s2 = (w * (x - m) ** 2).sum() / denom
    se = math.sqrt(max(s2, 0.0) * (w ** 2).sum()) / W
    t = m / se if se > 0 else 0.0
    return dict(n=n, net_bps=round(float(m), 3), tstat=round(float(t), 3))


def weighted_pf(x, w):
    x = np.asarray(x, dtype=float)
    w = np.asarray(w, dtype=float)
    wins = (w * x)[x > 0].sum()
    losses = (w * x)[x <= 0].sum()
    return round(float(wins / abs(losses)), 3) if losses != 0 else None


def cell_stats(sub):
    """sub must have columns net_bps, _w, entry_date (year taken from it)."""
    x = sub["net_bps"].to_numpy()
    w = sub["_w"].to_numpy()
    base = weighted_mean_t(x, w)
    base["pf"] = weighted_pf(x, w)
    per_year = {}
    for y in YEARS:
        ysub = sub[sub["entry_date"].dt.year == int(y)]
        if len(ysub) >= 2:
            yst = weighted_mean_t(ysub["net_bps"].to_numpy(), ysub["_w"].to_numpy())
        elif len(ysub) == 1:
            yst = dict(n=1, net_bps=round(float(ysub["net_bps"].iloc[0]), 3), tstat=None)
        else:
            yst = dict(n=0, net_bps=None, tstat=None)
        per_year[y] = yst
    base["per_year"] = per_year
    return base


def drop_top10_stats(sub):
    contrib = (sub.assign(_wc=sub["_w"] * sub["net_bps"])
                  .groupby("sym")["_wc"].sum().sort_values(ascending=False))
    top_syms = list(contrib.head(10).index)
    rest = sub[~sub["sym"].isin(set(top_syms))]
    st = weighted_mean_t(rest["net_bps"].to_numpy(), rest["_w"].to_numpy())
    st["dropped_syms"] = top_syms
    return st


# ============================================================= self-check ==
def selfcheck():
    tr = load_trades()
    eq = load_panel()
    eq = build_conditioners(eq)
    wk = attach_conditioners(tr, eq)

    assert wk["entry_time"].max() < OOS_START
    print(f"[selfcheck] IS-only OK: max entry_time = {wk['entry_time'].max()}")

    have_src = wk["D_src_date"].notna()
    assert (wk.loc[have_src, "D_src_date"] < wk.loc[have_src, "entry_date"]).all()
    print(f"[selfcheck] delivery-lag OK: {int(have_src.sum())}/{len(wk)} trades have a "
          f"D source date, all strictly before entry_date "
          f"(of these, {int(wk['D_fallback'].sum())} still fall back to w=1.0 because "
          f"deliv_per itself was NaN on the source session)")

    # weighted-formula sanity: at w=1 for all, must equal the ordinary t exactly
    x = wk["net_bps"].to_numpy()
    ones = np.ones(len(x))
    st = weighted_mean_t(x, ones)
    mean = x.mean()
    sd = x.std(ddof=1)
    ordinary_t = mean / (sd / math.sqrt(len(x)))
    assert abs(st["net_bps"] - round(mean, 3)) < 1e-6
    assert abs(st["tstat"] - round(ordinary_t, 3)) < 1e-6
    print(f"[selfcheck] weighted-formula reduces to ordinary t at w=1: "
          f"{st['net_bps']} bps / t {st['tstat']} (n={len(x)})")

    # P0
    day_counts = wk.groupby("entry_date").size()
    b_raw_cache = {0.3: raw_weight_B(wk["D"], 0.3), 0.6: raw_weight_B(wk["D"], 0.6)}
    sub_b0, w_b0 = build_cell(wk, day_counts, "B", 0.0, b_raw_cache)
    sub_a0, w_a0 = build_cell(wk, day_counts, "A", 0.0, b_raw_cache)
    st_b0 = weighted_mean_t(sub_b0["net_bps"].to_numpy(), w_b0)
    st_a0 = weighted_mean_t(sub_a0["net_bps"].to_numpy(), w_a0)
    print(f"[selfcheck] P0 arm B k=0: n={st_b0['n']} net={st_b0['net_bps']} t={st_b0['tstat']}")
    print(f"[selfcheck] P0 arm A q=0: n={st_a0['n']} net={st_a0['net_bps']} t={st_a0['tstat']}")
    print(f"[selfcheck] I6 registered IS: n={I6_IS_N} net={I6_IS_NET_BPS} t={I6_IS_TSTAT}")
    ok_b0 = abs(st_b0["net_bps"] - I6_IS_NET_BPS) <= 0.1
    ok_a0 = abs(st_a0["net_bps"] - I6_IS_NET_BPS) <= 0.1
    print(f"[selfcheck] P0 PASS: B0={ok_b0} A0={ok_a0}")
    assert ok_b0 and ok_a0, "P0 harness check failed"
    print("[selfcheck] ALL OK")


# ================================================================ pipeline =
def run():
    tr = load_trades()
    eq = load_panel()
    eq = build_conditioners(eq)
    wk = attach_conditioners(tr, eq)
    assert wk["entry_time"].max() < OOS_START, "post-2024 row reached run()"

    day_counts = wk.groupby("entry_date").size()
    b_raw_cache = {0.3: raw_weight_B(wk["D"], 0.3), 0.6: raw_weight_B(wk["D"], 0.6)}

    # ---- P0 ----
    sub_b0, w_b0 = build_cell(wk, day_counts, "B", 0.0, b_raw_cache)
    sub_a0, w_a0 = build_cell(wk, day_counts, "A", 0.0, b_raw_cache)
    st_b0 = weighted_mean_t(sub_b0["net_bps"].to_numpy(), w_b0)
    st_a0 = weighted_mean_t(sub_a0["net_bps"].to_numpy(), w_a0)
    p0 = dict(
        b0=st_b0, a0=st_a0, i6_ref=dict(n=I6_IS_N, net_bps=I6_IS_NET_BPS, tstat=I6_IS_TSTAT),
        passed=bool(abs(st_b0["net_bps"] - I6_IS_NET_BPS) <= 0.1
                    and abs(st_a0["net_bps"] - I6_IS_NET_BPS) <= 0.1))
    if not p0["passed"]:
        result = dict(p0=p0, STOP="P0 harness check failed -- halting per mandate")
        write_outputs(result)
        return result

    # ---- fallback counts ----
    fallback = dict(
        D_fallback_n=int(wk["D_fallback"].sum()),
        V_fallback_n=int(wk["V_fallback"].sum()),
        n_total=len(wk),
    )

    # ---- s4 diagnostic: delivery quintiles on I6's IS trades (unweighted) ----
    have_d = wk.loc[~wk["D_fallback"]].copy()
    have_d["quintile"] = pd.cut(have_d["D"], bins=[-0.001, .2, .4, .6, .8, 1.001],
                                 labels=[1, 2, 3, 4, 5])
    quintiles = {}
    for q in [1, 2, 3, 4, 5]:
        qsub = have_d[have_d["quintile"] == q]
        x = qsub["net_bps"].to_numpy()
        n = len(x)
        if n >= 2:
            mean = float(x.mean())
            sd = float(x.std(ddof=1))
            t = mean / (sd / math.sqrt(n)) if sd > 0 else 0.0
        else:
            mean, t = (float(x[0]) if n else None), None
        quintiles[q] = dict(n=n, net_bps=round(mean, 2) if mean is not None else None,
                             tstat=round(t, 2) if t is not None else None)
    corr_d_pitrank = float(have_d["D"].corr(have_d["rank"].astype(float)))
    diagnostic = dict(quintiles=quintiles, corr_D_pit_rank=round(corr_d_pitrank, 4),
                       n_used=len(have_d), n_excluded_D_fallback=int(wk["D_fallback"].sum()))

    # P1: sign check -- low-delivery quintile 1 must out-earn high-delivery quintile 5
    q1, q5 = quintiles[1]["net_bps"], quintiles[5]["net_bps"]
    p1_pass = q1 is not None and q5 is not None and q1 > q5
    p1 = dict(q1_net_bps=q1, q5_net_bps=q5, passed=bool(p1_pass))

    # ---- build all 8 weighted cells (A2 + B2 + C2 + N2) + I6 reference ----
    grid = [("A", 0.2), ("A", 0.4), ("B", 0.3), ("B", 0.6),
            ("C", 0.3), ("C", 0.6), ("N", 0.3), ("N", 0.6)]
    cells = {}
    for arm, param in grid:
        sub, w = build_cell(wk, day_counts, arm, param, b_raw_cache)
        sub = sub.assign(_w=w)
        st = cell_stats(sub)
        drop10 = drop_top10_stats(sub)
        cells[f"{arm}_{param}"] = dict(arm=arm, param=param, n_selected=len(sub),
                                        stats=st, drop_top10=drop10)

    i6_ref_full = cell_stats(sub_b0.assign(_w=w_b0))
    i6_ref_full["drop_top10"] = drop_top10_stats(sub_b0.assign(_w=w_b0))

    selectable = ["A_0.2", "A_0.4", "B_0.3", "B_0.6", "C_0.3", "C_0.6"]
    n_cells = ["N_0.3", "N_0.6"]

    # ---- P2: tilt (B/C) beats veto (A) on IS t ----
    best_a_t = max(cells[c]["stats"]["tstat"] for c in ("A_0.2", "A_0.4"))
    best_bc_t = max(cells[c]["stats"]["tstat"] for c in ("B_0.3", "B_0.6", "C_0.3", "C_0.6"))
    p2 = dict(best_a_t=best_a_t, best_bc_t=best_bc_t, passed=bool(best_bc_t > best_a_t))

    # ---- P3: dose-response, same direction & larger magnitude at higher k/q ----
    p3 = {}
    for arm, params in (("A", (0.2, 0.4)), ("B", (0.3, 0.6)), ("C", (0.3, 0.6))):
        lo = cells[f"{arm}_{params[0]}"]["stats"]["net_bps"] - i6_ref_full["net_bps"]
        hi = cells[f"{arm}_{params[1]}"]["stats"]["net_bps"] - i6_ref_full["net_bps"]
        same_sign = (lo == 0) or (np.sign(lo) == np.sign(hi))
        larger = abs(hi) >= abs(lo)
        p3[arm] = dict(delta_lo=round(float(lo), 3), delta_hi=round(float(hi), 3),
                        passed=bool(same_sign and larger))

    # ---- P4: best selectable arm beats BOTH N cells by >= 1.5bps ----
    best_sel_name = max(selectable, key=lambda c: cells[c]["stats"]["tstat"])
    best_sel_net = cells[best_sel_name]["stats"]["net_bps"]
    n_nets = {c: cells[c]["stats"]["net_bps"] for c in n_cells}
    p4 = dict(best_cell=best_sel_name, best_net_bps=best_sel_net, n_cells_net=n_nets,
              margin=[round(best_sel_net - n_nets[c], 3) for c in n_cells],
              passed=bool(all(best_sel_net - n_nets[c] >= 1.5 for c in n_cells)))

    # ---- s6 eligibility table ----
    elig = {}
    for c in selectable:
        st = cells[c]["stats"]
        drop = cells[c]["drop_top10"]
        cond1 = st["net_bps"] is not None and st["net_bps"] > I6_IS_NET_BPS
        cond2 = st["tstat"] is not None and st["tstat"] >= 3.3
        cond3 = all(st["per_year"].get(y, {}).get("net_bps") is not None
                    and st["per_year"][y]["net_bps"] > 0 for y in YEARS)
        cond4 = drop["net_bps"] is not None and drop["net_bps"] > 0
        cond5 = all(st["net_bps"] - n_nets[nc] >= 1.5 for nc in n_cells)
        elig[c] = dict(cond1_beats_i6=cond1, cond2_t_ge_3_3=cond2, cond3_all_years_pos=cond3,
                        cond4_drop_top10_pos=cond4, cond5_beats_both_N=cond5,
                        eligible=bool(cond1 and cond2 and cond3 and cond4 and cond5))

    mechanism_ok = p1["passed"] and p4["passed"]
    eligible_cells = [c for c in selectable if elig[c]["eligible"]] if mechanism_ok else []
    gate_passed = bool(mechanism_ok and len(eligible_cells) > 0 and p0["passed"])

    winner = None
    if gate_passed:
        arm_order = {"A": 0, "B": 1, "C": 2}
        ranked = sorted(eligible_cells,
                         key=lambda c: (-cells[c]["stats"]["tstat"],
                                        -cells[c]["stats"]["net_bps"],
                                        arm_order[cells[c]["arm"]]))
        winner = ranked[0]

    result = dict(
        p0=p0,
        fallback=fallback,
        diagnostic=diagnostic,
        p1=p1,
        cells=cells,
        i6_reference=i6_ref_full,
        selectable_note=(
            "PREREG s4 states 'ten cells' / 'eight selectable cells', but the "
            "s3 Arms table defines only 6 non-N (arm,param) combinations: "
            "A x {0.2,0.4}, B x {0.3,0.6}, C x {0.3,0.6}. The outer task brief "
            "also says '8 selectable cells'. Treating this as a count "
            "inconsistency in the locked doc (10 = 6 arm cells + 2 N + I6 ref "
            "+ diagnostic, all loosely called 'cells'; PREREG's own next "
            "sentence confirms only A/B/C/N are weighting arms). Implemented "
            "the 6 literal (arm,param) combinations from s3 as the selectable "
            "set, per 'if you think the spec is wrong, say so and follow it "
            "anyway' -- flagged here rather than inventing 2 extra cells."),
        p2=p2, p3=p3, p4=p4,
        eligibility=elig,
        gate_passed=gate_passed,
        winner=winner,
        mechanism_ok=mechanism_ok,
    )
    return result


# ================================================================= report ==
def write_outputs(result):
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(result, indent=2, default=str))
    OUT_MD.write_text(render_markdown(result))
    return OUT_JSON, OUT_MD


def render_markdown(r):
    L = []
    L.append("# I17 -- IS-only overlay results")
    L.append("")
    if "STOP" in r:
        L.append(f"**STOP: {r['STOP']}**")
        L.append(json.dumps(r["p0"], indent=2))
        return "\n".join(L)

    p0 = r["p0"]
    L.append(f"## P0 harness check")
    L.append(f"- Arm B k=0: n={p0['b0']['n']} net={p0['b0']['net_bps']} t={p0['b0']['tstat']}")
    L.append(f"- Arm A q=0: n={p0['a0']['n']} net={p0['a0']['net_bps']} t={p0['a0']['tstat']}")
    L.append(f"- I6 registered: n={p0['i6_ref']['n']} net={p0['i6_ref']['net_bps']} t={p0['i6_ref']['tstat']}")
    L.append(f"- **{'PASS' if p0['passed'] else 'FAIL'}**")
    L.append("")
    L.append("## Diagnostic -- delivery quintiles inside I6's IS trades")
    for q, v in r["diagnostic"]["quintiles"].items():
        L.append(f"- Q{q}: n={v['n']} net={v['net_bps']} t={v['tstat']}")
    L.append(f"- corr(D, pit_rank) = {r['diagnostic']['corr_D_pit_rank']}")
    L.append(f"- n used = {r['diagnostic']['n_used']}, D-fallback excluded = {r['diagnostic']['n_excluded_D_fallback']}")
    L.append("")
    L.append(f"## P1 (mechanism sign): **{'PASS' if r['p1']['passed'] else 'FAIL'}** "
              f"(Q1={r['p1']['q1_net_bps']} vs Q5={r['p1']['q5_net_bps']})")
    L.append("")
    L.append("## Cell table")
    for name, c in r["cells"].items():
        st = c["stats"]
        L.append(f"- {name}: n={st['n']} net={st['net_bps']} t={st['tstat']} pf={st['pf']} "
                 f"drop10={c['drop_top10']['net_bps']}")
    L.append(f"- I6 ref: net={r['i6_reference']['net_bps']} t={r['i6_reference']['tstat']}")
    L.append("")
    L.append(f"## P2 (tilt beats veto): **{'PASS' if r['p2']['passed'] else 'FAIL'}**")
    L.append(f"## P3 (dose-response): " + ", ".join(
        f"{a}={'PASS' if v['passed'] else 'FAIL'}" for a, v in r["p3"].items()))
    L.append(f"## P4 (beats null): **{'PASS' if r['p4']['passed'] else 'FAIL'}**")
    L.append("")
    L.append(f"## Gate: **{'PASSED' if r['gate_passed'] else 'REJECTED AT THE IS GATE'}**")
    if r["winner"]:
        L.append(f"Winner: {r['winner']}")
    return "\n".join(L)


# ==================================================================== cli ==
if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selfcheck", action="store_true")
    args = ap.parse_args()
    if args.selfcheck:
        selfcheck()
        sys.exit(0)
    res = run()
    j, m = write_outputs(res)
    print(f"wrote {j}")
    print(f"wrote {m}")
