"""I19 -- basis-at-entry filter on I6 (docs/PREREG-I19.md, locked 2026-08-23).

Cost-avoidance test, not a signal filter: skip I6 futures trades whose
entry-day basis is rich (top of the same-day cross-sectional percentile
across that date's PIT-160 universe), on the theory that richness reverts
overnight and eats the trade's overnight hold via decay. IS ONLY -- the
2025-01-01 cutoff is enforced once in build_base() and asserted at the end;
nothing past it is ever read into a printed statistic.

Reuses vehicle_bt.py's basis machinery (_basis_map, load_stream, lot_sizes)
and i6_costs.reprice's PIT-160/tiered-slippage repricing -- this script does
not re-derive either. Costing is ONE REAL FUTURES LOT throughout (PREREG s2),
matching the "1 futures lot (real)" row of `vehicle_bt.py cmp`.

    python3.11 i20_basisfilter_bt.py
"""
import bisect
import gzip
import json
import math
import random
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import i6_costs as ic
import vehicle_bt as vb
from engine.costs import futures_rt

ROOT = Path(__file__).resolve().parent
RES = ROOT / "results"
CACHE = RES / "i20_basis_cache.json.gz"          # new file -- basis map, built once
OUT_JSON = RES / "i20_basisfilter_is.json"        # new file -- deliverable
OUT_MD = RES / "i20_basisfilter_is.md"            # new file -- deliverable

ISYEARS = ("2022", "2023", "2024")
ISYEARS_SET = set(ISYEARS)
MAXRANK = 160
QS = (0.75, 0.60, 0.50)


# ------------------------------------------------------------------ stats ---
def stats(x):
    """{n, mean, t}. None mean/t if n<2 (mirrors vb.stats but dict-shaped and
    tolerant of n<2, since some year/bucket slices are thin)."""
    if len(x) < 2:
        return {"n": len(x), "mean": (x[0] if x else None), "t": None}
    m = st.mean(x)
    sd = st.stdev(x)
    return {"n": len(x), "mean": m, "t": (m / (sd / math.sqrt(len(x))) if sd > 0 else None)}


def yearsplit(vals_years):
    return {y: stats([v for v, yy in vals_years if yy == y]) for y in ISYEARS}


# -------------------------------------------------------------- base build --
def build_base():
    """I6's IS trades (entry_time year in 2022-24), priced at ONE REAL FUTURES
    LOT (PREREG s2), each trade tagged with its net bps ('nb') and a stable
    '_idx' used downstream to identify a trade across arm/null set-differences
    (safer than (sym, entry_time), which is not provably unique)."""
    lots = vb.lot_sizes()
    tr_full = vb.load_stream(ic.TIERS)           # PIT-160 + tiered slippage, full history
    base = []
    for t in tr_full:
        if t["entry_time"][:4] not in ISYEARS_SET:
            continue
        n = lots.get(t["sym"])
        if n is None:                             # no real-lot size on record -> dropped
            continue
        qty, d = n, t["dir"]                      # notional = n*entry, so qty = n exactly
        bv, sv = ((t["entry"] * qty, t["exit"] * qty) if d > 0
                  else (t["exit"] * qty, t["entry"] * qty))
        gross = d * (t["exit"] - t["entry"]) * qty
        notional = n * t["entry"]
        nb = (gross - futures_rt(bv, sv)) / notional * 1e4
        base.append(dict(t, nb=nb))
    for i, t in enumerate(base):
        t["_idx"] = i
    assert all(t["entry_time"][:4] in ISYEARS_SET for t in base), "IS filter leaked"
    return base


def p0_check():
    """Independent reproduction, run the same way `vehicle_bt.py cmp`'s
    '1 futures lot (real) | stock futures | IS' row is produced, so this is
    not just re-reading build_base()'s own arithmetic back at itself."""
    lots = vb.lot_sizes()
    tr_full = vb.load_stream(ic.TIERS)
    tr_is = [t for t in tr_full if t["entry_time"][:4] in ISYEARS_SET]
    lotn = lambda t: lots[t["sym"]] * t["entry"] if t["sym"] in lots else None
    rows = vb.priced(tr_is, futures_rt, lotn)
    n, m, t = vb.stats([v for v, y in rows])
    passed = n == 1869 and abs(m - 16.5) < 0.15 and abs(t - 4.18) < 0.05
    return {"n": n, "mean": round(m, 2), "t": round(t, 3), "pass": passed}


