"""Price-path excursion diagnostic for F4 entries (mr_rsi2_final_bt.py
ARMS["F4_refined_alt"]): RSI(3)<10 & close>SMA200 & VIX>SMA10(VIX), limit
fill next day at signal-close -0.5% (fill=min(open,level) if low<=level),
long, liquid-50, F&O-listing-gated.

Reuses mr_rsi2_final_bt.py's data path verbatim (build_sym_data -> engine
.data.load_1m ca_adjust=True -> daily bars) and its exact entry-selection +
in-position gating logic (find_f4_entries below is a straight copy of
simulate()'s entry loop, with F4's own target/stop/ts8d exit rule kept ONLY
to decide when a new entry may be taken -- i.e. to reproduce the identical
entry set the live F4 backtest would take). Once an entry is recorded, F4's
exit rule is discarded for the diagnostic itself: each entry is held a FIXED
15 trading days (or to data end) and the daily high/low/close path is
measured relative to entry price, in raw % and in ATR(14) (Wilder, frozen at
the signal day = day before entry) multiples.

entry_px here is the RAW fill price (limit level or gap-through open, no
slippage) -- this is a price-geometry diagnostic, not a P&L simulation.

A sanity check at startup re-runs mr_rsi2_final_bt.run_arm() (the real
backtest) and asserts the entry COUNT this script finds matches exactly.

Usage: PYTHONPATH=backtest python3.11 mr_rsi2_pathdiag.py
"""
import json
import time as _time

import numpy as np

from engine.data import RESULTS_DIR, universe
from mr_rsi2_final_bt import (
    ARMS,
    build_sym_data,
    build_vix_regime,
    load_listing_gate,
    run_arm,
)

HORIZON = 15
IS_OOS_SPLIT = "2025-01-01"
PCTS = [10, 25, 50, 75, 90]
K_REPORT = [3, 5, 8, 10, 15]
T_GRID = [1.0, 1.5, 2.0, 3.0]
S_GRID = [0.75, 1.0, 1.5, 2.0]
SPEC = ARMS["F4_refined_alt"]


# ---- entry selection: exact copy of simulate()'s entry+gating loop --------
def find_f4_entries(sym, sd, spec, gate=True):
    dates, open_, high, low, close = sd["dates"], sd["open"], sd["high"], sd["low"], sd["close"]
    atr = sd["atr"]
    sig = spec["sig"](sd)
    style, ttype, tval = spec["style"], spec["ttype"], spec["tval"]
    stype, sval, TS = spec["stype"], spec["sval"], spec["TS"]
    min_entry_date = sd["min_entry_date"] if gate else None

    n = len(close)
    entries = []
    in_pos = False
    entry_i = entry_px = eatr = None
    for i in range(1, n):
        was_open = in_pos
        if in_pos:
            stop_px = entry_px * (1 - sval / 100.0) if stype == "pct" else entry_px - sval * eatr
            target_px = entry_px * (1 + tval / 100.0) if ttype == "pct" else entry_px + tval * eatr
            stop_hit = low[i] <= stop_px
            target_hit = high[i] >= target_px
            if stop_hit or target_hit or (i - entry_i + 1) >= TS:
                in_pos = False
        if (not was_open) and sig[i - 1]:
            if min_entry_date is not None and str(dates[i]) < min_entry_date:
                continue
            raw_o = open_[i]
            if raw_o is None or (isinstance(raw_o, float) and np.isnan(raw_o)):
                continue
            if style == "open":
                filled, raw_entry = True, raw_o
            else:
                level = close[i - 1] * 0.995
                l = low[i]
                if not (isinstance(l, float) and np.isnan(l)) and l <= level:
                    filled, raw_entry = True, min(raw_o, level)
                else:
                    filled, raw_entry = False, None
            if filled:
                in_pos, entry_i, entry_px, eatr = True, i, raw_entry, atr[i - 1]
                entries.append({"symbol": sym, "entry_i": int(i), "entry_date": str(dates[i]),
                                 "entry_px": float(raw_entry), "atr": float(atr[i - 1])})
    return entries


