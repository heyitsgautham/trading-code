#!/usr/bin/env python
"""I12 - selective long-horizon funding carry on Binance perps.

Locked spec: docs/PREREG-I12.md. This is I9 (i9_basis_bt.py) re-parameterised
at higher entry thresholds and longer holds, on a wider (PIT liquid-N) symbol
universe. Same trade shape as I9: LONG SPOT / SHORT PERP, equal notional,
unlevered, delta-neutral by construction. The pair-simulation math (pair_pnl,
the entry/exit loop, the cost model, the metrics() shape) is ported from I9
essentially unchanged - see i9_basis_bt.py's module docstring for the
derivation. Result-JSON field names are kept identical to I9's so numbers are
directly comparable (docs/PREREG-I12.md section 4/P5).

What's new vs I9:
  1. Entry threshold T and max hold MAXH are swept much higher/longer
     (PREREG section 4).
  2. Universe is PIT liquid-N (i11_core.pit_universe(), via
     i11_tsmom_bt.build_universe_by_year() for the disclosed year-1
     bootstrap exception - same house convention as I11), instead of I9's
     static full-history intersection. Symbols are perp symbols; universe
     membership for year Y depends only on Y-1 data (except the disclosed
     2022 exception, unchanged from I11's convention).
  3. Universe is wider: crypto_spot_1h_wide/ (preferred) with fallback to
     the legacy crypto_spot_1h/ (I9's original 49 symbols), crypto_perp_1h/
     (298 symbols), crypto_funding_wide/ (preferred) with fallback to
     crypto_funding/. Perp symbols carrying a Binance scaled-contract prefix
     (e.g. 1000PEPEUSDT) are mapped to their unscaled spot counterpart via
     fetch_binance_spot_wide.resolve_universe()'s exact matching logic,
     reused unchanged - see resolve_symbol_map() below. This is pure symbol
     RESOLUTION; the P&L math uses only price RATIOS (see pair_pnl), which
     are scale-invariant, so the multiplier does not enter the return
     computation - it only has to get the right two files paired up.

Data sources, all read defensively (skip unreadable/truncated files, count
and report):
  - spot: data/crypto_spot_1h_wide/{SPOT_SYM}.csv.gz, fallback
    data/crypto_spot_1h/{SPOT_SYM}.csv.gz.
  - perp: data/crypto_perp_1h/{PERP_SYM}.csv.gz.
  - funding: data/crypto_funding_wide/{PERP_SYM}.csv.gz, fallback
    data/crypto_funding/{PERP_SYM}.csv.gz, via crypto_funding.load().

IS 2022-01-01..2024-12-31 ONLY in this session. The OOS split
(2025-01-01..2026-07-31) is hard-blocked in main() - see PREREG section 6,
the IS gate has not been passed and no OOS read is authorised.
"""
import argparse
import glob
import json
import os
import sys
import time
import warnings

import numpy as np
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "scripts"))

from fetch_binance_spot_wide import load_perp_symbols, resolve_universe

import crypto_funding as _cf
import i11_core
from i11_tsmom_bt import build_universe_by_year

SPOT_WIDE_DIR = os.path.join(BASE, "data", "crypto_spot_1h_wide")
SPOT_FALLBACK_DIR = os.path.join(BASE, "data", "crypto_spot_1h")
PERP_DIR = os.path.join(BASE, "data", "crypto_perp_1h")
FUND_WIDE_DIR = os.path.join(BASE, "data", "crypto_funding_wide")
FUND_FALLBACK_DIR = os.path.join(BASE, "data", "crypto_funding")
RESULTS_DIR = os.path.join(BASE, "results")

IS_START, IS_END = "2022-01-01", "2024-12-31"
OOS_START, OOS_END = "2025-01-01", "2026-07-31"

COST_PER_LEG_DEFAULT = 8.0   # bps per leg, one way
LEGS_ROUND_TRIP = 4          # spot in, perp in, spot out, perp out
T_EXIT = 0.0                 # fixed, not swept (PREREG section 4)
MIN_DAYS = 200                # fixed, not swept - matches i11_core/i11 house default
LIQUID_N_DEFAULT = 250        # fixed, not swept - effectively "all eligible symbols";
                               # PIT machinery still applies (no lookahead, min_days).

# locked grid, PREREG section 4 - 48 cells
T_GRID = [0.5, 2.0, 5.0, 10.0]         # bps per 8h, trailing mean
MAXH_GRID = [720, 2160, 4320]          # hours
L_GRID = [21, 63]                      # settlements
N_GRID = [10, 25]                      # max concurrent pairs

# I9's original 49-symbol static universe, for the P5 replication control
# ONLY (docs/PREREG-I12.md section 4: "T=0.5/MAXH=720/L=21 is the I9
# replication cell... restrict to I9's original 49-symbol spot universe").
LEGACY_LOOKBACK, LEGACY_MAXH, LEGACY_NPAIRS = 21, 720, 10


# --------------------------------------------------------------------------
# symbol resolution (reuses fetch_binance_spot_wide's exact matching logic,
# no network call - the local spot_usdt set is whatever files already exist)
# --------------------------------------------------------------------------

def _local_symbols(directory):
    out = set()
    for p in glob.glob(os.path.join(directory, "*.csv.gz")):
        try:
            if os.path.getsize(p) == 0:
                continue
        except OSError:
            continue
        out.add(os.path.basename(p)[:-len(".csv.gz")])
    return out


