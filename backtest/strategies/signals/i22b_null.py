"""I22-b random-entry NULL (PREREG-I22 §4c/§5 audit-a — IS-only).

Same eligible slots as i22b_fresh_buy (first 15m CLOSED bar in 10:00–14:30 IST
whose close crosses day-open×(1+thr) [mirrored down leg] AND bar vol >= rv ×
same-time-of-day trailing-20-session median) but only a deterministic seeded
subset of eligible symbol-day slots fires: numpy default_rng(seed=7) draws one
uniform per bar; a slot fires iff the draw AT ITS FIRST-CANDIDATE BAR is <
fire_frac. Selected slots therefore enter on exactly the bar the real signal
would have — only the slot count is thinned. Exits come from the YAML
(next_open overnight), identical to the real cell.

params: direction ("up"|"down"), thr, rv, seed=7, fire_frac=0.15
"""
import numpy as np
import pandas as pd


def entries(df, params):
    thr = float(params["thr"])
    rv_min = float(params.get("rv", 1.5))
    up = params.get("direction", "up") == "up"
    seed = int(params.get("seed", 7))
    frac = float(params.get("fire_frac", 0.15))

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

    rng = np.random.default_rng(seed)
    u = rng.random(len(d))
    fire = (cand & first_of_day & (u < frac)).to_numpy()

    esig = np.zeros(len(d), dtype=int)
    esig[fire] = 1
    return {"esig": esig, "sig": esig.copy()}