# ---- per-entry forward path (fixed 15d hold, ignoring F4's own exits) -----
def path_arrays(sd, entry_i, entry_px, eatr, horizon=HORIZON):
    high, low, n = sd["high"], sd["low"], len(sd["close"])
    last = min(entry_i + horizon, n - 1)
    avail = max(last - entry_i, 0)
    hi = np.full(horizon, np.nan)
    lo = np.full(horizon, np.nan)
    if avail > 0:
        hi[:avail] = high[entry_i + 1: entry_i + 1 + avail]
        lo[:avail] = low[entry_i + 1: entry_i + 1 + avail]
    if avail < horizon:  # data ends before 15d -- freeze (no further info)
        fill_hi = hi[avail - 1] if avail > 0 else entry_px
        fill_lo = lo[avail - 1] if avail > 0 else entry_px
        hi[avail:] = fill_hi
        lo[avail:] = fill_lo
    run_hi = np.maximum.accumulate(hi)
    run_lo = np.minimum.accumulate(lo)
    mfe_pct = (run_hi - entry_px) / entry_px * 100
    mae_pct = (entry_px - run_lo) / entry_px * 100
    mfe_atr = (run_hi - entry_px) / eatr
    mae_atr = (entry_px - run_lo) / eatr
    return mfe_pct, mae_pct, mfe_atr, mae_atr, hi


def first_touch_day(arr_atr, level):
    """1-based day index of first k where cumulative arr_atr[k-1] >= level, else None."""
    idx = np.argmax(arr_atr >= level) if np.any(arr_atr >= level) else -1
    return (idx + 1) if idx >= 0 else None


def pctl(vals, pcts=PCTS):
    if len(vals) == 0:
        return {f"p{p}": None for p in pcts}
    a = np.asarray(vals, dtype=float)
    return {f"p{p}": round(float(np.percentile(a, p)), 4) for p in pcts}


# ---- build entry set + full per-entry path record --------------------------
def build_records(sym_data):
    records = []
    for sym, sd in sym_data.items():
        for e in find_f4_entries(sym, sd, SPEC, gate=True):
            entry_i, entry_px, eatr = e["entry_i"], e["entry_px"], e["atr"]
            if not eatr or eatr <= 0:
                continue
            mfe_pct, mae_pct, mfe_atr, mae_atr, hi = path_arrays(sd, entry_i, entry_px, eatr)
            records.append({
                **e, "mfe_pct": mfe_pct, "mae_pct": mae_pct,
                "mfe_atr": mfe_atr, "mae_atr": mae_atr,
            })
    return records


def split_is_oos(records):
    is_r = [r for r in records if r["entry_date"] < IS_OOS_SPLIT]
    oos_r = [r for r in records if r["entry_date"] >= IS_OOS_SPLIT]
    return {"IS": is_r, "OOS": oos_r}


# ---- part 1: MFE/MAE percentile curves -------------------------------------
def mfe_mae_table(recs):
    out = {}
    for k in K_REPORT:
        j = k - 1
        out[f"k{k}"] = {
            "mfe_pct": pctl([r["mfe_pct"][j] for r in recs]),
            "mae_pct": pctl([r["mae_pct"][j] for r in recs]),
            "mfe_atr": pctl([r["mfe_atr"][j] for r in recs]),
            "mae_atr": pctl([r["mae_atr"][j] for r in recs]),
        }
    return out


# ---- part 2: first-touch race -----------------------------------------------
def race_table(recs):
    out = {}
    for T in T_GRID:
        for S in S_GRID:
            key = f"T{T}_S{S}"
            n_target, n_stop, n_neither = 0, 0, 0
            days_target, days_stop = [], []
            for r in recs:
                kt = first_touch_day(r["mfe_atr"], T)
                ks = first_touch_day(r["mae_atr"], S)
                if kt is not None:
                    days_target.append(kt)
                if ks is not None:
                    days_stop.append(ks)
                if kt is None and ks is None:
                    n_neither += 1
                elif kt is None:
                    n_stop += 1
                elif ks is None:
                    n_target += 1
                elif kt < ks:
                    n_target += 1
                else:  # kt > ks or same-day tie -> stop wins
                    n_stop += 1
            n = len(recs)
            out[key] = {
                "n": n,
                "p_target_first": round(n_target / n, 4) if n else None,
                "p_stop_first": round(n_stop / n, 4) if n else None,
                "p_neither": round(n_neither / n, 4) if n else None,
                "mean_days_to_target": round(float(np.mean(days_target)), 2) if days_target else None,
                "mean_days_to_stop": round(float(np.mean(days_stop)), 2) if days_stop else None,
                "n_target_touched": len(days_target), "n_stop_touched": len(days_stop),
            }
    return out


