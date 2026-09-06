"""I22-c index expiry-day momentum trigger (PREREG-I22 §4b — locked 2026-08-24).

Same machinery as i22a_expiry_momentum but INDEX-scale: fires on 15m CLOSED
bars in the 12:30–14:00 IST window ONLY on index-option expiry days for the
configured underlying+cycle (calendar cached at results/i22_index_expiries.csv,
built by scripts/i22_expiry_calendar.py --mode index from bhav_full IDO rows;
sym/cycle params select the leg).

  up:   close >= prev_daily_close * (1 + thr) AND bar vol >= rv * median
        of the SAME time-of-day bar volume over the trailing 20 sessions.
  down: mirrored at <= (1 - thr).
thr is fractional at index scale (e.g. 0.004 = 0.4% of prev close).

prev_daily_close is strictly the PRIOR session's last close (shift(1) on the
symbol's own session sequence — no lookahead; session_filter=true keeps the
frame to 09:15–15:25 so idx off-session prints never leak in). All inputs are
causal/closed-bar; entry itself is the engine's next-15m-open option fill.

invert_day_filter=true flips to NON-expiry days only (diagnostic mode).
params: direction ("up"|"down"), thr (fraction), rv, expiry_csv, sym,
        cycle, invert_day_filter (bool)
"""
import os

import numpy as np
import pandas as pd

_BACKTEST_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _expiry_dates(params):
    path = params.get("expiry_csv")
    if not path:
        raise ValueError("i22c_expiry_momentum needs expiry_csv param")
    if not os.path.isabs(path) and not os.path.exists(path):
        alt = os.path.join(_BACKTEST_DIR, path)
        if os.path.exists(alt):
            path = alt
    t = pd.read_csv(path, parse_dates=["date"])
    sym, cyc = params.get("sym"), params.get("cycle")
    if sym:
        t = t[t["sym"] == sym]
    if cyc:
        t = t[t["cycle"] == cyc]
    return set(t["date"].dt.date)


def entries(df, params):
    thr = float(params["thr"])
    rv_min = float(params.get("rv", 1.5))
    up = params.get("direction", "up") == "up"
    invert = bool(params.get("invert_day_filter", False))
    expiry_days = _expiry_dates(params)

    d = df.copy()
    d["date"] = d["datetime"].dt.date
    d["tod"] = d["datetime"].dt.strftime("%H:%M")

    daily_close = d.groupby("date")["close"].last().sort_index()
    prev_close = daily_close.shift(1)          # strictly prior session
    d["_pc"] = d["date"].map(prev_close)

    sessions = {dd: k for k, dd in enumerate(daily_close.index)}
    d["_s"] = d["date"].map(sessions)
    piv = d.pivot_table(index="_s", columns="tod", values="volume", aggfunc="first")
    med = piv.rolling(20, min_periods=20).median().shift(1)   # trailing 20 sessions
    mm = med.stack()
    key = pd.MultiIndex.from_arrays([d["_s"].to_numpy(), d["tod"].to_numpy()])
    d["_mv"] = pd.Series(mm.reindex(key).to_numpy(), index=d.index)

    on_day = d["date"].isin(expiry_days)
    if invert:
        on_day = ~on_day
    window = (d["tod"] >= "12:30") & (d["tod"] < "14:00")
    move_ok = (d["close"] >= d["_pc"] * (1.0 + thr)) if up \
        else (d["close"] <= d["_pc"] * (1.0 - thr))
    vol_ok = d["volume"] >= rv_min * d["_mv"]

    fire = (on_day & window & move_ok & vol_ok &
            d["_pc"].notna() & d["_mv"].notna()).to_numpy()

    esig = np.zeros(len(d), dtype=int)
    esig[fire] = 1
    return {"esig": esig, "sig": esig.copy()}
