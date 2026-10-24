"""I24 amendment families: rate-differential carry (CARRY), cross-sectional
momentum (XS) and the X family, plus the policy-rate table they share.

Moved out of i24_fx_bt.py unchanged; i24_fx_bt re-exports every name.
See docs/PREREG-I24-amend*.md."""

import math

import numpy as np
import pandas as pd

from i24_fx_core import (
    PAIRS,
    _event_trade,
    _ledger_and_segments,
)

# Monthly policy rates (%, month-end) 2022-01..2026-08. Exact through early 2025
# (author's knowledge), HELD FLAT beyond -- declared in PREREG-I24-amend3.md §1.
_RY = {  # policy rate % by year, month-ordered; 2026 = Jan..Aug (8 entries).
    # Public central-bank paths; exact to author's knowledge through early 2025,
    # HELD FLAT beyond -- declared approximation (PREREG-I24-amend3.md section 1).
    "USD": {2015:[.25]*11+[.50], 2016:[.50]*11+[.75],
            2017:[.75,.75,1.00,1.00,1.00,1.25,1.25,1.25,1.25,1.25,1.25,1.50],
            2018:[1.50,1.50,1.75,1.75,1.75,2.00,2.00,2.00,2.25,2.25,2.25,2.50],
            2019:[2.50]*7+[2.25,2.00]+[1.75]*3,
            2020:[1.75,1.75]+[0.25]*10, 2021:[0.25]*12,
            2022:[.25,.25,.50,.75,1.00,1.75,2.50,2.50,3.25,4.00,4.00,4.50],
            2023:[4.75,4.75,5.00,5.00,5.25,5.25,5.50,5.50,5.50,5.50,5.50,5.50],
            2024:[5.50]*10+[4.75,4.50], 2025:[4.50]*12, 2026:[4.50]*8},
    "EUR": {2015:[-.20]*11+[-.30], 2016:[-.30,-.30]+[-.40]*10,
            2017:[-.40]*12, 2018:[-.40]*12, 2019:[-.40]*8+[-.50]*4,
            2020:[-.50]*12, 2021:[-.50]*12,
            2022:[-.50]*6+[0.00,0.75,1.50,1.50,2.00,2.00],
            2023:[2.50,3.00,3.00,3.25,3.50,3.75,4.00,4.00,4.00,4.00,4.00,4.00],
            2024:[4.00,4.00,4.00,3.75,3.75,3.50,3.50,3.50,3.25,3.25,3.25,3.00],
            2025:[3.00]*12, 2026:[3.00]*8},
    "JPY": {2015:[0.05]*12, 2016:[0.05]+[-.10]*11,
            2017:[-.10]*12, 2018:[-.10]*12, 2019:[-.10]*12, 2020:[-.10]*12,
            2021:[-.10]*12, 2022:[-.10]*12, 2023:[-.10]*12,
            2024:[-.10,-.10,.10,.10,.10,.10,.25,.25,.25,.25,.25,.25],
            2025:[.50]*12, 2026:[.50]*8},
    "GBP": {2015:[.50]*12, 2016:[.50]*7+[.25]*5, 2017:[.25]*10+[.50]*2,
            2018:[.50]*7+[.75]*5, 2019:[.75]*12,
            2020:[.75,.75,.10]+[.10]*9, 2021:[.10]*11+[.25],
            2022:[.25,.50,.75,.75,1.00,1.25,1.75,1.75,2.25,2.25,3.00,3.50],
            2023:[4.00,4.25,4.25,4.50,4.50,5.00,5.00,5.25,5.25,5.25,5.25,5.25],
            2024:[5.25]*7+[5.00,5.00,5.00,4.75,4.75], 2025:[4.75]*12,
            2026:[4.75]*8},
    "CHF": {2015:[-.75]*12, 2016:[-.75]*12, 2017:[-.75]*12, 2018:[-.75]*12,
            2019:[-.75]*12, 2020:[-.75]*12, 2021:[-.75]*12,
            2022:[-.75]*5+[-.25]*3+[.50]*3+[1.00],
            2023:[1.00]*5+[1.75]*7,
            2024:[1.75,1.75,1.50,1.50,1.50,1.25,1.25,1.00,1.00,1.00,1.00,.50],
            2025:[.50,.50,.25,.25,.25]+[0.00]*7, 2026:[0.00]*8},
    "AUD": {2015:[2.50]+[2.25]*3+[2.00]*8, 2016:[2.00]*4+[1.75]*3+[1.50]*5,
            2017:[1.50]*12, 2018:[1.50]*12,
            2019:[1.50]*5+[1.25]+[1.00]*3+[0.75]*3,
            2020:[0.75]*2+[0.25]*8+[0.10]*2, 2021:[0.10]*12,
            2022:[.10]*4+[.35,.85,1.35,2.35,2.60,2.60,2.85,3.10],
            2023:[3.35,3.60,3.60,3.85,3.85,4.10]+[4.10]*6,
            2024:[4.35]*12, 2025:[4.35]+[4.10]*11, 2026:[4.10]*8},
    "CAD": {2015:[0.75]*12, 2016:[0.75]*6+[0.50]*6,
            2017:[0.50]*6+[0.75]*2+[1.00]*4, 2018:[1.00]*6+[1.50]*3+[1.75]*3,
            2019:[1.75]*12, 2020:[1.75,1.75]+[0.25]*10, 2021:[0.25]*12,
            2022:[0.25,0.25,0.50,1.00,1.00,1.50,2.50,2.50,3.25,3.25,3.75,4.25],
            2023:[4.50]*12,
            2024:[5.00]*5+[4.75,4.50,4.50,4.25,3.75,3.75,3.25],
            2025:[3.25,3.00]+[2.75]*10, 2026:[2.75]*8},
    "NZD": {2015:[3.50]*2+[3.25]*3+[3.00]+[2.75]*3+[2.50]*3,
            2016:[2.50]*2+[2.25]*5+[2.00]*3+[1.75]*2,
            2017:[1.75]*12, 2018:[1.75]*12, 2019:[1.75]*12,
            2020:[1.75,1.00]+[0.25]*10, 2021:[0.25]*9+[0.50,0.75,0.75],
            2022:[.75,1.00,1.00,1.50,2.00,2.00,2.50,3.00,3.00,3.50,4.25,4.25],
            2023:[4.25]*3+[4.50]*4+[4.75]*3+[4.25]*2,
            2024:[4.25,4.25,4.25,4.25]+[3.75,3.75,3.75,3.75,3.75,3.75,3.75]+[3.75],
            2025:[3.75]*12, 2026:[3.75]*8},
}


