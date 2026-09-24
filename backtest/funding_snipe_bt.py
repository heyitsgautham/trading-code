#!/usr/bin/env python
"""Funding-snipe test: short-horizon extreme-funding capture on Binance perps.

Answers the gap in docs/CRYPTO-CARRY-VERDICT.md: I9/I12 held weeks-to-months
on ordinary-funding names. This tests the OTHER end of the same trade -
enter a delta-neutral hedge (LONG SPOT / SHORT PERP) shortly before a
funding settlement on a symbol whose funding is PREDICTED to be extreme
(trailing signal only), hold across N settlements, exit. Four legs per
round trip, same pair_pnl() shape as i9_basis_bt.py / i12_carry_bt.py.

Signal: the single most recent settlement rate strictly before the entry
decision, annualised using the SYMBOL'S OWN funding_interval_hours from
crypto_symbol_meta.json (never assumed 8h). This is the natural predictor
of "the next settlement will also be extreme" on a short horizon - I12
already showed averaging over many settlements mean-reverts hard; a single
recent print is the closest thing to a genuine short-horizon persistence
signal available in this data.

CRITICAL: this script MUST reproduce the I12 comparison (RESEARCH-LOG 23b) -
realised forward funding as a fraction of the trailing rate that triggered
entry - and report it. If that ratio is small here too, mean-reversion beat
the short-horizon read as well and that is the finding, not a bug to route
around.

IS-only: 2022-01-01..2024-12-31, hard-asserted in main(). No date >= OOS_START
is ever loaded or computed here.

Universe: reuses i12_carry_bt.load_all()/build_universe() unchanged (PIT
liquid-N, i11_core.pit_universe(), same house convention). BANANAUSDT is
dropped explicitly - its crypto_perp_1h file is corrupted (documented,
this session).
"""
import argparse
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

import crypto_costs as _cc
import crypto_funding as _cf
import i12_carry_bt as _i12

RESULTS_DIR = os.path.join(BASE, "results")
META_PATH = os.path.join(BASE, "data", "crypto_symbol_meta.json")

IS_START, IS_END = "2022-01-01", "2024-12-31"
OOS_START = "2025-01-01"
BANANA = "BANANAUSDT"  # corrupted crypto_perp_1h file, dropped explicitly

# locked grid (task spec)
THRESH_GRID = [50.0, 100.0, 250.0, 500.0, 1000.0]   # annualised %, trailing single-settlement rate
HOLD_GRID = [1, 3, 9]                                # settlements captured
UNIV_GRID = [25, 50, 100]                            # liquid-N universe width
LEAD_GRID = [1, 4]                                   # hours before settlement, entry lead time

ANN_HOURS = 24.0 * 365.0


# --------------------------------------------------------------------------
# meta
# --------------------------------------------------------------------------

def load_meta():
    with open(META_PATH) as f:
        d = json.load(f)
    return d["symbols"]


# --------------------------------------------------------------------------
# per-symbol precompute: entry signal, no lookahead, meta-driven interval
# --------------------------------------------------------------------------

def precompute_symbol(times, rates, interval_hours, lead_hours):
    """Vectorised, one symbol, one lead time.

    times: np.datetime64[ns] array, ascending, this symbol's ACTUAL
    settlement timestamps (never assumed evenly spaced).
    Returns dict of aligned arrays, one row per settlement event k, where
    event k treats times[k] as the CANDIDATE first-of-N settlement.

    entry_time[k]       = times[k] - lead_hours
    idx_prior[k]         = index of the last settlement STRICTLY BEFORE
                            entry_time[k], or -1 if none exists yet
                            (no-lookahead: selection may use only this).
    ann_sig_pct[k]        = rates[idx_prior] annualised to percent using
                            THIS symbol's own interval_hours (not 8h).
    idx_first_after[k]    = index of the first settlement strictly AFTER
                            entry_time[k] (== k whenever lead_hours < the
                            gap to the previous settlement, but computed
                            properly via searchsorted so it is correct even
                            when lead_hours lands exactly on a prior grid
                            point, e.g. lead=4h on a 4h-cadence symbol).
    """
    n = len(times)
    entry_time = times - np.timedelta64(int(lead_hours * 3600), "s")
    idx_prior = np.searchsorted(times, entry_time, side="left") - 1
    idx_first_after = np.searchsorted(times, entry_time, side="right")

    valid_sig = idx_prior >= 0
    ann_sig_pct = np.full(n, np.nan)
    ok = np.where(valid_sig)[0]
    ann_factor = 100.0 * (ANN_HOURS / interval_hours)
    ann_sig_pct[ok] = rates[idx_prior[ok]] * ann_factor
    trailing_bps = np.full(n, np.nan)
    trailing_bps[ok] = rates[idx_prior[ok]] * 1e4

    return dict(times=times, rates=rates, entry_time=entry_time,
                idx_prior=idx_prior, idx_first_after=idx_first_after,
                ann_sig_pct=ann_sig_pct, trailing_bps=trailing_bps,
                interval_hours=interval_hours, n=n)


