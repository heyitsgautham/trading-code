#!/usr/bin/env python
"""I13 - liquidation-cascade reversal on Binance perps.

Locked spec: docs/PREREG-I13.md. IS-only sweep, 2022-01-01..2024-12-31. The
OOS split (2025-01-01..2026-07-31) is hard-blocked in main(), same house
convention as i11_tsmom_bt.py / i12_carry_bt.py - the IS gate (PREREG-I13
section 6) has not been passed and no OOS read is authorised this session.

Strategy (PREREG section 3). Hourly bars, PIT liquid-N (i11_core.pit_universe())
perp universe. At each hourly close, per eligible symbol, compute the return
over the trailing W hours, standardised (literally divided, no horizon
scaling) by that symbol's trailing 30-day (720h) HOURLY return volatility.
z <= -Z fires a long (crash) event, z >= +Z fires a short (spike) event.
Entry is a market order at the OPEN of the NEXT hourly bar after the event
bar - no lookahead, closed candles only. Exit is a pure time exit H hours
later, at that bar's open - no stop, no target, by design (PREREG section 2:
brackets have twice produced random-entry-equivalent results in this repo,
so I13 uses a fixed time exit only). Equal notional, at most K=10 concurrent
positions, gross capped at 1.0x, unlevered. Costs 8bps/side (16bps round
trip, default) plus real funding via crypto_funding.funding_bps()'s sign
convention. Long-only and short-only are separate cells, reported
separately (PREREG section 3).

Data sources, all read defensively (skip unreadable/truncated files, count
and report):
  - hourly perp OHLC: data/crypto_perp_1h/{SYM}.csv.gz (298 symbols). Same
    directory i11_core.load_daily()/i12_carry_bt.py already read; load_hourly()
    below is the HOURLY analogue of load_daily() - NOT a call to load_daily()
    itself, because load_daily() resamples straight to DAILY bars and throws
    away the hourly resolution this strategy needs. Its caching pattern
    (per-symbol cache file, mtime-invalidated against the source file) is
    mirrored here, writing to data/cache_crypto_hourly/ instead of
    cache_crypto_daily/, and keeping only the two columns (open, close) this
    strategy actually uses (no OHLC/volume needed for event detection or
    execution).
  - universe: i11_core.load_daily() (full 298-symbol daily resample, already
    cached) + i11_core.pit_universe(), through i11_tsmom_bt.build_universe_by_year()
    for the disclosed year-1 (2022) bootstrap exception - crypto data starts
    exactly 2022-01-01, so 2022 has no prior-year data anywhere in the
    archive (see i11_core.py's module docstring). Same house convention
    already used by I11/I12.
  - funding: real settlements via data/crypto_funding_wide/{SYM}.csv.gz
    (preferred, 297/298 symbols), fallback data/crypto_funding/{SYM}.csv.gz
    (legacy 51-symbol set), loaded through crypto_funding.load(). A
    vectorised cumulative-sum grid is built for speed (this strategy trades
    one leg at a time, not a spot/perp pair, so there is no I12-style /2
    convention here); self-check 6 cross-checks the vectorised sum against
    crypto_funding.funding_bps() directly on real data.

Return convention: gross_return = side_sign * (exit_open / entry_open - 1.0),
side_sign = +1 long, -1 short - a LINEAR sign flip, matching the convention
already used by i11_core.simulate_book (position P&L = sign * (price ratio -
1)), not literal short-sale compounding. This choice is load-bearing for
self-check 7: null_flip must mirror the real leg's gross return EXACTLY,
which only holds under a linear sign flip.

null_flip semantics (PREREG P4, "direction reversed"): the IDENTICAL trade
set as 'real' for the same (W, Z, H, side) - same symbol/entry_bar/exit_bar,
chosen by the same event detection under the same K-cap scheduler - with
side_sign flipped. This differs from I12's null_flip (which independently
re-selects an opposite-signed candidate pool): I13's self-check 7 requires
an EXACT mirror of the gross leg, only achievable by reusing the same trade
set. Disclosed here, not hidden.

null_random semantics (PREREG P4, "random entry times, matched count and
horizon"): draw random (symbol, entry_bar) pairs from the same PIT-eligible,
vol-populated decision-point pool 'real' could have chosen from, run them
through the IDENTICAL K-cap greedy scheduler, same H, truncated to n_real
accepted trades (an oversampled pool makes a shortfall negligible; any
shortfall is reported, not hidden).

Only pandas/numpy - scipy is not installed, t-stats are computed by hand. No
em-dashes. Not committed to git.
"""
import argparse
import json
import os
import sys
import time

