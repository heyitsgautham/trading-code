"""Stage 1, IN-SAMPLE ONLY (working name; the I19 label is NOT allocated here).

Question: can holding I6's CHoCH stream past next-day-open amortise the cash
DELIVERY route's ~27.4 bps statutory toll into net-positive territory? Prior art
tested horizons only under FUTURES costing (RESEARCH-LOG s14h: gross 33->63 bps
sublinear, IS t <= 0 at PIT-50) and delivery only at o1 (s26: -10.6 bps). This
cell -- delivery x oN -- has never been measured.

Cells: o1 (control, must reproduce s26), o2, o3, o5. Entry stream is EXACTLY
I6's: 15m bullish CHoCH size-25, vr>=1.5, ADX>=20, 10:00-14:30, next-15m-open
market entry, long only. Exits: open of day N after entry, TP(1.5R)/SL(swing)
monitored throughout per smc_bt.bracket_walk (gap-through fills at the open,
stop checked before target on ambiguous bars, trade skipped if day N exceeds
the panel). Exit mix shifts with N because the bracket gets N days to fire.

Reuse, no rebuild:
  - streams: results/i6_horizon_all210_slip3.json.gz (engine output of
    i6_bt.py --hor o1,o2,o3,o5, all-210, 3bp-embedded prices). Its o1 arm is
    asserted set-identical to the registered baseline stream.
  - PIT-160 universe + TIERS_CASH slippage applied INTO prices via
    i6_costs.reprice(base_bp=3.0) -- byte-for-byte the s26 pipeline
    (equity_route_cmp.price_route).
  - statutory cost: engine.costs.delivery_btst_rt at Rs1L each side.

TRAP: reprice() leaves t["net"]/t["net_bps"] carrying the source dumps'
FUTURES costs. They are ignored; net is recomputed as slippage-inclusive
gross minus delivery_btst_rt.

OOS HARD STOP: any trade with entry_time >= "2025-01-01" OR exit_time >=
"2025-01-01" is dropped before a single statistic is formed -- even a Jan-1
exit fill is 2025 data and is never read. (s26 keyed its split on entry year
only, so its IS contained a few Dec-31 entries that exited in Jan-25; the
control check tolerates that explicit delta.)

Locked selection rule (fixed before the run): among {o2,o3,o5} cells whose
EVERY IS year (2022, 2023, 2024) is net-positive, the cell with the highest
IS per-trade t-stat is locked for Stage 2. If none qualifies, Stage 1 fails
closed. o1 is a control and is not eligible.

Run: python3.11 i19_stage1_is.py
Writes results/i19_stage1_is.json.
"""
import csv
import gzip
import json
import math
import os
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import i6_costs as ic                                                  # noqa: E402
from engine.costs import delivery_btst_rt                              # noqa: E402

SRC = HERE / "results" / "i6_horizon_all210_slip3.json.gz"
REF_BASELINE = HERE / "results" / "i6_events_all210_slip3.json.gz"
OUT = HERE / "results" / "i19_stage1_is.json"
CALENDAR = HERE / "data" / "idx" / "INDIAVIX_daily.csv.gz"
CELLS = ["o1_rr1.5", "o2_rr1.5", "o3_rr1.5", "o5_rr1.5"]
CONTROL, ELIGIBLE = "o1_rr1.5", ["o2_rr1.5", "o3_rr1.5", "o5_rr1.5"]
MAXRANK, NOTIONAL, IS_END = 160, 100_000, "2025-01-01"
CTRL_WANT = dict(n=1886, net=-10.6, t=-2.72, gross=16.7)