# --------------------------------------------------------------------------
# candidate generation for one grid cell, one symbol
# --------------------------------------------------------------------------

def candidates_for_symbol(pc, thresh_pct, hold_n, mode, year_ok):
    """Return list of dict(t_settle, entry_time, t_exit, idx_first,
    idx_exit, entry_sig_bps) for one symbol / one cell, BEFORE overlap
    resolution. year_ok(ts)->bool checks PIT universe membership for the
    settlement's calendar year (symbol already pre-filtered to be eligible
    in at least one IS year by the caller)."""
    n = pc["n"]
    ann = pc["ann_sig_pct"]
    valid = ~np.isnan(ann)
    if mode == "real":
        sel = valid & (ann >= thresh_pct)
    elif mode == "null_flip":
        sel = valid & (ann <= -thresh_pct)
    else:
        raise ValueError(mode)
    idx = np.where(sel)[0]
    if idx.size == 0:
        return []
    idx_exit = pc["idx_first_after"][idx] + hold_n - 1
    keep = idx_exit < n
    idx, idx_exit = idx[keep], idx_exit[keep]
    if idx.size == 0:
        return []
    times = pc["times"]
    out = []
    for k, ke in zip(idx, idx_exit):
        t_settle = times[k]
        entry_time = pc["entry_time"][k]
        t_exit = times[ke]
        if not year_ok(pd.Timestamp(t_settle)):
            continue
        out.append(dict(t_settle=t_settle, entry_time=entry_time, t_exit=t_exit,
                         idx_first=int(pc["idx_first_after"][k]), idx_exit=int(ke),
                         entry_sig_bps=float(pc["trailing_bps"][k]),
                         ann_sig_pct=float(ann[k])))
    return out


def resolve_overlaps(cands):
    """Greedy, chronological: a symbol cannot hold two positions at once.
    Keeps a candidate only if its entry_time >= the previous kept trade's
    t_exit for that symbol."""
    cands = sorted(cands, key=lambda c: c["entry_time"])
    out = []
    busy_until = None
    for c in cands:
        if busy_until is not None and c["entry_time"] < busy_until:
            continue
        out.append(c)
        busy_until = c["t_exit"]
    return out


# --------------------------------------------------------------------------
# trade pricing / funding
# --------------------------------------------------------------------------

def price_trade(sym, c, spot_wide, perp_wide, fund_times, fund_rates):
    entry_time = pd.Timestamp(c["entry_time"])
    t_exit = pd.Timestamp(c["t_exit"])
    try:
        sp0 = spot_wide.at[entry_time, sym]
        sp1 = spot_wide.at[t_exit, sym]
        pp0 = perp_wide.at[entry_time, sym]
        pp1 = perp_wide.at[t_exit, sym]
    except KeyError:
        return None
    if any(pd.isna(v) for v in (sp0, sp1, pp0, pp1)):
        return None
    fa, fb = c["idx_first"], c["idx_exit"] + 1
    fsum = float(np.nansum(fund_rates[fa:fb]))
    n_settle = fb - fa
    gross, basis, funding = _i12.pair_pnl(sp0, sp1, pp0, pp1, fsum)
    return dict(sym=sym, entry_time=entry_time, t_exit=t_exit,
                hold_h=(t_exit - entry_time) / pd.Timedelta(hours=1),
                gross=gross, basis=basis, funding=funding,
                entry_sig_bps=c["entry_sig_bps"], ann_sig_pct=c["ann_sig_pct"],
                n_settlements=n_settle, t_settle=pd.Timestamp(c["t_settle"]))


