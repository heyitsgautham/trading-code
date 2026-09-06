#!/usr/bin/env python3.11
"""Emit the locked I22-a YAML grid (PREREG-I22.md §4–5, locked 2026-08-24).

12 cells: thr∈{.02,.03} × rv∈{1.5,2.0} × (sl,tp)∈{(.25,.75),(.40,1.00)}
× side∈{CE,PE}; the 4 single-side cells at thr=.03 & rv=2.0 are dropped
(power). side=BOTH is the CE+PE yaml PAIR (pooled view at aggregation),
never a separate config. Plus diagnostics: 2 random-entry nulls (seed 7,
15% fire; one per exit setting) and 2 invert_day_filter non-expiry-day
runs at cell01 params. All runs: IS-only 2022-01-01→2025-01-01,
purpose=tune (OOS lockout ON), universe liquid50, MONTH options,
options_premium route, zero spread slippage (haircuts applied post-hoc).
"""
import os

HERE = os.path.dirname(os.path.abspath(__file__))
STRAT = os.path.join(HERE, "..", "strategies")

TPL = """\
# I22-a prereg {tag} — PREREG-I22.md §4–5, locked 2026-08-24.
name: {name}
notes: "{notes}; IS-only tune run, OOS lockout active"
universe: liquid50
timeframe: 15
session_filter: false
signal: signals/{signal_mod}.py::entries
signal_params: {{{params}}}
warmup: {{}}
side: long
instrument: {{type: option, flag: MONTH, side: {opt_side}}}
costs: {{route: options_premium}}
slippage_bp: 0
notional: 100000
entry: {{squareoff: "15:15"}}
exit: {{type: prem_sl_tp, sl: {sl}, tp: {tp}}}
purpose: tune
date_from: "2022-01-01"
date_to: "2025-01-01"
window: {{is: ["2022-01-01", "2025-01-01"], oos: ["2025-01-01", "2026-12-31"]}}
"""

SLTPS = {"a": (0.25, 0.75), "b": (0.40, 1.00)}
CELLS = [(.02, 1.5), (.02, 2.0), (.03, 1.5)]          # (.03, 2.0) dropped by lock


def write(name, tag, notes, signal_mod, params, opt_side, sl, tp):
    body = TPL.format(tag=tag, name=name, notes=notes, signal_mod=signal_mod,
                      params=params, opt_side=opt_side, sl=sl, tp=tp)
    path = os.path.join(STRAT, f"{name}.yaml")
    with open(path, "w") as f:
        f.write(body)
    print("wrote", path)


def main():
    n = 0
    for ci, (thr, rv) in enumerate(CELLS, 1):
        for sk, (sl, tp) in SLTPS.items():
            for side, direction, opt_side in (("ce", "up", "CALL"), ("pe", "down", "PUT")):
                n += 1
                write(f"i22a_cell{n:02d}{side}", f"cell {n:02d}{side}",
                      f"thr={thr:.2f} rv={rv} sl={sl}/tp={tp} single-side",
                      "i22a_expiry_momentum",
                      f"direction: {direction}, thr: {thr}, rv: {rv}, "
                      f"expiry_csv: results/i22_stock_expiries.csv, "
                      f"invert_day_filter: False",
                      opt_side, sl, tp)

    # diagnostics: random-entry nulls, one per exit setting (seed 7, 15% slots)
    for sk, (sl, tp) in SLTPS.items():
        write(f"i22a_null_{sk}", f"null exits {sk}",
              f"random-entry null seed=7 fire_frac=0.15 sl={sl}/tp={tp}",
              "i22a_null",
              "expiry_csv: results/i22_stock_expiries.csv, seed: 7, "
              "fire_frac: 0.15, invert_day_filter: False",
              "CALL", sl, tp)

    # diagnostics: expiry-specificity check — same rules on NON-expiry days,
    # cell01 params (thr=.02 rv=1.5 sl=.25/tp=.75)
    for side, direction, opt_side in (("ce", "up", "CALL"), ("pe", "down", "PUT")):
        write(f"i22a_diag_{side}", f"invert diag {side}",
              "non-expiry days only (expiry-specificity check)",
              "i22a_expiry_momentum",
              f"direction: {direction}, thr: 0.02, rv: 1.5, "
              f"expiry_csv: results/i22_stock_expiries.csv, "
              f"invert_day_filter: True",
              opt_side, 0.25, 0.75)


if __name__ == "__main__":
    main()