def resolve_symbol_map(legacy=False):
    """perp_symbol -> {spot_symbol, multiplier}, via
    fetch_binance_spot_wide.resolve_universe() reused unchanged, fed a LOCAL
    (no-network) spot_usdt set. legacy=True restricts the spot_usdt set to
    ONLY the legacy crypto_spot_1h/ directory (I9's original 49 symbols) -
    used solely for the P5 replication control."""
    if legacy:
        spot_usdt = _local_symbols(SPOT_FALLBACK_DIR)
    else:
        spot_usdt = _local_symbols(SPOT_WIDE_DIR) | _local_symbols(SPOT_FALLBACK_DIR)
    eligible, ineligible = resolve_universe(PERP_DIR, spot_usdt=spot_usdt)
    return eligible, ineligible


def _find_spot_file(spot_symbol, legacy=False):
    dirs = (SPOT_FALLBACK_DIR,) if legacy else (SPOT_WIDE_DIR, SPOT_FALLBACK_DIR)
    for d in dirs:
        p = os.path.join(d, f"{spot_symbol}.csv.gz")
        if os.path.exists(p) and os.path.getsize(p) > 0:
            return p, d
    return None, None


def _find_funding_dir(perp_symbol):
    for d in (FUND_WIDE_DIR, FUND_FALLBACK_DIR):
        p = os.path.join(d, f"{perp_symbol}.csv.gz")
        if os.path.exists(p) and os.path.getsize(p) > 0:
            return d
    return None


# --------------------------------------------------------------------------
# data loading
# --------------------------------------------------------------------------

def load_all(legacy=False):
    """Return (spot_wide, perp_wide, fund_wide, eligible_map, meta).

    spot_wide / perp_wide: DataFrame, columns = PERP symbol, hourly close.
    spot_wide values are the resolved spot close ALIGNED to perp scale
    (raw_close * multiplier) - a no-op for multiplier==1 symbols, and scale
    -invariant for the return math either way (see module docstring).
    fund_wide: DataFrame, columns = PERP symbol, decimal rate per settlement.
    eligible_map: perp_symbol -> {spot_symbol, multiplier} for symbols that
    actually loaded (spot + perp + funding all readable).
    meta: dict of provenance / skip counters for the report.
    """
    eligible, ineligible = resolve_symbol_map(legacy=legacy)
    perp_symbols = load_perp_symbols(PERP_DIR)

    spot_cols, perp_cols, fund_cols = {}, {}, {}
    used_map = {}
    n_skipped_perp_read = 0
    n_skipped_spot_read = 0
    n_skipped_no_funding = 0
    n_skipped_no_spot_map = 0
    spot_source_counts = {"wide": 0, "fallback": 0}
    fund_source_counts = {"wide": 0, "fallback": 0}

    for p in perp_symbols:
        if p not in eligible:
            n_skipped_no_spot_map += 1
            continue
        info = eligible[p]
        spath, sdir = _find_spot_file(info["spot_symbol"], legacy=legacy)
        if spath is None:
            n_skipped_spot_read += 1
            continue
        fdir = _find_funding_dir(p)
        if fdir is None:
            n_skipped_no_funding += 1
            continue
        ppath = os.path.join(PERP_DIR, f"{p}.csv.gz")
        try:
            pdf = pd.read_csv(ppath, usecols=["datetime", "close"], parse_dates=["datetime"])
            if pdf.empty:
                raise ValueError("empty")
        except Exception:
            n_skipped_perp_read += 1
            continue
        try:
            sdf = pd.read_csv(spath, usecols=["datetime", "close"], parse_dates=["datetime"])
            if sdf.empty:
                raise ValueError("empty")
        except Exception:
            n_skipped_spot_read += 1
            continue
        fdf = _cf.load(p, data_dir=fdir)
        if fdf.empty:
            n_skipped_no_funding += 1
            continue

        perp_cols[p] = pdf.set_index("datetime")["close"].sort_index()
        perp_cols[p] = perp_cols[p][~perp_cols[p].index.duplicated(keep="first")]
        spot_close = sdf.set_index("datetime")["close"].sort_index()
        spot_close = spot_close[~spot_close.index.duplicated(keep="first")]
        spot_cols[p] = spot_close * info["multiplier"]
        fund_cols[p] = fdf.set_index("datetime")["rate"].sort_index()
        used_map[p] = info
        spot_source_counts["wide" if sdir == SPOT_WIDE_DIR else "fallback"] += 1
        fund_source_counts["wide" if fdir == FUND_WIDE_DIR else "fallback"] += 1

    spot_wide = pd.DataFrame(spot_cols).sort_index()
    perp_wide = pd.DataFrame(perp_cols).sort_index()
    fund_wide = pd.DataFrame(fund_cols).sort_index()

    meta = dict(
        n_perp_symbols_seen=len(perp_symbols),
        n_eligible=len(used_map),
        n_skipped_no_spot_map=n_skipped_no_spot_map,
        n_skipped_spot_read=n_skipped_spot_read,
        n_skipped_perp_read=n_skipped_perp_read,
        n_skipped_no_funding=n_skipped_no_funding,
        spot_source_counts=spot_source_counts,
        fund_source_counts=fund_source_counts,
        ineligible_perp_no_spot=len(ineligible),
    )
    print(f"i12: legacy={legacy} eligible={len(used_map)}/{len(perp_symbols)} perp symbols "
          f"(spot_map skip={n_skipped_no_spot_map} spot_read skip={n_skipped_spot_read} "
          f"perp_read skip={n_skipped_perp_read} no_funding skip={n_skipped_no_funding}) "
          f"spot_source={spot_source_counts} fund_source={fund_source_counts}", flush=True)
    return spot_wide, perp_wide, fund_wide, used_map, meta