# -------------------------------------------------------------- basis map ---
def load_or_build_basis_map(base, pit):
    """{day: {sym: (near_expiry, basis)}}, cached to disk (this is the slow
    step over ~700 days of bhav_full/sec_bhavdata). Built over the UNION of
    (a) that day's year's PIT-160 eligible universe -- needed for the
    same-day cross-sectional percentile -- and (b) every symbol I6 actually
    traded -- needed so an exit-day lookup never misses a traded symbol that
    happened to drop out of the FOLLOWING year's top-160. _basis_map's cost
    is dominated by the CSV scan, not by len(syms), so widening it here is
    free."""
    if CACHE.exists():
        raw = json.loads(gzip.open(CACHE, "rt").read())
        return {d: {s: tuple(v) for s, v in day.items()} for d, day in raw.items()}
    all_traded = {t["sym"] for t in base}
    year_elig = {y: {s for s, r in pit.get(y, {}).items() if r < MAXRANK} for y in pit}
    days = sorted({t["entry_time"][:10] for t in base} | {t["exit_time"][:10] for t in base})
    B = {}
    for d in days:
        syms = year_elig.get(d[:4], set()) | all_traded
        B[d] = vb._basis_map(d.replace("-", ""), syms)
    RES.mkdir(exist_ok=True)
    gzip.open(CACHE, "wt").write(json.dumps(B))
    return B


def compute_pct_and_decay(base, B, year_elig):
    """Attach to each trade:
      pct   -- entry-day basis, same-day cross-sectional percentile across
               that date's PIT-160 eligible universe (fraction of the
               universe at-or-below this trade's basis level, via
               bisect_right/len -- a standard "percent of population <= x"
               definition; PREREG doesn't pin a tie convention tighter than
               that, so this is the one used, noted here per the ambiguity
               rule). None if unmeasurable (missing bhav_full/sec_bhavdata
               for that day, or no near-month contract, or missing cash
               close) -- coverage rule: never skip, never drop these.
      decay -- dir-signed basis change over the hold, in bps, EXACTLY
               vehicle_bt.py::cmd_basis's adj() (copied verbatim as a
               ponytail: it's a 6-line closure over B, not exported by
               vehicle_bt.py, so duplicating beats refactoring a working
               module to export a private helper for one caller).
    """
    for t in base:
        ed, xd, ey = t["entry_time"][:10], t["exit_time"][:10], t["entry_time"][:4]
        elig = year_elig.get(ey, set())
        day_map = B.get(ed, {})
        entry_rec = day_map.get(t["sym"])
        if entry_rec is None or t["sym"] not in elig:
            t["pct"] = None
        else:
            vals = sorted(v[1] for s, v in day_map.items() if s in elig)
            t["pct"] = bisect.bisect_right(vals, entry_rec[1]) / len(vals)

        # ponytail: verbatim copy of cmd_basis's adj(), see docstring above.
        a = B.get(ed, {}).get(t["sym"])
        b = B.get(xd, {}).get(t["sym"])
        if not a or not b or a[0] != b[0]:
            t["decay"] = None
        else:
            t["decay"] = (b[1] - a[1]) * 1e4 * t["dir"]
    return base


# -------------------------------------------------------------------- P1 ----
def p1_diagnostic(base):
    labels = ["Q1 [0,.25)", "Q2 [.25,.5)", "Q3 [.5,.75)", "Q4 [.75,1]"]
    buckets = {k: [] for k in labels}
    for t in base:
        if t["pct"] is None or t["decay"] is None:
            continue
        p = t["pct"]
        k = labels[0] if p < .25 else labels[1] if p < .50 else labels[2] if p < .75 else labels[3]
        buckets[k].append(t["decay"])
    out = {k: {"n": len(v), "mean_decay_bps": (st.mean(v) if v else None)}
           for k, v in buckets.items()}
    means = [out[k]["mean_decay_bps"] for k in labels]
    monotone = all(m is not None for m in means) and all(
        means[i] >= means[i + 1] for i in range(len(means) - 1))
    return out, monotone


