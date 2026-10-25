#!/usr/bin/env python
"""I11 - vol-targeted time-series momentum on Binance USDS-M perps.

Locked spec: docs/PREREG-I11.md. Implements it exactly: no extra grid
parameters, no changed vol target / leverage cap. See that document for the
mechanism claim, the falsifiable predictions (P1-P5) and the selection rule -
none of that is re-derived here, only executed.

Design, per PREREG section 3:
  1. signal s_i = sign of the trailing F-day return, closes at/before t only.
  2. risk v_i = trailing 30d annualised realised vol of daily log returns,
     floored at the 10th percentile of that day's cross-section.
  3. base weight w_i = s_i * (1/v_i) / sum(1/v_j)  [invvol]
                 or   = s_i / n                     [equal]
     (gross 1x by construction: sum|w_i| = sum(1/v_i)/sum(1/v_j) = 1, resp.
     n/n = 1, since every live symbol has a nonzero sign in practice).
  4. book scaled by k = min(TARGET_VOL / sigma_portfolio_est, MAX_LEVERAGE).
     sigma_portfolio_est is the trailing 30d realised vol of the BASE
     (pre-leverage, gross-1x) book's own price-only daily return series -
     this is the standard, non-circular vol-targeting construction (estimate
     the raw signal book's vol, then lever to target; using the levered
     return series instead would make the vol estimate depend on the
     leverage decision it is meant to produce). k is looked up using only
     base returns REALISED strictly before the rebalance date (no lookahead)
     and is held constant, like the weights, until the next rebalance.
  5. hold R days, no stops/targets.
  6. costs 8bps one-way on turnover, real funding via i11_core (backed by
     crypto_funding.py) on held notional.

Universe: PIT liquid-N (i11_core.pit_universe, mirrors i6_costs.pit_ranks()).
ONE DISCLOSED EXCEPTION: crypto data starts exactly 2022-01-01 (see
docs/DATA-INVENTORY.md #14) - there is no 2021 data anywhere, so year 2022
(the first IS year) has no prior year to rank on at all under the strict PIT
rule. build_universe_by_year() below detects this (no data exists for
year-1, for ANY symbol) and bootstraps 2022's universe MEMBERSHIP from 2022's
own full-year volume - a one-time, minimal-scope, loudly-printed exception
confined to which large-cap symbols are eligible to trade in 2022 at all.
The trading signal and risk sizing inside 2022 remain fully point-in-time
regardless (they only ever look at closes/vol at or before the rebalance
date). Every subsequent year (2023, 2024, 2025, 2026) uses the strict
prior-year rule with no exception, since that data exists.

IS 2022-01-01..2024-12-31, OOS 2025-01-01..2026-07-31 (capped at 07-31, not
08-18, because the funding archive ends there - docs/DATA-INVENTORY.md #14b -
and a strategy that pays real funding cannot be measured past its horizon).
Select on IS only. The sweep below is IS-only by construction and refuses to
run if --split oos sneaks in; the OOS split is not read in this session.
"""
import argparse
import json
import os

import numpy as np
import pandas as pd

import i11_core

BASE = os.path.dirname(os.path.abspath(__file__))
RESULTS_DIR = os.path.join(BASE, "results")

IS_START, IS_END = "2022-01-01", "2024-12-31"
OOS_START, OOS_END = "2025-01-01", "2026-07-31"

COST_ONE_WAY = 8.0
FORMATIONS = [14, 30, 60, 90, 120]     # days
REBALS = [7, 14, 30]                   # days
SIZINGS = ["invvol", "equal"]
LIQUID_N = 30
MIN_DAYS = 200                          # PREREG section 2, fixed, not swept

TARGET_VOL = 0.25                       # PREREG section 3.4, fixed, not swept
MAX_LEVERAGE = 3.0                      # PREREG section 3.4, fixed, not swept
VOL_WINDOW = 30


# --------------------------------------------------------------------------
# universe
# --------------------------------------------------------------------------

