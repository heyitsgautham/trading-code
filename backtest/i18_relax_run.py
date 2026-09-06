"""Driver for PREREG-I18 (docs/PREREG-I18.md). See i18_relax_bt.py for the
shared prep/build_events/simulate/costing machinery this calls into.

    python3.11 i18_relax_run.py timing      # step 2: 15-symbol timing + extrapolation
    python3.11 i18_relax_run.py full        # step 3: 12-cell x 210-symbol grid, checkpointed
    python3.11 i18_relax_run.py selfcheck   # P0 + IS-only asserts against the saved JSON
"""
import gzip
import json
import os
import sys
import time
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from engine.data import universe                                       # noqa: E402
from i18_relax_bt import (make_arms, run_symbol_one, run_symbol_multi,  # noqa: E402
                          price_is_trades, tstat_stats, per_year_stats,
                          drop_top10_stats, build_superset_and_excluded,
                          cell_key, REFERENCE_KEY, ADX_VALUES, VR_VALUES,
                          OOS_START)
from i6_bt import I2                                                     # noqa: E402

RESULTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results")
RAW_OUT = os.path.join(RESULTS, "i18_events_all210_slip3.json.gz")   # NEW file, not i6's
IS_OUT = os.path.join(RESULTS, "i18_relax_is.json")                   # NEW file
CHECKPOINT = os.path.join(RESULTS, "i18_checkpoint.json.gz")          # NEW file, intermediate

REG_IS = dict(n=1886, net_bps=12.8, tstat=3.27)         # STRATEGY-REGISTRY.md:79 / vehicle_bt.py


def timing_check():
    syms = universe("all210")[:15]
    arms = make_arms()
    ref_arm = dict(I2, adx=20, vr=1.5)
    print(f"[i18-timing] {len(syms)} symbols: {syms}")

    t0 = time.time()
    with Pool(min(8, os.cpu_count() or 4)) as pool:
        for _ in pool.imap_unordered(run_symbol_one,
                                     [(s, REFERENCE_KEY, ref_arm) for s in syms]):
            pass
    t_one_cell = time.time() - t0
    print(f"[i18-timing] 1 cell  x 15 syms: {t_one_cell:.1f}s "
          f"({t_one_cell/15:.2f}s/sym)")

    t0 = time.time()
    with Pool(min(8, os.cpu_count() or 4)) as pool:
        for _ in pool.imap_unordered(run_symbol_multi, [(s, arms) for s in syms]):
            pass
    t_twelve_cells = time.time() - t0
    print(f"[i18-timing] 12 cells x 15 syms: {t_twelve_cells:.1f}s "
          f"({t_twelve_cells/15:.2f}s/sym)")

    naive_full = (t_one_cell / 15) * 210 * 12
    shared_full = (t_twelve_cells / 15) * 210
    overhead_pct = 100.0 * (t_twelve_cells - t_one_cell) / t_one_cell
    print(f"\n[i18-timing] naive 12x-separate-reruns extrapolated to 210 syms: "
          f"{naive_full:.0f}s ({naive_full/60:.1f} min)")
    print(f"[i18-timing] shared-prep (this script's actual plan) extrapolated: "
          f"{shared_full:.0f}s ({shared_full/60:.1f} min)")
    print(f"[i18-timing] 12-arm overhead over 1-arm on the same 15 syms: "
          f"{overhead_pct:+.0f}%  (confirms simulate() is cheap vs prep/build_events)")
    return dict(t_one_cell=t_one_cell, t_twelve_cells=t_twelve_cells,
                naive_full_s=naive_full, shared_full_s=shared_full,
                overhead_pct=overhead_pct)


def full_run(workers=10, checkpoint_every=25):
    syms = universe("all210")
    arms = make_arms()
    print(f"[i18-full] {len(syms)} symbols x {len(arms)} cells, workers={workers}", flush=True)

    trades_by_key = {k: [] for k, _ in arms}
    errs = []
    t0 = time.time()
    done = 0
    with Pool(workers) as pool:
        for res in pool.imap_unordered(run_symbol_multi, [(s, arms) for s in syms], chunksize=1):
            done += 1
            if "__err__" in res:
                errs.append(res["__err__"])
                continue
            for k, trades in res.items():
                trades_by_key[k].extend(trades)
            if done % checkpoint_every == 0 or done == len(syms):
                with gzip.open(CHECKPOINT, "wt") as f:
                    json.dump(trades_by_key, f, default=str)
                elapsed = time.time() - t0
                print(f"[i18-full] checkpoint {done}/{len(syms)} symbols "
                      f"({elapsed:.0f}s elapsed) -> {CHECKPOINT}", flush=True)
    elapsed = time.time() - t0
    print(f"[i18-full] done: {elapsed:.0f}s, {len(errs)} errors"
          + (f" (first 3: {errs[:3]})" if errs else ""), flush=True)

    with gzip.open(RAW_OUT, "wt") as f:
        json.dump(trades_by_key, f, default=str)
    print(f"[i18-full] raw trades (full period, all 12 cells) -> {RAW_OUT}", flush=True)

    return analyze(trades_by_key)


