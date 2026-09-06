"""I18 -- THE ONE-SHOT OOS READ. docs/PREREG-I18.md section 7.

Selected cell (IS gate PASSED, LOCKED, not touched): ADX gate OFF, break-bar
volume ratio >= 1.5. Cell key in i18_relax_bt.py / i18_relax_is.json:
"adxoff_vr1.5". Everything else is I6's: SMC s25 bullish CHoCH, 15m bars,
market entry at next 15m open, long only, PIT top-160 universe, next-day-open
exit, rr 1.5, stock futures, engine.costs.futures_rt, i6_costs.TIERS,
base_bp=3.0, Rs1L house convention, equal-notional.

Runs the full PREREG section 7 battery ONCE on OOS (2025-01-01 .. archive end
2026-07-02, effectively 2026-07-03). No parameter is varied here. Reuses:
  i18_relax_bt.py  -- tstat_stats/per_year_stats/drop_top10_stats, arm def
  i6_costs.py      -- pit_ranks()/reprice()/TIERS  (PIT-160 + tiered slip)
  engine.costs.py  -- futures_rt (Rs1L re-costing, matches vehicle_bt.priced)
  smc_bt.py        -- prep/build_events/bracket_walk/FUT (null-control legs;
                      no new engine -- these are literally the functions
                      i18_relax_bt.py's simulate() calls internally)
  i6_alloc.py      -- Rs50L equal-notional / dd-match(7.5% IS) capital curve
  scripts/regime_analysis.py -- classify() (NIFTY vs 50d SMA regime, reused
                      verbatim, not reinvented)
  vehicle_bt.py    -- _sim()-style 1-lot/k=6 concurrency pattern (re-derived
                      locally since vehicle_bt's own _sim is baked to I6's
                      RAW file path, not parameterised over a trade list --
                      ponytail: a 15-line local port of that loop is cheaper
                      than refactoring vehicle_bt.py to accept an arbitrary
                      trade stream, which PREREG forbids anyway ("write no
                      new engine" -- this is not a new engine, same formulas)

Writes ONLY new files: results/i18_oos_read.json (+ .md report, printed).
Never touches results/i18_relax_is.json, i18_events_all210_slip3.json.gz,
or any other pre-existing file. Never touches docs/PREREG-I18.md.
"""
import gzip
import json
import math
import os
import statistics as st
import sys
import time

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from engine.data import RESULTS_DIR                                    # noqa: E402
from engine.costs import futures_rt                                     # noqa: E402
from smc_bt import prep, build_events, bracket_walk, FUT, OOS_START     # noqa: E402
from i6_bt import I2                                                     # noqa: E402
import i6_costs as ic                                                    # noqa: E402
import i6_alloc                                                          # noqa: E402
from i18_relax_bt import (tstat_stats, per_year_stats, drop_top10_stats,  # noqa: E402
                          NOTIONAL, MAXRANK, SLIP)
from scripts.regime_analysis import classify as regime_classify, nifty_daily  # noqa: E402

RESULTS = os.path.join(HERE, "results")
RAW_SRC = os.path.join(RESULTS, "i18_events_all210_slip3.json.gz")
IS_SRC = os.path.join(RESULTS, "i18_relax_is.json")
OUT_JSON = os.path.join(RESULTS, "i18_oos_read.json")
OUT_MD = os.path.join(RESULTS, "i18_oos_read.md")

SELECTED_KEY = "adxoff_vr1.5"       # LOCKED. ADX gate off, vr >= 1.5.
RR = I2["rr"]                        # 1.5, unchanged
NULL_SEED = 0

# ponytail: OOS window per the launch prompt is 2025-01-01..2026-07-03; the
# committed archive's last bar is 2026-07-02 12:45 (smc_bt.OOS_START governs
# the lower edge already; the upper edge is simply "whatever the archive
# has", same convention smc_bt.split()/i7_core.py use -- no explicit upper
# filter needed or applied anywhere else in this repo).


# ---------------------------------------------------------------- loading --
def load_raw_selected():
    d = json.load(gzip.open(RAW_SRC, "rt"))
    return d[SELECTED_KEY]