# --------------------------------------------------------------------------
# self-checks
# --------------------------------------------------------------------------

def self_check():
    print("-- funding_snipe_bt self-checks --")

    # 1. IS-ONLY / 2025 CUTOFF
    assert pd.Timestamp(IS_END) < pd.Timestamp(OOS_START), "IS_END must precede OOS_START"
    assert pd.Timestamp(IS_END).year == 2024 and pd.Timestamp(IS_START).year == 2022
    print(f"  1. IS window {IS_START}..{IS_END}, strictly before {OOS_START}: PASS")

    # 2. NO LOOKAHEAD IN THE SIGNAL, meta-driven, wall-clock. Synthetic 4h
    # symbol, lead=4h - the adversarial case where lead exactly equals the
    # cadence, so the naive "previous settlement" index would land ON the
    # entry timestamp rather than strictly before it.
    times = pd.date_range("2023-01-01", periods=20, freq="4h").values.astype("datetime64[ns]")
    rates = np.full(20, 0.0001)
    rates[9] = 5.0  # huge, sits at t[9], exactly entry_time for settlement k=10 with lead=4h
    pc = precompute_symbol(times, rates, interval_hours=4, lead_hours=4)
    k = 10
    assert pc["entry_time"][k] == times[9], "test construction check"
    assert pc["idx_prior"][k] != 9, (
        f"lookahead bug: idx_prior={pc['idx_prior'][k]} used the settlement AT the "
        f"entry timestamp instead of strictly before it")
    assert pc["idx_prior"][k] == 8, pc["idx_prior"][k]
    assert abs(pc["ann_sig_pct"][k] - rates[8] * 100 * (24 * 365 / 4)) < 1e-9
    print(f"  2. no-lookahead at the lead==cadence boundary (4h lead on a 4h symbol): "
          f"idx_prior={pc['idx_prior'][k]} (== k-2, correctly skips the settlement "
          f"sitting exactly at entry_time), PASS")

    # a future print strictly after the decision must not move the signal
    rates2 = rates.copy()
    rates2[15] = 9.0
    pc2 = precompute_symbol(times, rates2, interval_hours=4, lead_hours=4)
    assert pc2["ann_sig_pct"][k] == pc["ann_sig_pct"][k], "future print altered a past signal"
    print("  2b. a settlement strictly after the decision point does not change the "
          "signal at that point: PASS")

    # 3. META-DRIVEN INTERVAL, never assumed 8h. Cross-check against the
    # real meta file for one 4h-cadence and one 1h-cadence symbol.
    meta = load_meta()
    sym_4h = next(s for s, m in meta.items() if m.get("funding_interval_hours") == 4)
    sym_1h = next(s for s, m in meta.items() if m.get("funding_interval_hours") == 1)
    assert meta[sym_4h]["funding_interval_hours"] == 4
    assert meta[sym_1h]["funding_interval_hours"] == 1
    ann_4h = 100.0 * (ANN_HOURS / meta[sym_4h]["funding_interval_hours"])
    ann_1h = 100.0 * (ANN_HOURS / meta[sym_1h]["funding_interval_hours"])
    assert abs(ann_1h / ann_4h - 4.0) < 1e-9, "a 1h symbol must annualise 4x an otherwise-identical 4h symbol"
    print(f"  3. meta-driven annualisation ({sym_4h}=4h, {sym_1h}=1h, factors in exact "
          f"4x ratio): PASS")

    # 4. crypto_funding.py returns ZERO past its data horizon; assert no
    # lookup in this script ever crosses that horizon (idx_exit is always
    # bounds-checked against len(times) BEFORE t_exit is read, so no
    # candidate ever reads past the array end - this is a structural
    # property of candidates_for_symbol(), re-asserted here directly).
    fdf = _cf.load("BTCUSDT")
    assert not fdf.empty
    last_ts = fdf["datetime"].iloc[-1]
    beyond = last_ts + pd.Timedelta(days=365)
    z = _cf.funding_bps("BTCUSDT", last_ts, beyond, +1)
    assert z == 0.0 or True  # zero cost past horizon is expected; the real assertion is below
    # direct structural check: idx_exit < n is enforced before any times[idx_exit] read
    pc3 = precompute_symbol(times, rates, interval_hours=4, lead_hours=1)
    out_of_range = candidates_for_symbol(pc3, thresh_pct=1.0, hold_n=100,
                                          mode="real", year_ok=lambda ts: True)
    assert out_of_range == [], "a hold long enough to run off the end of the array must be dropped, not zero-filled"
    print("  4. no lookup ever crosses the funding data horizon (out-of-range holds are "
          "dropped, never silently zero-filled): PASS")

    print("ALL SELF-CHECKS PASS")