def analyze(trades_by_key):
    """IS-only costing/stats for all 12 cells + P0/P4/shortcut diagnostics.
    Every input here is the raw (multi-year) trade list per cell; is_only()
    inside price_is_trades() is the ONE place the 2025+ half gets dropped,
    before any statistic is touched."""
    priced = {}
    for key, trades in trades_by_key.items():
        priced[key] = price_is_trades(trades)     # -> IS-only, futures_rt-costed rows

    cells = {}
    for key, rows in priced.items():
        st_ = tstat_stats(rows)
        py = per_year_stats(rows)
        d10 = drop_top10_stats(rows)
        cells[key] = dict(n=st_["n"], net_bps=st_["net_bps"], tstat=st_["tstat"],
                          pf=st_["pf"], per_year=py, drop_top10=d10)

    # ---- P0: harness reproduction ----
    ref = cells[REFERENCE_KEY]
    p0_pass = (ref["n"] == REG_IS["n"]
               and ref["net_bps"] is not None
               and abs(ref["net_bps"] - REG_IS["net_bps"]) <= 0.1
               and ref["tstat"] is not None
               and abs(ref["tstat"] - REG_IS["tstat"]) <= 0.05)
    print(f"\n[i18-P0] reference cell {REFERENCE_KEY}: n={ref['n']} (want {REG_IS['n']}) "
          f"net={ref['net_bps']} (want {REG_IS['net_bps']}) t={ref['tstat']} "
          f"(want {REG_IS['tstat']})  -> {'PASS' if p0_pass else 'FAIL'}")

    # ---- shortcut equivalence check: filter the gates-off superset post-hoc ----
    off_key = cell_key(None, None)
    off_rows = priced[off_key]
    short_rows = [r for r in off_rows if r["adx"] is not None and r["adx"] >= 20
                  and r["vr"] is not None and r["vr"] >= 1.5]
    short_stats = tstat_stats(short_rows)
    shortcut_matches = (short_stats["n"] == ref["n"]
                        and short_stats["net_bps"] is not None
                        and abs(short_stats["net_bps"] - ref["net_bps"]) <= 0.1)
    print(f"[i18-shortcut] post-hoc-filtered-superset cell: n={short_stats['n']} "
          f"net={short_stats['net_bps']} t={short_stats['tstat']}  vs dedicated-run "
          f"n={ref['n']} net={ref['net_bps']} t={ref['tstat']}  -> "
          f"{'MATCHES (shortcut valid)' if shortcut_matches else 'DIFFERS (shortcut INVALID -- busy_until ordering effect confirmed; dedicated per-cell simulate() runs, as used here, are required)'}")

    # ---- P4: the excluded signals, standalone ----
    p4 = build_superset_and_excluded(off_rows, priced[REFERENCE_KEY])

    # ---- IS-only invariant, re-asserted at the top level ----
    for key, rows in priced.items():
        assert all(r["entry_time"] < OOS_START for r in rows), \
            f"cell {key}: a 2025+ trade leaked past is_only()"

    out = dict(reg_target=REG_IS, p0_pass=p0_pass,
               shortcut_valid=shortcut_matches, shortcut_stats=short_stats,
               p4=p4, cells=cells, reference_key=REFERENCE_KEY,
               adx_values=[str(v) for v in ADX_VALUES], vr_values=[str(v) for v in VR_VALUES])
    with open(IS_OUT, "w") as f:
        json.dump(out, f, indent=1, default=str)
    print(f"\n[i18-full] IS-only analysis -> {IS_OUT}")
    return out


def selfcheck():
    """MANDATORY acceptance test against the saved i18_relax_is.json. Loud
    PASS/FAIL, hard-exits on FAIL."""
    if not os.path.exists(IS_OUT):
        print(f"[i18-selfcheck] {IS_OUT} not found -- run `full` first", file=sys.stderr)
        sys.exit(1)
    data = json.load(open(IS_OUT))
    ok = True

    ref = data["cells"][data["reference_key"]]
    want = data["reg_target"]
    n_ok = ref["n"] == want["n"]
    nb_ok = abs(ref["net_bps"] - want["net_bps"]) <= 0.1
    t_ok = abs(ref["tstat"] - want["tstat"]) <= 0.05
    print(f"[{'PASS' if n_ok else 'FAIL'}] P0 n:        got={ref['n']} want={want['n']}")
    print(f"[{'PASS' if nb_ok else 'FAIL'}] P0 net_bps:  got={ref['net_bps']} want={want['net_bps']} (tol 0.1)")
    print(f"[{'PASS' if t_ok else 'FAIL'}] P0 t:        got={ref['tstat']} want={want['tstat']} (tol 0.05)")
    ok = ok and n_ok and nb_ok and t_ok

    # no-post-2024 constraint: every dumped IS row (via drop_top10 dropped_syms
    # doesn't carry dates, so re-check on the raw checkpoint if present)
    if os.path.exists(RAW_OUT):
        import gzip as _gz
        raw = json.load(_gz.open(RAW_OUT, "rt"))
        # re-derive one cell's IS trades the same way analyze() does, and check dates
        from i18_relax_bt import price_is_trades as _p
        rows = _p(raw[data["reference_key"]])
        post = [r for r in rows if r["entry_time"] >= "2025-01-01"]
        post_ok = len(post) == 0
        print(f"[{'PASS' if post_ok else 'FAIL'}] IS-only: 0 trades >= 2025-01-01 in "
              f"reference cell (found {len(post)})")
        ok = ok and post_ok
    else:
        print(f"[SKIP] {RAW_OUT} not found -- cannot re-verify the IS-only date constraint "
              "directly; relying on analyze()'s in-run asserts")

    print(f"\n[i18-selfcheck] OVERALL: {'PASS' if ok else 'FAIL'}")
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "timing":
        timing_check()
    elif cmd == "full":
        full_run()
    elif cmd == "selfcheck":
        selfcheck()
    else:
        print(__doc__)
        sys.exit(1)
