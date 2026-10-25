#!/usr/bin/env python
"""I11 Family B - cross-sectional low-volatility / betting-against-beta on
Binance USDS-M perps.

Locked spec: docs/PREREG-I11.md section 7b (family B). Independent of Family
A (i11_tsmom_bt.py) and runnable whether A passes or fails - A was rejected
at the IS gate (zero of 30 cells reached |t| >= 2), so this is the next
family in the register, not a rescue of A.

Mechanism claim: low-volatility perps deliver a better risk-adjusted return
than high-volatility perps, so a dollar-neutral book long the lowest-vol
names and short the highest-vol names earns a positive risk-adjusted return
net of costs. The friction argument is that volatility ranks are highly
persistent, so realised turnover should be the lowest of any cross-sectional
signal tried in this repo.

Design:
  1. universe: PIT liquid-N, i11_core.pit_universe() via i11_tsmom_bt's
     build_universe_by_year() (same PIT semantics as Family A, including its
     one disclosed 2022 bootstrap exception - see that module's docstring).
  2. signal: rank eligible symbols by trailing realised vol over a lookback
     of V days (i11_core.realised_vol()), computed on closes at/before the
     rebalance date t. Lowest-vol K -> long leg, highest-vol K -> short leg.
  3. book: within each leg, weight is either equal (1/K per symbol) or
     invvol (inverse trailing-vol weighted), vol floored at the 10th
     percentile of that day's eligible cross-section (same floor rationale
     as Family A - stop a dead-quiet symbol taking infinite size). Each leg
     is normalised to occupy exactly half of gross, so the book is
     dollar-neutral to floating point at every rebalance and total gross is
     1.0 pre-leverage.
  4. vol targeting: identical construction to Family A - lever the gross-1x
     base book to TARGET_VOL=25% annualised using the base book's OWN
     trailing 30d realised vol, known strictly before the rebalance decision
     (shift(1)), gross capped at MAX_LEVERAGE=3.0. Neither constant is
     swept.
  5. hold R days, no stops/targets. Exit mix is 100% time-based - there is
     no stop-loss, no take-profit, no price exit of any kind.
  6. costs: 8bps one-way on turnover (i11_core.simulate_book), real funding
     via i11_core.load_funding_wide() (backed by crypto_funding.py) on held
     notional. Never a flat approximation.

IS 2022-01-01..2024-12-31, OOS 2025-01-01..2026-07-31 (same cap as Family A,
funding archive ends there). Select on IS only. The sweep below is IS-only
by construction and refuses to run if --split oos sneaks in; the OOS split
is not read in this session (docs/PREREG-I11.md section 6 gate, applied
independently to this family).
"""
import argparse
import json
import os
import time

import numpy as np
import pandas as pd

import i11_core
from i11_tsmom_bt import build_close_panel, build_universe_by_year

BASE = os.path.dirname(os.path.abspath(__file__))
RESULTS_DIR = os.path.join(BASE, "results")

IS_START, IS_END = "2022-01-01", "2024-12-31"
OOS_START, OOS_END = "2025-01-01", "2026-07-31"

COST_ONE_WAY = 8.0
VOL_LOOKBACKS = [20, 30, 60, 90]     # days, V
K_SIDES = [3, 5, 8]                  # symbols per side, K
REBALS = [7, 14, 30]                 # days, R
SIZINGS = ["equal", "invvol"]
LIQUID_N = 30
MIN_DAYS = 200                        # PREREG section 2, fixed, not swept

TARGET_VOL = 0.25                     # PREREG section 3.4 constant, fixed, not swept
MAX_LEVERAGE = 3.0                    # fixed, not swept
VOL_WINDOW = 30                       # window for the strategy's OWN vol used in vol-targeting


# --------------------------------------------------------------------------
# base (pre-leverage) weights
# --------------------------------------------------------------------------

def _leg_weights(syms, sizing, v_floored):
    """Weights for one leg (a list/Index of symbols), normalised so the leg
    sums to exactly 1.0 within itself. Caller scales by 0.5 to make the leg
    occupy half of total gross (dollar neutrality)."""
    if sizing == "invvol":
        raw = 1.0 / v_floored.reindex(syms)
    else:
        raw = pd.Series(1.0, index=syms)
    return raw / raw.sum()