def build_universe_by_year(daily, years, n, min_days=MIN_DAYS):
    """{year: [symbols]}, via i11_core.pit_universe() (strict prior-year
    PIT) for every year that has prior-year data anywhere in the archive.

    See module docstring: crypto data starts exactly 2022-01-01, so year
    2022 has no 2021 data for any symbol. When that happens (checked
    generically, not hardcoded to 2022, in case the archive's start date
    ever changes) this falls back to i11_core._rank_by_year(daily, year,
    n, min_days) - ranking 2022 on its own full-year volume - printing a
    loud, explicit disclosure. This is the ONLY place in the codebase that
    bends the point-in-time rule, and it bends it only for universe
    membership, only for the one year with literally zero prior-year rows.
    """
    out = {}
    for y in years:
        has_prior = any((df.index.year == y - 1).any() for df in daily.values())
        if has_prior:
            out[y] = i11_core.pit_universe(daily, y, n, min_days)
        else:
            print(f"i11_tsmom_bt: NO {y - 1} DATA EXISTS ANYWHERE IN THE ARCHIVE - "
                  f"bootstrapping {y}'s universe from {y}'s OWN full-year volume. "
                  f"One-time disclosed exception (docs/DATA-INVENTORY.md #14: crypto "
                  f"data starts 2022-01-01, there is no 2021 data to rank {y} on). "
                  f"Confined to universe membership only; the signal and risk sizing "
                  f"inside {y} stay strictly point-in-time.", flush=True)
            out[y] = i11_core._rank_by_year(daily, y, n, min_days)
    return out


def build_close_panel(daily):
    return pd.DataFrame({s: df["close"] for s, df in daily.items()}).sort_index()


# --------------------------------------------------------------------------
# base (pre-leverage) weights
# --------------------------------------------------------------------------

def build_base_weights(px, universe_by_year, formation_d, rebal_d, sizing, idx,
                        mode="real", rng=None):
    """DAILY, forward-filled, gross-1x-pre-leverage target weights.

    px: FULL daily close panel (must include history before idx[0], so the
    F-day lookback at the first rebalance is real, not padded).
    idx: the daily calendar to produce weights over (a slice of px.index).
    mode: real | null_flip (every s_i -> -s_i) | null_random (signs of the
    live symbols redrawn independently, same magnitude/eligibility
    structure - "matched turnover").
    """
    cols = px.columns
    logret = np.log(px / px.shift(1))
    vol30 = i11_core.realised_vol(logret, window=VOL_WINDOW)  # ends at t inclusive

    rebal_dates = idx[::rebal_d]
    rows = []
    for t in rebal_dates:
        pos = px.index.get_loc(t)
        cur = pd.Series(0.0, index=cols)
        if pos >= formation_d:
            p_now = px.iloc[pos]
            p_then = px.iloc[pos - formation_d]
            with np.errstate(invalid="ignore", divide="ignore"):
                sig = np.sign(p_now / p_then - 1.0)
            if mode == "null_flip":
                sig = -sig
            v = vol30.iloc[pos]
            elig = universe_by_year.get(int(t.year), [])
            elig_mask = pd.Series(cols.isin(elig), index=cols)
            live = sig.notna() & v.notna() & elig_mask
            n_live = int(live.sum())
            if n_live >= 2:
                if mode == "null_random":
                    live_idx = sig.index[live]
                    sig = sig.copy()
                    sig.loc[live_idx] = rng.choice([-1.0, 1.0], size=len(live_idx))
                v_live = v[live].to_numpy(dtype=float)
                floor = float(np.percentile(v_live, 10))
                v_floored = v.where(live).clip(lower=floor)
                if sizing == "invvol":
                    raw = (sig / v_floored).where(live)
                else:
                    raw = sig.where(live)
                gross = float(raw.abs().sum())
                if gross > 0:
                    cur = (raw / gross).reindex(cols).fillna(0.0)
        rows.append(cur.rename(t))
    base = pd.DataFrame(rows)
    return base.reindex(idx).ffill().fillna(0.0)


# --------------------------------------------------------------------------
# full run: base weights -> vol-target leverage -> real simulation
# --------------------------------------------------------------------------