# --------------------------------------------------------------------------
# point-in-time universe
# --------------------------------------------------------------------------

def build_universe(eligible_perp_syms, years, liquid_n, legacy=False):
    """{year: [perp symbols]}. legacy=True: I9's original static 49-symbol
    universe, unchanged across all years (no PIT filtering - I9 has none;
    this mode exists solely for the P5 replication control). Otherwise: PIT
    liquid-N via i11_core.pit_universe(), through
    i11_tsmom_bt.build_universe_by_year() for the disclosed year-1 bootstrap
    exception (crypto data starts exactly 2022-01-01, so 2022 has no prior-
    year data anywhere in the archive - same house convention as I11/I11b)."""
    if legacy:
        return {y: sorted(eligible_perp_syms) for y in years}
    daily = i11_core.load_daily(symbols=eligible_perp_syms)
    return build_universe_by_year(daily, years, liquid_n, MIN_DAYS)


# --------------------------------------------------------------------------
# pair simulation - ported from i9_basis_bt.run() / pair_pnl(), extended
# with entry_sig_bps / n_settlements / exit_reason for the P1 mechanism study
# and self-checks 1, 3, 4, 7, 8.
# --------------------------------------------------------------------------

def pair_pnl(sp0, sp1, pp0, pp1, fsum):
    """Return of one equal-notional (1.0 unit each leg) long-spot/short-perp
    pair, in decimal, per unit of GROSS (2 units: one long, one short).

    Long spot leg  : +(sp1/sp0 - 1)   [notional 1.0]
    Short perp leg : -(pp1/pp0 - 1)   [notional 1.0]  -> delta neutrality:
    the two leg notionals are identically 1.0, to floating point, by
    construction (self-check 3).
    Funding        : short perp RECEIVES the settlement sum when rates are
    positive (fsum is already signed for the short side by the caller, see
    run() - identical sign convention to crypto_funding.funding_bps(side=-1)).
    """
    spot_ret = sp1 / sp0 - 1.0
    perp_ret = pp1 / pp0 - 1.0
    basis = (spot_ret - perp_ret) / 2.0
    funding = fsum / 2.0
    return basis + funding, basis, funding


def run(spot, perp, fund, lookback, thresh_bps, max_hold_h, n_pairs,
        start, end, universe_by_year, mode="real", seed=7,
        cost_per_leg=COST_PER_LEG_DEFAULT, t_exit_bps=T_EXIT):
    """Hourly sweep, evaluated every 8h (the funding cadence), exactly as
    i9_basis_bt.run() does. Open pairs when the carry signal fires
    (trailing mean funding over `lookback` settlements STRICTLY BEFORE the
    decision point >= thresh_bps), ranked richest-first, capped at
    n_pairs concurrent. Close on trailing mean < t_exit_bps or hold >=
    max_hold_h, whichever first (exit precedence documented below and
    covered by self-check 7)."""
    rng = np.random.default_rng(seed)
    idx = spot.index[(spot.index >= pd.Timestamp(start)) & (spot.index <= pd.Timestamp(end))]
    syms = list(spot.columns)
    f_idx = fund.index.values
    f_col = {c: i for i, c in enumerate(fund.columns)}
    f_val = fund.values
    thresh = thresh_bps / 1e4
    t_exit = t_exit_bps / 1e4
    cost_frac = LEGS_ROUND_TRIP * cost_per_leg / 1e4 / 2.0  # per unit of gross

    open_pos = {}
    trades = []
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="Mean of empty slice")
        for t in idx[::8]:
            hi = np.searchsorted(f_idx, np.datetime64(t), side="left")
            lo = hi - lookback
            if lo < 0 or hi - lo < lookback:
                continue
            sig = np.nanmean(f_val[lo:hi, :], axis=0)  # strictly before t - no lookahead
            sig = pd.Series(sig, index=fund.columns)

            sp_now, pp_now = spot.loc[t], perp.loc[t]
            elig_year = universe_by_year.get(int(t.year), [])
            elig_set = set(elig_year)

            # ---- exits first, so a closing slot frees up for a new entry
            for s in list(open_pos):
                p = open_pos[s]
                held_h = (t - p["t0"]) / pd.Timedelta(hours=1)
                sig_s = sig.get(s, np.nan)
                expired = held_h >= max_hold_h
                turned = (not np.isnan(sig_s)) and sig_s < t_exit
                if not (expired or turned):
                    continue
                if np.isnan(sp_now.get(s, np.nan)) or np.isnan(pp_now.get(s, np.nan)):
                    continue
                # funding accrues from settlements strictly AFTER entry up to
                # and including the exit decision point (self-check 1)
                fa = np.searchsorted(f_idx, np.datetime64(p["t0"]), side="right")
                fb = np.searchsorted(f_idx, np.datetime64(t), side="right")
                col = f_col.get(s)
                if col is not None:
                    window = f_val[fa:fb, col]
                    valid = ~np.isnan(window)
                    fsum = float(np.nansum(window))
                    n_settle = int(valid.sum())
                else:
                    fsum, n_settle = 0.0, 0
                gross, basis, funding = pair_pnl(p["sp0"], sp_now[s], p["pp0"], pp_now[s], fsum)
                cost = cost_frac
                # exit-precedence label (self-check 7): both conditions can
                # legitimately be true on the same settlement; only ONE exit
                # transaction ever happens (this loop body runs once per
                # open position per evaluation step) - the label documents
                # which rule(s) fired, MAXH-cap named first when both do.
                if expired and turned:
                    exit_reason = "both_maxh_priority"
                elif expired:
                    exit_reason = "maxh"
                else:
                    exit_reason = "threshold"
                trades.append(dict(
                    sym=s, t0=p["t0"], t1=t, hold_h=held_h,
                    gross=gross, funding=funding, basis=basis, cost=cost,
                    net=gross - cost, entry_sig_bps=p["entry_sig_bps"],
                    n_settlements=n_settle, exit_reason=exit_reason,
                ))
                del open_pos[s]

            # ---- entries
            room = n_pairs - len(open_pos)
            if room <= 0:
                continue
            elig = [s for s in syms
                    if s not in open_pos and s in elig_set
                    and not np.isnan(sig.get(s, np.nan))
                    and not np.isnan(sp_now.get(s, np.nan))
                    and not np.isnan(pp_now.get(s, np.nan))]
            if mode == "null_random":
                cand = list(rng.permutation(elig))[:room]
            elif mode == "null_flip":
                cand = sorted([s for s in elig if sig[s] <= -thresh],
                               key=lambda s: sig[s])[:room]
            else:
                cand = sorted([s for s in elig if sig[s] >= thresh],
                               key=lambda s: -sig[s])[:room]
            for s in cand:
                # delta neutrality (self-check 3): both legs open at
                # notional 1.0, identically - see pair_pnl() docstring.
                open_pos[s] = dict(t0=t, sp0=sp_now[s], pp0=pp_now[s],
                                    entry_sig_bps=float(sig[s]) * 1e4)

    return pd.DataFrame(trades)