_R = {c: sum((v for y, v in ys.items()), []) for c, ys in _RY.items()}


def _rate(ccy, period):
    """Monthly policy rate for ccy at a pandas monthly Period."""
    i = (period.year - 2015) * 12 + (period.month - 1)
    arr = _R[ccy]
    return arr[max(0, min(i, len(arr) - 1))]


_PAIR_CCY = {p: (p[:3], p[3:]) for p in PAIRS}


def _carry_series(pair, d_idx):
    """Daily carry (annualized fraction) for pair, refreshed at month starts."""
    b, q = _PAIR_CCY[pair]
    per = pd.PeriodIndex(d_idx, freq="M")
    return pd.Series([(_rate(b, p) - _rate(q, p)) / 100 for p in per], index=d_idx)


def fam_CARRY(data, mode="sign", vol_gate=False, vol_scale=False):
    """Amendment #3/#4 carry books from policy-rate differentials (monthly
    refresh). mode 'sign': every pair held sign(carry). mode 'rank': long top-3
    carry pairs, short bottom-3. vol_gate: flat when bucket mean 20d ann sigma
    exceeds its trailing 252d 75th pct. vol_scale: scale = min(2, 0.10/bucket)."""
    car = {p: _carry_series(p, dd["d"].index) for p, dd in data.items()}
    cols, colsx, segs = {}, {}, []
    bucket = None
    if vol_gate or vol_scale:
        sigs = pd.DataFrame({p: dd["d"]["close"].pct_change().rolling(20).std()
                             * math.sqrt(252) for p, dd in data.items()})
        bucket = sigs.mean(axis=1)
    if mode == "sign":
        books = {}
        for pair, dd in data.items():
            books[pair] = np.sign(car[pair]).fillna(0.0)
    else:
        ref = data[next(iter(data))]["d"]
        months = list(ref.index.to_series()
                      .groupby(ref.index.to_period("M")).first()) \
            + [pd.Timestamp("2100-01-01")]
        books = {p: pd.Series(0.0, index=dd["d"].index) for p, dd in data.items()}
        for k, t0 in enumerate(months[:-1]):
            t1 = months[k + 1]
            cr = sorted(((car[p].loc[t0], p) for p in data), reverse=True)
            longs = {p for _, p in cr[:3]}
            shorts = {p for _, p in cr[-3:]}
            for p in data:
                dpi = data[p]["d"].index
                books[p].loc[(dpi >= t0) & (dpi < t1)] = \
                    1.0 if p in longs else (-1.0 if p in shorts else 0.0)
    for pair, dd in data.items():
        pos = books[pair]
        if vol_gate:
            gate = bucket <= bucket.rolling(252).quantile(0.75)
            pos = pos.where(gate.reindex(pos.index).fillna(False), 0.0)
        if vol_scale:
            scale = (0.10 / bucket).clip(upper=2.0)
            pos = pos * scale.reindex(pos.index).fillna(1.0)
        nd, ns, sg = _ledger_and_segments(pair, dd["d"], pos)
        cols[pair], colsx[pair], _ = nd, ns, segs.append(sg)
    return (pd.concat(segs) if segs else pd.DataFrame()), \
        pd.DataFrame(cols).mean(axis=1), pd.DataFrame(colsx).mean(axis=1)


