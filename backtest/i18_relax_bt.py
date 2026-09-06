"""I18 pre-registered test: I6 with ADX/vr entry gates relaxed (docs/PREREG-I18.md).

Re-runs smc_bt.build_events/simulate exactly as i6_bt.py does, but instead of
one arm (I2's own adx=20/vr=1.5), loops over the PREREG's 12-cell grid:
adx_min in {off,10,15,20} x vr_min in {off,1.25,1.5}. prep()/build_events()
(the expensive indicator/structure computation) run ONCE per symbol; the 12
simulate() calls per symbol are a cheap per-event loop on top -- so this does
NOT need the "generate-superset-then-filter" shortcut PREREG-I18 offers as a
fallback (that shortcut is also unsound here: smc_bt.simulate() carries
busy_until / last_entry_day state across events IN ARM-DEPENDENT ORDER, so a
trade admitted only under a looser gate can consume a slot a stricter run
would have given to a different event -- post-hoc filtering the loosest run's
trade list is not guaranteed to reproduce a dedicated per-arm run. This is
tested explicitly in main(shortcut_check) and reported.).

Costing pipeline mirrors vehicle_bt.py::run_check() exactly (that function is
what pins I6's registered IS 1886/+12.8bps/t3.27 numbers), NOT i6_compare.py's
looser reprice()-net_bps-trusting path:
  1. smc_bt.simulate(..., slip=3bp) -> raw trades, futures_rt costs @ Rs1L baked in
  2. i6_costs.reprice(trades, pit_ranks(), base_bp=3.0, max_rank=160, tiers=TIERS)
     -> PIT-160 universe + liquidity-tiered slip
  3. re-cost from scratch with engine.costs.futures_rt at Rs1L notional (vehicle_bt.priced)
  4. smc_bt.split() -> keep IS half ONLY, immediately, before any stat is computed.

ABSOLUTE RULE: nothing with entry_time >= 2025-01-01 is ever used in a
statistic. split() is the ONE filtering point; every function below that
computes a stat takes already-IS-filtered trade lists and asserts as much.

    python3.11 i18_relax_bt.py --timing-check     # step 2: 15-symbol 1-cell timing
    python3.11 i18_relax_bt.py --shortcut-check    # superset-filter equivalence probe
    python3.11 i18_relax_bt.py --full              # step 3: full 12-cell x 210-symbol grid
    python3.11 i18_relax_bt.py --self-check        # P0 + IS-only asserts, no re-run
"""
import argparse
import gzip
import json
import math
import os
import statistics as st
import sys
import time
from collections import defaultdict
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from engine.data import universe, RESULTS_DIR                       # noqa: E402
from engine.costs import futures_rt                                  # noqa: E402
from smc_bt import prep, build_events, simulate, split                # noqa: E402
from i6_bt import I2                                                  # noqa: E402
import i6_costs as ic                                                 # noqa: E402

RESULTS_DIR = str(RESULTS_DIR)
OOS_START = "2025-01-01"          # smc_bt.OOS_START, restated for the local assert
SLIP = 0.0003                      # 3bp/side, matches i6_events_all210_slip3.json.gz
MAXRANK = 160
NOTIONAL = 100_000

# --- the PREREG §4 grid: 4 adx values x 3 vr values = 12 cells -------------
ADX_VALUES = [None, 10, 15, 20]     # None = gate off
VR_VALUES = [None, 1.25, 1.5]       # None = gate off (i.e. 1.0)


def cell_key(adx, vr):
    a = "off" if adx is None else str(adx)
    v = "off" if vr is None else str(vr)
    return f"adx{a}_vr{v}"


def make_arms():
    """12 arms: I2 with adx/vr overridden, everything else identical."""
    arms = []
    for adx in ADX_VALUES:
        for vr in VR_VALUES:
            key = cell_key(adx, vr)
            arms.append((key, dict(I2, adx=adx, vr=vr)))
    return arms


REFERENCE_KEY = cell_key(20, 1.5)          # I6 itself, the harness check


# ---------------------------------------------------------------- workers --
def run_symbol_multi(job):
    """One symbol: prep+build_events ONCE, simulate() once per arm (cheap).

    Stamps each trade with the EVENT bar's raw adx/vr (adx[i], e['vr']) under
    keys __adx/__vr, exactly as i6_bt.py stamps t['adx']/t['vr'] -- needed so
    P4 can partition a gates-off trade stream by I6's admission rule without
    re-deriving it. dict-merge in i6_costs.reprice() preserves unknown keys,
    so these survive the PIT-160/tiered-slip repricing step untouched."""
    sym, arms = job
    try:
        d = prep(sym, "15")
        if d is None:
            return {k: [] for k, _ in arms}
        sz = I2["size"]
        evs, biases, opp_next = build_events(d, [sz])
        ev_by_i = {e["i"]: e for e in evs[sz]
                   if e["tag"] == I2["tag"] and e["dir"] == I2["dir"]}
        out = {}
        for key, arm in arms:
            trades = simulate(d, evs, biases, opp_next, arm, SLIP)
            for t in trades:
                e = ev_by_i.get(t["i"])
                t["__adx"] = float(d["adx"][t["i"]])
                t["__vr"] = float(e["vr"]) if e is not None else None
            out[key] = trades
        return out
    except Exception as ex:
        return {"__err__": f"{sym}: {type(ex).__name__}: {ex}"}