# ------------------------------------------------------------------ arms ----
def real_arm(base, q):
    skip = [t for t in base if t["pct"] is not None and t["pct"] > q]
    skip_idx = {t["_idx"] for t in skip}
    kept = [t for t in base if t["_idx"] not in skip_idx]
    return kept, skip


def null_arm(base, real_skip, seed=0):
    """Size-matched random skip, stratified by entry calendar month so the
    month mix matches the real arm's. Drawn ONLY from trades with measurable
    entry-basis (same candidate pool the real filter draws from -- the real
    filter can never skip an unmeasurable trade, so a null that could would
    not be testing the same mechanism)."""
    by_month_target = {}
    for t in real_skip:
        m = t["entry_time"][:7]
        by_month_target[m] = by_month_target.get(m, 0) + 1
    by_month_pool = {}
    for t in base:
        if t["pct"] is None:
            continue
        by_month_pool.setdefault(t["entry_time"][:7], []).append(t)
    rng = random.Random(seed)
    null_skip = []
    for m, k in sorted(by_month_target.items()):
        pool = sorted(by_month_pool.get(m, []), key=lambda t: (t["entry_time"], t["sym"]))
        k = min(k, len(pool))  # ponytail: safety floor, should never actually bind
        null_skip.extend(rng.sample(pool, k))
    skip_idx = {t["_idx"] for t in null_skip}
    kept = [t for t in base if t["_idx"] not in skip_idx]
    return kept, null_skip


# ------------------------------------------------------------- cell report --
def cell_report(name, base_n, kept):
    n_skipped = base_n - len(kept)
    n_unmeasurable_kept = sum(1 for t in kept if t["pct"] is None)
    spot = [(t["nb"], t["entry_time"][:4]) for t in kept]
    covered = [t for t in kept if t["decay"] is not None]
    bc = [(t["nb"] + t["decay"], t["entry_time"][:4]) for t in covered]
    return {
        "name": name, "n": len(kept), "n_skipped": n_skipped,
        "n_unmeasurable_kept": n_unmeasurable_kept, "n_covered": len(covered),
        "spot_proxy": stats([v for v, _ in spot]),
        "spot_proxy_per_year": yearsplit(spot),
        "basis_corrected": stats([v for v, _ in bc]),
        "basis_corrected_per_year": yearsplit(bc),
    }


# ------------------------------------------------------------------- gate ---
def eligibility(q, cell, baseline, null_cell):
    bc, bl, nl = cell["basis_corrected"], baseline["basis_corrected"], null_cell["basis_corrected"]
    spot, blspot = cell["spot_proxy"], baseline["spot_proxy"]
    c1 = bc["mean"] is not None and bl["mean"] is not None and (bc["mean"] - bl["mean"]) >= 3.0
    c2 = bc["mean"] is not None and nl["mean"] is not None and (bc["mean"] - nl["mean"]) >= 2.0
    c3 = bc["t"] is not None and bc["t"] >= 3.8
    c4 = all((cell["basis_corrected_per_year"][y]["mean"] or -1e9) > 0 for y in ISYEARS)
    c5 = spot["mean"] is not None and blspot["mean"] is not None and (spot["mean"] - blspot["mean"]) <= 2.0
    return {
        "q": q,
        "P3_beats_baseline_by_ge_3bp": c1,
        "P4_beats_null_by_ge_2bp": c2,
        "t_ge_3.8": c3,
        "all_3_IS_years_positive": c4,
        "P2_spot_not_up_more_than_2bp": c5,
        "ELIGIBLE": c1 and c2 and c3 and c4 and c5,
        "basis_corrected_mean": bc["mean"], "basis_corrected_t": bc["t"],
    }


# --------------------------------------------------------------- coverage ---
def coverage_by_year(base):
    out = {}
    for y in ISYEARS:
        rows = [t for t in base if t["entry_time"][:4] == y]
        n = len(rows)
        pct_cov = sum(1 for t in rows if t["pct"] is not None)
        decay_cov = sum(1 for t in rows if t["decay"] is not None)
        out[y] = {"n": n,
                   "entry_basis_coverage_pct": round(100 * pct_cov / n, 1) if n else None,
                   "basis_corrected_coverage_pct": round(100 * decay_cov / n, 1) if n else None}
    return out