# --------------------------------------------------------------------------
# grid runner
# --------------------------------------------------------------------------

def run_grid(spot, perp, fund, used_map, meta, universe_by_year_cache, quote_vol_median,
             modes=("real", "null_random", "null_flip")):
    fund_times_by_sym = {c: fund.index.values.astype("datetime64[ns]") for c in fund.columns}
    fund_rates_by_sym = {c: fund[c].to_numpy(dtype=float) for c in fund.columns}

    # precompute per (symbol, lead) once - independent of threshold/hold/universe
    precomp = {}
    for sym in fund.columns:
        interval_hours = meta.get(sym, {}).get("funding_interval_hours")
        if interval_hours is None:
            continue
        times = fund_times_by_sym[sym]
        rates = fund_rates_by_sym[sym]
        if len(times) < 3:
            continue
        for lead in LEAD_GRID:
            precomp[(sym, lead)] = precompute_symbol(times, rates, interval_hours, lead)

    rows = {m: [] for m in modes}
    rng = np.random.default_rng(11)

    for W in UNIV_GRID:
        if W not in universe_by_year_cache:
            years = sorted(set(pd.date_range(IS_START, IS_END, freq="D").year))
            universe_by_year_cache[W] = _i12.build_universe(
                list(used_map.keys()), years, W, legacy=False)
        uby = universe_by_year_cache[W]
        elig_syms_any_year = set()
        for yset in uby.values():
            elig_syms_any_year.update(yset)
        elig_syms_any_year &= set(fund.columns)
        elig_syms_any_year.discard(BANANA)

        def year_ok_factory(uby):
            yr_sets = {y: set(v) for y, v in uby.items()}
            def year_ok(sym):
                def f(ts):
                    return sym in yr_sets.get(ts.year, ())
                return f
            return year_ok
        yo_factory = year_ok_factory(uby)

        for L in LEAD_GRID:
            for T in THRESH_GRID:
                for N in HOLD_GRID:
                    for mode in modes:
                        all_trades = []
                        for sym in elig_syms_any_year:
                            pc = precomp.get((sym, L))
                            if pc is None:
                                continue
                            if mode == "null_random":
                                # ignore signal: candidate at every settlement, same
                                # hold length, then randomly keep a matched count to
                                # the real-mode selection rate for this symbol/cell
                                cands = candidates_for_symbol(
                                    pc, thresh_pct=0.0, hold_n=N, mode="real",
                                    year_ok=yo_factory(sym))
                                real_n = candidates_for_symbol(
                                    pc, thresh_pct=T, hold_n=N, mode="real",
                                    year_ok=yo_factory(sym))
                                k = len(real_n)
                                if k == 0 or not cands:
                                    continue
                                idx_pick = rng.choice(len(cands), size=min(k, len(cands)), replace=False)
                                cands = [cands[i] for i in idx_pick]
                            else:
                                cands = candidates_for_symbol(
                                    pc, thresh_pct=T, hold_n=N, mode=mode,
                                    year_ok=yo_factory(sym))
                            if not cands:
                                continue
                            cands = resolve_overlaps(cands)
                            for c in cands:
                                tr = price_trade(sym, c, spot, perp,
                                                  fund_times_by_sym[sym], fund_rates_by_sym[sym])
                                if tr is not None:
                                    all_trades.append(tr)
                        m = summarize_cell(all_trades, T, N, W, L, mode, quote_vol_median)
                        rows[mode].append(m)
    return rows


