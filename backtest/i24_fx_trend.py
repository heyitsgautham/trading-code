"""I24 amendment families E (channel breakout with ATR trail) and G.

Moved out of i24_fx_bt.py unchanged; i24_fx_bt re-exports every name."""

import numpy as np
import pandas as pd

from i24_fx_core import (
    _agg,
    _event_trade,
    atr,
    sma,
)


def fam_E(data, chan=160, trail_k=2.5, atr_n=40):
    """4h Donchian breakout + ATR chandelier trail (Amendment #2 family E).
    Conservative intrabar order: SL vs bar low/high first (fill min/max with
    open), then trail advances. Both sides native; exit mix = 100% trail."""
    tr = []
    for pair, dd in data.items():
        f = _agg(dd["h"], "4h")
        c, hi, lo, op = (f[x].values for x in ("close", "high", "low", "open"))
        at = atr(f, atr_n).values
        hh = f["high"].shift(1).rolling(chan).max().values
        ll = f["low"].shift(1).rolling(chan).min().values
        n = len(c)
        st = 0
        entry = trail = hh0 = None
        for t in range(chan + 1, n):
            if st != 0:
                stop_hit = (lo[t] <= trail) if st == 1 else (hi[t] >= trail)
                if stop_hit:
                    fill = min(trail, op[t]) if st == 1 else max(trail, op[t])
                    tr.append(_event_trade(pair, st, f.index[t], entry, fill,
                                           "trail"))
                    st = 0
                else:
                    hh0 = max(hh0, hi[t]) if st == 1 else min(hh0, lo[t])
                    trail = (hh0 - trail_k * at[t]) if st == 1 \
                        else (hh0 + trail_k * at[t])
                continue
            if np.isnan(hh[t]):
                continue
            if c[t] > hh[t] and t + 1 < n:
                st, entry, hh0 = 1, op[t + 1], hi[t]
                trail = hi[t] - trail_k * at[t]
            elif c[t] < ll[t] and t + 1 < n:
                st, entry, hh0 = -1, op[t + 1], lo[t]
                trail = lo[t] + trail_k * at[t]
    return pd.DataFrame(tr)


def fam_G(data, use_filter):
    """Scale-free z-reversion (Amendment #2): 3d return vs 20d sigma, entry at
    +/-2 sigma against trend filter, exit back inside 1 sigma or 5 bars."""
    tr = []
    for pair, dd in data.items():
        f = dd["d"]
        o, c = f["open"].values, f["close"].values
        z = (f["close"].pct_change(3) / f["close"].pct_change().rolling(20).std()).values
        flt = sma(f["close"], 200).values if use_filter else None
        n = len(c)
        i = 210 if use_filter else 25
        while i < n - 6:
            long_ok = np.isfinite(z[i]) and z[i] <= -2 and \
                (flt is None or c[i] > flt[i])
            short_ok = np.isfinite(z[i]) and z[i] >= 2 and \
                (flt is None or c[i] < flt[i])
            if not (long_ok or short_ok):
                i += 1
                continue
            s = 1 if long_ok else -1
            epx = o[i + 1]
            xj, reason = None, None
            for j in range(i + 1, i + 6):
                back = z[j] >= -1 if s == 1 else z[j] <= 1
                if back:
                    xj, reason = j, "signal"
                    break
            if xj is None:
                xj, reason = i + 5, "time"
            if xj + 1 >= n:
                break
            tr.append(_event_trade(pair, s, f.index[xj + 1], epx,
                                   o[xj + 1], reason))
            i = xj + 1
    return pd.DataFrame(tr)