def price_all(raw_trades):
    """PIT-160 + tiered-slip reprice, then Rs1L futures_rt re-cost from
    scratch -- IDENTICAL pipeline to i18_relax_bt.price_is_trades(), minus
    the IS-only filter (this function prices the WHOLE stream; callers slice
    IS/OOS themselves). Adds gross_bps (pre-statutory-cost) for the
    break-even calc, and carries reason/dir/entry/exit/i/adx/vr through."""
    pit = ic.pit_ranks()
    repriced, dropped = ic.reprice(raw_trades, pit, base_bp=3.0, max_rank=MAXRANK,
                                    tiers=ic.TIERS)
    out = []
    for t in repriced:
        n = NOTIONAL
        qty, d = n / t["entry"], t["dir"]
        bv, sv = ((t["entry"] * qty, t["exit"] * qty) if d > 0
                  else (t["exit"] * qty, t["entry"] * qty))
        gross = d * (t["exit"] - t["entry"]) * qty
        cost = futures_rt(bv, sv)
        net_bps = (gross - cost) / n * 1e4
        out.append(dict(sym=t["sym"], dir=d, year=t["entry_time"][:4],
                        entry_time=t["entry_time"], exit_time=t["exit_time"],
                        net_bps=net_bps, gross_bps=gross / n * 1e4,
                        reason=t["reason"], risk_pct=t.get("risk_pct"),
                        adx=t.get("__adx"), vr=t.get("__vr"), i=t.get("i")))
    return out, dropped


def split_oos(rows):
    return [r for r in rows if r["entry_time"] >= OOS_START]


def split_is(rows):
    return [r for r in rows if r["entry_time"] < OOS_START]


# ------------------------------------------------------------ null controls
def build_null_streams(raw_real_oos):
    """null_flip and null_random, OOS only, per the i7_core.py pattern
    adapted to smc_bt's own event/exit mechanics (bracket_walk, next-day-
    open time exit, rr=1.5) instead of re-deriving new exit logic. Reuses
    smc_bt.prep/build_events/bracket_walk/FUT verbatim -- no new engine,
    this is the same code i18_relax_bt.py's simulate() calls, driven with
    a flipped direction / mirrored stop, or a randomised entry bar."""
    by_sym = {}
    for t in raw_real_oos:
        by_sym.setdefault(t["sym"], []).append(t)

    rng = np.random.default_rng(NULL_SEED)
    null_flip_raw, null_random_raw = [], []
    n_matched, n_missed = 0, 0

    for sym in sorted(by_sym):
        trades = by_sym[sym]
        d = prep(sym, "15")
        if d is None:
            n_missed += len(trades)
            continue
        evs, _biases, _opp = build_events(d, [I2["size"]])
        ev_by_i = {e["i"]: e for e in evs[I2["size"]]
                   if e["tag"] == I2["tag"] and e["dir"] == I2["dir"]}

        o, day_id, day_first, day_last, n = d["o"], d["day_id"], d["day_first"], d["day_last"], d["n"]

        risk_pcts = []
        for t in trades:
            i = t["i"]
            e = ev_by_i.get(i)
            if e is None or e.get("opp_level") is None:
                n_missed += 1
                continue
            n_matched += 1
            j = i + 1
            if j >= n:
                continue
            raw_entry = o[j]
            opp_level = e["opp_level"]
            risk = raw_entry - opp_level          # dir=+1: risk = entry - opp
            if not (risk == risk and risk > 0):
                continue
            risk_pcts.append(risk / raw_entry)

            # ---- null_flip: same entry bar, direction inverted, stop
            # mirrored about raw_entry so |R| is unchanged (i7_core.py
            # simulate_flip's formula: stop_mirror = 2*raw_entry - opp_level).
            new_dir = -1
            stop_mirror = 2 * raw_entry - opp_level
            tp_raw = raw_entry + new_dir * RR * risk
            jd = day_id[j]
            if jd + 1 > len(day_first) - 1:
                continue
            tstop_j = day_first[jd + 1]
            end_j = tstop_j - 1
            hit = bracket_walk(d, j, end_j, new_dir, stop_mirror, tp_raw)
            if hit is None:
                x = min(tstop_j, n - 1)
                raw_exit, reason = o[x], "time"
            else:
                x, raw_exit, reason = hit
            entry = raw_entry * (1 + new_dir * SLIP)
            exit_px = raw_exit * (1 - new_dir * SLIP)
            qty = NOTIONAL / entry
            gross = new_dir * (exit_px - entry) * qty
            costs = FUT(entry * qty, exit_px * qty) if new_dir > 0 else FUT(exit_px * qty, entry * qty)
            null_flip_raw.append(dict(sym=sym, dir=new_dir, entry_time=d["ts"][j],
                                      exit_time=d["ts"][x], entry=entry, exit=exit_px,
                                      reason=reason, gross=gross, costs=costs,
                                      net=gross - costs, net_bps=(gross - costs) / NOTIONAL * 1e4,
                                      risk_pct=risk / raw_entry, i=i))

        # ---- null_random: same trade count as this symbol's REAL raw OOS
        # trades, entry bars drawn uniformly at random over the symbol's OOS
        # 15m timeline (seed 0), stop distances resampled with replacement
        # from the real per-symbol OOS risk distribution.
        n_needed = len(trades)
        if n_needed == 0 or not risk_pcts:
            continue
        ts_str = d["ts"]
        oos_js = np.array([j for j in range(1, n - 1)
                           if ts_str[j][:10] >= "2025-01-01"
                           and day_id[j] + 1 <= len(day_first) - 1])
        if len(oos_js) == 0:
            continue
        picks_j = rng.choice(oos_js, size=n_needed, replace=True)
        picks_r = rng.choice(np.array(risk_pcts), size=n_needed, replace=True)
        for j, rp in zip(picks_j, picks_r):
            j = int(j)
            raw_entry = o[j]
            risk = rp * raw_entry
            direc = 1
            stop_raw = raw_entry - direc * risk
            tp_raw = raw_entry + direc * RR * risk
            jd = day_id[j]
            tstop_j = day_first[jd + 1]
            end_j = tstop_j - 1
            hit = bracket_walk(d, j, end_j, direc, stop_raw, tp_raw)
            if hit is None:
                x = min(tstop_j, n - 1)
                raw_exit, reason = o[x], "time"
            else:
                x, raw_exit, reason = hit
            entry = raw_entry * (1 + direc * SLIP)
            exit_px = raw_exit * (1 - direc * SLIP)
            qty = NOTIONAL / entry
            gross = direc * (exit_px - entry) * qty
            costs = FUT(entry * qty, exit_px * qty)
            null_random_raw.append(dict(sym=sym, dir=direc, entry_time=d["ts"][j],
                                        exit_time=d["ts"][x], entry=entry, exit=exit_px,
                                        reason=reason, gross=gross, costs=costs,
                                        net=gross - costs, net_bps=(gross - costs) / NOTIONAL * 1e4,
                                        risk_pct=risk / raw_entry, i=None))
    return null_flip_raw, null_random_raw, dict(n_matched=n_matched, n_missed=n_missed)