def run(daily, px, formation_d, rebal_d, sizing, start, end, liquid_n,
        mode="real", seed=7, cost_one_way=COST_ONE_WAY, min_days=MIN_DAYS,
        universe_by_year=None, funding_wide=None):
    rng = np.random.default_rng(seed)
    idx_all = px.index
    idx = idx_all[(idx_all >= pd.Timestamp(start)) & (idx_all <= pd.Timestamp(end))]
    if len(idx) < 2:
        return pd.DataFrame(columns=["price", "funding", "cost", "ret", "turnover", "gross"]), {}

    if universe_by_year is None:
        years = sorted(set(idx.year))
        universe_by_year = build_universe_by_year(daily, years, liquid_n, min_days)
    all_syms = sorted({s for syms in universe_by_year.values() for s in syms})
    px_u = px[[c for c in px.columns if c in all_syms]]

    base = build_base_weights(px_u, universe_by_year, formation_d, rebal_d,
                               sizing, idx, mode=mode, rng=rng)

    # Vol estimate driving the leverage: trailing 30d realised vol of the
    # BASE (gross-1x, pre-leverage) book's own price-only daily returns.
    # Standard vol-targeting construction (see module docstring) - avoids
    # the circularity of estimating vol from a series whose own leverage
    # depends on that same estimate.
    base_sim = i11_core.simulate_book(base, px_u, funding_wide=None, cost_one_way=0.0)
    base_ret = base_sim["price"]  # indexed at the realisation day (t+1)
    vol_daily = i11_core.realised_vol(base_ret, window=VOL_WINDOW).reindex(idx).ffill()
    # day t's decision may only use vol computed from returns REALISED
    # strictly before t - shift(1) turns "vol known as of the end of today"
    # into "vol known at the start of today", i.e. at the decision instant.
    vol_known = vol_daily.shift(1)

    k = (TARGET_VOL / vol_known).clip(upper=MAX_LEVERAGE)
    k = k.where(vol_known.notna() & (vol_known > 0), 1.0)  # warm-up: unlevered
    rebal_dates = idx[::rebal_d]
    k_at_rebal = k.reindex(rebal_dates)
    lev = k_at_rebal.reindex(idx).ffill().fillna(1.0)

    weights = base.mul(lev, axis=0)

    if funding_wide is None:
        funding_wide = i11_core.load_funding_wide(all_syms)
    sim = i11_core.simulate_book(weights, px_u, funding_wide=funding_wide,
                                  cost_one_way=cost_one_way)
    return sim, universe_by_year


# --------------------------------------------------------------------------
# self-check
# --------------------------------------------------------------------------

def _synthetic_price_panel(n_days=250, n_syms=4, seed=0, spike_day=None,
                            spike_symbol=None, spike_mult=5.0, start="2022-01-01"):
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start, periods=n_days, freq="D")
    cols = [f"SYN{i}" for i in range(n_syms)]
    logret = rng.normal(0.0002, 0.02, size=(n_days, n_syms))
    px = 100.0 * np.exp(np.cumsum(logret, axis=0))
    df = pd.DataFrame(px, index=idx, columns=cols)
    if spike_day is not None:
        df.loc[df.index[spike_day]:, spike_symbol] *= spike_mult
    return df


