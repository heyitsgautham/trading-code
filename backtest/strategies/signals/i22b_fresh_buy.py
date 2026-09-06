"""I22-b fresh-BUY momentum trigger (PREREG-I22 §4c — locked 2026-08-24).

Fires ONCE per symbol-day: the FIRST 15m CLOSED bar in the 10:00–14:30 IST
window whose close crosses day-open×(1+thr) (direction=up; mirrored at
day-open×(1−thr) for direction=down, the PUT diagnostic leg), AND bar vol
>= rv × median of the SAME time-of-day bar volume over the trailing 20
sessions. Day-open = that session's first 15m bar open. NO expiry filter —
every eligible trading day is in scope (§4c).

All inputs causal/closed-bar; entry itself is the engine's next-15m-open
option fill. Exit (next_open overnight vs EOD square-off diagnostic arm)
comes from the YAML.

params: direction ("up"|"down"), thr (fraction, e.g. 0.02), rv
"""
import numpy as np
import pandas as pd


def entries(df, params):
    thr = float(params["thr"])
    rv_min = float(params.get("rv", 1.5))
    up = params.get("direction", "up") == "up"

    d = df.copy()
    d["date"] = d["datetime"].dt.date
    d["tod"] = d["datetime"].dt.strftime("%H:%M")

    day_open = d.groupby("date")["open"].transform("first")
    d["_do"] = day_open

    sessions = {dd: k for k, dd in enumerate(sorted(d["date"].unique()))}
    d["_s"] = d["date"].map(sessions)
    piv = d.pivot_table(index="_s", columns="tod", values="volume", aggfunc="first")
    med = piv.rolling(20, min_periods=20).median().shift(1)   # trailing 20 sessions
    mm = med.stack()
    key = pd.MultiIndex.from_arrays([d["_s"].to_numpy(), d["tod"].to_numpy()])
    d["_mv"] = pd.Series(mm.reindex(key).to_numpy(), index=d.index)

    window = (d["tod"] >= "10:00") & (d["tod"] <= "14:30")
    move_ok = (d["close"] >= d["_do"] * (1.0 + thr)) if up \
        else (d["close"] <= d["_do"] * (1.0 - thr))
    vol_ok = d["volume"] >= rv_min * d["_mv"]

    cand = (window & move_ok & vol_ok & d["_mv"].notna() & d["_do"].notna())
    first_of_day = cand.groupby(d["date"]).cumsum() == 1
    fire = (cand & first_of_day).to_numpy()

    esig = np.zeros(len(d), dtype=int)
    esig[fire] = 1
    return {"esig": esig, "sig": esig.copy()}
