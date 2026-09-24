#!/usr/bin/env python
"""Regenerate the LOCKED I9 and I12 CELL-B trade streams, IS and OOS, and
dump per-trade records (with an intra-hold adverse-excursion measurement) to
JSON for the capital-accounting re-costing (see backtest/carry_capital.py).

This is a NEW, read-only script. It imports i9_basis_bt.py and
i12_carry_bt.py UNCHANGED and drives their existing run()/load_all()/
build_universe() functions with the two LOCKED, already-published cells.
It does not alter any constant, default, or selection rule in either module,
and it runs ONLY the locked parameters below - no sweep, no new selection.

Locked cells (docs/RESEARCH-LOG.md sections 18/23):
  I12 CELL-B: T=0.5bps, MAXH=4320h, L=63, N=10, liquid_n=250 (script default)
  I9  locked: L=21, threshold=0.5bps, MAXH=720h, N=10 (I9 has no PIT universe)

Splits: IS 2022-01-01..2024-12-31, OOS 2025-01-01..2026-07-31 (both modules'
own published IS_START/IS_END/OOS_START/OOS_END constants, untouched).

Output: backtest/results/carry_trades_dump/{tag}.json, one file per
(strategy, split): i12_cellb_is, i12_cellb_oos, i9_locked_is, i9_locked_oos.
Each record: sym, t0, t1, hold_h, gross_bps, funding_bps, basis_bps,
cost_bps, net_bps (all already expressed per unit of GROSS pair notional,
i.e. 2.0 units = spot leg + perp leg, matching pair_pnl()'s own convention
in both source modules - see their docstrings), plus
worst_perp_adverse_bps (largest rise in the shorted perp's price relative
to entry observed during the hold, as bps of the perp leg's 1.0-unit
notional) and worst_basis_adverse_bps (most negative basis mark observed
during the hold, bps of gross notional) for the STEP 4 liquidation check.
"""
import json
import os
import sys
import time

import numpy as np
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import i9_basis_bt as i9
import i12_carry_bt as i12

OUT_DIR = os.path.join(BASE, "results", "carry_trades_dump")
os.makedirs(OUT_DIR, exist_ok=True)

I12_CELL_B = dict(T=0.5, MAXH=4320, L=63, N=10, liquid_n=i12.LIQUID_N_DEFAULT)
I9_LOCKED = dict(L=21, thresh_bps=0.5, MAXH=720, N=10)


def _excursion(spot_col, perp_col, t0, t1, sp0, pp0):
    """Hourly path between t0 and t1 (inclusive), worst adverse marks.

    worst_perp_adverse: max(perp_ret, 0) over the path - the largest rise
    in the shorted perp's price relative to entry (a loss on the short leg,
    ignoring any offset from the long spot leg).
    worst_basis_adverse: min(basis) over the path, basis = (spot_ret -
    perp_ret)/2 - the worst NET mark assuming full cross-margin offset
    between the two legs.
    Returns (worst_perp_adverse, worst_basis_adverse) in decimal (of gross
    notional for basis, of one-leg notional for perp_ret), or (0.0, 0.0) if
    no interior path (t1 == t0's index).
    """
    try:
        sp_path = spot_col.loc[t0:t1].to_numpy()
        pp_path = perp_col.loc[t0:t1].to_numpy()
    except Exception:
        return 0.0, 0.0
    if len(sp_path) < 2:
        return 0.0, 0.0
    with np.errstate(invalid="ignore"):
        spot_ret = sp_path / sp0 - 1.0
        perp_ret = pp_path / pp0 - 1.0
        basis = (spot_ret - perp_ret) / 2.0
    perp_ret = perp_ret[~np.isnan(perp_ret)]
    basis = basis[~np.isnan(basis)]
    worst_perp = float(np.nanmax(perp_ret)) if len(perp_ret) else 0.0
    worst_basis = float(np.nanmin(basis)) if len(basis) else 0.0
    return max(worst_perp, 0.0), min(worst_basis, 0.0)