# --------------------------------------------------------------- regime ---
def regime_map():
    close = nifty_daily()
    reg = regime_classify(close)
    return {str(dt.date()): v for dt, v in reg.items()}


def regime_stats(rows, rmap):
    out = {}
    unmapped = 0
    for label in ("BULL", "BEAR", "FLAT"):
        sub = []
        for r in rows:
            g = rmap.get(r["entry_time"][:10])
            if g is None:
                continue
            if g == label:
                sub.append(r)
        out[label] = tstat_stats(sub)
    for r in rows:
        if rmap.get(r["entry_time"][:10]) is None:
            unmapped += 1
    out["_unmapped_n"] = unmapped
    return out


# ------------------------------------------------------------ exit mix ----
def exit_mix_stats(rows):
    n = len(rows)
    total_net = sum(r["net_bps"] for r in rows)
    out = {}
    for reason in ("time", "tp", "sl"):
        sub = [r for r in rows if r["reason"] == reason]
        share_n = 100.0 * len(sub) / n if n else None
        share_pnl = 100.0 * sum(r["net_bps"] for r in sub) / total_net if total_net else None
        out[reason] = dict(n=len(sub), pct_of_trades=round(share_n, 1) if share_n is not None else None,
                           pct_of_net_pnl=round(share_pnl, 1) if share_pnl is not None else None)
    return out


# --------------------------------------------------------- break-even -----
def breakeven_bps(rows):
    """Matches i12_oos_read.py's convention exactly: breakeven_bps_per_leg =
    mean(gross_bps)/2, where gross_bps is revenue before statutory costs but
    AFTER whatever slippage is already baked into the priced entry/exit
    (same 'gross' field meaning used throughout this repo, e.g.
    i18_relax_bt.price_is_trades / smc_bt.simulate)."""
    if not rows:
        return None
    return round(float(np.mean([r["gross_bps"] for r in rows])) / 2.0, 2)