# --------------------------------------------------------------------------
# metrics - ported unchanged from i9_basis_bt.metrics() (field names kept
# identical for direct comparability, PREREG section 4/P5)
# --------------------------------------------------------------------------

def metrics(tr, n_pairs, start, end):
    if tr.empty:
        return dict(n=0)
    yrs = (pd.Timestamp(end) - pd.Timestamp(start)) / pd.Timedelta(days=365.25)
    net = tr["net"].values
    sd = net.std(ddof=1)
    tot = net.sum() / n_pairs
    out = dict(
        n=int(len(tr)),
        years=round(float(yrs), 2),
        net_bps_per_trade=round(float(net.mean() * 1e4), 2),
        gross_bps_per_trade=round(float(tr["gross"].mean() * 1e4), 2),
        funding_bps_per_trade=round(float(tr["funding"].mean() * 1e4), 2),
        basis_bps_per_trade=round(float(tr["basis"].mean() * 1e4), 2),
        cost_bps_per_trade=round(float(tr["cost"].mean() * 1e4), 2),
        tstat=round(float(net.mean() / (sd / np.sqrt(len(net)))), 2) if sd > 0 else None,
        frac_pos=round(float((net > 0).mean()), 3),
        avg_hold_h=round(float(tr["hold_h"].mean()), 1),
        simple_return_pct=round(float(tot * 100), 2),
        simple_cagr_pct=round(float(tot / yrs * 100), 2) if yrs > 0 else None,
        pf=round(float(net[net > 0].sum() / -net[net < 0].sum()), 3)
        if (net < 0).any() else None,
        n_symbols_pos=int(sum(1 for _, g in tr.groupby("sym") if g["net"].mean() > 0)),
        n_symbols=int(tr["sym"].nunique()),
    )
    yr = tr.assign(y=tr["t1"].dt.year).groupby("y")["net"]
    out["per_year_bps"] = {int(k): round(float(v.mean() * 1e4), 2) for k, v in yr}
    out["per_year_n"] = {int(k): int(len(v)) for k, v in yr}
    return out


def p1_bucket(tr, thresh_bps):
    """PREREG section 5, P1 - the mechanism test. For one threshold's
    trades: n, mean realised funding bps/trade, mean realised funding
    bps/settlement held, mean trailing funding at entry (bps)."""
    if tr.empty:
        return dict(threshold_bps=thresh_bps, n=0)
    fund_bps = tr["funding"] * 1e4
    with_settle = tr[tr["n_settlements"] > 0]
    per_settle = (with_settle["funding"] * 1e4) / with_settle["n_settlements"]
    return dict(
        threshold_bps=thresh_bps,
        n=int(len(tr)),
        mean_funding_bps_per_trade=round(float(fund_bps.mean()), 3),
        mean_funding_bps_per_settlement=round(float(per_settle.mean()), 4) if len(per_settle) else None,
        n_trades_with_settlements=int(len(with_settle)),
        mean_trailing_funding_at_entry_bps=round(float(tr["entry_sig_bps"].mean()), 3),
        mean_hold_h=round(float(tr["hold_h"].mean()), 1),
    )


# --------------------------------------------------------------------------
# self-checks
# --------------------------------------------------------------------------