import numpy as np
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import crypto_funding as _cf
import i11_core
from i13_data import (  # noqa: F401  (moved out, re-exported for importers)
    CACHE_HOURLY_DIR,
    COST_BPS_SIDE_DEFAULT,
    FUND_FALLBACK_DIR,
    FUND_WIDE_DIR,
    H_GRID,
    IS_END,
    IS_HOURS,
    IS_START,
    K_MAX_CONCURRENT,
    LIQUID_N_DEFAULT,
    MIN_DAYS,
    NULL_RANDOM_OVERSAMPLE,
    NULL_RANDOM_SEED,
    OOS_END,
    OOS_START,
    PERP_1H_DIR,
    RESULTS_DIR,
    SIDE_GRID,
    VOL_WINDOW_H,
    W_GRID,
    Z_GRID,
    _hourly_cache_path,
    _list_symbol_files,
    build_panels,
    build_universe,
    compute_retW,
    compute_vol_h,
    compute_z,
    eligibility_mask,
    load_hourly,
    union_symbols,
)
from i13_engine import (  # noqa: F401  (moved out, re-exported for importers)
    Context,
    _find_funding_source,
    _tstat,
    bar_index,
    build_funding_grid,
    build_trades,
    cell_metrics,
    concurrent_series,
    extract_candidates,
    funding_cumsum_grid,
    funding_frac_for_trades,
    overlap_adjusted_t,
    run_cell,
    schedule_trades,
)

# --------------------------------------------------------------------------
# sweep (locked 72-cell grid, IS only)
# --------------------------------------------------------------------------

def run_sweep(ctx, cost_bps_side=COST_BPS_SIDE_DEFAULT, out_path=None):
    rows = []
    t0 = time.time()
    for side in SIDE_GRID:
        for W in W_GRID:
            for Z in Z_GRID:
                for H in H_GRID:
                    tr, n_invalid = run_cell(ctx, W, Z, H, side, mode="real",
                                              cost_bps_side=cost_bps_side)
                    m = cell_metrics(tr, W, Z, H, side, ctx.is_start_i, ctx.is_end_i)
                    m["n_invalid_price"] = n_invalid
                    rows.append(m)
                    print("side=%-5s W=%-3d Z=%-3s H=%-3d | n=%-6s net %8s t %6s adj_t %6s "
                          "pf %6s conc %5s" % (
                              side, W, Z, H, m.get("n"), m.get("net_bps_per_trade"),
                              m.get("tstat"), m.get("adj_tstat"), m.get("pf"),
                              m.get("avg_concurrent")), flush=True)
    runtime = time.time() - t0
    rows.sort(key=lambda r: -(r.get("net_bps_per_trade") if r.get("net_bps_per_trade")
                               is not None else -1e18))
    out_path = out_path or os.path.join(RESULTS_DIR, "i13_reversal_sweep_is.json")
    meta = dict(is_start=IS_START, is_end=IS_END, is_hours=IS_HOURS,
                liquid_n=ctx.liquid_n, k_max_concurrent=K_MAX_CONCURRENT,
                cost_bps_side=cost_bps_side, n_symbols_loaded=ctx.n_loaded,
                n_symbols_requested=ctx.n_requested, n_symbols_skipped=ctx.n_skipped,
                runtime_sec=round(runtime, 1))
    json.dump(dict(meta=meta, cells=rows), open(out_path, "w"), indent=1, default=str)
    print(f"\nsweep runtime {runtime:.1f}s -> {out_path}")
    print("\nTOP 12 by net bps/trade:")
    for m in rows[:12]:
        print("  side=%-5s W=%-3d Z=%-3s H=%-3d n=%-6s net %8sbps t %6s adj_t %6s "
              "pf %6s frac_pos %6s worst %8s" % (
                  m["side"], m["W"], m["Z"], m["H"], m.get("n"),
                  m.get("net_bps_per_trade"), m.get("tstat"), m.get("adj_tstat"),
                  m.get("pf"), m.get("frac_pos"), m.get("worst_trade_bps")))
    return rows


