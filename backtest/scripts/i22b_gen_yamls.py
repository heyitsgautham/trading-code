#!/usr/bin/env python3.11
"""Emit the locked I22-b YAML grid (PREREG-I22.md §4c–5, locked 2026-08-24).

8 configs: exit∈{nextopen,eod} × thr∈{0.02,0.03} × side∈{CALL,PUT}.
liquid50 stock options MONTH flag; identical entries (i22b_fresh_buy);
nextopen arms hold overnight (exit next_open), eod arms square off 15:15
(exit eod) — the mandatory carry-isolating pair per §4c.
All runs IS-only 2022-01-01→2024-12-31 (date_to exclusive 2025-01-01),
purpose=tune (OOS lockout ON), options_premium route, slippage_bp pinned 0.
Offset note: engine pins ATM (offset 0, nearest available); no yaml offset key.
"""
import os

HERE = os.path.dirname(os.path.abspath(__file__))
STRAT = os.path.join(HERE, "..", "strategies")

TPL = """\
# I22-b prereg {tag} — PREREG-I22.md §4c–5, locked 2026-08-24.
name: {name}
notes: "{notes}; IS-only tune run, OOS lockout active"
universe: liquid50
timeframe: 15
session_filter: false
signal: signals/i22b_fresh_buy.py::entries
signal_params: {{{params}}}
warmup: {{}}
side: long
instrument: {{type: option, flag: MONTH, side: {opt_side}}}
costs: {{route: options_premium}}
slippage_bp: 0
notional: 100000
entry: {{squareoff: "15:15"}}
exit: {{type: {exit_type}}}
purpose: tune
date_from: "2022-01-01"
date_to: "2025-01-01"
window: {{is: ["2022-01-01", "2025-01-01"], oos: ["2025-01-01", "2026-12-31"]}}
"""


def main():
    for arm, exit_type in (("nextopen", "next_open"), ("eod", "eod")):
        for tt, thr in (("02", 0.02), ("03", 0.03)):
            for side, direction, opt_side in (("call", "up", "CALL"),
                                              ("put", "down", "PUT")):
                name = f"i22b_{arm}_thr{tt}_{side}"
                hold = "overnight" if arm == "nextopen" else "EOD 15:15"
                role = "primary" if side == "call" else "diag"
                notes = f"fresh-buy thr={thr} {hold} {role}"
                body = TPL.format(tag=name, name=name, notes=notes,
                                  params=f"direction: {direction}, thr: {thr}, rv: 1.5",
                                  opt_side=opt_side, exit_type=exit_type)
                path = os.path.join(STRAT, f"{name}.yaml")
                with open(path, "w") as f:
                    f.write(body)
                print("wrote", path)


if __name__ == "__main__":
    main()
