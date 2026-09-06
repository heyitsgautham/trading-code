"""I21 rule-5 diligence: SHORT-side mirror of Families A/B/C, IS-ONLY.

Reuses i21_bt machinery verbatim (same events, exits, costing); runs every
config with direc=-1. OOS never touched — recorded in PREREG-I21.md before
any OOS read.
"""
import gzip, json, sys, time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import numpy as np
import i6_costs as ic
import i21_bt as ib


def main():
    t0 = time.time()
    df = ib.load_dailies()
    pit = ic.pit_ranks()
    events = {}
    events.update(ib.gen_events_a(df))
    events.update(ib.gen_events_b(df))
    events.update(ib.gen_events_c(df, pit))

    ff = df.dropna(subset=["first_fut"]).groupby("sym")["first_fut"].min()
    for k, ev in events.items():
        if len(ev) == 0:
            continue
        joined = ev.join(ff.rename("ff"), on="sym")
        bad = joined[joined["sig_date"] < joined["ff"]]
        assert len(bad) == 0, f"{k}: {len(bad)} pre-first-listing events"

    configs = {}
    for k, ev in events.items():
        fam = k.split("_")[0]
        if fam in ("A", "B"):
            specs = ib.AB_EXITS
        else:
            H = int(k.split("_H")[1].split("_")[0])
            specs = ib.c_exits(H)
        lag = H if fam == "C" else None
        for ex in specs:
            configs[f"{k}|{ib.ex_key(ex)}|short"] = (ev, -1, ex, lag)

    ev_by_sym = defaultdict(lambda: defaultdict(list))
    for key, (ev, d, ex, lag) in configs.items():
        if len(ev) == 0:
            continue
        for sdt, ss in zip(ev["sig_date"], ev["sym"]):
            ev_by_sym[ss][key].append(sdt)

    raw_trades = defaultdict(list)
    nsim = 0
    for si, sym in enumerate(sorted(ev_by_sym)):
        sd = ib.SymData(sym, df[df["sym"] == sym])
        date_to_row = {d: i for i, d in enumerate(sd.dates)}
        for key, sig_dates in ev_by_sym[sym].items():
            ev, d, ex, lag = configs[key]
            rows = sorted({date_to_row[x] for x in sig_dates
                           if x in date_to_row})
            if not rows:
                continue
            got = ib.run_stream(sd, rows, ex, d)
            if got:
                raw_trades[key].extend(got)
            nsim += 1
        if (si + 1) % 25 == 0:
            print(f"[i21-short-sim] {si+1}/{len(ev_by_sym)} syms "
                  f"({time.time()-t0:.0f}s)", flush=True)

    sweep = {}
    for key in sorted(configs):
        priced, dropped = ib.price_trades(raw_trades.get(key, []))
        is_rows = [r for r in priced if r["entry_time"] < ib.OOS_START]
        assert all(r["entry_time"] < ib.OOS_START for r in is_rows)
        st = ib.stats(is_rows, nw_lag=configs[key][3])
        st["n_raw_full_period"] = len(raw_trades.get(key, []))
        st["dropped_not_pit160"] = dropped
        sweep[key] = st

    with gzip.open(ib.RESULTS_DIR / "i21_short_mirror_is.json.gz", "wt") as f:
        json.dump({"mode": "IS_ONLY short mirror (rule-5 scoping)",
                   "oos_start": ib.OOS_START, "cells": sweep}, f)
    print(f"[i21-short] done {len(sweep)} configs ({time.time()-t0:.0f}s)")


if __name__ == "__main__":
    main()