def build_base_weights(px, universe_by_year, vol_lookback, k_side, rebal_d,
                        sizing, idx, mode="real", rng=None):
    """DAILY, forward-filled, gross-1x-pre-leverage target weights: long the
    lowest-vol k_side eligible symbols, short the highest-vol k_side,
    dollar-neutral (each leg exactly 0.5 of gross).

    px: FULL daily close panel (must include history before idx[0], so the
    V-day vol lookback at the first rebalance is real, not padded).
    idx: the daily calendar to produce weights over (a slice of px.index).
    mode: real | null_flip (long/short leg assignment swapped on the SAME
    selected symbols - exact sign mirror) | null_random (same selected
    2*k_side symbols, long/short assignment redrawn independently - matched
    turnover, membership from the real ranking, direction random).
    """
    cols = px.columns
    logret = np.log(px / px.shift(1))
    vol = i11_core.realised_vol(logret, window=vol_lookback)  # ends at t inclusive, no lookahead

    rebal_dates = idx[::rebal_d]
    rows = []
    for t in rebal_dates:
        pos = px.index.get_loc(t)
        cur = pd.Series(0.0, index=cols)
        elig = universe_by_year.get(int(t.year), [])
        elig_mask = pd.Series(cols.isin(elig), index=cols)
        v = vol.iloc[pos]
        live = v.notna() & elig_mask
        n_live = int(live.sum())
        if n_live >= 2 * k_side:
            v_live = v[live]
            order = v_live.sort_values(kind="mergesort")  # ascending: lowest vol first
            low_syms = order.index[:k_side]     # lowest vol -> long leg (real mode)
            high_syms = order.index[-k_side:]   # highest vol -> short leg (real mode)

            if mode == "null_flip":
                long_syms, short_syms = high_syms, low_syms
            elif mode == "null_random":
                chosen = np.array(list(low_syms) + list(high_syms))
                rr = rng.permutation(chosen)
                long_syms, short_syms = rr[:k_side], rr[k_side:2 * k_side]
            else:
                long_syms, short_syms = low_syms, high_syms

            floor = float(np.percentile(v_live.to_numpy(dtype=float), 10))
            v_floored = v_live.clip(lower=floor)

            long_w = _leg_weights(long_syms, sizing, v_floored) * 0.5
            short_w = _leg_weights(short_syms, sizing, v_floored) * 0.5

            cur.loc[long_w.index] = long_w.to_numpy()
            cur.loc[short_w.index] = -short_w.to_numpy()
        rows.append(cur.rename(t))
    base = pd.DataFrame(rows)
    return base.reindex(idx).ffill().fillna(0.0)


# --------------------------------------------------------------------------
# full run: base weights -> vol-target leverage -> real simulation
# --------------------------------------------------------------------------

