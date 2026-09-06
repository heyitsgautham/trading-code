#!/usr/bin/env python3.11
"""Emit the locked I22-c YAML grid (PREREG-I22.md §4b–5, locked 2026-08-24).

8 legs: {NIFTY,BANKNIFTY} × WEEK × thr∈{0.004,0.007} × side∈{CALL,PUT}
(BANKNIFTY WEEK dirs exist and its calendar weeklies run to ~Nov-2024 inside
IS — "run whatever the dirs cover"). Plus diagnostics: per-underlying
seed-7/15% random-entry nulls on the same expiry days (CALL side,
exit-matched .25/.75) and per-underlying inverted non-expiry-day runs
(both sides, primary-cell params). All runs IS-only 2022-01-01→2024-12-31
(date_to exclusive 2025-01-01), purpose=tune (OOS lockout ON),
universe [SYM], session_filter true (idx_1m carries off-session prints),
options_premium route, slippage_bp pinned 0 (haircuts applied post-hoc).

Offset note: engine SymbolOptions/simulate_option_intraday pin offset 0
(nearest available ATM file); no yaml key expresses CE{0,+1}/PE{0,-1}.
"""
import os

HERE = os.path.dirname(os.path.abspath(__file__))
STRAT = os.path.join(HERE, "..", "strategies")

TPL = """\
# I22-c prereg {tag} — PREREG-I22.md §4b–5, locked 2026-08-24.
name: {name}
notes: "{notes}; IS-only tune run, OOS lockout active"
universe: [{sym}]
timeframe: 15
session_filter: true
signal: signals/{signal_mod}.py::entries
signal_params: {{{params}}}
warmup: {{}}
side: long
instrument: {{type: option, flag: {cycle}, side: {opt_side}}}
costs: {{route: options_premium}}
slippage_bp: 0
notional: 100000
entry: {{squareoff: "15:15"}}
exit: {{type: prem_sl_tp, sl: 0.25, tp: 0.75}}
purpose: tune
date_from: "2022-01-01"
date_to: "2025-01-01"
window: {{is: ["2022-01-01", "2025-01-01"], oos: ["2025-01-01", "2026-12-31"]}}
"""


def write(name, tag, notes, signal_mod, params, sym, cycle, opt_side):
    body = TPL.format(tag=tag, name=name, notes=notes, signal_mod=signal_mod,
                      params=params, sym=sym, cycle=cycle, opt_side=opt_side)
    path = os.path.join(STRAT, f"{name}.yaml")
    with open(path, "w") as f:
        f.write(body)
    print("wrote", path)


def main():
    legs = [("NIFTY", "nf"), ("BANKNIFTY", "bn")]
    for sym, tag in legs:
        cyc = "WEEK"                       # both underlyings' weekly dirs exist
        for thr in (0.004, 0.007):
            tt = int(round(thr * 1e4))     # thr40 / thr70
            for side, direction, opt_side in (("call", "up", "CALL"),
                                              ("put", "down", "PUT")):
                name = f"i22c_{tag}_week_thr{tt}_{side}"
                write(name, f"{sym} {cyc} leg",
                      f"expiry-day momentum {sym} {cyc} thr={thr} single-side",
                      "i22c_expiry_momentum",
                      f"direction: {direction}, thr: {thr}, rv: 1.5, "
                      f"expiry_csv: results/i22_index_expiries.csv, "
                      f"sym: {sym}, cycle: {cyc}, invert_day_filter: False",
                      sym, cyc, opt_side)

        # diagnostics: random-entry null, seed 7 / 15% slots, same expiry days
        write(f"i22c_{tag}_null", f"{sym} null",
              f"random-entry null seed=7 fire_frac=0.15 on {sym} {cyc} expiries",
              "i22c_null",
              f"expiry_csv: results/i22_index_expiries.csv, "
              f"sym: {sym}, cycle: {cyc}, seed: 7, fire_frac: 0.15",
              sym, cyc, "CALL")

        # diagnostics: inverted non-expiry filter (specificity check),
        # primary-cell params thr=.004
        for side, direction, opt_side in (("ce", "up", "CALL"), ("pe", "down", "PUT")):
            write(f"i22c_{tag}_diag_{side}", f"{sym} invert diag {side}",
                  f"non-expiry days only ({sym} specificity check)",
                  "i22c_expiry_momentum",
                  f"direction: {direction}, thr: 0.004, rv: 1.5, "
                  f"expiry_csv: results/i22_index_expiries.csv, "
                  f"sym: {sym}, cycle: {cyc}, invert_day_filter: True",
                  sym, cyc, opt_side)


if __name__ == "__main__":
    main()