# ---- part 3a: MAE before eventually reaching +2xATR ------------------------
def conditional_2atr_mae(recs, T=2.0):
    hits = []
    for r in recs:
        kt = first_touch_day(r["mfe_atr"], T)
        if kt is not None:
            hits.append((r["mae_atr"][kt - 1], r["mae_pct"][kt - 1]))
    return {
        "n_reached_2xATR": len(hits), "n_total": len(recs),
        "pct_reached_2xATR": round(len(hits) / len(recs), 4) if recs else None,
        "mae_atr_before_touch_pctl": pctl([h[0] for h in hits]),
        "mae_pct_before_touch_pctl": pctl([h[1] for h in hits]),
    }


# ---- part 3b: of trades hitting -1xATR first, % recover to +1xATR later ----
def conditional_stop1_recover(recs, T=1.0, S=1.0):
    stop_first = []
    for r in recs:
        kt = first_touch_day(r["mfe_atr"], T)
        ks = first_touch_day(r["mae_atr"], S)
        is_stop_first = (ks is not None) and (kt is None or ks <= kt)
        if is_stop_first:
            stop_first.append((r, ks))
    n = len(stop_first)
    recovered = 0
    for r, ks in stop_first:
        later = r["mfe_atr"][ks:]  # strictly after day ks (0-based slice from index ks = day ks+1)
        if later.size and np.any(later >= T):
            recovered += 1
    return {
        "n_total": len(recs), "n_hit_minus1xATR_first": n,
        "pct_hit_minus1xATR_first": round(n / len(recs), 4) if recs else None,
        "pct_recovered_to_plus1xATR_later": round(recovered / n, 4) if n else None,
        "n_recovered": recovered,
    }


# ---- part 4: post +0.75xATR-target run-up before 1xATR pullback from peak --
def post_bounce_trailing(recs, T0=0.75, pullback=1.0):
    reached = []
    for r in recs:
        k0 = first_touch_day(r["mfe_atr"], T0)
        if k0 is None:
            continue
        entry_px, eatr = r["entry_px"], r["atr"]
        target_px = entry_px + T0 * eatr
        reached.append((r, k0, target_px, eatr))
    n_reached = len(reached)
    runup_vals = []
    days_to_pullback = []
    n_censored = 0
    for r, k0, target_px, eatr in reached:
        hi = r["hi"]
        peak = np.maximum.accumulate(hi)  # cumulative peak, all 15 days
        lo = r["lo"]
        trig_k = None
        for k in range(k0, HORIZON + 1):
            j = k - 1
            if lo[j] <= peak[j] - pullback * eatr:
                trig_k = k
                break
        if trig_k is not None:
            peak_at_trig = peak[trig_k - 1]
            runup_vals.append((peak_at_trig - target_px) / eatr)
            days_to_pullback.append(trig_k - k0)
        else:
            n_censored += 1
            peak_final = peak[-1]
            runup_vals.append((peak_final - target_px) / eatr)
    return {
        "n_reached_target_075xATR": n_reached, "n_total": len(recs),
        "pct_reached_target": round(n_reached / len(recs), 4) if recs else None,
        "n_pullback_triggered_in_horizon": n_reached - n_censored,
        "n_censored_no_pullback_in_horizon": n_censored,
        "pct_censored": round(n_censored / n_reached, 4) if n_reached else None,
        "additional_runup_atr_pctl": pctl(runup_vals),
        "mean_days_target_to_pullback": round(float(np.mean(days_to_pullback)), 2) if days_to_pullback else None,
    }


