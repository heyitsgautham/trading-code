"""Supertrend BUY-flip signal — EXACT port of st_overnight_bt.py's flip
detection + arm gates (window / volume checked on the FLIP bar).

params: length=10, mult=3.0, src="hl2",
        window=null | ["10:00","14:30"]   (flip-bar time gate)
        vol_mult=null | 1.5               (flip-bar volume vs 20-bar avg)
        vol_len=20
        adx_thr=null | 20 | 25            (ADX(14) at the flip bar, st_clean_bt
                                           formula — the "cleaning" gate)
        confirm_bars=0 | 2 | 3            (flip must persist N bars; esig moves
                                           to the confirmation bar, st_clean
                                           flip-to-flip convention)
Warmup masking (first 3*length bars) is the config's job: warmup: {bars: 30}.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2].parent / "alert-system"))
from indicators import supertrend  # noqa: E402


def _wilder(s, n):
    return s.ewm(alpha=1.0 / n, adjust=False).mean()


def adx_stclean(df, n=14):
    """EXACT port of st_clean_bt.py adx() (differs subtly from
    alert-system indicators.adx in zero handling — keep the study's math)."""
    h, l, c = df["high"], df["low"], df["close"]
    up, dn = h.diff(), -l.diff()
    plus_dm = np.where((up > dn) & (up > 0), up, 0.0)
    minus_dm = np.where((dn > up) & (dn > 0), dn, 0.0)
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    atr = _wilder(tr, n)
    pdi = 100 * _wilder(pd.Series(plus_dm, index=df.index), n) / atr
    mdi = 100 * _wilder(pd.Series(minus_dm, index=df.index), n) / atr
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return _wilder(dx.fillna(0), n)


def entries(df, params):
    length = int(params.get("length", 10))
    mult = float(params.get("mult", 3.0))
    src = params.get("src", "hl2")
    _st, direction = supertrend(df, length, mult, src)
    d = direction.to_numpy()
    n = len(df)

    flip = np.zeros(n, dtype=bool)
    flip[1:] = (d[1:] == -1) & (d[:-1] == 1)      # BUY flip only (long-only board)
    ok = flip

    w = params.get("window")
    if w:
        t0, t1 = pd.Timestamp(w[0]).time(), pd.Timestamp(w[1]).time()
        t = df["datetime"].dt.time.to_numpy()
        ok = ok & np.array([t0 <= x <= t1 for x in t])

    vm = params.get("vol_mult")
    if vm:
        vol = df["volume"].to_numpy(dtype=float)
        vol_avg = df["volume"].rolling(int(params.get("vol_len", 20))).mean().shift(1).to_numpy()
        ok = ok & ~np.isnan(vol_avg) & (vol >= vm * vol_avg)

    thr = params.get("adx_thr")
    if thr is not None:
        ok = ok & (adx_stclean(df).to_numpy() >= float(thr))

    wb = int(params.get("warmup_bars", 0))
    if wb:                     # st_clean_bt convention: the FLIP bar must be
        ok[:wb] = False        # past warmup (confirm may push entry later)

    cf = int(params.get("confirm_bars", 0))
    if cf:
        # entry moves to the confirmation bar; flip must persist through it
        esig = np.zeros(n, dtype=int)
        for i in np.flatnonzero(ok):
            ei = i + cf
            if ei < n and all(d[j] == -1 for j in range(i, ei + 1)):
                esig[ei] = 1
    else:
        esig = np.where(ok, 1, 0)
    return {"esig": esig, "sig": np.where(d == -1, 1, -1)}