def fam_XS(data, L):
    """Cross-sectional FX momentum (Amendment #6): monthly rank by trailing L-day
    return; long top-3 / short bottom-3 / flat middle 4."""
    mom = {p: dd["d"]["close"].pct_change(L) for p, dd in data.items()}
    ref = data[next(iter(data))]["d"]
    months = list(ref.index.to_series().groupby(ref.index.to_period("M")).first()) \
        + [pd.Timestamp("2100-01-01")]
    books = {p: pd.Series(0.0, index=dd["d"].index) for p, dd in data.items()}
    cols, colsx, segs = {}, {}, []
    for k, t0 in enumerate(months[:-1]):
        t1 = months[k + 1]
        ci = ref.index.get_loc(t0)
        if ci < L:
            continue
        cr = sorted(((mom[p].iloc[ci], p) for p in data if
                     np.isfinite(mom[p].iloc[ci])), reverse=True)
        if len(cr) < 6:
            continue
        longs = {p for _, p in cr[:3]}
        shorts = {p for _, p in cr[-3:]}
        for p in data:
            dpi = data[p]["d"].index
            books[p].loc[(dpi >= t0) & (dpi < t1)] = \
                1.0 if p in longs else (-1.0 if p in shorts else 0.0)
    for pair, dd in data.items():
        nd, ns, sg = _ledger_and_segments(pair, dd["d"], books[pair])
        cols[pair], colsx[pair], _ = nd, ns, segs.append(sg)
    return (pd.concat(segs) if segs else pd.DataFrame()), \
        pd.DataFrame(cols).mean(axis=1), pd.DataFrame(colsx).mean(axis=1)


def fam_X(data, sig=2.0):
    """Cross-sectional USD-shock fade: broad USD move >= 2 sigma of the bucket
    mean fades across all 7 USD pairs next day (Amendment #3 X1)."""
    sgn = {p: (1.0 if p.startswith("USD") else -1.0)
           for p in PAIRS if p.startswith("USD") or p.endswith("USD")}
    rets = pd.DataFrame({p: dd["d"]["close"].pct_change() * sgn[p]
                         for p, dd in data.items() if p in sgn})
    m = rets.mean(axis=1)
    z = m / m.rolling(60).std()
    tr = []
    idx = z.index
    zvals = z.values
    for pair, dd in data.items():
        d = dd["d"]
        o, c = d["open"].values, d["close"].values
        for t in range(61, len(idx) - 1):
            zv = zvals[t]
            if not np.isfinite(zv) or abs(zv) < sig:
                continue
            s = -float(np.sign(zv))          # fade the broad USD move
            ti = d.index.get_indexer([idx[t + 1]])[0]
            if ti < 0:
                continue
            tr.append(_event_trade(pair, s, d.index[ti], o[ti], c[ti], "time"))
    return pd.DataFrame(tr)


AMEND3_CELLS = {
    "CARRY1": lambda d: fam_CARRY(d, "rank"),
    "CARRY2": lambda d: fam_CARRY(d, "sign"),
    "X1": lambda d: fam_X(d),
}


AMEND3_FAM = {"CARRY1": "K", "CARRY2": "K", "X1": "X"}


# Amendment #4 grid (docs/PREREG-I24-amend4.md) -- locked 2026-08-24.
AMEND4_CELLS = {
    "K3": lambda d: fam_CARRY(d, "sign", vol_gate=True),
    "K4": lambda d: fam_CARRY(d, "rank", vol_scale=True),
}


AMEND4_FAM = {"K3": "K", "K4": "K"}
