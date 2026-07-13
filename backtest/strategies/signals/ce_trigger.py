"""Intraday momentum option-buy trigger — port of opt_stage_b.py gen_trades()
trigger logic (RESEARCH-LOG #4, REFUTED by real premiums — kept for the
Phase-3 engine verify).

Signal on the checkpoint bar (closed): move from prev daily close >= move_min %
AND relative volume >= rvol_min. First passing checkpoint per day only, and
only if at least 2 bars remain before the square-off bar (as the old script
required). direction=long -> up-moves only (the CE-only final verdict).

params: move_min=2.5, rvol_min=1.5, checkpoints=["10:15","11:15"],
        squareoff="15:15", direction="long"
"""
import numpy as np
import pandas as pd


def entries(df, params):
    move_min = float(params.get("move_min", 2.5))
    rvol_min = float(params.get("rvol_min", 1.5))
    checkpoints = tuple(params.get("checkpoints", ("10:15", "11:15")))
    sq = params.get("squareoff", "15:15")
    direction = params.get("direction", "long")

    d = df.copy()
    d["date"] = d["datetime"].dt.date
    d["t"] = d["datetime"].dt.strftime("%H:%M")
    days = list(d.groupby("date", sort=True))
    daily_close = pd.Series({dd: g["close"].iloc[-1] for dd, g in days})
    avgvol = pd.Series({dd: g["volume"].sum() for dd, g in days}).rolling(20).mean().shift(1)
    prev_close = daily_close.shift(1)

    esig = np.zeros(len(d), dtype=int)
    for dd, g in days:
        pc, av = prev_close.get(dd), avgvol.get(dd)
        if not pc or not av or pd.isna(pc) or pd.isna(av):
            continue
        gi = g.reset_index()                       # gi["index"] = position in df
        sqi = gi.index[gi["t"] >= sq]
        if len(sqi) == 0:
            continue
        sqi = sqi[0]
        cumv = gi["volume"].cumsum()
        frac = (np.arange(len(gi)) + 1) / 25.0
        for cp in checkpoints:
            idx = gi.index[gi["t"] == cp]
            if len(idx) == 0:
                continue
            i = idx[0]
            mv = (float(gi["close"].iloc[i]) - pc) / pc * 100
            rv = cumv.iloc[i] / (av * frac[i]) if av > 0 else 0
            hit = (mv >= move_min) if direction == "long" else (abs(mv) >= move_min)
            if hit and rv >= rvol_min:
                if i + 2 < sqi:                    # old script's room-to-trade guard
                    esig[gi["index"].iloc[i]] = 1 if mv > 0 else -1
                break                              # first checkpoint per day only
    return {"esig": esig, "sig": esig.copy()}