def main():
    t0 = _time.time()
    listing_gate = load_listing_gate()
    syms50 = universe("liquid50")
    vix_above = build_vix_regime()
    sym_data = build_sym_data(syms50, vix_above, listing_gate)
    print(f"[{_time.time()-t0:.0f}s] loaded {len(sym_data)}/{len(syms50)} symbols")

    records = build_records(sym_data)
    # attach hi/lo raw arrays for part 4 (recompute once, cheap)
    for r in records:
        sd = sym_data[r["symbol"]]
        _, _, _, _, hi = path_arrays(sd, r["entry_i"], r["entry_px"], r["atr"])
        # also need lo raw array -- recompute directly
        high, low, n = sd["high"], sd["low"], len(sd["close"])
        last = min(r["entry_i"] + HORIZON, n - 1)
        avail = max(last - r["entry_i"], 0)
        lo = np.full(HORIZON, np.nan)
        if avail > 0:
            lo[:avail] = low[r["entry_i"] + 1: r["entry_i"] + 1 + avail]
        if avail < HORIZON:
            fv = lo[avail - 1] if avail > 0 else r["entry_px"]
            lo[avail:] = fv
        r["hi"], r["lo"] = hi, lo

    print(f"[{_time.time()-t0:.0f}s] {len(records)} F4 entries found across "
          f"{len(sym_data)} symbols")

    # sanity check: entry count must match the real F4 backtest's trade count
    arm_trades = run_arm(syms50, sym_data, SPEC)
    n_real = len(arm_trades)
    assert len(records) == n_real, (
        f"entry-set mismatch: pathdiag found {len(records)} entries, "
        f"real F4 backtest has {n_real} trades")
    print(f"[{_time.time()-t0:.0f}s] sanity check OK: {len(records)} entries "
          f"== {n_real} real F4 trades")

    splits = split_is_oos(records)
    print(f"[{_time.time()-t0:.0f}s] IS n={len(splits['IS'])}  OOS n={len(splits['OOS'])}")

    report = {
        "strategy": "F4_refined_alt path-excursion diagnostic (entries only; "
                    "F4's own target/stop/ts8d exit ignored for the hold -- "
                    "fixed 15-trading-day hold or to data end)",
        "entry_spec": SPEC["desc"],
        "horizon_days": HORIZON, "is_oos_split": IS_OOS_SPLIT,
        "notes": [
            "entry_px is the raw fill price (limit level or gap-through open), no slippage -- price-geometry diagnostic, not P&L.",
            "ATR is ATR(14) Wilder, frozen at the signal day (day before entry).",
            "day k = k-th trading day after entry (entry day itself excluded, matching F4's own 'exit checks start day after entry' convention).",
            "same-day target+stop tie-break: stop wins (matches F4's own convention).",
            "part 3b 'recover later' requires the +1xATR touch strictly AFTER the -1xATR touch day.",
            "part 4 measures run-up from the +0.75xATR TARGET PRICE (not the touch-day high), until low <= running-peak-high - 1xATR; entries with no such pullback within the 15d horizon are included as right-censored (peak as of day 15/data end).",
        ],
        "counts": {"total_entries": len(records), "IS": len(splits["IS"]), "OOS": len(splits["OOS"]),
                   "sanity_check_matches_f4_trades": True},
    }

    for split_name, recs in splits.items():
        report[split_name] = {
            "n": len(recs),
            "mfe_mae_percentiles": mfe_mae_table(recs),
            "first_touch_race": race_table(recs),
            "conditional_reach_2xATR_mae_before_touch": conditional_2atr_mae(recs),
            "conditional_stop1xATR_first_recover_to_1xATR_later": conditional_stop1_recover(recs),
            "post_target_075xATR_additional_runup_before_1xATR_pullback": post_bounce_trailing(recs),
        }
    print(f"[{_time.time()-t0:.0f}s] all tables computed")

    out = RESULTS_DIR / "mr_rsi2_pathdiag.json"
    out.write_text(json.dumps(report, indent=1, default=str))
    print(f"[{_time.time()-t0:.0f}s] saved {out}")
    return report


if __name__ == "__main__":
    main()