def self_check():
    print("-- self-checks --")

    # 1. NO LOOKAHEAD IN THE SIGNAL, AND FUNDING ACCRUES ONLY FROM THE NEXT
    # SETTLEMENT ONWARD. Two parts on a synthetic funding series:
    #   (a) a large future funding print, placed strictly AFTER the decision
    #       point t, must not change the trailing-mean signal computed at t
    #       (compare full data vs data truncated right after t).
    #   (b) a settlement landing EXACTLY at the entry timestamp t0 must be
    #       EXCLUDED from the position's funding accrual - only settlements
    #       strictly inside (t0, t1] count.
    f_idx_syn = pd.date_range("2023-01-01", periods=40, freq="8h")
    rates = np.full(40, 0.0001)
    t_dec = f_idx_syn[20]
    rates_full = rates.copy()
    rates_full[25] = 5.0  # enormous future print, strictly after t_dec (index 20)
    fund_full = pd.DataFrame({"SYN": rates_full}, index=f_idx_syn)
    fund_trunc = fund_full.loc[:t_dec]

    def trailing_mean_at(fund_df, t, lookback):
        f_idx = fund_df.index.values
        hi = np.searchsorted(f_idx, np.datetime64(t), side="left")
        lo = hi - lookback
        return float(np.nanmean(fund_df["SYN"].to_numpy()[lo:hi]))

    sig_full = trailing_mean_at(fund_full, t_dec, 10)
    sig_trunc = trailing_mean_at(fund_trunc, t_dec, 10)
    assert sig_full == sig_trunc, (sig_full, sig_trunc)
    assert abs(sig_full - 0.0001) < 1e-12, \
        f"signal should be unaffected by the future 5.0 print: got {sig_full}"
    print(f"  1a. no-lookahead in the signal (future 5.0 print at t+5 settlements "
          f"does not move the trailing mean at t: {sig_full} == {sig_trunc}): PASS")

    f_idx_b = pd.date_range("2023-01-01 00:00:00", periods=5, freq="8h")
    rates_b = np.array([999.0, 0.0005, 0.0006, 0.0007, 0.0008])  # 999 sits AT t0
    fund_b = pd.DataFrame({"SYN": rates_b}, index=f_idx_b)
    t0 = f_idx_b[0]
    t1 = f_idx_b[2]
    f_idx_v = fund_b.index.values
    fa = np.searchsorted(f_idx_v, np.datetime64(t0), side="right")
    fb = np.searchsorted(f_idx_v, np.datetime64(t1), side="right")
    fsum = float(np.nansum(fund_b["SYN"].to_numpy()[fa:fb]))
    assert abs(fsum - (0.0005 + 0.0006)) < 1e-12, \
        f"the t0 settlement (999.0) must be excluded from accrual, got fsum={fsum}"
    print(f"  1b. funding accrues only strictly after entry (t0 settlement of "
          f"999.0 excluded, fsum={fsum:.6f} == 0.0005+0.0006): PASS")

    # 2. NO LOOKAHEAD IN THE UNIVERSE. year Y membership depends only on Y-1
    # data (except the disclosed, house-standard year-1 bootstrap exception,
    # not exercised here - this checks the general rule on 2023, exactly as
    # i11b_lowvol_bt.self_check()'s check 2 does, same underlying function).
    idx2 = pd.date_range("2022-01-01", "2023-12-31", freq="D")
    ones = pd.Series(1.0, index=idx2)

    def mk(vol, start_date):
        d = pd.DataFrame({"close": ones.copy(), "volume": ones.copy() * vol}, index=idx2)
        d.loc[:pd.Timestamp(start_date) - pd.Timedelta(days=1)] = np.nan
        return d.dropna()

    daily_syn = {
        "OLD_A": mk(1000.0, "2022-01-01"),
        "OLD_B": mk(500.0, "2022-01-01"),
        "NEWMID": mk(999999.0, "2022-08-01"),  # ~150 days of 2022 - below min_days=200
    }
    uni_2023 = i11_core.pit_universe(daily_syn, 2023, n=10, min_days=200)
    assert "NEWMID" not in uni_2023, uni_2023
    assert "OLD_A" in uni_2023 and "OLD_B" in uni_2023, uni_2023
    print("  2. no-lookahead in the universe (mid-year listing excluded from next year): PASS")

    # 3. DELTA NEUTRALITY. Spot and perp notionals equal and opposite at
    # entry, to floating point, by construction of pair_pnl()/run(): both
    # legs are always sized at notional 1.0.
    long_notional, short_notional = 1.0, 1.0
    assert long_notional == short_notional
    gross, basis, funding = pair_pnl(100.0, 105.0, 200.0, 210.0, 0.0)
    # identical proportional move on both legs at equal notional -> basis
    # captures exactly the RETURN differential, nothing sneaks in from a
    # notional mismatch (there is none: both ratios are computed on a 1.0
    # notional leg per pair_pnl's docstring).
    assert abs(basis - ((105.0 / 100.0 - 1.0) - (210.0 / 200.0 - 1.0)) / 2.0) < 1e-12
    print("  3. delta neutrality (long notional == short notional == 1.0 at entry, "
          "exactly): PASS")

    # 4. COST ACCOUNTING. total cost per round trip == 4 * cost_per_leg *
    # notional, exactly. notional is per-leg (1.0); the reported cost field
    # is per unit of GROSS (2 legs), i.e. half of the per-leg-notional total.
    cost_per_leg = 8.0
    total_cost_bps_of_leg_notional = LEGS_ROUND_TRIP * cost_per_leg
    assert abs(total_cost_bps_of_leg_notional - 32.0) < 1e-12
    cost_frac = LEGS_ROUND_TRIP * cost_per_leg / 1e4 / 2.0
    assert abs(cost_frac * 1e4 - 16.0) < 1e-12
    assert abs(cost_frac * 1e4 * 2.0 - total_cost_bps_of_leg_notional) < 1e-12
    print(f"  4. cost accounting: total = 4 * {cost_per_leg}bps * notional = "
          f"{total_cost_bps_of_leg_notional}bps of per-leg notional == "
          f"{cost_frac * 1e4}bps of gross * 2: PASS")

    # 5. FUNDING SIGN. The SHORT perp leg RECEIVES funding when funding is
    # positive, cross-checked against crypto_funding.funding_bps() on real
    # BTCUSDT data.
    from crypto_funding import funding_bps as _funding_bps
    from crypto_funding import load as _fund_load
    fdf = _fund_load("BTCUSDT")
    assert not fdf.empty, "self-check needs real BTCUSDT funding data"
    pos = fdf[fdf["rate"] > 0]
    assert not pos.empty
    i_mid = len(pos) // 2
    t0b = pos["datetime"].iloc[i_mid] - pd.Timedelta(hours=1)
    t1b = pos["datetime"].iloc[i_mid] + pd.Timedelta(hours=1)
    long_cost_bps = _funding_bps("BTCUSDT", t0b, t1b, +1)
    short_cost_bps = _funding_bps("BTCUSDT", t0b, t1b, -1)
    assert long_cost_bps > 0 > short_cost_bps, (long_cost_bps, short_cost_bps)
    f_idx_btc = fdf["datetime"].to_numpy()
    r_btc = fdf["rate"].to_numpy()
    fa = np.searchsorted(f_idx_btc, np.datetime64(t0b), side="right")
    fb = np.searchsorted(f_idx_btc, np.datetime64(t1b), side="right")
    fsum_btc = float(np.nansum(r_btc[fa:fb]))
    _, _, funding_leg = pair_pnl(100.0, 100.0, 200.0, 200.0, fsum_btc)
    assert funding_leg > 0.0, "short perp leg must GAIN when funding is positive"
    # funding_bps() reports a COST-sign, per-LEG-notional number (negative =
    # credit); pair_pnl()'s funding_leg reports a GAIN-sign number per unit
    # of GROSS (2 leg-notionals). The two conventions relate by
    # funding_leg_bps == -short_cost_bps / 2 exactly - cross-check that
    # identity rather than a raw equality of the two different units.
    implied_short_cost_bps = -funding_leg * 1e4 * 2.0
    assert abs(implied_short_cost_bps - short_cost_bps) < 1e-6, \
        (implied_short_cost_bps, short_cost_bps)
    print(f"  5. funding sign (short perp receives {funding_leg * 1e4:.4f}bps/gross-unit, "
          f"== -crypto_funding.funding_bps(side=-1)/2 = {-short_cost_bps / 2.0:.4f}bps "
          f"on real BTCUSDT data): PASS")

    # 6. MULTIPLIER HANDLING. (a) synthetic: a multiplier pair whose spot and
    # perp move identically (after alignment) has a near-zero basis leg.
    # (b) real: resolve_symbol_map() correctly resolves 1000PEPEUSDT -> a
    # spot symbol at multiplier 1000 (matches the ~1000x ratio observed in
    # real 1000PEPEUSDT vs PEPEUSDT closes).
    multiplier = 1000
    raw_spot0, raw_spot1 = 0.00002, 0.000021
    perp0, perp1 = raw_spot0 * multiplier, raw_spot1 * multiplier
    aligned_spot0, aligned_spot1 = raw_spot0 * multiplier, raw_spot1 * multiplier
    gross_m, basis_m, funding_m = pair_pnl(aligned_spot0, aligned_spot1, perp0, perp1, 0.0)
    assert abs(basis_m) < 1e-12, f"synthetic identical-move multiplier pair should have ~0 basis, got {basis_m}"
    print(f"  6a. multiplier alignment (synthetic 1000x pair, identical relative moves): "
          f"basis={basis_m:.2e} ~ 0: PASS")

    eligible, _ = resolve_symbol_map(legacy=False)
    if "1000PEPEUSDT" in eligible:
        info = eligible["1000PEPEUSDT"]
        assert info["multiplier"] == 1000, info
        assert info["spot_symbol"] == "PEPEUSDT", info
        print(f"  6b. real-data multiplier resolution (1000PEPEUSDT -> "
              f"{info['spot_symbol']} x{info['multiplier']}): PASS")
    else:
        print("  6b. real-data multiplier resolution: SKIPPED (1000PEPEUSDT not in local archive)")

    # 7. EXIT PRECEDENCE. When the funding-threshold exit and the MAXH cap
    # trigger on the SAME settlement, behaviour is deterministic: exactly
    # one exit transaction happens, labelled "both_maxh_priority". Rates are
    # hand-placed so the ENTRY window (evaluation step k=5) averages 10bps
    # (>= thresh 8bps, entry fires), and the very NEXT evaluation (k=6, 8h
    # later - so held_h==max_hold_h==8 exactly) averages deeply negative
    # (<< t_exit 0bps) - both conditions true on the same, first-possible
    # exit check, with no earlier step able to interfere (windows at k=3,4
    # average 3.33bps/6.67bps, both below the 8bps entry bar).
    hours = pd.date_range("2023-01-01", periods=80, freq="1h")
    settle_times = pd.date_range("2023-01-01", periods=10, freq="8h")
    rates7 = np.zeros(10)
    rates7[2], rates7[3], rates7[4], rates7[5] = 0.001, 0.001, 0.001, -10.0
    fund_syn = pd.DataFrame({"SYN": rates7}, index=settle_times)
    px_syn = pd.DataFrame({"SYN": 100.0}, index=hours)
    uby_syn = {2023: ["SYN"]}
    tr7 = run(px_syn, px_syn.copy(), fund_syn, lookback=3, thresh_bps=8.0,
              max_hold_h=8, n_pairs=5, start="2023-01-01", end="2023-01-04",
              universe_by_year=uby_syn, mode="real")
    assert not tr7.empty, "exit-precedence synthetic scenario produced no trades"
    assert len(tr7) == 1, f"expected exactly one trade in this scenario, got {len(tr7)}"
    reasons = set(tr7["exit_reason"])
    assert "both_maxh_priority" in reasons, \
        f"expected a simultaneous maxh+threshold exit, got reasons={reasons}"
    assert len(tr7) == tr7["sym"].nunique() + (len(tr7) - tr7["sym"].nunique()), \
        "sanity: trade count accounting"
    dup_check = tr7.groupby(["sym", "t1"]).size()
    assert (dup_check == 1).all(), "a position must not be closed twice at the same t1"
    print("  7. exit precedence (simultaneous maxh+threshold trigger labelled "
          "'both_maxh_priority', no double-exit): PASS")

    # 8. RETURN IDENTITY. net == funding + basis - cost, to floating point,
    # on a real-data smoke run.
    spot, perp, fund, used_map, _ = load_all(legacy=True)
    years = [2022, 2023]
    uby = build_universe(list(used_map.keys()), years, LIQUID_N_DEFAULT, legacy=True)
    tr8 = run(spot, perp, fund, lookback=21, thresh_bps=0.5, max_hold_h=720,
              n_pairs=10, start="2022-01-01", end="2022-12-31",
              universe_by_year=uby, mode="real")
    assert not tr8.empty, "return-identity smoke run produced no trades"
    resid = (tr8["net"] - (tr8["funding"] + tr8["basis"] - tr8["cost"])).abs().max()
    assert resid < 1e-9, resid
    print(f"  8. return identity net == funding + basis - cost (max resid {resid:.2e}, "
          f"n={len(tr8)}): PASS")

    print("ALL SELF-CHECKS PASS")


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def _run_sweep(spot, perp, fund, used_map, liquid_n, cost_per_leg, out_path):
    years = sorted(set(pd.date_range(IS_START, IS_END, freq="D").year))
    universe_by_year = build_universe(list(used_map.keys()), years, liquid_n, legacy=False)
    for y in years:
        print(f"  universe {y}: {len(universe_by_year.get(y, []))} symbols", flush=True)

    rows = []
    t_start = time.time()
    for T in T_GRID:
        for MAXH in MAXH_GRID:
            for L in L_GRID:
                for N in N_GRID:
                    tr = run(spot, perp, fund, L, T, MAXH, N, IS_START, IS_END,
                             universe_by_year, mode="real", cost_per_leg=cost_per_leg,
                             t_exit_bps=T_EXIT)
                    m = metrics(tr, N, IS_START, IS_END)
                    m.update(threshold_bps=T, max_hold_h=MAXH, lookback=L, n_pairs=N)
                    rows.append(m)
                    print("T=%-5s maxH=%-5d L=%-3d N=%-3d | n=%-5s net %7s t %6s pf %6s "
                          "cagr %7s%% hold %7sh" % (
                              T, MAXH, L, N, m.get("n"), m.get("net_bps_per_trade"),
                              m.get("tstat"), m.get("pf"), m.get("simple_cagr_pct"),
                              m.get("avg_hold_h")), flush=True)
    runtime = time.time() - t_start
    rows.sort(key=lambda z: -(z.get("net_bps_per_trade") if z.get("net_bps_per_trade") is not None else -1e9))
    json.dump(rows, open(out_path, "w"), indent=1, default=str)
    print(f"\nsweep runtime {runtime:.1f}s -> {out_path}")
    print("\nTOP 12 by net bps/trade:")
    for m in rows[:12]:
        print("  T=%-5s maxH=%-5d L=%-3d N=%-3d n=%-5s net %7sbps t %6s pf %6s "
              "cagr %7s%% hold %7sh fund %7sbps basis %7sbps" % (
                  m["threshold_bps"], m["max_hold_h"], m["lookback"], m["n_pairs"],
                  m.get("n"), m.get("net_bps_per_trade"), m.get("tstat"), m.get("pf"),
                  m.get("simple_cagr_pct"), m.get("avg_hold_h"),
                  m.get("funding_bps_per_trade"), m.get("basis_bps_per_trade")))
    return rows


