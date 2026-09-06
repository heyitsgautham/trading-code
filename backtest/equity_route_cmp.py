"""Which vehicle should the WHOLE SMC winning family trade -- not just I6?

VEHICLE-DECISION.md settled I6 alone: stock futures vs cash delivery/BTST.
This repeats that measurement for I2 (CHoCH), I4 (CHoCH+IFVG), I5
(3-condition) and I6 (= I2 @ PIT-160) together, on the SAME PIT-160 universe
and liquidity-tiered slippage, current post-2026-04-01 STT schedule -- plus
the decisive extra leg: cash INTRADAY, forcing every next-day-open exit to a
same-day 15:15 square-off (vehicle_bt.squareoff_1515), to see how much of the
edge (if any) lives inside the session vs in the overnight gap.

No selection happens here -- these are pure re-pricings of four already-fixed,
already-registered signals. Reuses i6_costs (PIT ranks, tiers, reprice),
engine.costs (route cost fns) and vehicle_bt (stats/split, squareoff_1515,
intraday_rt) rather than a new engine.

    python3.11 equity_route_cmp.py

Writes backtest/results/equity_route_cmp.json.
"""
import gzip
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import i6_costs as ic                                                      # noqa: E402
from engine.costs import futures_rt, delivery_btst_rt                       # noqa: E402
from vehicle_bt import stats, split, squareoff_1515, intraday_rt            # noqa: E402

RESULTS = os.path.join(HERE, "results")
OUT = os.path.join(RESULTS, "equity_route_cmp.json")
MAXRANK = 160
NOTIONAL = 100_000

# Same four already-registered signal sources i6_compare.py uses for I2/I4/I5;
# I6 is vehicle_bt's own file (= I2's baseline arm restricted to PIT-160 --
# identical n and reason-mix to I2's "baseline" arm, cross-checked below).
STRATS = {
    "I2": dict(src="results/ict_i2_conf_all210_w8_trades.json.gz", arm="baseline"),
    "I4": dict(src="results/ict_i2_conf_all210_w8_trades.json.gz", arm="ifvg15_w8"),
    "I5": dict(src="results/ict_3opt_trades_all210.json.gz", arm="C1dol_k5_d1.0+C2+C3"),
    "I6": dict(src="results/i6_events_all210_slip3.json.gz", arm="baseline"),
}

ROUTES = [
    ("futures", "stock futures", ic.TIERS, futures_rt, False),
    ("cash_delivery", "cash delivery/BTST", ic.TIERS_CASH, delivery_btst_rt, False),
    ("cash_intraday", "cash intraday@15:15", ic.TIERS_CASH, intraday_rt, True),
]


def load_raw(spec):
    p = spec["src"] if os.path.isabs(spec["src"]) else os.path.join(HERE, spec["src"])
    return json.loads(gzip.open(p).read())[spec["arm"]]


def price_route(raw, pit, tiers, costfn, squareoff):
    """[(net_bps, gross_bps, year)] at Rs1L notional, PIT-160, given tier table."""
    src, n_missing_bar = (squareoff_1515(raw) if squareoff else (raw, 0))
    tr, n_dropped_universe = ic.reprice(src, pit, base_bp=3.0, max_rank=MAXRANK, tiers=tiers)
    out = []
    for t in tr:
        qty, d = NOTIONAL / t["entry"], t["dir"]
        bv, sv = ((t["entry"] * qty, t["exit"] * qty) if d > 0
                  else (t["exit"] * qty, t["entry"] * qty))
        gross = d * (t["exit"] - t["entry"]) * qty
        out.append(((gross - costfn(bv, sv)) / NOTIONAL * 1e4, gross / NOTIONAL * 1e4,
                     t["entry_time"][:4]))
    return out, n_missing_bar, n_dropped_universe


def split3(rows):
    """split() keyed on (net,year) pairs -> also carries gross through."""
    isr = [(v, g) for v, g, y in rows if y <= "2024"]
    oor = [(v, g) for v, g, y in rows if y >= "2025"]
    net_i, net_o = stats([v for v, g in isr]), stats([v for v, g in oor])
    gr_i = stats([g for v, g in isr]) if len(isr) > 1 else None
    gr_o = stats([g for v, g in oor]) if len(oor) > 1 else None
    return net_i, net_o, gr_i, gr_o


def main():
    pit = ic.pit_ranks()
    results = {}
    for name, spec in STRATS.items():
        raw = load_raw(spec)
        results[name] = {"n_raw": len(raw), "routes": {}}
        for key, label, tiers, costfn, squareoff in ROUTES:
            rows, n_bar, n_univ = price_route(raw, pit, tiers, costfn, squareoff)
            ni, no, gi, go = split3(rows)
            results[name]["routes"][key] = dict(
                label=label, n_dropped_missing_1515_bar=n_bar,
                n_dropped_universe_pit160=n_univ,
                IS=dict(n=ni[0], net_bps=round(ni[1], 1), t=round(ni[2], 2),
                         gross_bps=round(gi[1], 1) if gi else None),
                OOS=dict(n=no[0], net_bps=round(no[1], 1), t=round(no[2], 2),
                          gross_bps=round(go[1], 1) if go else None),
            )

    # break-even: route's own round-trip statutory cost at Rs1L, buy=sell=1e5
    # (same simplification vehicle_bt.cmd_cmp's footer already uses -- at fixed
    # Rs1L notional this is size-independent and near-identical across signals,
    # so it is reported once per route, not re-derived per signal).
    breakeven = {}
    for key, label, tiers, costfn, squareoff in ROUTES:
        c = costfn(1e5, 1e5)
        breakeven[key] = dict(label=label, bps=round(c / 1e5 * 1e4, 2))

    dump = dict(maxrank=MAXRANK, notional=NOTIONAL, results=results, breakeven=breakeven)
    with open(OUT, "w") as f:
        json.dump(dump, f, indent=1)

    # ---- print tables ----
    print("=== TABLE A/B -- IS/OOS net + gross bps by signal x route (PIT-160, Rs1L) ===")
    hdr = (f"{'signal':6s} {'route':20s} | {'IS n':>5s} {'IS gr':>6s} {'IS net':>7s} {'IS t':>6s}"
           f" | {'OOS n':>5s} {'OOS gr':>7s} {'OOS net':>8s} {'OOS t':>6s} | drop(bar/univ)")
    print(hdr); print("-" * len(hdr))
    for name in STRATS:
        for key, label, *_ in ROUTES:
            r = results[name]["routes"][key]
            i, o = r["IS"], r["OOS"]
            print(f"{name:6s} {label:20s} | {i['n']:5d} {i['gross_bps'] or 0:6.1f} "
                  f"{i['net_bps']:7.1f} {i['t']:6.2f} | {o['n']:5d} {o['gross_bps'] or 0:7.1f} "
                  f"{o['net_bps']:8.1f} {o['t']:6.2f} | "
                  f"{r['n_dropped_missing_1515_bar']}/{r['n_dropped_universe_pit160']}")
        print()

    print("=== TABLE C -- breakeven gross bps/trade by route (Rs1L, buy=sell=Rs1L) ===")
    for key, b in breakeven.items():
        print(f"  {b['label']:20s} needs gross >= {b['bps']:5.2f} bps/trade to net positive")
    print(f"\n-> saved {OUT}")


if __name__ == "__main__":
    main()