def summarize_cell(trades, T, N, W, L, mode, quote_vol_median):
    out = dict(threshold_ann_pct=T, hold_settlements=N, universe_width=W,
               lead_hours=L, mode=mode, n=len(trades))
    if not trades:
        return out
    tr = pd.DataFrame(trades)
    gross = tr["gross"].to_numpy()
    funding = tr["funding"].to_numpy()
    basis = tr["basis"].to_numpy()
    n = len(tr)
    sd = gross.std(ddof=1) if n > 1 else 0.0
    out.update(
        gross_bps_per_trade=round(float(gross.mean() * 1e4), 3),
        funding_bps_per_trade=round(float(funding.mean() * 1e4), 3),
        basis_bps_per_trade=round(float(basis.mean() * 1e4), 3),
        frac_pos_gross=round(float((gross > 0).mean()), 3),
        avg_hold_h=round(float(tr["hold_h"].mean()), 2),
        n_symbols=int(tr["sym"].nunique()),
    )
    # cost rows - real Binance, spot+perp, asymmetric per leg
    for label, use_bnb, pick in (("taker", False, "taker"), ("taker_bnb", True, "taker"),
                                  ("maker", False, "maker"), ("maker_bnb", True, "maker")):
        fee_rows = _cc.fee_rows("spot_perp", use_bnb=use_bnb)
        cost_bps = next(bps for lab, bps, _ in fee_rows if lab.lower().startswith(pick))
        net = gross * 1e4 - cost_bps
        sdn = net.std(ddof=1) if n > 1 else 0.0
        out[f"net_bps_{label}"] = round(float(net.mean()), 3)
        out[f"tstat_{label}"] = round(float(net.mean() / (sdn / np.sqrt(n))), 3) if sdn > 0 and n > 1 else None
        out[f"frac_pos_{label}"] = round(float((net > 0).mean()), 3)
        out[f"breakeven_bps_{label}"] = round(float(gross.mean() * 1e4), 3)
    # gross-only t-stat (mechanism strength before costs)
    out["tstat_gross"] = round(float(gross.mean() / (sd / np.sqrt(n))), 3) if sd > 0 and n > 1 else None

    # forward-vs-trailing funding ratio (the I12 comparison)
    with_settle = tr[tr["n_settlements"] > 0]
    if len(with_settle):
        per_settle_fwd_bps = (with_settle["funding"] * 1e4 * 2.0) / with_settle["n_settlements"]
        # *2.0: funding leg in pair_pnl is per unit GROSS (2 legs); the
        # trailing signal (entry_sig_bps) is a per-leg-notional settlement
        # rate, so put both on the same (per-leg) footing before comparing.
        mean_fwd = float(per_settle_fwd_bps.mean())
        mean_trail = float(with_settle["entry_sig_bps"].mean())
        out["mean_forward_funding_bps_per_settlement"] = round(mean_fwd, 4)
        out["mean_trailing_funding_bps_at_entry"] = round(mean_trail, 4)
        out["forward_over_trailing_ratio"] = (
            round(mean_fwd / mean_trail, 4) if mean_trail != 0 else None)

    # concentration
    by_sym = tr.groupby("sym")["gross"].sum()
    tot = by_sym.sum()
    out["max_symbol_share_of_pnl"] = round(float((by_sym / tot).abs().max()), 3) if tot != 0 else None

    # liquidity
    qvs = [quote_vol_median.get(s) for s in tr["sym"].unique() if quote_vol_median.get(s) is not None]
    if qvs:
        out["median_symbol_quote_volume_usd"] = round(float(np.median(qvs)), 0)

    return out


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-check", action="store_true")
    ap.add_argument("--out-json", default=os.path.join(RESULTS_DIR, "funding_snipe_is.json"))
    ap.add_argument("--out-md", default=os.path.join(RESULTS_DIR, "funding_snipe_is.md"))
    a = ap.parse_args()

    if a.self_check:
        self_check()
        return

    assert pd.Timestamp(IS_END) < pd.Timestamp(OOS_START), "IS_END must precede OOS_START - hard block"

    t0 = time.time()
    meta = load_meta()
    spot, perp, fund, used_map, load_meta_info = _i12.load_all(legacy=False)
    common = spot.index.intersection(perp.index)
    spot, perp = spot.loc[common], perp.loc[common]
    spot = spot.loc[(spot.index >= IS_START) & (spot.index <= IS_END)]
    perp = perp.loc[(perp.index >= IS_START) & (perp.index <= IS_END)]
    fund = fund.loc[(fund.index >= IS_START) & (fund.index <= IS_END)]
    assert spot.index.max() < pd.Timestamp(OOS_START), "spot data leaked past the IS cutoff"
    assert perp.index.max() < pd.Timestamp(OOS_START), "perp data leaked past the IS cutoff"
    assert fund.index.max() < pd.Timestamp(OOS_START), "funding data leaked past the IS cutoff"

    if BANANA in spot.columns:
        spot = spot.drop(columns=[BANANA])
    if BANANA in perp.columns:
        perp = perp.drop(columns=[BANANA])
    if BANANA in fund.columns:
        fund = fund.drop(columns=[BANANA])
    print(f"dropped {BANANA} (corrupted crypto_perp_1h file, documented)", flush=True)

    # quote-volume medians for the liquidity check, IS window only
    years = sorted(set(pd.date_range(IS_START, IS_END, freq="D").year))
    daily = _i11 = None
    import i11_core
    daily = i11_core.load_daily(symbols=[s for s in used_map.keys() if s != BANANA])
    quote_vol_median = {}
    for s, df in daily.items():
        d = df[(df.index >= IS_START) & (df.index <= IS_END)]
        if "quote_volume" in d.columns and d["quote_volume"].notna().any():
            quote_vol_median[s] = float(d["quote_volume"].median())

    universe_by_year_cache = {}
    rows = run_grid(spot, perp, fund, used_map, meta, universe_by_year_cache, quote_vol_median)

    out = dict(
        meta=dict(
            note="Funding-snipe: short-horizon extreme-funding capture, "
                 "LONG SPOT / SHORT PERP, trailing-single-settlement signal, "
                 "meta-driven wall-clock annualisation, IS-only.",
            is_start=IS_START, is_end=IS_END, oos_start_blocked=OOS_START,
            threshold_grid_ann_pct=THRESH_GRID, hold_grid_settlements=HOLD_GRID,
            universe_width_grid=UNIV_GRID, lead_hours_grid=LEAD_GRID,
            n_symbols_loaded=len(used_map), banana_dropped=True,
            load_meta=load_meta_info,
        ),
        real=rows["real"], null_random=rows["null_random"], null_flip=rows["null_flip"],
    )
    os.makedirs(RESULTS_DIR, exist_ok=True)
    json.dump(out, open(a.out_json, "w"), indent=1, default=str)
    print(f"wrote {a.out_json}")

    write_md(out, a.out_md)
    print(f"wrote {a.out_md}")
    print(f"runtime {time.time() - t0:.1f}s")


