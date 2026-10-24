"""SMC BOS/CHoCH strategy sweep — LuxAlgo smart-money-concepts.pine port.

Triggers: structure breaks (BOS/CHoCH) at pivot sizes 5..50 on 15m/60m/daily
bars. Entries: market next open / limit retest of broken level / order-block
edge. Stops: opposite swing, ATR multiple, OB distal edge. Targets: RR
multiple or none. Horizons: EOD, open+N days, opposite-structure flip.
Filters: swing-bias alignment, premium/discount zone, volume ratio, ADX.

Protocol: arms evaluated on IS 2022-24; OOS 2025-26 computed only for arms
passing IS gates (never tuned on OOS). Futures costs, 3bp/side slip.
Goal metric: WR>=60% with realized RR>=1.5 (avg win / avg loss), net.
"""
import argparse
import itertools
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from engine.data import RESULTS_DIR, universe
from smc_prep import (  # noqa: F401  (moved out, re-exported for importers)
    _REGIME,
    FUT,
    NOTIONAL,
    OOS_START,
    SWING_SIZE,
    _rma,
    adx_fn,
    build_events,
    load_regime,
    prep,
)
from smc_sim import (  # noqa: F401  (moved out, re-exported for importers)
    bracket_walk,
    simulate,
    split,
    stats,
)

# ---------------------------------------------------------------- grids
FILTER_SETS = [
    dict(),
    dict(align=True),
    dict(zone=0.5),
    dict(vr=1.5),
    dict(adx=20),
    dict(align=True, zone=0.5),
    dict(align=True, adx=20),
]