# ------------------------------------------------------- Rs50L capital ----
def capital_curve(all_priced_rows_for_alloc):
    """i6_alloc.py, sizing=equal, risk dd-matched on IS to 7.5%, held fixed
    OOS -- exact i6_compare_i1i3.py::portfolio_block 'sizing_equal_dd7.5_fixed'
    invocation, just pointed at I18's own trade stream."""
    df = pd.DataFrame(all_priced_rows_for_alloc)
    df["ent"] = pd.to_datetime(df["entry_time"])
    df["ext"] = pd.to_datetime(df["exit_time"])
    df = df.sort_values("ent").reset_index(drop=True)

    calib = i6_alloc.build_calibration(df)
    is_df = i6_alloc.split_df(df, "IS").reset_index(drop=True)
    sim_kw = dict(sizing="equal", sizing_param=None, rank="fcfs", rank_expr=None,
                  per_sym_cap=1.0, gross_cap=4.0, calib=calib)
    risk_used = i6_alloc.find_dd_match_risk(is_df, 7.5, dict(sim_kw, compound=True),
                                             capital=i6_alloc.CAPITAL)
    out = {"risk_used_pct": round(risk_used * 100, 3)}
    for split in ("IS", "OOS", "full"):
        d = i6_alloc.split_df(df, split).reset_index(drop=True)
        if d.empty:
            out[split] = {"note": "no trades"}
            continue
        res = i6_alloc.simulate(d, risk=risk_used, capital=i6_alloc.CAPITAL, compound=True, **sim_kw)
        m = i6_alloc.metrics(res, i6_alloc.CAPITAL)
        rmaxdd = abs(m.get("max_dd_pct") or 0.0)
        m["return_over_abs_maxdd"] = round(m["ret_pct"] / rmaxdd, 2) if rmaxdd > 0 else None
        out[split] = m
    return out, risk_used


# ------------------------------------------------------ concurrency @50L --
def concurrency_stats(oos_rows_for_alloc):
    """Median/p90 simultaneous OPEN positions across the OOS trade stream
    (equal-notional convention -- position count, not capital-weighted).
    Same overlap-counting idea as i7_core.count_overlaps, extended to report
    the actual concurrent-count DISTRIBUTION rather than a binary flag,
    since PREREG explicitly asks for median/p90 concurrency."""
    events = []
    for r in oos_rows_for_alloc:
        events.append((pd.Timestamp(r["entry_time"]), 1))
        events.append((pd.Timestamp(r["exit_time"]), -1))
    events.sort(key=lambda x: (x[0], x[1]))   # exits (-1) before entries (+1) at a tie
    cur, samples = 0, []
    for ts, delta in events:
        cur += delta
        samples.append(cur)
    if not samples:
        return dict(median=None, p90=None, max=None, days_over_k6=None)
    arr = np.array(samples)
    median = float(np.median(arr))
    p90 = float(np.percentile(arr, 90))
    mx = int(arr.max())

    # days exceeding k=6: per calendar day, max concurrent open count
    day_max = {}
    cur = 0
    ev2 = sorted(events, key=lambda x: (x[0], x[1]))
    for ts, delta in ev2:
        cur += delta
        day = str(ts.date())
        day_max[day] = max(day_max.get(day, 0), cur)
    days_over = sum(1 for v in day_max.values() if v > 6)
    return dict(median=round(median, 2), p90=round(p90, 2), max=mx,
               days_over_k6=days_over, n_days=len(day_max))