def session_calendar():
    """{YYYY-MM-DD: session index} over every NSE trading day. Primary source:
    bhav_full/sec_bhavdata filenames (one file per actual session -- the
    INDIAVIX daily file has gaps, e.g. 2022-04-22); INDIAVIX csv is the
    fallback for a machine without those [not-in-git] stores."""
    days = {f"{p.name[:4]}-{p.name[4:6]}-{p.name[6:8]}"
            for pat in ("bhav_full", "sec_bhavdata")
            for p in (HERE / "data" / pat).glob("*.csv.gz") if p.name[:4].isdigit()}
    if not days:
        with gzip.open(CALENDAR, "rt") as f:
            days = {r["date"].strip()[:10] for r in csv.DictReader(f)}
    idx = {d: i for i, d in enumerate(sorted(days))}
    assert "2022-01-03" in idx and "2024-12-31" in idx, \
        f"calendar gap: {min(idx)}..{max(idx)}"
    return idx


def stage1_rows(raw, pit, cal):
    n_raw, n_entry_dropped = len(raw), 0
    kept = []
    for t in raw:
        if t["entry_time"] < IS_END:
            kept.append(t)
        else:
            n_entry_dropped += 1
    tr, n_univ_dropped = ic.reprice(kept, pit, base_bp=3.0,
                                    max_rank=MAXRANK, tiers=ic.TIERS_CASH)
    rows, n_x_dropped = [], 0
    for t in tr:
        et, xt = t["entry_time"], t["exit_time"]
        if xt >= IS_END:
            n_x_dropped += 1
            continue
        assert t["dir"] == 1 and et[:4] < "2025"
        qty = NOTIONAL / t["entry"]
        gross = t["dir"] * (t["exit"] - t["entry"]) * qty
        cost = delivery_btst_rt(t["entry"] * qty, t["exit"] * qty)
        rows.append(dict(
            sym=t["sym"], year=et[:4], reason=t["reason"],
            net_bps=(gross - cost) / NOTIONAL * 1e4,
            gross_bps=gross / NOTIONAL * 1e4,
            cost_bps=cost / NOTIONAL * 1e4,
            hold=cal[xt[:10]] - cal[et[:10]]))
    return rows, n_raw, n_entry_dropped, n_univ_dropped, n_x_dropped


