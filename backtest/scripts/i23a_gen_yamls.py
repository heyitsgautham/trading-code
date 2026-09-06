#!/usr/bin/env python3.11
"""Emit the LOCKED PREREG-I23 §4 I23-a grid as YAML configs.

12 cells:
  cells 01-08  BOTH (CALL+PUT yamls, one cell) over the full
               thr{.02,.03} x rv{1.5,2.0} x sl/tp{(.25,.75),(.40,1.00)} cube.
  cells 09-12  single-side at the central node thr=.02/rv=1.5:
               09 CE-(.25,.75) 10 PE-(.25,.75) 11 CE-(.40,1.00) 12 PE-(.40,1.00)
(The prereg's dropped set — single-side cells at thr=3/rv=2.0 — never exists
in this enumeration; both-side breadth carries that corner.)

Plus non-gating runs: i23a_null_{ce,pe} (seed-7 ~15% slots, same window/
exits) and i23a_diag_{ce,pe} (momentum on NON-expiry days, central params).

All runs: universe liquid50, MONTH ATM options via engine default offset-0,
costs route options_premium, slip 0 (haircuts applied post-hoc),
purpose=tune with IS window 2022-01-01 -> 2025-01-01 (OOS lockout active).
"""
import os

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
STRAT = os.path.join(HERE, "..", "strategies")
EXPIRY_CSV = "results/i23_stock_expiries.csv"

TPL = """\
# I23-a prereg cell {cell} ({desc}) — PREREG-I23.md §4, locked 2026-08-24.
name: {name}
notes: "I23-a {desc}; IS-only tune run, OOS locked"
universe: liquid50
timeframe: 15
session_filter: false
signal: signals/{signal_mod}.py::entries
signal_params: {{{sp}}}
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

SLTPS = {"A": (0.25, 0.75), "B": (0.40, 1.00)}
NODES = [  # (thr, rv, sltp-key) over the full cube
    ("02", 1.5, "A"), ("02", 1.5, "B"),
    ("02", 2.0, "A"), ("02", 2.0, "B"),
    ("03", 1.5, "A"), ("03", 1.5, "B"),
    ("03", 2.0, "A"), ("03", 2.0, "B"),
]

manifest = []


def emit(name, signal_mod, sp, opt_side, sl, tp, cell, desc):
    body = TPL.format(name=name, desc=desc, signal_mod=signal_mod,
                      sp=", ".join(f"{k}: {v}" for k, v in sp.items()),
                      opt_side=opt_side, sl=sl, tp=tp, cell=cell)
    path = os.path.join(STRAT, f"{name}.yaml")
    with open(path, "w") as fh:
        fh.write(body)
    cfg = yaml.safe_load(body)          # validate parse
    assert cfg["name"] == name
    manifest.append((name, desc))


for i, (thr, rv, sk) in enumerate(NODES, 1):
    sl, tp = SLTPS[sk]
    desc = f"BOTH cell thr={thr}% rv={rv} sl={sl}/tp={tp}"
    for side, dmod, ddir in (("ce", "up", "CALL"), ("pe", "down", "PUT")):
        sp = dict(direction=dmod, thr=int(thr) / 100, rv=rv,
                  expiry_csv=EXPIRY_CSV, invert_day_filter=False)
        emit(f"i23a_cell{i:02d}{side}", "i23a_expiry_momentum", sp, ddir,
             sl, tp, f"{i:02d}{side}", desc)

# single-side attribution cells at the central node (09-12)
for n, (side, dmod, dside, sk) in enumerate(
        [("ce", "up", "CALL", "A"), ("pe", "down", "PUT", "A"),
         ("ce", "up", "CALL", "B"), ("pe", "down", "PUT", "B")], 9):
    sl, tp = SLTPS[sk]
    sp = dict(direction=dmod, thr=0.02, rv=1.5, expiry_csv=EXPIRY_CSV,
              invert_day_filter=False)
    emit(f"i23a_cell{n:02d}", "i23a_expiry_momentum", sp, dside, sl, tp,
         f"{n:02d}", f"SINGLE {side.upper()} thr=2% rv=1.5 sl={sl}/tp={tp}")

# null + diagnostics (non-gating)
for side, dmod, dside in (("ce", "up", "CALL"), ("pe", "down", "PUT")):
    sp = dict(expiry_csv=EXPIRY_CSV, seed=7, fire_frac=0.15,
              invert_day_filter=False)
    emit(f"i23a_null_{side}", "i23a_null", sp, dside, 0.25, 0.75,
         "null", f"random-entry NULL seed7 ~15% slots {side.upper()}")
    sp = dict(direction=dmod, thr=0.02, rv=1.5, expiry_csv=EXPIRY_CSV,
              invert_day_filter=True)
    emit(f"i23a_diag_{side}", "i23a_expiry_momentum", sp, dside, 0.25, 0.75,
         "diag", f"non-expiry-day diagnostic {side.upper()}")

print(f"wrote {len(manifest)} configs:")
for nm, ds in manifest:
    print(f"  {nm}: {ds}")