def self_check():
    print("-- self-checks --")

    # 1. NO LOOKAHEAD IN SIGNAL. A future price spike must not change any
    # weight decided before it happens: rerun on data truncated right at
    # the last rebalance and compare that rebalance's weight vector to the
    # one produced when the (future, post-truncation) spike is present.
    full = _synthetic_price_panel(n_days=250, spike_day=201, spike_symbol="SYN0")
    truncated = full.iloc[:201]  # ends exactly at the rebalance date, spike not yet in the data
    uby = {2022: list(full.columns)}
    idx_full = full.index[full.index <= full.index[200]]
    idx_trunc = truncated.index
    w_full = build_base_weights(full, uby, formation_d=30, rebal_d=14,
                                 sizing="invvol", idx=idx_full)
    w_trunc = build_base_weights(truncated, uby, formation_d=30, rebal_d=14,
                                  sizing="invvol", idx=idx_trunc)
    last_t = idx_trunc[-1]
    assert last_t in w_full.index and last_t in w_trunc.index
    diff = (w_full.loc[last_t] - w_trunc.loc[last_t]).abs().max()
    assert diff < 1e-12, f"a future spike changed a weight decided before it: diff={diff}"
    print("  no-lookahead in signal (future spike does not move a prior decision): PASS")

    # 2. NO LOOKAHEAD IN UNIVERSE. A symbol listed mid-year must be absent
    # from the following year's PIT universe (insufficient prior-year
    # history), while a symbol with a full prior year is included.
    idx2 = pd.date_range("2022-01-01", "2023-12-31", freq="D")
    ones = pd.Series(1.0, index=idx2)

    def mk(vol, start_date):
        d = pd.DataFrame({"close": ones.copy(), "volume": ones.copy() * vol}, index=idx2)
        d.loc[:pd.Timestamp(start_date) - pd.Timedelta(1, unit="D")] = np.nan
        return d.dropna()

    daily_syn = {
        "OLD_A": mk(1000.0, "2022-01-01"),   # full 2022 history
        "OLD_B": mk(500.0, "2022-01-01"),    # full 2022 history
        "NEWMID": mk(999999.0, "2022-08-01"),  # ~150 days of 2022 - below min_days=200
    }
    uni_2023 = i11_core.pit_universe(daily_syn, 2023, n=10, min_days=200)
    assert "NEWMID" not in uni_2023, uni_2023
    assert "OLD_A" in uni_2023 and "OLD_B" in uni_2023, uni_2023
    print("  no-lookahead in universe (mid-year listing excluded from next year): PASS")

    # real-data smoke run, small and short, used by checks 3-6 below
    daily = i11_core.load_daily()
    px = build_close_panel(daily)
    years = [2022]
    uby_real = build_universe_by_year(daily, years, n=8, min_days=MIN_DAYS)
    all_syms = sorted({s for v in uby_real.values() for s in v})
    assert len(all_syms) >= 4, f"too few symbols in the real smoke-test universe: {all_syms}"
    fw = i11_core.load_funding_wide(all_syms)

    sim_real, _ = run(daily, px, formation_d=30, rebal_d=14, sizing="invvol",
                       start="2022-01-01", end="2022-09-30", liquid_n=8,
                       mode="real", universe_by_year=uby_real, funding_wide=fw)
    assert not sim_real.empty

    # 3. RETURN IDENTITY. ret == price + funding - cost exactly, and the
    # compounded equity curve matches stats()'s own total return.
    resid = (sim_real["ret"] - (sim_real["price"] + sim_real["funding"] - sim_real["cost"])).abs().max()
    assert resid < 1e-12, resid
    m = i11_core.stats(sim_real)
    eq_manual = float(np.prod(1.0 + sim_real["ret"].to_numpy()) - 1.0) * 100
    # stats() rounds total_return_pct to 3dp; compare within that rounding
    assert abs(eq_manual - m["total_return_pct"]) < 5e-3, (eq_manual, m["total_return_pct"])
    print(f"  return identity price+funding-cost==ret (max resid {resid:.2e}) "
          f"and equity curve == compounded returns: PASS")

    # 4. NULL_FLIP MIRRORS GROSS. Flipping every sign flips the gross
    # (pre-cost, pre-funding) PRICE return exactly, row for row.
    sim_flip, _ = run(daily, px, formation_d=30, rebal_d=14, sizing="invvol",
                       start="2022-01-01", end="2022-09-30", liquid_n=8,
                       mode="null_flip", universe_by_year=uby_real, funding_wide=fw)
    aligned = sim_real["price"].align(sim_flip["price"], join="inner")
    assert len(aligned[0]) > 20
    max_mismatch = (aligned[0] + aligned[1]).abs().max()
    assert max_mismatch < 1e-9, max_mismatch
    print(f"  null_flip mirrors the gross price leg exactly (max mismatch {max_mismatch:.2e}): PASS")

    # 5. TURNOVER ACCOUNTING. total cost bps == cost_one_way * total
    # one-way turnover, to floating point, on the real smoke run.
    total_cost_bps = float(sim_real["cost"].sum() * 1e4)
    total_turnover = float(sim_real["turnover"].sum())
    expected = COST_ONE_WAY * total_turnover
    assert abs(total_cost_bps - expected) < 1e-9, (total_cost_bps, expected)
    print(f"  turnover accounting: total_cost_bps ({total_cost_bps:.6f}) == "
          f"{COST_ONE_WAY} * total_turnover ({total_turnover:.6f}): PASS")

    # 6. LEVERAGE CAP BINDS. Adversarial synthetic case: near-zero-vol
    # prices (so TARGET_VOL/vol would be huge without the cap) must still
    # respect gross <= MAX_LEVERAGE, and the cap must actually engage.
    idx6 = pd.date_range("2022-01-01", periods=200, freq="D")
    quiet = pd.DataFrame(
        {f"Q{i}": 100.0 * (1.0 + 0.00001 * np.sin(np.arange(200) + i)) for i in range(6)},
        index=idx6)
    uby6 = {2022: list(quiet.columns)}
    sim6, _ = run({s: pd.DataFrame({"close": quiet[s], "volume": pd.Series(1.0, index=idx6),
                                     "open": quiet[s], "high": quiet[s], "low": quiet[s]})
                   for s in quiet.columns},
                  quiet, formation_d=14, rebal_d=7, sizing="invvol",
                  start="2022-01-01", end="2022-07-19", liquid_n=6,
                  mode="real", universe_by_year=uby6, funding_wide=pd.DataFrame())
    assert not sim6.empty
    max_gross = float(sim6["gross"].max())
    assert max_gross <= MAX_LEVERAGE + 1e-9, max_gross
    assert max_gross >= MAX_LEVERAGE - 1e-6, (
        f"cap never engaged in an adversarial near-zero-vol case: max_gross={max_gross}")
    print(f"  leverage cap binds (near-zero-vol book: max gross {max_gross:.4f}, "
          f"cap {MAX_LEVERAGE}): PASS")

    # 7. FUNDING SIGN. A long in positive funding LOSES; a short GAINS.
    # Cross-validated against crypto_funding.funding_bps() directly on real
    # BTCUSDT data, and against our own vectorised simulate_book().
    from crypto_funding import funding_bps as _funding_bps
    from crypto_funding import load as _fund_load
    fdf = _fund_load("BTCUSDT")
    assert not fdf.empty, "self-check needs real BTCUSDT funding data"
    pos = fdf[fdf["rate"] > 0]
    assert not pos.empty
    i_mid = len(pos) // 2
    t0 = pos["datetime"].iloc[i_mid] - pd.Timedelta(1, unit="h")
    t1 = pos["datetime"].iloc[i_mid] + pd.Timedelta(1, unit="h")
    long_cost_bps = _funding_bps("BTCUSDT", t0, t1, +1)
    short_cost_bps = _funding_bps("BTCUSDT", t0, t1, -1)
    assert long_cost_bps > 0 > short_cost_bps, (long_cost_bps, short_cost_bps)

    day0 = pd.Timestamp(t0.date())
    day1 = day0 + pd.Timedelta(1, unit="D")
    weights_long = pd.DataFrame({"BTCUSDT": [1.0, 1.0]}, index=[day0, day1])
    weights_short = pd.DataFrame({"BTCUSDT": [-1.0, -1.0]}, index=[day0, day1])
    close_flat = pd.DataFrame({"BTCUSDT": [100.0, 100.0]}, index=[day0, day1])
    fw_btc = i11_core.load_funding_wide(["BTCUSDT"])
    sim_long = i11_core.simulate_book(weights_long, close_flat, funding_wide=fw_btc, cost_one_way=0.0)
    sim_short = i11_core.simulate_book(weights_short, close_flat, funding_wide=fw_btc, cost_one_way=0.0)
    f_idx = fw_btc.index.values
    fa = np.searchsorted(f_idx, np.datetime64(day0), side="right")
    fb = np.searchsorted(f_idx, np.datetime64(day1), side="right")
    settle_sum = float(np.nansum(fw_btc["BTCUSDT"].to_numpy()[fa:fb]))
    expected_long_fund = -1.0 * settle_sum
    assert abs(float(sim_long["funding"].iloc[0]) - expected_long_fund) < 1e-12
    assert float(sim_long["funding"].iloc[0]) < 0.0, "long must LOSE when funding is positive"
    assert float(sim_short["funding"].iloc[0]) > 0.0, "short must GAIN when funding is positive"
    assert abs(float(sim_long["funding"].iloc[0]) + float(sim_short["funding"].iloc[0])) < 1e-12
    # cross-check against funding_bps() on this exact window (side +1/-1)
    bps_long = _funding_bps("BTCUSDT", day0, day1, +1)
    bps_short = _funding_bps("BTCUSDT", day0, day1, -1)
    assert abs(float(sim_long["funding"].iloc[0]) - (-1.0 * bps_long / 1e4)) < 1e-9
    assert abs(float(sim_short["funding"].iloc[0]) - (1.0 * bps_long / 1e4)) < 1e-9
    print(f"  funding sign (long loses {sim_long['funding'].iloc[0] * 1e4:.4f}bps, "
          f"short gains {sim_short['funding'].iloc[0] * 1e4:.4f}bps; matches "
          f"funding_bps() and is symmetric): PASS")

    print("ALL SELF-CHECKS PASS")


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="is", choices=["is", "oos"])
    ap.add_argument("--formation-d", type=int, default=30)
    ap.add_argument("--rebal-d", type=int, default=14)
    ap.add_argument("--sizing", default="invvol", choices=["invvol", "equal"])
    ap.add_argument("--liquid-n", type=int, default=LIQUID_N)
    ap.add_argument("--mode", default="all",
                     choices=["real", "null_random", "null_flip", "all"])
    ap.add_argument("--cost-one-way", type=float, default=COST_ONE_WAY)
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--self-check", action="store_true")
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    if a.self_check:
        self_check()
        return

    daily = i11_core.load_daily()
    px = build_close_panel(daily)
    print(f"daily px {px.shape}, source={i11_core.LAST_LOAD_SOURCE}, "
          f"symbols={i11_core.LAST_LOAD_N_SYMBOLS}, skipped={i11_core.LAST_LOAD_N_SKIPPED}",
          flush=True)

    if a.sweep:
        if a.split != "is":
            raise SystemExit("sweep is IS-only by design")
        years = sorted(set(pd.date_range(IS_START, IS_END, freq="D").year))
        universe_by_year = build_universe_by_year(daily, years, a.liquid_n, MIN_DAYS)
        all_syms = sorted({s for v in universe_by_year.values() for s in v})
        print(f"IS PIT liquid-{a.liquid_n} universe, union across {years}: "
              f"{len(all_syms)} symbols", flush=True)
        funding_wide = i11_core.load_funding_wide(all_syms)

        rows = []
        for F in FORMATIONS:
            for R in REBALS:
                for S in SIZINGS:
                    sim, _ = run(daily, px, F, R, S, IS_START, IS_END, a.liquid_n,
                                 mode="real", cost_one_way=a.cost_one_way,
                                 universe_by_year=universe_by_year,
                                 funding_wide=funding_wide)
                    m = i11_core.stats(sim)
                    m.update(formation_d=F, rebal_d=R, sizing=S)
                    rows.append(m)
                    print("F=%-3d R=%-3d sizing=%-6s | sharpe %7s cagr %8s dd %8s t %6s "
                          "gross %5s turnover %7s" % (
                              F, R, S, m.get("sharpe"), m.get("cagr_pct"),
                              m.get("max_dd_pct"), m.get("tstat"),
                              m.get("avg_gross_leverage"), m.get("ann_turnover")),
                          flush=True)
        rows.sort(key=lambda z: -(z.get("sharpe") if z.get("sharpe") is not None else -99))
        p = a.out or os.path.join(RESULTS_DIR, "i11_tsmom_sweep_is.json")
        json.dump(rows, open(p, "w"), indent=1, default=str)
        print(f"\nTOP 10 by Sharpe -> {p}")
        for m in rows[:10]:
            print("  F=%-3d R=%-3d %-6s sharpe %6s cagr %8s%% dd %8s%% t %6s" % (
                m["formation_d"], m["rebal_d"], m["sizing"], m.get("sharpe"),
                m.get("cagr_pct"), m.get("max_dd_pct"), m.get("tstat")))
        return

    if a.split == "oos":
        raise SystemExit("OOS split is locked for this session - not to be run "
                          "until the IS gate (PREREG-I11.md section 6) is passed.")

    start, end = IS_START, IS_END
    modes = ["real", "null_random", "null_flip"] if a.mode == "all" else [a.mode]
    res = {}
    for m in modes:
        sim, uby = run(daily, px, a.formation_d, a.rebal_d, a.sizing, start, end,
                        a.liquid_n, mode=m, cost_one_way=a.cost_one_way)
        res[m] = i11_core.stats(sim)
    meta = dict(split=a.split, formation_d=a.formation_d, rebal_d=a.rebal_d,
                sizing=a.sizing, liquid_n=a.liquid_n, start=start, end=end,
                cost_one_way=a.cost_one_way, source=i11_core.LAST_LOAD_SOURCE)
    p = a.out or os.path.join(RESULTS_DIR, f"i11_tsmom_{a.split}.json")
    json.dump(dict(meta=meta, results=res), open(p, "w"), indent=1, default=str)

    print(f"\n=== {a.split.upper()} F={a.formation_d}d R={a.rebal_d}d sizing={a.sizing} "
          f"liquid-{a.liquid_n} cost={a.cost_one_way}bps ===")
    print("%-12s %7s %8s %8s %7s %8s %8s %8s" % (
        "mode", "sharpe", "cagr%", "maxDD%", "t", "price", "fund", "cost"))
    for m, v in res.items():
        print("%-12s %7s %8s %8s %7s %8s %8s %8s" % (
            m, v.get("sharpe"), v.get("cagr_pct"), v.get("max_dd_pct"),
            v.get("tstat"), v.get("price_bps"), v.get("funding_bps"),
            v.get("cost_bps")))
    print("per-year:", json.dumps(res[modes[0]].get("per_year_pct", {})))
    print(f"-> {p}")


if __name__ == "__main__":
    main()