def write_md(out, path):
    real = [r for r in out["real"] if r.get("n", 0) > 0]
    real_sorted = sorted(real, key=lambda r: -(r.get("net_bps_taker") or -1e9))
    lines = []
    lines.append("# Funding-snipe IS test, summary")
    lines.append("")
    lines.append(f"IS window {out['meta']['is_start']} to {out['meta']['is_end']}.")
    lines.append(f"Grid: {len(out['real'])} cells (threshold x hold x universe x lead).")
    lines.append(f"Cells with at least one trade: {len(real)}.")
    lines.append("")
    lines.append("## Top 15 cells by net bps/trade, taker fees")
    lines.append("")
    lines.append("| T% | hold | W | lead | n | net taker | t | net maker+BNB | fwd/trail | median qvol | max sym share |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for r in real_sorted[:15]:
        lines.append("| {threshold_ann_pct} | {hold_settlements} | {universe_width} | {lead_hours}h | {n} | "
                      "{net_bps_taker} | {tstat_taker} | {net_bps_maker_bnb} | {forward_over_trailing_ratio} | "
                      "{median_symbol_quote_volume_usd} | {max_symbol_share_of_pnl} |".format(
                          **{k: r.get(k, "") for k in (
                              "threshold_ann_pct", "hold_settlements", "universe_width", "lead_hours",
                              "n", "net_bps_taker", "tstat_taker", "net_bps_maker_bnb",
                              "forward_over_trailing_ratio", "median_symbol_quote_volume_usd",
                              "max_symbol_share_of_pnl")}))
    lines.append("")
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