def make_grid(phase, tf):
    base = dict(val=16, win=(600, 870) if tf != "D" else None,
                zone=None, vr=None, adx=None, align=False)
    grid = []
    if phase == 1:
        for size, tag, direc, ent, stop, rr, hor in itertools.product(
                [5, 50], ["BOS", "CHoCH"], [1, -1], ["mkt", "retest"],
                ["swing", "atr1.5"], [1.5, 2.0], ["eod", "o1", "o3"]):
            grid.append(dict(base, size=size, tag=tag, dir=direc, entry=ent,
                             stop=stop, rr=rr, hor=hor))
        return grid
    if phase == 10:
        # RR uncapping on the high-displacement cells
        for brk, adx, pmin, rr, hor in itertools.product(
                [0.7, 0.75, 0.8, 0.85, 0.9], [22, 25], [None, 50],
                [1.5, 1.75, 2.0, None], ["o1", "m2"]):
            grid.append(dict(base, size=25, tag="CHoCH", dir=1, entry="mkt",
                             stop="swing", rr=rr, hor=hor, vr=1.5, adx=adx,
                             align=True, brk=brk, pmin=pmin))
        return grid
    if phase == 9:
        # displacement axis extension: brk 0.6-1.0 on the plateau
        for align, brk, pmin, vr, adx in itertools.product(
                [False, True], [0.6, 0.65, 0.7, 0.75, 0.8, 0.9, 1.0],
                [None, 50], [1.4, 1.5, 1.6], [20, 25]):
            grid.append(dict(base, size=25, tag="CHoCH", dir=1, entry="mkt",
                             stop="swing", rr=1.5, hor="o1", vr=vr, adx=adx,
                             align=align, brk=brk, pmin=pmin))
        return grid
    if phase == 8:
        # HTF (daily) structure bias gate on the candidate family
        for align, brk, pmin, dbias, hor in itertools.product(
                [False, True], [0.5, 0.6], [None, 50], [None, 3, 5],
                ["o1", "m2"]):
            grid.append(dict(base, size=25, tag="CHoCH", dir=1, entry="mkt",
                             stop="swing", rr=1.5, hor=hor, vr=1.5, adx=20,
                             align=align, brk=brk, pmin=pmin, dbias=dbias))
        return grid
    if phase == 7:
        # liquidity-pool targets + morning-extended exits on the plateau
        for align, brk, hor, pmin, (tgt, rr) in itertools.product(
                [False, True], [0.5, 0.6], ["o1", "m1", "m2"], [None, 50],
                [(None, 1.5), ("eqh", 1.5), ("eqh", 2.0)]):
            grid.append(dict(base, size=25, tag="CHoCH", dir=1, entry="mkt",
                             stop="swing", rr=rr, hor=hor, vr=1.5, adx=20,
                             align=align, brk=brk, pmin=pmin, tgt=tgt))
        return grid
    if phase == 6:
        # final: tick-size realism (price floor) + last WR levers on the
        # brk plateau
        for size, align, brk, gp, mk, pmin, win, rr in itertools.product(
                [25, 50], [False, True], [0.5, 0.6], [False, True],
                [False, True], [None, 50, 100], [(600, 870), (600, 780)],
                [1.5]):
            if align and size == SWING_SIZE:
                continue
            grid.append(dict(base, size=size, tag="CHoCH", dir=1, entry="mkt",
                             stop="swing", rr=rr, hor="o1", vr=1.5, adx=20,
                             align=align, brk=brk, gapc=gp, mkt=mk, pmin=pmin,
                             win=win))
        return grid
    if phase == 5:
        # candidate neighborhood: s25 CHoCH-L mkt swing rr1.5 o1 — parameter
        # stability + (fixed) VIX/NIFTY regime filters
        for size, align, brk, vr, adx, vix, mkt, rr in itertools.product(
                [25, 50], [False, True], [0.25, 0.4, 0.5, 0.6], [1.3, 1.5, 1.7],
                [15, 20, 25], [False, True], [False, True], [1.5, 2.0]):
            if align and size == SWING_SIZE:
                continue
            grid.append(dict(base, size=size, tag="CHoCH", dir=1, entry="mkt",
                             stop="swing", rr=rr, hor="o1", vr=vr, adx=adx,
                             align=align, brk=brk, vix=vix, mkt=mkt))
        return grid
    if phase == 4:
        # WR push on the surviving family: 15m CHoCH-L o1, vr1.5+adx20 core.
        # New: displacement (brk), gap-confirm, VIX/NIFTY regime, eodE entry,
        # am/pm windows.
        for size, align, ent, rr, brk, gapc, vix, mkt, win in itertools.product(
                [25, 50], [False, True], ["mkt", "eodE"], [None, 1.5, 2.0],
                [None, 0.25, 0.5], [False, True], [False, True], [False, True],
                [(600, 870), (600, 720), (720, 870)]):
            if align and size == SWING_SIZE:
                continue
            if ent == "eodE" and gapc:
                continue                      # gap-confirm only for mkt entry
            grid.append(dict(base, size=size, tag="CHoCH", dir=1, entry=ent,
                             stop="swing", rr=rr, hor="o1", vr=1.5, adx=20,
                             align=align, brk=brk, gapc=gapc, vix=vix, mkt=mkt,
                             win=win))
        return grid
    if phase == 3:
        # focused on the phase-2 winner family: CHoCH long, mkt/dip entries,
        # RR via conditional holds, WR via confluence filters
        fsets = [dict(vr=1.5), dict(vr=2.0), dict(vr=1.5, adx=20),
                 dict(vr=1.5, zone=0.618), dict(vr=1.5, sweep=True),
                 dict(vr=1.5, fvg=True), dict(vr=1.5, sweep=True, fvg=True),
                 dict(vr=2.0, adx=20), dict(align=True, adx=20),
                 dict(align=True, adx=20, vr=1.5), dict(adx=20),
                 dict(vr=1.5, adx=20, zone=0.618)]
        for size, ent, stop, rr, hor, fs in itertools.product(
                [10, 25, 50], ["mkt", "dip0.3", "dip0.5"],
                ["swing", "atr1.5", "ob"], [None, 1.5],
                ["o1", "o3", "c3", "c5"], fsets):
            if fs.get("align") and size == SWING_SIZE:
                continue
            grid.append(dict(base, size=size, tag="CHoCH", dir=1, entry=ent,
                             stop=stop, rr=rr, hor=hor, **fs))
        return grid
    sizes = [3, 5, 10] if tf == "D" else [10, 25, 50]
    hors = ["o1", "o3", "o5", "flip"] if tf == "D" else ["o1", "o3", "flip"]
    for size, tag, direc, ent, stop, rr, hor, fs in itertools.product(
            sizes, ["BOS", "CHoCH"], [1, -1], ["mkt", "retest", "ob"],
            ["swing", "atr1.5", "ob"], [1.5, 2.0, None], hors, FILTER_SETS):
        if fs.get("align") and size == SWING_SIZE:
            continue
        grid.append(dict(base, size=size, tag=tag, dir=direc, entry=ent,
                         stop=stop, rr=rr, hor=hor, **fs))
    return grid