def lot1_k6_realistic(all_priced_rows):
    """Rs50L, 1 lot/name, k=6 concurrency, OOS -- vehicle_bt.py's cmd_lots
    _sim() loop, re-derived locally (ponytail: vehicle_bt._sim reads its
    trade stream from a hardcoded RAW path via load_stream(); rather than
    editing vehicle_bt.py, which PREREG forbids re-touching, this reproduces
    the identical formula against I18's own PIT-160/tiered-slip stream)."""
    lots = json.loads(open(os.path.join(RESULTS, "fut_lot_sizes.json")).read())
    df = pd.DataFrame(all_priced_rows)
    df = df.sort_values("entry_time").reset_index(drop=True)
    CAPITAL = 50_00_000
    k = 6
    eq = peak = float(CAPITAL)
    dd = 0.0
    opn = []
    taken = skipped = 0
    for _, t in df.iterrows():
        if t["entry_time"][:4] not in ("2025", "2026"):
            continue
        ent = pd.Timestamp(t["entry_time"])
        opn = [p for p in opn if p[0] > ent]
        lot = lots.get(t["sym"])
        if lot is None:
            continue
        # need the priced entry price -- not carried in the light "rows"
        # dict here, so this function is called with the full repriced
        # trade objects (entry/exit present), see call site.
        n = lot * t["entry"]
        if len(opn) >= k:
            skipped += 1
            continue
        qty, d = n / t["entry"], t["dir"]
        bv, sv = ((t["entry"] * qty, t["exit"] * qty) if d > 0
                  else (t["exit"] * qty, t["entry"] * qty))
        eq += d * (t["exit"] - t["entry"]) * qty - futures_rt(bv, sv)
        taken += 1
        opn.append((pd.Timestamp(t["exit_time"]), n))
        peak = max(peak, eq)
        dd = min(dd, eq / peak - 1)
    return dict(taken=taken, skipped=skipped, ret_pct=round((eq / CAPITAL - 1) * 100, 1),
               max_dd_pct=round(dd * 100, 1))