def run(daily, px, vol_lookback, k_side, rebal_d, sizing, start, end, liquid_n,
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

    base = build_base_weights(px_u, universe_by_year, vol_lookback, k_side,
                               rebal_d, sizing, idx, mode=mode, rng=rng)

    # Vol estimate driving the leverage: trailing 30d realised vol of the
    # BASE (gross-1x, pre-leverage) book's own price-only daily returns.
    # Identical construction to Family A - see i11_tsmom_bt.run() docstring
    # for why this avoids circularity.
    base_sim = i11_core.simulate_book(base, px_u, funding_wide=None, cost_one_way=0.0)
    base_ret = base_sim["price"]
    vol_daily = i11_core.realised_vol(base_ret, window=VOL_WINDOW).reindex(idx).ffill()
    vol_known = vol_daily.shift(1)  # known strictly before the decision, no lookahead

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

def _synthetic_price_panel(n_days=250, n_syms=8, seed=0, spike_day=None,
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

    # 1. NO LOOKAHEAD IN THE VOL SIGNAL. A future price spike must not change
    # any weight decided before it happens: rerun on data truncated right at
    # the last rebalance and compare that rebalance's weight vector to the
    # one produced when the (future, post-truncation) spike is present.
    full = _synthetic_price_panel(n_days=250, n_syms=8, spike_day=201, spike_symbol="SYN0")
    truncated = full.iloc[:201]  # ends exactly at the rebalance date, spike not yet in the data
    uby = {2022: list(full.columns)}
    idx_full = full.index[full.index <= full.index[200]]
    idx_trunc = truncated.index
    w_full = build_base_weights(full, uby, vol_lookback=30, k_side=3, rebal_d=14,
                                 sizing="invvol", idx=idx_full)
    w_trunc = build_base_weights(truncated, uby, vol_lookback=30, k_side=3, rebal_d=14,
                                  sizing="invvol", idx=idx_trunc)
    last_t = idx_trunc[-1]
    assert last_t in w_full.index and last_t in w_trunc.index
    diff = (w_full.loc[last_t] - w_trunc.loc[last_t]).abs().max()
    assert diff < 1e-12, f"a future spike changed a weight decided before it: diff={diff}"
    print("  1. no-lookahead in the vol signal (future spike does not move a prior decision): PASS")

    # 2. NO LOOKAHEAD IN THE UNIVERSE. A symbol listed mid-year must be
    # absent from the following year's PIT universe (insufficient
    # prior-year history), while a symbol with a full prior year is
    # included. Tests i11_core.pit_universe() directly, same as Family A.
    idx2 = pd.date_range("2022-01-01", "2023-12-31", freq="D")
    ones = pd.Series(1.0, index=idx2)

    def mk(vol, start_date):
        d = pd.DataFrame({"close": ones.copy(), "volume": ones.copy() * vol}, index=idx2)
        d.loc[:pd.Timestamp(start_date) - pd.Timedelta(1, unit="D")] = np.nan
        return d.dropna()

    daily_syn = {
        "OLD_A": mk(1000.0, "2022-01-01"),     # full 2022 history
        "OLD_B": mk(500.0, "2022-01-01"),      # full 2022 history
        "NEWMID": mk(999999.0, "2022-08-01"),  # ~150 days of 2022 - below min_days=200
    }
    uni_2023 = i11_core.pit_universe(daily_syn, 2023, n=10, min_days=200)
    assert "NEWMID" not in uni_2023, uni_2023
    assert "OLD_A" in uni_2023 and "OLD_B" in uni_2023, uni_2023
    print("  2. no-lookahead in the universe (mid-year listing excluded from next year): PASS")

    # 3. DOLLAR NEUTRALITY. Long notional equals short notional at every
    # rebalance, to floating point - checked on both sizing modes over the
    # full synthetic panel above (includes the warm-up period, where both
    # sides are legitimately zero).
    for sizing in ("equal", "invvol"):
        b = build_base_weights(full, uby, vol_lookback=30, k_side=3, rebal_d=14,
                                sizing=sizing, idx=idx_full)
        long_sum = b.clip(lower=0.0).sum(axis=1)
        short_sum = (-b.clip(upper=0.0)).sum(axis=1)
        neut_diff = (long_sum - short_sum).abs().max()
        assert neut_diff < 1e-9, (sizing, neut_diff)
    print(f"  3. dollar neutrality (long==short notional every rebalance, max diff {neut_diff:.2e}): PASS")

    # real-data smoke run, small and short, used by checks 4-6 below
    daily = i11_core.load_daily()
    px = build_close_panel(daily)
    years = [2022]
    uby_real = build_universe_by_year(daily, years, n=16, min_days=MIN_DAYS)
    all_syms = sorted({s for v in uby_real.values() for s in v})
    assert len(all_syms) >= 10, f"too few symbols in the real smoke-test universe: {all_syms}"
    fw = i11_core.load_funding_wide(all_syms)

    sim_real, _ = run(daily, px, vol_lookback=30, k_side=5, rebal_d=14, sizing="invvol",
                       start="2022-01-01", end="2022-09-30", liquid_n=16,
                       mode="real", universe_by_year=uby_real, funding_wide=fw)
    assert not sim_real.empty

    # 4. RETURN IDENTITY. ret == price + funding - cost exactly, and the
    # compounded equity curve matches stats()'s own total return.
    resid = (sim_real["ret"] - (sim_real["price"] + sim_real["funding"] - sim_real["cost"])).abs().max()
    assert resid < 1e-12, resid
    m = i11_core.stats(sim_real)
    eq_manual = float(np.prod(1.0 + sim_real["ret"].to_numpy()) - 1.0) * 100
    assert abs(eq_manual - m["total_return_pct"]) < 5e-3, (eq_manual, m["total_return_pct"])
    print(f"  4. return identity price+funding-cost==ret (max resid {resid:.2e}) "
          f"and equity curve == compounded returns: PASS")

    # 5. NULL_FLIP MIRRORS GROSS. Swapping the long/short leg assignment on
    # the SAME selected symbols flips the gross (pre-cost, pre-funding)
    # PRICE return exactly, row for row.
    sim_flip, _ = run(daily, px, vol_lookback=30, k_side=5, rebal_d=14, sizing="invvol",
                       start="2022-01-01", end="2022-09-30", liquid_n=16,
                       mode="null_flip", universe_by_year=uby_real, funding_wide=fw)
    aligned = sim_real["price"].align(sim_flip["price"], join="inner")
    assert len(aligned[0]) > 20
    max_mismatch = (aligned[0] + aligned[1]).abs().max()
    assert max_mismatch < 1e-9, max_mismatch
    print(f"  5. null_flip mirrors the gross price leg exactly (max mismatch {max_mismatch:.2e}): PASS")

    # 6. TURNOVER ACCOUNTING. total cost bps == cost_one_way * total
    # one-way turnover, to floating point, on the real smoke run.
    total_cost_bps = float(sim_real["cost"].sum() * 1e4)
    total_turnover = float(sim_real["turnover"].sum())
    expected = COST_ONE_WAY * total_turnover
    assert abs(total_cost_bps - expected) < 1e-9, (total_cost_bps, expected)
    print(f"  6. turnover accounting: total_cost_bps ({total_cost_bps:.6f}) == "
          f"{COST_ONE_WAY} * total_turnover ({total_turnover:.6f}): PASS")

    # 7. LEVERAGE CAP BINDS. Adversarial synthetic case: near-zero-vol
    # prices (so TARGET_VOL/vol would be huge without the cap) must still
    # respect gross <= MAX_LEVERAGE, and the cap must actually engage.
    idx7 = pd.date_range("2022-01-01", periods=200, freq="D")
    quiet = pd.DataFrame(
        {f"Q{i}": 100.0 * (1.0 + 0.00001 * np.sin(np.arange(200) + i)) for i in range(8)},
        index=idx7)
    uby7 = {2022: list(quiet.columns)}
    daily_quiet = {s: pd.DataFrame({"close": quiet[s], "volume": pd.Series(1.0, index=idx7),
                                     "open": quiet[s], "high": quiet[s], "low": quiet[s]})
                   for s in quiet.columns}
    sim7, _ = run(daily_quiet, quiet, vol_lookback=14, k_side=3, rebal_d=7, sizing="invvol",
                  start="2022-01-01", end="2022-07-19", liquid_n=8,
                  mode="real", universe_by_year=uby7, funding_wide=pd.DataFrame())
    assert not sim7.empty
    max_gross = float(sim7["gross"].max())
    assert max_gross <= MAX_LEVERAGE + 1e-9, max_gross
    assert max_gross >= MAX_LEVERAGE - 1e-6, (
        f"cap never engaged in an adversarial near-zero-vol case: max_gross={max_gross}")
    print(f"  7. leverage cap binds (near-zero-vol book: max gross {max_gross:.4f}, "
          f"cap {MAX_LEVERAGE}): PASS")

    # 8. FUNDING SIGN. A long in positive funding LOSES; a short GAINS.
    # Cross-validated against crypto_funding.funding_bps() directly on real
    # BTCUSDT data, and against our own vectorised simulate_book() - this
    # exercises i11_core, shared unchanged with Family A.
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
    bps_long = _funding_bps("BTCUSDT", day0, day1, +1)
    assert abs(float(sim_long["funding"].iloc[0]) - (-1.0 * bps_long / 1e4)) < 1e-9
    assert abs(float(sim_short["funding"].iloc[0]) - (1.0 * bps_long / 1e4)) < 1e-9
    print(f"  8. funding sign (long loses {sim_long['funding'].iloc[0] * 1e4:.4f}bps, "
          f"short gains {sim_short['funding'].iloc[0] * 1e4:.4f}bps; matches "
          f"funding_bps() and is symmetric): PASS")

    print("ALL SELF-CHECKS PASS")


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="is", choices=["is", "oos"])
    ap.add_argument("--vol-lookback", type=int, default=30)
    ap.add_argument("--k-side", type=int, default=5)
    ap.add_argument("--rebal-d", type=int, default=14)
    ap.add_argument("--sizing", default="equal", choices=["equal", "invvol"])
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

    t_start = time.time()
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
        for V in VOL_LOOKBACKS:
            for K in K_SIDES:
                for R in REBALS:
                    for S in SIZINGS:
                        sim, _ = run(daily, px, V, K, R, S, IS_START, IS_END, a.liquid_n,
                                     mode="real", cost_one_way=a.cost_one_way,
                                     universe_by_year=universe_by_year,
                                     funding_wide=funding_wide)
                        m = i11_core.stats(sim)
                        m.update(vol_lookback=V, k_side=K, rebal_d=R, sizing=S)
                        rows.append(m)
                        print("V=%-3d K=%-2d R=%-3d sizing=%-6s | sharpe %7s cagr %8s dd %8s t %6s "
                              "gross %5s turnover %7s" % (
                                  V, K, R, S, m.get("sharpe"), m.get("cagr_pct"),
                                  m.get("max_dd_pct"), m.get("tstat"),
                                  m.get("avg_gross_leverage"), m.get("ann_turnover")),
                              flush=True)
        rows.sort(key=lambda z: -(z.get("sharpe") if z.get("sharpe") is not None else -99))
        p = a.out or os.path.join(RESULTS_DIR, "i11b_lowvol_sweep_is.json")
        json.dump(rows, open(p, "w"), indent=1, default=str)
        runtime = time.time() - t_start
        print(f"\nTOP 12 by Sharpe -> {p} (runtime {runtime:.1f}s)")
        for m in rows[:12]:
            print("  V=%-3d K=%-2d R=%-3d %-6s sharpe %6s cagr %8s%% dd %8s%% t %6s" % (
                m["vol_lookback"], m["k_side"], m["rebal_d"], m["sizing"], m.get("sharpe"),
                m.get("cagr_pct"), m.get("max_dd_pct"), m.get("tstat")))
        return

    if a.split == "oos":
        raise SystemExit("OOS split is locked for this session - not to be run "
                          "until the IS gate (PREREG-I11.md section 6) is passed "
                          "for this family.")

    start, end = IS_START, IS_END
    modes = ["real", "null_random", "null_flip"] if a.mode == "all" else [a.mode]
    res = {}
    for m in modes:
        sim, uby = run(daily, px, a.vol_lookback, a.k_side, a.rebal_d, a.sizing,
                        start, end, a.liquid_n, mode=m, cost_one_way=a.cost_one_way)
        res[m] = i11_core.stats(sim)
    meta = dict(split=a.split, vol_lookback=a.vol_lookback, k_side=a.k_side,
                rebal_d=a.rebal_d, sizing=a.sizing, liquid_n=a.liquid_n, start=start, end=end,
                cost_one_way=a.cost_one_way, source=i11_core.LAST_LOAD_SOURCE,
                exit_mix="100% time-based (hold R days, no stop, no target)")
    p = a.out or os.path.join(RESULTS_DIR, f"i11b_lowvol_{a.split}.json")
    json.dump(dict(meta=meta, results=res), open(p, "w"), indent=1, default=str)

    print(f"\n=== {a.split.upper()} V={a.vol_lookback}d K={a.k_side} R={a.rebal_d}d "
          f"sizing={a.sizing} liquid-{a.liquid_n} cost={a.cost_one_way}bps ===")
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