def summarise(rows):
    nets = sorted(r["net_bps"] for r in rows)
    n = len(nets)
    m = sum(nets) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in nets) / (n - 1)) if n > 1 else float("nan")
    wins = sum(x for x in nets if x > 0)
    losses = -sum(x for x in nets if x < 0)
    by_sym = {}
    for r in rows:
        by_sym[r["sym"]] = by_sym.get(r["sym"], 0.0) + r["net_bps"]
    top10 = {s for s, _ in sorted(by_sym.items(), key=lambda kv: -kv[1])[:10]}
    kept = [r["net_bps"] for r in rows if r["sym"] not in top10]
    return dict(
        n=n, net=round(m, 2), t=round(m / (sd / math.sqrt(n)), 2),
        pf=round(wins / losses, 2) if losses > 0 else None,
        gross=round(sum(r["gross_bps"] for r in rows) / n, 2),
        cost=round(sum(r["cost_bps"] for r in rows) / n, 2),
        med_hold=int(sorted(r["hold"] for r in rows)[n // 2]),
        per_year={y: round(sum(r["net_bps"] for r in rows if r["year"] == y)
                           / max(1, sum(1 for r in rows if r["year"] == y)), 2)
                  for y in ("2022", "2023", "2024")},
        drop_top10=dict(net=round(sum(kept) / len(kept), 2),
                        n_kept=len(kept)),
        exit_mix={k: round(100 * v / n, 1)
                  for k, v in Counter(r["reason"] for r in rows).items()})


def main():
    cal = session_calendar()
    pit = ic.pit_ranks()
    streams = json.loads(gzip.open(SRC, "rt").read())

    ref = json.loads(gzip.open(REF_BASELINE, "rt").read())["baseline"]
    key = lambda t: (t["sym"], t["entry_time"], t["exit_time"], round(t["entry"], 6))
    assert {key(t) for t in streams[CONTROL]} == {key(t) for t in ref}, \
        "o1 arm drifted from the registered baseline stream"
    print(f"[provenance] o1 arm == registered baseline stream "
          f"({len(ref)} trades, set-equal)")

    results, meta = {}, {}
    for cell in CELLS:
        rows, n_raw, n_ed, n_univ, n_x = stage1_rows(streams[cell], pit, cal)
        results[cell] = summarise(rows)
        meta[cell] = dict(n_raw=n_raw,
                          dropped_entry_ge_2025=n_ed,
                          dropped_not_in_pit160=n_univ,
                          dropped_exit_ge_2025=n_x)

    ok = True
    c, cm = results[CONTROL], meta[CONTROL]
    checks = [("n", c["n"], CTRL_WANT["n"], 20),
              ("net", c["net"], CTRL_WANT["net"], 0.5),
              ("t", c["t"], CTRL_WANT["t"], 0.12),
              ("gross", c["gross"], CTRL_WANT["gross"], 0.5)]
    print(f"\n[control] o1 delivery IS vs RESEARCH-LOG s26 "
          f"(want n~{CTRL_WANT['n']}, net~{CTRL_WANT['net']}, "
          f"t~{CTRL_WANT['t']}, gross~{CTRL_WANT['gross']})")
    for name, got, want, tol in checks:
        p = abs(got - want) <= tol
        ok &= p
        print(f"  [{'PASS' if p else 'FAIL'}] {name:5s} got={got:<8} want~{want}")
    print(f"  [info] entry>=2025 dropped={cm['dropped_entry_ge_2025']}, "
          f"exit-in-2025 straddles dropped={cm['dropped_exit_ge_2025']} "
          f"(s26 included the straddles; excluded here), pit160 drops="
          f"{cm['dropped_not_in_pit160']}")

    hdr = (f"{'cell':10s} {'n':>5s} {'net':>7s} {'t':>6s} {'pf':>5s} {'gross':>6s} "
           f"{'cost':>6s} {'medH':>4s} {'22':>6s} {'23':>6s} {'24':>6s} "
           f"{'drp10':>12s} {'tp/sl/time %':>14s}")
    print("\n[IS 2022-24, PIT-160, TIERS_CASH into prices, delivery_btst_rt @ Rs1L]")
    print(hdr)
    print("-" * len(hdr))
    for cell in CELLS:
        r = results[cell]
        y = r["per_year"]
        d = r["drop_top10"]
        x = r["exit_mix"]
        print(f"{cell:10s} {r['n']:5d} {r['net']:+7.2f} {r['t']:6.2f} "
              f"{r['pf']:5.2f} {r['gross']:6.2f} {r['cost']:6.2f} {r['med_hold']:4d} "
              f"{y['2022']:+6.1f} {y['2023']:+6.1f} {y['2024']:+6.1f} "
              f"{d['net']:+6.2f}/{d['n_kept']:<5d} "
              f"{x.get('tp', 0):4.1f}/{x.get('sl', 0):4.1f}/{x.get('time', 0):4.1f}")

    qual = [k for k in ELIGIBLE
            if all(results[k]["per_year"][y] > 0 for y in ("2022", "2023", "2024"))]
    if qual:
        locked = max(qual, key=lambda k: results[k]["t"])
        print(f"\n[LOCKED] qualifying cells (every IS year net-positive): {qual}"
              f" -> locked '{locked}' (highest IS t = {results[locked]['t']})")
    else:
        locked = None
        print(f"\n[LOCKED] NO QUALIFYING CELL -- no oN variant is net-positive in "
              f"every IS year. Valid Stage-1 outcome; do not proceed to Stage 2.")

    if not ok:
        print("\nCONTROL FAILED -- cost/slippage wiring is wrong; fix before "
              "trusting anything above.", file=sys.stderr)
        sys.exit(1)

    OUT.write_text(json.dumps(
        dict(stage="IS-only 2022-24", oos_guard="entries and exits < 2025-01-01",
             selection_rule="every IS year net>0, then highest IS t",
             locked_cell=locked, control_check=ok, meta=meta, cells=results),
        indent=1))
    print(f"-> {OUT}")


if __name__ == "__main__":
    main()
