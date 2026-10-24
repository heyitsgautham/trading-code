"""I17 sizing overlay on I6 trades: paths, I6 reference numbers, trade and
panel loaders, conditioners, overlay weights and the weighted statistics.

Moved out of i17_overlay_bt.py unchanged; i17_overlay_bt re-exports every name.
See docs/PREREG-I17.md."""

import datetime as dt
import gzip
import json
import math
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
