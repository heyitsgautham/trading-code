#!/usr/bin/env python3
"""Stress the option model's two biggest optimism sources:

1. ENTRY IV markup: on a stock already +/-2.5% on volume by 10:15, market
   makers quote richer IV than calm realized vol. We buy at marked-up IV but
   value the exit at base IV (worst case for a buyer: pay the panic premium,
   sell after the crush).
2. Spread: 0.5% vs 1.0% half-spread per side.

Grid: entry_iv_markup x half_spread on the CE-only sl40_tp100 config,
IS/OOS split. If the edge dies at plausible markups, the strategy is a model
artifact; if it survives, it's worth paper-validating.
"""
import json

import numpy as np
import pandas as pd

from backtest import RESULTS_DIR, load_1m, resample
from opt_engine import OptionTrade, realized_iv
from opt_stage_b import (IS_END, MOVE_MIN, RVOL_MIN, CHECKPOINTS, SQ,
                         liquid_universe)

VARIANT_SL, VARIANT_TP = -0.40, 1.00


def gen(sym, iv_markup, half_spread, strike_offset=0):
    df = resample(load_1m(sym), 15)
    df["date"] = df["datetime"].dt.date
    df["t"] = df["datetime"].dt.strftime("%H:%M")
    days = list(df.groupby("date", sort=True))
    daily_close = pd.Series({d: g["close"].iloc[-1] for d, g in days})
    iv = realized_iv(daily_close)
    avgvol = pd.Series({d: g["volume"].sum() for d, g in days}).rolling(20).mean().shift(1)
    prev_close = daily_close.shift(1)
    out = []
    for d, g in days:
        pc, av, v_iv = prev_close.get(d), avgvol.get(d), iv.get(d)
        if not pc or not av or pd.isna(pc) or pd.isna(av) or pd.isna(v_iv):
            continue
        g = g.reset_index(drop=True)
        sqi = g.index[g["t"] >= SQ]
        if len(sqi) == 0:
            continue
        sqi = sqi[0]
        cumv = g["volume"].cumsum()
        frac = (np.arange(len(g)) + 1) / 25.0
        trig = None
        for cp in CHECKPOINTS:
            idx = g.index[g["t"] == cp]
            if len(idx) == 0:
                continue
            i = idx[0]
            mv = (float(g["close"].iloc[i]) - pc) / pc * 100
            rv = cumv.iloc[i] / (av * frac[i]) if av > 0 else 0
            if mv >= MOVE_MIN and rv >= RVOL_MIN:   # CE-only: up-moves
                trig = i
                break
        if trig is None or trig + 2 >= sqi:
            continue
        e = trig + 1
        # buy at marked-up IV...
        tr = OptionTrade(float(g["open"].iloc[e]), g["datetime"].iloc[e],
                         min(v_iv * iv_markup, 0.95), call=True,
                         half_spread=half_spread, strike_offset=strike_offset)
        # ...but value/sell all exits at BASE IV (post-panic crush)
        tr_val = OptionTrade(float(g["open"].iloc[e]), g["datetime"].iloc[e],
                             v_iv, call=True, half_spread=half_spread,
                             strike_offset=strike_offset)
        ep = tr.entry_prem
        exit_j = sqi
        for j in range(e, sqi):
            sell = tr_val.premium_at(float(g["close"].iloc[j]),
                                     g["datetime"].iloc[j]) * (1 - half_spread)
            pct = (sell - ep) / ep
            if pct <= VARIANT_SL or pct >= VARIANT_TP:
                exit_j = j
                break
        S_x = float(g["open"].iloc[sqi]) if exit_j == sqi else float(g["close"].iloc[exit_j])
        fair_x = tr_val.premium_at(S_x, g["datetime"].iloc[exit_j])
        xp = fair_x * (1 - half_spread)
        from opt_engine import opt_charges
        gross = (xp - ep) * tr.lot
        costs = tr.entry_cost + opt_charges(xp * tr.lot, False)
        out.append({"entry_time": str(g["datetime"].iloc[e]),
                    "net": gross - costs, "outlay": ep * tr.lot,
                    "pct": (gross - costs) / (ep * tr.lot) * 100})
    return out


def main():
    import sys
    offset = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    syms = liquid_universe()
    print(f"strike offset {offset} ({'deep ITM' if offset < 0 else 'ATM'})")
    for markup in (1.0, 1.2, 1.4):
        for hs in (0.005, 0.01):
            rows = []
            for sym in syms:
                try:
                    rows.extend(gen(sym, markup, hs, offset))
                except Exception:
                    pass
            t = pd.DataFrame(rows)
            for lab, seg in (("IS ", t[t["entry_time"] < IS_END]),
                             ("OOS", t[t["entry_time"] >= IS_END])):
                s = seg["net"]
                ts = s.mean() / s.std() * np.sqrt(len(s)) if len(s) > 1 else 0
                print(f"markup {markup:.1f} spread {hs * 100:.1f}% {lab} "
                      f"n={len(s):5,} avg {s.mean():+7.0f} "
                      f"({seg['pct'].mean():+5.1f}% prem) t {ts:+5.1f} "
                      f"total {s.sum():+12,.0f}", flush=True)
        print()


if __name__ == "__main__":
    main()