# --------------------------------------------------------------------------
# mechanism study (P1/P2), separate from the sweep - PREREG section 5
# --------------------------------------------------------------------------

def run_mechanism(ctx, sweep_rows, cost_bps_side=COST_BPS_SIDE_DEFAULT, out_path=None):
    valid = [r for r in sweep_rows if r.get("n", 0) > 0 and r.get("net_bps_per_trade") is not None]
    if not valid:
        raise SystemExit("i13 mechanism study: no cell in the sweep produced any trade - "
                          "cannot pick a (W,H,side) to fix for P1/P2")
    best = max(valid, key=lambda r: r["net_bps_per_trade"])
    W_best, H_best, Z_best, side_best = best["W"], best["H"], best["Z"], best["side"]
    print(f"i13 mechanism: winning cell by net bps/trade = side={side_best} W={W_best} "
          f"Z={Z_best} H={H_best} net={best['net_bps_per_trade']}bps n={best['n']}", flush=True)

    # ---- P1: fixed (W, H, side) = winning combination, vary Z ----
    p1_rows = []
    for Z in Z_GRID:
        tr, _ = run_cell(ctx, W_best, Z, H_best, side_best, mode="real",
                          cost_bps_side=cost_bps_side)
        net_bps = round(float(tr["net"].mean() * 1e4), 3) if not tr.empty else None
        p1_rows.append(dict(Z=Z, n=int(len(tr)), net_bps_per_trade=net_bps))
        print(f"  P1 Z={Z}: n={len(tr)} net_bps={net_bps}", flush=True)
    p1_vals = [r["net_bps_per_trade"] for r in p1_rows]
    p1_monotone = all((p1_vals[i] if p1_vals[i] is not None else -1e18) <=
                       (p1_vals[i + 1] if p1_vals[i + 1] is not None else -1e18)
                       for i in range(len(p1_vals) - 1))

    # ---- P2: fixed (W, Z, side) = winning combination, vary H ----
    p2_rows = []
    for H in H_GRID:
        tr, _ = run_cell(ctx, W_best, Z_best, H, side_best, mode="real",
                          cost_bps_side=cost_bps_side)
        net_bps = float(tr["net"].mean() * 1e4) if not tr.empty else None
        per_hour = round(net_bps / H, 4) if net_bps is not None else None
        p2_rows.append(dict(H=H, n=int(len(tr)),
                             net_bps_per_trade=round(net_bps, 3) if net_bps is not None else None,
                             net_bps_per_hour_held=per_hour))
        print(f"  P2 H={H}: n={len(tr)} net_bps={net_bps} per_hour={per_hour}", flush=True)
    p2_vals = [r["net_bps_per_hour_held"] for r in p2_rows]
    p2_declining = all((p2_vals[i] if p2_vals[i] is not None else 1e18) >=
                        (p2_vals[i + 1] if p2_vals[i + 1] is not None else 1e18)
                        for i in range(len(p2_vals) - 1))

    out = dict(
        winning_cell=dict(W=W_best, Z=Z_best, H=H_best, side=side_best,
                           net_bps_per_trade=best["net_bps_per_trade"], n=best["n"]),
        p1_gradient=dict(fixed=dict(W=W_best, H=H_best, side=side_best),
                          rows=p1_rows, monotone_increasing_in_Z=p1_monotone),
        p2_decay=dict(fixed=dict(W=W_best, Z=Z_best, side=side_best),
                      rows=p2_rows, declining_with_H=p2_declining),
    )
    out_path = out_path or os.path.join(RESULTS_DIR, "i13_mechanism.json")
    json.dump(out, open(out_path, "w"), indent=1, default=str)
    print(f"\nP1 monotone increasing in Z: {p1_monotone}")
    print(f"P2 declining per-hour edge with H: {p2_declining}")
    print(f"-> {out_path}")
    return out