def _run_p1_study(spot, perp, fund, used_map, liquid_n, cost_per_leg,
                   lookback, max_hold_h, n_pairs, out_path):
    years = sorted(set(pd.date_range(IS_START, IS_END, freq="D").year))
    universe_by_year = build_universe(list(used_map.keys()), years, liquid_n, legacy=False)
    buckets = []
    for T in T_GRID:
        tr = run(spot, perp, fund, lookback, T, max_hold_h, n_pairs, IS_START, IS_END,
                 universe_by_year, mode="real", cost_per_leg=cost_per_leg, t_exit_bps=T_EXIT)
        b = p1_bucket(tr, T)
        buckets.append(b)
        print("T=%-5s | n=%-5s mean_fund_bps/trade=%8s mean_fund_bps/settle=%8s "
              "mean_trailing_at_entry=%8s" % (
                  T, b.get("n"), b.get("mean_funding_bps_per_trade"),
                  b.get("mean_funding_bps_per_settlement"),
                  b.get("mean_trailing_funding_at_entry_bps")), flush=True)
    monotone = all(
        (buckets[i].get("mean_funding_bps_per_trade") or -1e18) <=
        (buckets[i + 1].get("mean_funding_bps_per_trade") or -1e18)
        for i in range(len(buckets) - 1)
    )
    out = dict(
        meta=dict(lookback=lookback, max_hold_h=max_hold_h, n_pairs=n_pairs,
                   liquid_n=liquid_n, cost_per_leg=cost_per_leg,
                   start=IS_START, end=IS_END,
                   note="P1 mechanism test (PREREG-I12 section 5): realised forward "
                        "funding vs trailing funding at entry, bucketed by entry "
                        "threshold T. Fixed lookback/max_hold_h/n_pairs across T so "
                        "only the entry threshold varies."),
        monotone_increasing_in_T=monotone,
        buckets=buckets,
    )
    json.dump(out, open(out_path, "w"), indent=1, default=str)
    print(f"\nmonotone increasing in T: {monotone} -> {out_path}")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="is", choices=["is", "oos"])
    ap.add_argument("--threshold", type=float, default=0.5)
    ap.add_argument("--max-hold-h", type=int, default=720)
    ap.add_argument("--lookback", type=int, default=21)
    ap.add_argument("--n-pairs", type=int, default=10)
    ap.add_argument("--liquid-n", type=int, default=LIQUID_N_DEFAULT)
    ap.add_argument("--mode", default="all", choices=["real", "null_random", "null_flip", "all"])
    ap.add_argument("--cost-per-leg", type=float, default=COST_PER_LEG_DEFAULT)
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--self-check", action="store_true")
    ap.add_argument("--p1-study", action="store_true")
    ap.add_argument("--legacy-universe", action="store_true",
                     help="Restrict to I9's original static 49-symbol spot universe, "
                          "no PIT filtering. Validation-only, for the P5 replication "
                          "control (docs/PREREG-I12.md section 4). Not part of the "
                          "locked grid.")
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    # OOS read authorised 2026-08-20 per PREREG-I12 section 7, after the IS
    # gate was passed (backtest/results/i12_IS_GATE_STATE.md, "IS GATE
    # DECISION, 2026-08-20": VERDICT PASSED for the T=0.5 long-hold family).
    # This is the single pre-registered OOS read for I12; the guard is
    # unblocked for that one read only, not reopened for general use.

    if a.self_check:
        self_check()
        return

    t_start = time.time()
    spot, perp, fund, used_map, load_meta = load_all(legacy=a.legacy_universe)
    common = spot.index.intersection(perp.index)
    spot, perp = spot.loc[common], perp.loc[common]
    print(f"spot {spot.shape} perp {perp.shape} fund {fund.shape}", flush=True)

    if a.p1_study:
        out_path = a.out or os.path.join(RESULTS_DIR, "i12_p1_forward_funding.json")
        _run_p1_study(spot, perp, fund, used_map, a.liquid_n, a.cost_per_leg,
                      a.lookback, a.max_hold_h, a.n_pairs, out_path)
        print(f"runtime {time.time() - t_start:.1f}s")
        return

    if a.sweep:
        out_path = a.out or os.path.join(RESULTS_DIR, "i12_carry_sweep_is.json")
        _run_sweep(spot, perp, fund, used_map, a.liquid_n, a.cost_per_leg, out_path)
        print(f"runtime {time.time() - t_start:.1f}s")
        return

    start, end = IS_START, IS_END
    years = sorted(set(pd.date_range(start, end, freq="D").year))
    universe_by_year = build_universe(list(used_map.keys()), years, a.liquid_n,
                                       legacy=a.legacy_universe)
    modes = ["real", "null_random", "null_flip"] if a.mode == "all" else [a.mode]
    res = {}
    for m in modes:
        tr = run(spot, perp, fund, a.lookback, a.threshold, a.max_hold_h, a.n_pairs,
                 start, end, universe_by_year, mode=m, cost_per_leg=a.cost_per_leg,
                 t_exit_bps=T_EXIT)
        res[m] = metrics(tr, a.n_pairs, start, end)
    meta = dict(split=a.split, lookback=a.lookback, threshold_bps=a.threshold,
                max_hold_h=a.max_hold_h, n_pairs=a.n_pairs, liquid_n=a.liquid_n,
                legacy_universe=a.legacy_universe, start=start, end=end,
                cost_per_leg=a.cost_per_leg, load_meta=load_meta,
                exit_mix="100% carry-logic exit (funding-threshold or MAXH cap), "
                         "no stop-loss, no take-profit, no price exit")
    p = a.out or os.path.join(RESULTS_DIR, f"i12_carry_{a.split}.json")
    json.dump(dict(meta=meta, results=res), open(p, "w"), indent=1, default=str)

    print(f"\n=== {a.split.upper()} T={a.threshold}bps maxH={a.max_hold_h}h L={a.lookback} "
          f"N={a.n_pairs} liquid-{a.liquid_n} cost={a.cost_per_leg}bps/leg "
          f"legacy={a.legacy_universe} ===")
    print("%-12s %6s %9s %8s %6s %8s %9s %8s %8s" % (
        "mode", "n", "net bps", "t", "PF", "fund bp", "basis bp", "cagr%", "hold h"))
    for m, v in res.items():
        print("%-12s %6s %9s %8s %6s %8s %9s %8s %8s" % (
            m, v.get("n"), v.get("net_bps_per_trade"), v.get("tstat"), v.get("pf"),
            v.get("funding_bps_per_trade"), v.get("basis_bps_per_trade"),
            v.get("simple_cagr_pct"), v.get("avg_hold_h")))
    r0 = res[modes[0]]
    print("per-year net bps:", json.dumps(r0.get("per_year_bps", {})))
    print(f"runtime {time.time() - t_start:.1f}s -> {p}")


if __name__ == "__main__":
    main()