def arm_key(a):
    return (f"s{a['size']}_{a['tag']}_{'L' if a['dir']==1 else 'S'}_{a['entry']}"
            f"_{a['stop']}_rr{a['rr']}_{a['hor']}"
            + ("_al" if a.get("align") else "")
            + (f"_z{a['zone']}" if a['zone'] is not None else "")
            + (f"_vr{a['vr']}" if a['vr'] is not None else "")
            + (f"_adx{a['adx']}" if a['adx'] is not None else "")
            + ("_sw" if a.get("sweep") else "")
            + ("_fvg" if a.get("fvg") else "")
            + (f"_brk{a['brk']}" if a.get("brk") is not None else "")
            + ("_gp" if a.get("gapc") else "")
            + ("_vx" if a.get("vix") else "")
            + ("_mk" if a.get("mkt") else "")
            + (f"_p{a['pmin']}" if a.get("pmin") else "")
            + ("_teqh" if a.get("tgt") else "")
            + (f"_db{a['dbias']}" if a.get("dbias") else "")
            + (f"_w{a['win'][0]}-{a['win'][1]}" if a.get("win") and a["win"] != (600, 870) else ""))


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--universe", default="liquid50")
    ap.add_argument("--tf", default="15")
    ap.add_argument("--slip-bp", type=float, default=3.0)
    ap.add_argument("--phase", type=int, default=2)
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--out", default=None)
    ap.add_argument("--dump-trades", action="store_true",
                    help="also write per-arm trade lists (gz) for robustness slicing")
    a = ap.parse_args()
    slip = a.slip_bp / 1e4
    tf = a.tf if a.tf == "D" else a.tf

    syms = universe(a.universe) if "," not in a.universe else a.universe.split(",")
    if a.quick:
        syms = syms[:3]
    grid = make_grid(a.phase, tf)
    sizes = sorted({g["size"] for g in grid})
    print(f"universe={len(syms)} syms, grid={len(grid)} arms, sizes={sizes}, tf={tf}")

    all_trades = {arm_key(g): [] for g in grid}
    assert len(all_trades) == len(grid), "arm_key collision"
    t0 = time.time()
    for si, sym in enumerate(syms):
        try:
            d = prep(sym, tf)
        except Exception as ex:
            print(f"  {sym}: LOAD FAIL {ex}"); continue
        if d is None:
            continue
        evs, biases, opp_next = build_events(d, sizes)
        for g in grid:
            all_trades[arm_key(g)].extend(simulate(d, evs, biases, opp_next, g, slip))
        if (si + 1) % 10 == 0 or si == len(syms) - 1:
            print(f"  [{si+1}/{len(syms)}] {sym} elapsed={time.time()-t0:.0f}s", flush=True)

    report = {}
    for g in grid:
        k = arm_key(g)
        is_t, oos_t = split(all_trades[k])
        report[k] = dict(arm={kk: vv for kk, vv in g.items() if kk not in ("val", "win")},
                         IS=stats(is_t))
        s = report[k]["IS"]
        if s.get("n", 0) >= 80 and s.get("net_bps", -1) > 0:
            report[k]["OOS"] = stats(oos_t)

    out = Path(a.out) if a.out else RESULTS_DIR / f"smc_phase{a.phase}_{a.universe}_{tf}{'m' if tf!='D' else ''}.json"
    out.write_text(json.dumps(dict(
        meta=dict(universe=a.universe, tf=tf, slip_bp=a.slip_bp,
                  n_syms=len(syms), phase=a.phase, notional=NOTIONAL,
                  goal="WR>=60 & realized RR>=1.5 net"),
        arms=report), indent=1, default=str))
    print(f"wrote {out}")
    if a.dump_trades:
        import gzip
        tp = str(out).replace(".json", "_trades.json.gz")
        with gzip.open(tp, "wt") as f:
            json.dump(all_trades, f, default=str)
        print(f"wrote {tp}")

    rows = [(k, v["IS"]) for k, v in report.items() if v["IS"].get("n", 0) >= 80]
    rows.sort(key=lambda r: -(r[1].get("wr") or 0))
    print("\ntop-10 IS by WR (n>=80):")
    for k, s in rows[:10]:
        print(f"  {k:60s} n={s['n']:5d} wr={s['wr']:5.1f} rr={s['rr']} pf={s['pf']} net={s['net_bps']:+7.1f} t={s['tstat']}")


if __name__ == "__main__":
    main()