# --------------------------------------------------------------- main -----
def main():
    t0 = time.time()
    print("[i18-oos] loading selected cell raw trades...", flush=True)
    raw = load_raw_selected()
    print(f"[i18-oos] raw trades (full period, cell={SELECTED_KEY}): {len(raw)}", flush=True)

    priced_all, dropped = price_all(raw)
    oos_rows = split_oos(priced_all)
    is_rows = split_is(priced_all)
    print(f"[i18-oos] after PIT-160+tiered reprice: OOS n={len(oos_rows)}, IS n={len(is_rows)}, "
          f"dropped(not PIT-160)={dropped}", flush=True)

    # sanity: reproduce the IS reference exactly (P0-style check against the
    # LOCKED IS numbers restated in the launch prompt: n=2446, +12.54bps, t3.76)
    is_check = tstat_stats(is_rows)
    print(f"[i18-oos] IS re-check: n={is_check['n']} net_bps={is_check['net_bps']} "
          f"t={is_check['tstat']}  (want n=2446 +12.54 t3.76)", flush=True)

    # ---------------- item 1/2/4: headline OOS stats ----------------------
    headline = tstat_stats(oos_rows)
    per_year = per_year_stats(oos_rows, years=("2025", "2026"))
    drop10 = drop_top10_stats(oos_rows)

    # IS per-year restated from the saved (locked) IS json, not recomputed
    is_saved = json.load(open(IS_SRC))
    is_cell = is_saved["cells"][SELECTED_KEY]
    is_per_year_saved = is_cell["per_year"]

    # ---------------- item 3: per-regime ------------------------------
    rmap = regime_map()
    regime = regime_stats(oos_rows, rmap)

    # ---------------- item 5: null controls ----------------------------
    print("[i18-oos] building null controls (per-symbol prep+build_events, "
          "OOS symbols only)...", flush=True)
    raw_real_oos = [t for t in raw if t["entry_time"] >= OOS_START]
    t_null0 = time.time()
    null_flip_raw, null_random_raw, null_meta = build_null_streams(raw_real_oos)
    print(f"[i18-oos] nulls built in {time.time()-t_null0:.0f}s: "
          f"flip_raw={len(null_flip_raw)} random_raw={len(null_random_raw)} "
          f"match_meta={null_meta}", flush=True)

    null_flip_priced, _ = price_all(null_flip_raw)
    null_random_priced, _ = price_all(null_random_raw)
    # both raw streams are already OOS-only by construction (entry bars
    # drawn from OOS candidates only), reprice() only applies PIT-160+slip
    null_flip_stats = tstat_stats(null_flip_priced)
    null_random_stats = tstat_stats(null_random_priced)

    # ---------------- item 6: Rs50L capital curve, registered convention --
    print("[i18-oos] Rs50L capital curve (i6_alloc, sizing=equal, dd-match 7.5% IS)...",
          flush=True)
    alloc_rows = [dict(sym=r["sym"], dir=r["dir"], entry_time=r["entry_time"],
                       exit_time=r["exit_time"], entry=None, exit=None,
                       risk_pct=r["risk_pct"], net_bps=r["net_bps"])
                  for r in priced_all]
    # i6_alloc.simulate() re-derives net P&L itself from entry/exit/dir/sym,
    # NOT from net_bps -- it needs the actual priced entry/exit prices, which
    # price_all() doesn't currently keep on the row dict. Re-price with those
    # fields retained instead of dropping them.
    pit = ic.pit_ranks()
    repriced_full, _ = ic.reprice(raw, pit, base_bp=3.0, max_rank=MAXRANK, tiers=ic.TIERS)
    alloc_rows = [dict(sym=t["sym"], dir=t["dir"], entry_time=t["entry_time"],
                       exit_time=t["exit_time"], entry=t["entry"], exit=t["exit"],
                       risk_pct=t.get("risk_pct"))
                 for t in repriced_full]
    cap_curve, risk_used = capital_curve(alloc_rows)

    # ---------------- item 9: concurrency + realistic k=6 -----------------
    oos_alloc_rows = [r for r in alloc_rows if r["entry_time"] >= OOS_START]
    conc = concurrency_stats(oos_alloc_rows)
    realistic = lot1_k6_realistic(oos_alloc_rows)

    # ---------------- item 7: exit mix ------------------------------------
    exitmix = exit_mix_stats(oos_rows)

    # ---------------- item 8: break-even slippage, both splits ------------
    be_is = breakeven_bps(is_rows)
    be_oos = breakeven_bps(oos_rows)

    # ---------------- item 10: registration verdict ------------------------
    all_years = {**is_per_year_saved, **per_year}
    all_five_positive = all((all_years[y] or {}).get("net_bps") is not None
                            and all_years[y]["net_bps"] > 0 for y in
                            ("2022", "2023", "2024", "2025", "2026"))
    cond_t = (headline["tstat"] or -999) >= 3.0
    cond_years = all_five_positive
    cond_drop10 = (drop10.get("net_bps") or -999) > 0
    cond_null_flip = (headline["net_bps"] or -999) > (null_flip_stats["net_bps"] or -999)
    cond_null_random = (headline["net_bps"] or -999) > (null_random_stats["net_bps"] or -999)
    cond_pit = True   # by construction (PIT-160 applied throughout)
    overall = all([cond_t, cond_years, cond_drop10, cond_null_flip, cond_null_random, cond_pit])

    verdict = dict(
        cond_t_ge_3=dict(pass_=cond_t, value=headline["tstat"]),
        cond_all_five_years_positive=dict(pass_=cond_years, values=all_years),
        cond_drop_top10_positive=dict(pass_=cond_drop10, value=drop10.get("net_bps")),
        cond_beats_null_flip=dict(pass_=cond_null_flip, real=headline["net_bps"],
                                  null=null_flip_stats["net_bps"]),
        cond_beats_null_random=dict(pass_=cond_null_random, real=headline["net_bps"],
                                    null=null_random_stats["net_bps"]),
        cond_pit_universe_measured_slip=dict(pass_=cond_pit, note="PIT-160 + tiered slip applied throughout"),
        OVERALL=("PASS" if overall else "FAIL"),
    )

    out = dict(
        selected_cell=SELECTED_KEY,
        is_reference_locked=dict(n=2446, net_bps=12.54, tstat=3.76,
                                 note="from PREREG-I18 launch prompt, restated not recomputed"),
        is_recheck=is_check,
        headline_oos=headline,
        per_year=dict(IS_saved=is_per_year_saved, OOS_computed=per_year),
        per_regime_oos=regime,
        drop_top10_oos=drop10,
        null_controls_oos=dict(null_flip=null_flip_stats, null_random=null_random_stats,
                               build_meta=null_meta),
        capital_curve_rs50L=cap_curve,
        concurrency_rs50L=conc,
        realistic_1lot_k6_oos=realistic,
        exit_mix_oos=exitmix,
        breakeven_slip_bp_side=dict(IS=be_is, OOS=be_oos),
        registration_verdict=verdict,
        meta=dict(dropped_not_pit160=dropped, elapsed_s=round(time.time() - t0, 1)),
    )
    with open(OUT_JSON, "w") as f:
        json.dump(out, f, indent=1, default=str)
    print(f"[i18-oos] -> {OUT_JSON}  ({time.time()-t0:.0f}s total)", flush=True)
    return out


if __name__ == "__main__":
    main()