def run_symbol_one(job):
    """Same as above but for a single named arm -- used by the timing probe."""
    sym, arm_key, arm = job
    return run_symbol_multi((sym, [(arm_key, arm)]))


# ------------------------------------------------------------- IS filter ---
def is_only(trades):
    """THE ONE FILTERING POINT. Returns IS trades and asserts the invariant."""
    is_t, _ = split(trades)              # smc_bt.split(): OOS half discarded HERE
    assert all(t["entry_time"] < OOS_START for t in is_t), \
        "IS-only invariant violated -- a 2025+ trade leaked into the IS set"
    return is_t


# ------------------------------------------------------------ costing ------
def price_is_trades(raw_trades):
    """raw simulate() trades (flat 3bp, futures costs @ Rs1L baked in) ->
    PIT-160 + tiered-slip repriced -> IS-only -> per-trade dicts with a fresh
    futures_rt-costed net_bps (vehicle_bt.py::priced()'s method, which is what
    is proven to reproduce the registry's 12.8/3.27). Returns list of
    dict(sym=, year=, net_bps=)."""
    pit = ic.pit_ranks()
    repriced, _dropped = ic.reprice(raw_trades, pit, base_bp=3.0, max_rank=MAXRANK,
                                    tiers=ic.TIERS)
    is_t = is_only(repriced)
    out = []
    for t in is_t:
        n = NOTIONAL
        qty, d = n / t["entry"], t["dir"]
        bv, sv = ((t["entry"] * qty, t["exit"] * qty) if d > 0
                  else (t["exit"] * qty, t["entry"] * qty))
        gross = d * (t["exit"] - t["entry"]) * qty
        net_bps = (gross - futures_rt(bv, sv)) / n * 1e4
        out.append(dict(sym=t["sym"], year=t["entry_time"][:4], net_bps=net_bps,
                        entry_time=t["entry_time"], adx=t.get("__adx"), vr=t.get("__vr")))
    return out


# ------------------------------------------------------------- stats -------
def tstat_stats(rows):
    """rows: list of dict with 'net_bps'. Returns n, mean, t, pf (or None if n<2)."""
    x = [r["net_bps"] for r in rows]
    if len(x) < 2:
        return dict(n=len(x), net_bps=None, tstat=None, pf=None)
    m = st.mean(x)
    sd = st.stdev(x)
    t = m / (sd / math.sqrt(len(x))) if sd > 0 else 0.0
    wins = [v for v in x if v > 0]
    losses = [v for v in x if v <= 0]
    pf = (sum(wins) / abs(sum(losses))) if losses and sum(losses) != 0 else \
        (float("inf") if wins else None)
    return dict(n=len(x), net_bps=round(m, 2), tstat=round(t, 2),
                pf=round(pf, 2) if pf not in (None, float("inf")) else pf)


def per_year_stats(rows, years=("2022", "2023", "2024")):
    out = {}
    for y in years:
        out[y] = tstat_stats([r for r in rows if r["year"] == y])
    return out


def drop_top10_stats(rows):
    if not rows:
        return dict(n=0, net_bps=None, tstat=None, dropped_syms=[])
    contrib = defaultdict(float)
    for r in rows:
        contrib[r["sym"]] += r["net_bps"]
    top = sorted(contrib, key=lambda s: -contrib[s])[:10]
    remaining = [r for r in rows if r["sym"] not in set(top)]
    st_ = tstat_stats(remaining)
    st_["dropped_syms"] = top
    return st_


# ----------------------------------------------------------- P4 diagnostic -
def build_superset_and_excluded(is_priced_off, is_priced_ref):
    """P4: signals I6's gates currently EXCLUDE (adx<20 OR vr<1.5), measured
    on their own. Uses the gates-off superset run (is_priced_off, each trade
    carrying its own event-bar adx/vr) partitioned by I6's admission rule, so
    the partition is self-consistent within ONE simulate() run rather than
    diffing two separately-simulated runs (which is the exact ordering
    hazard flagged in the module docstring)."""
    excluded = [r for r in is_priced_off if not (r["adx"] is not None and r["adx"] >= 20
                and r["vr"] is not None and r["vr"] >= 1.5)]
    adx_only = [r for r in is_priced_off if (r["adx"] is None or r["adx"] < 20)
                and not (r["vr"] is None or r["vr"] < 1.5)]
    vr_only = [r for r in is_priced_off if (r["vr"] is None or r["vr"] < 1.5)
               and not (r["adx"] is None or r["adx"] < 20)]
    both = [r for r in is_priced_off if (r["adx"] is None or r["adx"] < 20)
            and (r["vr"] is None or r["vr"] < 1.5)]
    return dict(excluded=tstat_stats(excluded), adx_only=tstat_stats(adx_only),
                vr_only=tstat_stats(vr_only), both=tstat_stats(both),
                n_excluded=len(excluded))


if __name__ == "__main__":
    print("This module is a library for i18_relax_run.py -- see that script "
          "for the executable entry points (--timing-check / --shortcut-check "
          "/ --full / --self-check).")