# ------------------------------------------------------------------- main ---
def main():
    p0 = p0_check()
    print(f"P0: n={p0['n']} net={p0['mean']} t={p0['t']} -> {'PASS' if p0['pass'] else 'FAIL'}",
          file=sys.stderr)
    if not p0["pass"]:
        Path(OUT_JSON).write_text(json.dumps({"p0": p0, "gate_pass": False,
                                               "note": "P0 FAILED, stopping per PREREG"}, indent=2))
        print("P0 FAILED -- stopping, per instructions.", file=sys.stderr)
        return

    pit = ic.pit_ranks()
    base = build_base()
    assert base and base[-1]["_idx"] == len(base) - 1

    B = load_or_build_basis_map(base, pit)
    year_elig = {y: {s for s, r in pit.get(y, {}).items() if r < MAXRANK} for y in pit}
    base = compute_pct_and_decay(base, B, year_elig)

    p1_buckets, p1_pass = p1_diagnostic(base)

    baseline_cell = cell_report("baseline", len(base), base)
    cells = {"baseline": baseline_cell}
    gate_rows = []
    for q in QS:
        kept, skip = real_arm(base, q)
        real_cell = cell_report(f"q{q}", len(base), kept)
        nkept, nskip = null_arm(base, skip, seed=0)
        null_cell = cell_report(f"null_q{q}", len(base), nkept)
        cells[f"q{q}"] = real_cell
        cells[f"null_q{q}"] = null_cell
        gate_rows.append(eligibility(q, real_cell, baseline_cell, null_cell))

    eligible_rows = [r for r in gate_rows if r["ELIGIBLE"]]
    gate_pass = p0["pass"] and p1_pass and len(eligible_rows) > 0
    selected = None
    if eligible_rows:
        best_t = max(r["basis_corrected_t"] for r in eligible_rows)
        tied = [r for r in eligible_rows if abs(r["basis_corrected_t"] - best_t) < 1e-9]
        selected = max(tied, key=lambda r: r["q"])["q"]   # ties -> loosest q (fewest removed)

    cov = coverage_by_year(base)

    # ------------------------------------------------------------ self-check
    assert p0["n"] == 1869 and abs(p0["mean"] - 16.5) < 0.15 and abs(p0["t"] - 4.18) < 0.05
    for name, c in cells.items():
        kept_unmeas = c["n_unmeasurable_kept"]
        total_unmeas = sum(1 for t in base if t["pct"] is None)
        assert kept_unmeas == total_unmeas, f"{name}: unmeasurable-kept rule violated"
    assert all(t["entry_time"][:4] in ISYEARS_SET for t in base), "IS filter leaked post-build"
    for c in cells.values():
        assert set(c["spot_proxy_per_year"]) <= ISYEARS_SET
        assert set(c["basis_corrected_per_year"]) <= ISYEARS_SET
    assert set(cov) <= ISYEARS_SET
    print("self-check OK: P0 reproduced, unmeasurable-kept rule holds, no year outside 2022-24 "
          "appears in any per-year row.", file=sys.stderr)

    result = {
        "prereg": "docs/PREREG-I19.md, locked 2026-08-23",
        "is_window": "2022-01-01..2024-12-31 (entry_time year)",
        "costing": "one real futures lot, engine.costs.futures_rt, i6_costs.reprice base_bp=3.0 max_rank=160 TIERS",
        "p0": p0,
        "p1_basis_decay_by_entry_quartile": p1_buckets,
        "p1_pass_monotonic": p1_pass,
        "cells": cells,
        "gate_rows": gate_rows,
        "gate_pass": gate_pass,
        "selected_q": selected,
        "coverage_by_year": cov,
    }
    RES.mkdir(exist_ok=True)
    OUT_JSON.write_text(json.dumps(result, indent=2, default=str))
    print(f"wrote {OUT_JSON}", file=sys.stderr)
    return result


if __name__ == "__main__":
    main()