# --------------------------------------------------------------------------
# self-checks
# --------------------------------------------------------------------------

def self_check():
    print("-- self-checks --")

    # ---- 1. NO LOOKAHEAD IN THE EVENT: z at bar t uses only closes <= t,
    # entry is at the OPEN of bar t+1. Synthetic: one symbol, flat baseline
    # with small alternating noise (keeps vol_h nonzero and well-defined),
    # ONE big jump placed exactly at bar E. W=1 makes the 1-bar return at E
    # equal to the jump itself, so z(E) is extreme while z(E-1) (computed
    # from bars strictly before the jump) is not.
    n_bars = 900
    idx1 = pd.date_range("2023-01-01", periods=n_bars, freq="1h")
    ratios = 1.0 + 0.001 * np.sin(np.arange(n_bars))  # tiny nonzero return each step
    ratios[0] = 1.0
    E = 800
    ratios[E] = 1.5  # bar E's OWN return (close[E]/close[E-1]) is a 50% spike
    close1 = 100.0 * np.cumprod(ratios)  # close1[i] = close1[i-1]*ratios[i] for i>=1
    close_df = pd.DataFrame({"SYN": close1}, index=idx1)
    vol_h1 = compute_vol_h(close_df)
    z1 = compute_z(close_df, vol_h1, W=1)
    elig1 = pd.DataFrame(True, index=idx1, columns=["SYN"])

    # the jump is a SPIKE (price up) -> the 'short' side detector (z >= +Z)
    entry_full, sym_full, absz_full = extract_candidates(z1, elig1, Z=3.0, side="short",
                                                           is_start_i=0, is_end_i=n_bars - 1)
    fired_at_E = E in set((entry_full - 1).tolist())  # event bar = entry_bar - 1
    entry_at_E = E in set(entry_full.tolist())
    entry_at_Eplus1 = (E + 1) in set(entry_full.tolist())
    assert fired_at_E, "the jump at bar E must fire an event AT bar E"
    assert not entry_at_E, \
        "a spike realised in bar E's own close must NOT trigger an entry executed AT bar E"
    assert entry_at_Eplus1, \
        "the event at bar E must trigger an entry at bar E+1 (the next bar's open), not later"

    # truncation-invariance: z computed with the full series vs a series
    # truncated to end exactly at bar E-1 (i.e. the jump at E does not exist
    # yet) must agree on every bar <= E-1 - proves z at any bar t uses only
    # closes <= t, independent of what exists after t.
    close_trunc = close_df.iloc[:E]  # bars 0..E-1 only
    vol_h_trunc = compute_vol_h(close_trunc)
    z_trunc = compute_z(close_trunc, vol_h_trunc, W=1)
    cmp_n = E - 1
    diff = (z1["SYN"].iloc[:cmp_n].to_numpy() - z_trunc["SYN"].iloc[:cmp_n].to_numpy())
    diff = diff[np.isfinite(diff)]
    assert len(diff) > 0 and np.nanmax(np.abs(diff)) < 1e-9, \
        f"z-score before the jump must be identical whether or not future data exists, max diff {np.nanmax(np.abs(diff)) if len(diff) else None}"
    print(f"  1. no lookahead in the event (spike realised in bar {E}'s close fires an "
          f"event AT {E}, entry at {E+1} not {E}; z before {E} unchanged by truncating "
          f"the series right after it, max diff {np.nanmax(np.abs(diff)):.2e}): PASS")

    # ---- 2. NO LOOKAHEAD IN THE VOL ESTIMATE: trailing 30d hourly vol at t
    # uses only data <= t. Insert an enormous return strictly AFTER a
    # decision bar t_dec; vol_h at t_dec must be identical whether computed
    # on the full series or one truncated right after t_dec.
    n2 = 1000
    idx2 = pd.date_range("2023-01-01", periods=n2, freq="1h")
    rng2 = np.random.default_rng(1)
    rets2 = 1.0 + 0.0005 * rng2.standard_normal(n2)
    close2_full = np.cumprod(rets2)
    t_dec = 750
    close2_full = close2_full.copy()
    close2_full[t_dec + 1] *= 50.0  # enormous move at the VERY NEXT bar after t_dec
    close2_df_full = pd.DataFrame({"SYN": close2_full}, index=idx2)
    close2_df_trunc = close2_df_full.iloc[:t_dec + 1]  # ends exactly at t_dec, does
                                                          # not contain the spike at all
    vol_full = compute_vol_h(close2_df_full)
    vol_trunc = compute_vol_h(close2_df_trunc)
    v_full = float(vol_full["SYN"].iloc[t_dec])
    v_trunc = float(vol_trunc["SYN"].iloc[t_dec])
    assert np.isfinite(v_full) and np.isfinite(v_trunc)
    assert abs(v_full - v_trunc) < 1e-12, (v_full, v_trunc)
    print(f"  2. no lookahead in the vol estimate (trailing-30d hourly vol at bar "
          f"{t_dec} = {v_full:.6f}, identical whether computed on the full series or "
          f"one truncated to end AT {t_dec} - the 50x spike one bar later never "
          f"enters the window): PASS")

    # ---- 3. NO LOOKAHEAD IN THE UNIVERSE: year Y membership depends only on
    # Y-1 data (mirrors i11/i12's own self-check pattern, same underlying
    # i11_core.pit_universe() call).
    idx3 = pd.date_range("2022-01-01", "2023-12-31", freq="D")
    ones = pd.Series(1.0, index=idx3)

    def mk(vol, start_date):
        d = pd.DataFrame({"close": ones.copy(), "volume": ones.copy() * vol}, index=idx3)
        d.loc[:pd.Timestamp(start_date) - pd.Timedelta(1, unit="D")] = np.nan
        return d.dropna()

    daily_syn = {
        "OLD_A": mk(1000.0, "2022-01-01"),
        "OLD_B": mk(500.0, "2022-01-01"),
        "NEWMID": mk(999999.0, "2022-08-01"),  # ~150 days of 2022 - below min_days=200
    }
    uni_2023 = i11_core.pit_universe(daily_syn, 2023, n=10, min_days=200)
    assert "NEWMID" not in uni_2023, uni_2023
    assert "OLD_A" in uni_2023 and "OLD_B" in uni_2023, uni_2023
    print("  3. no lookahead in the universe (mid-2022 listing excluded from the "
          "2023 universe): PASS")

    # ---- 4. EXIT TIMING: a position entered at bar t+1 open, held H hours,
    # exits at bar t+1+H open, exactly H bars later.
    n4 = 200
    idx4 = pd.date_range("2023-01-01", periods=n4, freq="1h")
    rng4 = np.random.default_rng(2)
    ratios4 = 1.0 + 0.001 * rng4.standard_normal(n4)
    ratios4[0] = 1.0
    E4 = 50
    ratios4[E4] = 0.7  # a crash IS bar E4's own return (long-side event)
    close4 = 100.0 * np.cumprod(ratios4)
    close4_df = pd.DataFrame({"SYN": close4}, index=idx4)
    # vol needs a warm-up window of 720h which this 200-bar synthetic does not
    # have; bypass compute_vol_h here and hand-supply a constant, nonzero vol
    # so the event still fires deterministically - the WARM-UP requirement
    # itself is already exercised for real by check 2/6 above and by the
    # sweep's own IS run (vol_h is NaN, hence no event, for the archive's
    # first 720 hours, by construction of compute_vol_h's min_periods).
    vol4_const = pd.DataFrame({"SYN": np.full(n4, 0.02)}, index=idx4)
    z4 = compute_z(close4_df, vol4_const, W=1)
    elig4 = pd.DataFrame(True, index=idx4, columns=["SYN"])
    entry4, sym4, absz4 = extract_candidates(z4, elig4, Z=3.0, side="long",
                                              is_start_i=0, is_end_i=n4 - 1)
    assert len(entry4) >= 1 and entry4[0] == E4 + 1, (entry4, E4)
    H4 = 20
    acc_entry4, acc_exit4, acc_sym4 = schedule_trades(entry4, sym4, absz4, H4, n4 - 1)
    assert len(acc_entry4) == 1
    assert acc_entry4[0] == E4 + 1
    assert acc_exit4[0] == acc_entry4[0] + H4
    assert acc_exit4[0] - acc_entry4[0] == H4
    print(f"  4. exit timing (event at bar {E4}, entry at {acc_entry4[0]} = E+1, "
          f"exit at {acc_exit4[0]} = entry+{H4} exactly): PASS")

    # ---- 5. COST ACCOUNTING: total cost == 16bps * n_trades * notional,
    # exactly (cost_bps_side default = 8.0, round trip 16.0).
    n5 = 50
    entry5 = np.arange(1, n5 + 1, dtype=np.int64)
    exit5 = entry5 + 3
    sym5 = np.zeros(n5, dtype=np.int64)
    open_np5 = np.ones((max(exit5) + 1, 1)) * 100.0
    full_idx5 = pd.date_range("2023-01-01", periods=max(exit5) + 1, freq="1h")
    fund_cumsum5 = np.zeros((max(exit5) + 1, 1))
    tr5, _ = build_trades(entry5, exit5, sym5, ["SYN"], open_np5, full_idx5, "long",
                           fund_cumsum5, cost_bps_side=8.0)
    total_cost_bps = float(tr5["cost"].sum() * 1e4)
    expected = 16.0 * len(tr5)
    assert abs(total_cost_bps - expected) < 1e-9, (total_cost_bps, expected)
    print(f"  5. cost accounting (total cost = {total_cost_bps:.6f}bps == "
          f"16.0 * {len(tr5)} trades = {expected:.6f}bps, exactly): PASS")

    # ---- 6. FUNDING SIGN: long pays positive funding, short receives.
    # Cross-check the vectorised cumsum-grid method against
    # crypto_funding.funding_bps() directly, on real BTCUSDT data.
    fdf = _cf.load("BTCUSDT")
    assert not fdf.empty, "self-check needs real BTCUSDT funding data"
    pos = fdf[fdf["rate"] > 0]
    assert not pos.empty
    i_mid = len(pos) // 2
    t0b = pos["datetime"].iloc[i_mid] - pd.Timedelta(2, unit="h")
    t1b = pos["datetime"].iloc[i_mid] + pd.Timedelta(10, unit="h")
    long_bps_ref = _cf.funding_bps("BTCUSDT", t0b, t1b, +1)
    short_bps_ref = _cf.funding_bps("BTCUSDT", t0b, t1b, -1)
    assert long_bps_ref > 0 > short_bps_ref, (long_bps_ref, short_bps_ref)
    assert abs(long_bps_ref + short_bps_ref) < 1e-9

    full_idx6 = pd.date_range(t0b.floor("h") - pd.Timedelta(5, unit="h"),
                               t1b.floor("h") + pd.Timedelta(5, unit="h"), freq="1h")
    fgrid6 = build_funding_grid(["BTCUSDT"], full_idx6)
    fcum6 = funding_cumsum_grid(fgrid6).to_numpy()
    eb6 = bar_index(full_idx6, t0b.floor("h"))
    xb6 = bar_index(full_idx6, t1b.floor("h"))
    long_frac = funding_frac_for_trades(fcum6, np.array([eb6]), np.array([xb6]),
                                         np.array([0]), side_sign=1.0)[0]
    short_frac = funding_frac_for_trades(fcum6, np.array([eb6]), np.array([xb6]),
                                          np.array([0]), side_sign=-1.0)[0]
    assert long_frac > 0 > short_frac
    assert abs(long_frac * 1e4 - long_bps_ref) < 1e-6, (long_frac * 1e4, long_bps_ref)
    assert abs(short_frac * 1e4 - short_bps_ref) < 1e-6, (short_frac * 1e4, short_bps_ref)
    print(f"  6. funding sign (long pays {long_frac*1e4:.4f}bps, short receives "
          f"{short_frac*1e4:.4f}bps; vectorised grid matches "
          f"crypto_funding.funding_bps() to {abs(long_frac*1e4-long_bps_ref):.2e}bps): PASS")

    # ---- 7. NULL_FLIP MIRRORS THE GROSS LEG EXACTLY (pre-cost, pre-funding).
    n7 = 30
    entry7 = np.arange(1, n7 + 1, dtype=np.int64)
    exit7 = entry7 + 5
    sym7 = (np.arange(n7) % 3).astype(np.int64)
    rng7 = np.random.default_rng(3)
    open_np7 = 100.0 * np.cumprod(1.0 + 0.01 * rng7.standard_normal((int(exit7.max()) + 1, 3)), axis=0)
    full_idx7 = pd.date_range("2023-01-01", periods=open_np7.shape[0], freq="1h")
    fund_cumsum7 = np.zeros_like(open_np7)
    tr_long, _ = build_trades(entry7, exit7, sym7, ["A", "B", "C"], open_np7, full_idx7,
                               "long", fund_cumsum7, cost_bps_side=8.0)
    tr_short, _ = build_trades(entry7, exit7, sym7, ["A", "B", "C"], open_np7, full_idx7,
                                "short", fund_cumsum7, cost_bps_side=8.0)
    diff7 = (tr_long["gross"].to_numpy() + tr_short["gross"].to_numpy())
    assert np.abs(diff7).max() < 1e-12, diff7
    print(f"  7. null_flip mirrors the gross leg exactly (same entry/exit prices, "
          f"opposite side: long.gross + short.gross max abs = {np.abs(diff7).max():.2e}): PASS")

    # ---- 8. CONCURRENCY CAP: never more than K=10 open simultaneously.
    # Synthetic overload: 25 candidate symbols all firing at the SAME bar -
    # the scheduler must accept exactly K=10 of them.
    K = 10
    n8 = 25
    entry8 = np.full(n8, 5, dtype=np.int64)
    sym8 = np.arange(n8, dtype=np.int64)
    absz8 = np.linspace(2.0, 6.0, n8)
    acc_e8, acc_x8, acc_s8 = schedule_trades(entry8, sym8, absz8, H=4, is_end_i=1000, K=K)
    assert len(acc_e8) == K, f"expected exactly {K} accepted from {n8} same-bar candidates, got {len(acc_e8)}"
    conc8 = concurrent_series(acc_e8, acc_x8, is_start_i=0, is_end_i=20)
    assert conc8.max() <= K, f"concurrency exceeded K: max={conc8.max()}"
    # also check on a real IS run for one cheap, event-rich cell
    ctx_small = Context(liquid_n=10)
    tr8, _ = run_cell(ctx_small, W=4, Z=2.0, H=4, side="long", mode="real")
    if not tr8.empty:
        conc_real = concurrent_series(tr8["entry_bar"].to_numpy(), tr8["exit_bar"].to_numpy(),
                                       ctx_small.is_start_i, ctx_small.is_end_i)
        assert conc_real.max() <= K, f"real-run concurrency exceeded K: max={conc_real.max()}"
        print(f"  8. concurrency cap (25 same-bar candidates -> exactly {K} accepted; "
              f"real IS run W4/Z2/H4/long max concurrent = {conc_real.max()} <= {K}): PASS")
    else:
        print(f"  8. concurrency cap (25 same-bar candidates -> exactly {K} accepted; "
              f"real-run cross-check produced 0 trades, synthetic proof stands): PASS")

    print("\nALL SELF-CHECKS PASS")


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="is", choices=["is", "oos"])
    ap.add_argument("--window-h", type=int, default=4)
    ap.add_argument("--zscore", type=float, default=2.0)
    ap.add_argument("--hold-h", type=int, default=24)
    ap.add_argument("--side", default="long", choices=["long", "short"])
    ap.add_argument("--liquid-n", type=int, default=LIQUID_N_DEFAULT)
    ap.add_argument("--mode", default="real", choices=["real", "null_random", "null_flip", "all"])
    ap.add_argument("--cost-bps-side", type=float, default=COST_BPS_SIDE_DEFAULT)
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--self-check", action="store_true")
    ap.add_argument("--mechanism", action="store_true")
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    if a.self_check:
        self_check()
        return

    # HARD BLOCK: the OOS split (2025-01-01..2026-07-31) is never read in
    # this session - PREREG-I13.md section 6, the IS gate has not been
    # passed. Same house convention as i11_tsmom_bt.py / i12_carry_bt.py.
    if a.split == "oos":
        raise SystemExit("OOS split is locked for this session - not to be run "
                          "until the IS gate (PREREG-I13.md section 6) is passed.")

    t0 = time.time()
    ctx = Context(liquid_n=a.liquid_n)
    print(f"panels {ctx.open_wide.shape} loaded in {time.time()-t0:.1f}s "
          f"(symbols requested={ctx.n_requested} loaded={ctx.n_loaded} "
          f"skipped={ctx.n_skipped})", flush=True)

    if a.sweep:
        rows = run_sweep(ctx, cost_bps_side=a.cost_bps_side, out_path=a.out or None)
        if a.mechanism:
            run_mechanism(ctx, rows, cost_bps_side=a.cost_bps_side)
        print(f"total runtime {time.time()-t0:.1f}s")
        return

    if a.mechanism:
        sweep_path = os.path.join(RESULTS_DIR, "i13_reversal_sweep_is.json")
        if os.path.exists(sweep_path):
            rows = json.load(open(sweep_path))["cells"]
        else:
            rows = run_sweep(ctx, cost_bps_side=a.cost_bps_side)
        run_mechanism(ctx, rows, cost_bps_side=a.cost_bps_side)
        print(f"total runtime {time.time()-t0:.1f}s")
        return

    modes = ["real", "null_random", "null_flip"] if a.mode == "all" else [a.mode]
    res = {}
    for m in modes:
        tr, n_invalid = run_cell(ctx, a.window_h, a.zscore, a.hold_h, a.side, mode=m,
                                  cost_bps_side=a.cost_bps_side)
        met = cell_metrics(tr, a.window_h, a.zscore, a.hold_h, a.side,
                            ctx.is_start_i, ctx.is_end_i)
        met["n_invalid_price"] = n_invalid
        res[m] = met
        print(f"{m:12s} n={met.get('n')} net_bps={met.get('net_bps_per_trade')} "
              f"t={met.get('tstat')} adj_t={met.get('adj_tstat')} pf={met.get('pf')}")

    p = a.out or os.path.join(RESULTS_DIR, f"i13_reversal_{a.split}.json")
    meta = dict(split=a.split, window_h=a.window_h, zscore=a.zscore, hold_h=a.hold_h,
                side=a.side, liquid_n=a.liquid_n, cost_bps_side=a.cost_bps_side,
                is_start=IS_START, is_end=IS_END,
                exit_mix="100%% time exit (H hours after entry), no stop, no target")
    json.dump(dict(meta=meta, results=res), open(p, "w"), indent=1, default=str)
    print(f"runtime {time.time()-t0:.1f}s -> {p}")


if __name__ == "__main__":
    main()