def dump_i12(split):
    start, end = (i12.IS_START, i12.IS_END) if split == "is" else (i12.OOS_START, i12.OOS_END)
    print(f"[i12 CELL-B {split}] loading data...", flush=True)
    spot, perp, fund, used_map, load_meta = i12.load_all(legacy=False)
    common = spot.index.intersection(perp.index)
    spot, perp = spot.loc[common], perp.loc[common]

    years = sorted(set(pd.date_range(start, end, freq="D").year))
    uby = i12.build_universe(list(used_map.keys()), years, I12_CELL_B["liquid_n"], legacy=False)

    t0 = time.time()
    tr = i12.run(spot, perp, fund, I12_CELL_B["L"], I12_CELL_B["T"], I12_CELL_B["MAXH"],
                 I12_CELL_B["N"], start, end, uby, mode="real",
                 cost_per_leg=i12.COST_PER_LEG_DEFAULT, t_exit_bps=i12.T_EXIT)
    m = i12.metrics(tr, I12_CELL_B["N"], start, end)
    print(f"  n={len(tr)} net_bps/trade={m.get('net_bps_per_trade')} "
          f"({time.time()-t0:.1f}s)", flush=True)

    records = []
    for row in tr.itertuples(index=False):
        wp, wb = _excursion(spot[row.sym], perp[row.sym], row.t0, row.t1,
                             spot.at[row.t0, row.sym], perp.at[row.t0, row.sym])
        records.append(dict(
            sym=row.sym, t0=str(row.t0), t1=str(row.t1), hold_h=float(row.hold_h),
            gross_bps=float(row.gross) * 1e4, funding_bps=float(row.funding) * 1e4,
            basis_bps=float(row.basis) * 1e4, cost_bps=float(row.cost) * 1e4,
            net_bps=float(row.net) * 1e4,
            worst_perp_adverse_bps=wp * 1e4, worst_basis_adverse_bps=wb * 1e4,
        ))

    out = dict(
        meta=dict(strategy="I12", cell="CELL-B", split=split, start=start, end=end,
                   params=I12_CELL_B, cost_per_leg_bps=i12.COST_PER_LEG_DEFAULT,
                   n_pairs=I12_CELL_B["N"], published_metrics=m),
        trades=records,
    )
    p = os.path.join(OUT_DIR, f"i12_cellb_{split}.json")
    json.dump(out, open(p, "w"), indent=1, default=str)
    print(f"  -> {p}")
    return out


def dump_i9(split):
    start, end = (i9.IS_START, i9.IS_END) if split == "is" else (i9.OOS_START, i9.OOS_END)
    print(f"[i9 locked {split}] loading data...", flush=True)
    syms = i9.symbols()
    spot, perp, fund = i9.load_all(syms)
    common = spot.index.intersection(perp.index)
    spot, perp = spot.loc[common], perp.loc[common]

    t0 = time.time()
    tr = i9.run(spot, perp, fund, I9_LOCKED["L"], I9_LOCKED["thresh_bps"], I9_LOCKED["MAXH"],
                I9_LOCKED["N"], start, end, mode="real", cost_one_way=i9.COST_ONE_WAY)
    m = i9.metrics(tr, I9_LOCKED["N"], start, end)
    print(f"  n={len(tr)} net_bps/trade={m.get('net_bps_per_trade')} "
          f"({time.time()-t0:.1f}s)", flush=True)

    records = []
    for row in tr.itertuples(index=False):
        wp, wb = _excursion(spot[row.sym], perp[row.sym], row.t0, row.t1,
                             spot.at[row.t0, row.sym], perp.at[row.t0, row.sym])
        records.append(dict(
            sym=row.sym, t0=str(row.t0), t1=str(row.t1), hold_h=float(row.hold_h),
            gross_bps=float(row.gross) * 1e4, funding_bps=float(row.funding) * 1e4,
            basis_bps=float(row.basis) * 1e4, cost_bps=float(row.cost) * 1e4,
            net_bps=float(row.net) * 1e4,
            worst_perp_adverse_bps=wp * 1e4, worst_basis_adverse_bps=wb * 1e4,
        ))

    out = dict(
        meta=dict(strategy="I9", cell="locked", split=split, start=start, end=end,
                   params=I9_LOCKED, cost_one_way_bps=i9.COST_ONE_WAY,
                   n_pairs=I9_LOCKED["N"], published_metrics=m),
        trades=records,
    )
    p = os.path.join(OUT_DIR, f"i9_locked_{split}.json")
    json.dump(out, open(p, "w"), indent=1, default=str)
    print(f"  -> {p}")
    return out


if __name__ == "__main__":
    t_start = time.time()
    dump_i12("is")
    dump_i12("oos")
    dump_i9("is")
    dump_i9("oos")
    print(f"\nall dumps done in {time.time()-t_start:.1f}s")
