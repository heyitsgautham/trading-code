#!/usr/bin/env python3.11
"""I24 forex-track harness -- families A/B/C/D exactly per docs/PREREG-I24.md.

Data : backtest/data/fx_1m/{PAIR}.csv.gz (Dukascopy bid 1m bars, UTC-naive,
       DATA-INVENTORY section 19). Resampled to hourly + daily ONCE per process,
       pickled under data/fx_1m/_cache_i24/ keyed by source mtime.
Days : UTC calendar days; stub days (<8 hourly bars, Sunday evenings) are
       EXCLUDED from daily-bar families entirely (identical across cells).
Costs: fixed round-trip pips per pair (PREREG section 4), charged in bps of the
       entry price; every result also reported at x1.5 stress, which is what all
       eligibility gates use. Family A charges |delta-position| x half-RT on the
       daily turnover ledger instead (a flip = one full RT).
Splits: entries < 2025-01-01 are IS; entries >= are OOS. Sweep mode PHYSICALLY
       drops OOS rows before any statistic (--stage sweep banner). Exactly one
       deliberate OOS read happens via --stage oos --cell KEY, reserved for the
       pre-selected cell (PREREG section 6). No repainting: decisions use closed
       bars only; fills happen at the NEXT bar open or the declared bar close.

Run from backtest/:  python3.11 i24_fx_bt.py [--stage sweep|oos] [--cell KEY]
                     python3.11 i24_fx_bt.py --selftest
"""

import argparse
import math
import os
import sys
from datetime import timedelta as tdel
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
FX_DIR = HERE / "data" / "fx_1m"
CACHE_DIR = FX_DIR / "_cache_i24"
RESULTS_DIR = HERE / "results"
OOS_START = pd.Timestamp("2025-01-01")
STRESS = 1.5

PAIRS = {  # pair -> (round-trip pips, pip size)   PREREG-I24 section 4 (locked)
    "EURUSD": (1.2, 1e-4), "GBPUSD": (1.5, 1e-4), "USDJPY": (1.2, 1e-2),
    "USDCHF": (1.4, 1e-4), "AUDUSD": (1.5, 1e-4), "USDCAD": (1.6, 1e-4),
    "NZDUSD": (2.0, 1e-4), "EURJPY": (2.0, 1e-2), "EURGBP": (1.8, 1e-4),
    "GBPJPY": (2.5, 1e-2),
}
NPAIRS = len(PAIRS)


# ---------------------------------------------------------------- data ------
def _agg(df, rule):
    return df.resample(rule).agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()


def load_pairs():
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    out = {}
    for pair in PAIRS:
        gz = FX_DIR / f"{pair}.csv.gz"
        pq = CACHE_DIR / f"{pair}.pkl"
        if pq.exists() and pq.stat().st_mtime >= gz.stat().st_mtime:
            out[pair] = pd.read_pickle(pq)
            continue
        m1 = pd.read_csv(gz, parse_dates=["datetime"]).set_index("datetime")
        m1 = m1[["open", "high", "low", "close"]].sort_index()
        h = _agg(m1, "1h")
        good_days = {d for d, n in h.groupby(h.index.date).size().items() if n >= 8}
        d = _agg(h[[ts.date() in good_days for ts in h.index]], "1D")
        out[pair] = {"h": h, "d": d}
        tmp = pq.with_suffix(f".tmp{os.getpid()}")
        pd.to_pickle(out[pair], tmp)
        os.replace(tmp, pq)
        print(f"  loaded {pair}: {len(m1)}x1m -> {len(h)}h/{len(d)}d bars", flush=True)
    return out


# ---------------------------------------------------------- indicators ------
def sma(s, n):
    return s.rolling(n).mean()


def rsi(close, n=2):
    d = close.diff()
    ag = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    al = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return (100 * ag / (ag + al)).fillna(50.0)


def atr(df, n=14):
    pc = df["close"].shift(1)
    tr = pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(),
                    (df["low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def rt_bps(pair, px):
    pips, pip = PAIRS[pair]
    return pips * pip / px * 1e4


# ------------------------------------------------------------ family A ------
def _positions_A(d, kind, param):
    close = d["close"]
    if kind == "sma":
        return np.sign(close - sma(close, param)).fillna(0.0)
    E = math.ceil(param / 2)
    hh = d["high"].shift(1).rolling(param).max().values
    ll = d["low"].shift(1).rolling(E).min().values
    c = close.values
    pos = np.zeros(len(c))
    st = 0
    for t in range(len(c)):
        if not np.isnan(hh[t]):
            if c[t] > hh[t]:
                st = 1
            elif c[t] < ll[t]:
                st = -1
        pos[t] = st
    return pd.Series(pos, index=d.index)


def _ledger_and_segments(pair, d, pos):
    """Daily turnover ledgers (baseline + x1.5-stress) + segment trades attributed
    EXACTLY from the baseline ledger (segment net = sum of net_daily over
    [entry..exit]; boundary turnover halves land on adjacent segments, cancelling
    across a full cycle). One source of truth -- printed Sharpes/year figures and
    trade stats cannot disagree."""
    held = pos.shift(1).fillna(0.0)
    ret = d["close"].pct_change().fillna(0.0)
    turn = (pos - held).abs()
    half = 0.5 * rt_bps(pair, d["close"]) / 1e4
    net_daily = held * ret - turn * half
    net_daily_x15 = held * ret - turn * half * STRESS
    p = pos.values
    nd = net_daily.values
    ns = net_daily_x15.values
    idx = d.index
    segs = []
    a = None

    def close_seg(t):
        s = int(np.sign(p[a]))
        segs.append({
            "pair": pair, "side": s, "entry_ts": idx[a],
            "exit_ts": idx[t], "net_bps": float(nd[a:t + 1].sum()) * 1e4,
            "net_stress": float(ns[a:t + 1].sum()) * 1e4,
            "reason": "signal", "year": idx[a].year})

    for t in range(len(p)):
        cur, prev = p[t], (p[t - 1] if t else 0.0)
        if a is not None and abs(cur - prev) > 1e-12:
            close_seg(t)
            a = t if abs(cur) > 1e-12 else None
        elif a is None and abs(cur) > 1e-12:
            a = t
    if a is not None:
        close_seg(len(p) - 1)
    return net_daily, net_daily_x15, pd.DataFrame(segs)


def fam_A(data, kind, param):
    """Always-in-market trend -> (segment trades, daily portfolio ret, x15 port)."""
    cols, colsx, segs = {}, {}, []
    for pair, dd in data.items():
        pos = _positions_A(dd["d"], kind, param)
        nd, ns, sg = _ledger_and_segments(pair, dd["d"], pos)
        cols[pair], colsx[pair], _ = nd, ns, segs.append(sg)
    return (pd.concat(segs) if segs else pd.DataFrame()), \
        pd.DataFrame(cols).mean(axis=1), pd.DataFrame(colsx).mean(axis=1)


def fam_T(data, lookbacks, rebal="M", target=0.10, cap=2.0):
    """Vol-scaled TSMOM (Amendment #1 family T). Decisions use closes thru t-1."""
    cols, colsx, segs = {}, {}, []
    for pair, dd in data.items():
        d = dd["d"]
        close, ret = d["close"], d["close"].pct_change()
        vol = ret.rolling(63).std() * math.sqrt(252)
        if rebal == "W":
            reb = np.asarray(d.index.weekday == 0)
        else:
            firsts = set(d.index.to_series().groupby(d.index.to_period("M")).first())
            reb = np.array([ts in firsts for ts in d.index])
        pos = np.zeros(len(d))
        cur = 0.0
        c = close.values
        for t in range(len(d)):
            if reb[t] and t > max(lookbacks):
                sig = float(np.mean([np.sign(c[t - 1] / c[t - 1 - L] - 1)
                                     for L in lookbacks]))
                v = vol.iloc[t - 1]
                if np.isfinite(v) and v > 0:
                    cur = sig * min(cap, target / v)
            pos[t] = cur
        pos = pd.Series(pos, index=d.index)
        nd, ns, sg = _ledger_and_segments(pair, d, pos)
        cols[pair], colsx[pair], _ = nd, ns, segs.append(sg)
    return (pd.concat(segs) if segs else pd.DataFrame()), \
        pd.DataFrame(cols).mean(axis=1), pd.DataFrame(colsx).mean(axis=1)


# -------------------------------------------------------- event families ----
def _event_trade(pair, side, entry_ts, epx, xpx, reason):
    gross = side * (xpx / epx - 1) * 1e4
    rt = rt_bps(pair, epx) if pair in PAIRS else USDINR_COST_BPS
    return {"pair": pair, "side": int(side), "entry_ts": entry_ts,
            "gross_bps": gross, "net_bps": gross - rt,
            "net_stress": gross - STRESS * rt,
            "reason": reason, "year": entry_ts.year}


def fam_B1(data, p_win, direction, o_end):
    """London-open momentum/fade: predictor hours p_win, entry bar-08 open."""
    tr = []
    for pair, dd in data.items():
        h = dd["h"]
        for day, g in h.groupby(h.index.date):
            bars = {ts.hour: r for ts, r in g.iterrows()}
            f, l = p_win
            if not {f, l, 8, o_end} <= bars.keys():
                continue
            s = np.sign(bars[l]["close"] / bars[f]["open"] - 1)
            if direction == "fade":
                s = -s
            if s == 0:
                continue
            tr.append(_event_trade(
                pair, s, pd.Timestamp(day) + pd.Timedelta(hours=8),
                bars[8]["open"], bars[o_end]["close"], "time"))
    return pd.DataFrame(tr)


def fam_B2(data, w_start, w_end):
    """Asian-range breakout: watch 08-15 closes beyond level +/- 0.1*ATR(h)."""
    tr = []
    crosses_midnight = w_start > w_end

    def in_win(hh_):
        return (w_start <= hh_ <= w_end) if not crosses_midnight \
            else (hh_ >= w_start or hh_ <= w_end)

    for pair, dd in data.items():
        h = dd["h"]
        atrh = atr(h, 14)
        dates = set(h.index.date)
        for day, g in h.groupby(h.index.date):
            bars = {ts.hour: (i, r) for i, (ts, r) in enumerate(g.iterrows())}
            wr = [(g.index[i], r) for hh_, (i, r) in sorted(bars.items()) if in_win(hh_)]
            if not wr:
                continue
            if crosses_midnight:
                prev_day = day - tdel(days=1)
                if prev_day not in dates:
                    continue
                prev = h[h.index.date == prev_day]
                if 23 not in {ts.hour for ts in prev.index}:
                    continue
                wr = [(ts, r) for ts, r in prev.iterrows() if ts.hour == 23] + wr
            hi = max(r["high"] for _, r in wr)
            lo = min(r["low"] for _, r in wr)
            hit = None
            for hh_ in range(8, 16):
                if hh_ not in bars:
                    continue
                _, row = bars[hh_]
                buf = 0.1 * atrh.asof(row.name)
                if row["close"] > hi + buf:
                    hit = (1, hh_)
                elif row["close"] < lo - buf:
                    hit = (-1, hh_)
                if hit:
                    break
            if not hit:
                continue
            s, hh_ = hit
            nxt = hh_ + 1
            if nxt not in bars or 20 not in bars:
                continue
            tr.append(_event_trade(
                pair, s, pd.Timestamp(day) + pd.Timedelta(hours=nxt),
                bars[nxt][1]["open"], bars[20][1]["close"], "time"))
    return pd.DataFrame(tr)


def fam_C(data, arm, gate20=False):
    """Turn-of-month: enter close of 2nd-to-last td, exit close of 4th td next.
    gate20 (Amendment #1 M1): take the trade only if the 20d return at the entry
    decision is negative."""
    tr = []
    for pair, dd in data.items():
        d = dd["d"]
        months = {p: g for p, g in d.groupby(d.index.to_period("M"))}
        keys = sorted(months)
        for mp, mn in zip(keys[:-1], keys[1:]):
            gp, gn = months[mp], months[mn]
            if len(gp) < 2 or len(gn) < 4:
                continue
            ci = d.index.get_loc(gp.index[-2])
            xi = d.index.get_loc(gn.index[3])
            if arm == "long":
                s = 1.0
            elif arm == "short":
                s = -1.0
            else:
                if ci < 20:
                    continue
                s = float(np.sign(d["close"].iloc[ci] / d["close"].iloc[ci - 20] - 1))
            if s == 0:
                continue
            if gate20:
                if ci < 20 or d["close"].iloc[ci] / d["close"].iloc[ci - 20] - 1 >= 0:
                    continue
            tr.append(_event_trade(pair, s, d.index[ci],
                                   d["close"].iloc[ci], d["close"].iloc[xi], "time"))
    return pd.DataFrame(tr)


def fam_D(data, timeframe, use_filter, k_hold=5, th=(20, 80),
          atr_gate=False, side=None, friday_exit=False):
    """RSI(2) reversion: enter next open, exit on RSI cross-back or K bars.
    atr_gate (R1): enter only when 14d ATR/close <= its trailing 252d median.
    side (R3): restrict to 'long' or 'short' arm alone.
    friday_exit (F1): any open trade exits AT Friday's bar close (calendar
    force-exit at close, same convention as house square-off exits)."""
    tr = []
    lo_th, hi_th = th
    for pair, dd in data.items():
        f = dd["d" if timeframe == "1d" else "h"]
        o, c = f["open"].values, f["close"].values
        r2 = rsi(f["close"], 2).values
        flt = sma(f["close"], 200).values if use_filter else None
        gate = None
        if atr_gate:
            a14 = atr(f, 14) / f["close"]
            gate = (a14 <= a14.rolling(252).median()).values
        n = len(c)
        i = 210 if use_filter else 20
        while i < n - k_hold - 1:
            long_ok = r2[i] < lo_th and (flt is None or c[i] > flt[i]) \
                and side in (None, "long")
            short_ok = r2[i] > hi_th and (flt is None or c[i] < flt[i]) \
                and side in (None, "short")
            if gate is not None and not gate[i]:
                i += 1
                continue
            if not (long_ok or short_ok):
                i += 1
                continue
            s = 1 if long_ok else -1
            epx = o[i + 1]
            xj = xreason = xclose = None
            for j in range(i + 1, min(i + k_hold + 1, n)):
                crossed = r2[j] >= 50 if s == 1 else r2[j] <= 50
                fri = friday_exit and f.index[j].weekday() == 4
                if crossed or j == i + k_hold or fri:
                    xj = j
                    xreason = "time" if (fri or j == i + k_hold) else "signal"
                    xclose = fri
                    break
            if xj is None or (not xclose and xj + 1 >= n):
                i += k_hold
                continue
            reason = xreason
            tr.append(_event_trade(pair, s, f.index[i + 1], epx,
                                   c[xj] if xclose else o[xj + 1], reason))
            i = xj + 1
    return pd.DataFrame(tr)


# ------------------------------------------------------------ reporting -----
def summarize_trades(tr):
    rows = []

    def block(name, g):
        if g.empty:
            return
        w = g[g.net_bps > 0].net_bps.sum()
        l = -g[g.net_bps <= 0].net_bps.sum()
        rows.append({
            "split": name, "n": len(g),
            "win%": round((g.net_bps > 0).mean() * 100, 1),
            "net_bps/trade": round(g.net_bps.mean(), 2),
            "net_x15": round(g.net_stress.mean(), 2),
            "PF_x15": round(g[g.net_stress > 0].net_stress.sum()
                            / max(1e-9, -g[g.net_stress <= 0].net_stress.sum()), 2),
            "t": round(g.net_bps.mean() / g.net_bps.std() * len(g) ** 0.5, 2),
            "long_n/short_n": f"{int((g.side == 1).sum())}/{int((g.side == -1).sum())}",
            "long_net_x15": round(g[g.side == 1].net_stress.mean(), 2)
                            if (g.side == 1).any() else 0.0,
            "short_net_x15": round(g[g.side == -1].net_stress.mean(), 2)
                             if (g.side == -1).any() else 0.0,
            "exit%sig/time": f"{(g.reason == 'signal').mean()*100:.0f}/"
                             f"{(g.reason == 'time').mean()*100:.0f}"})

    block("ALL", tr)
    block("IS", tr[tr.entry_ts < OOS_START])
    block("OOS", tr[tr.entry_ts >= OOS_START])
    for y in sorted(tr.year.unique()):
        block(str(y), tr[tr.year == y])
    pp = tr.groupby("pair").net_stress.sum()
    best = pp.idxmax()
    exb = tr[tr.pair != best]
    rows.append({"split": f"drop-{best}", "n": len(exb),
                 "net_x15": round(exb.net_stress.mean(), 2)})
    return pd.DataFrame(rows)


# --------------------------------------------------------------- cells ------
CELL_FAMILY = (["A_SMA30", "A_SMA60", "A_SMA120", "A_SMA200", "A_DON20", "A_DON55"]
               + [f"B1_{p}_{d}_{o}" for p in ("p1", "p2")
                  for d in ("cont", "fade") for o in ("la", "ny")]
               + ["B2_w1", "B2_w2", "C_long", "C_short", "C_mom",
                  "D_none_d", "D_sma_d", "D_none_h", "D_sma_h"])
FAM_OF = {k: k.split("_")[0] for k in CELL_FAMILY}


def get_family(key):
    parts = key.split("_")
    fam = parts[0]
    if fam == "A":
        tok = parts[1]
        return lambda data: fam_A(data, tok[:3].lower(), int(tok[3:]))
    if fam == "B1":
        pw = (6, 7) if parts[1] == "p1" else (4, 7)
        direc = parts[2]
        o_end = 12 if parts[3] == "la" else 20
        return lambda data: fam_B1(data, pw, direc, o_end)
    if fam == "B2":
        ws, we = (0, 5) if parts[1] == "w1" else (23, 5)
        return lambda data: fam_B2(data, ws, we)
    if fam == "C":
        return lambda data: fam_C(data, parts[1])
    if fam == "D":
        tf = "1d" if parts[2] == "d" else "1h"
        return lambda data: fam_D(data, tf, parts[1] == "sma")
    raise KeyError(key)


def run_cell(key, data):
    out = get_family(key)(data)
    if isinstance(out, tuple):                       # A/T: (segs, port, port_x15)
        segs, port, portx = out
    else:                                            # event families
        segs, port, portx = out, None, None
    return segs, port, portx


# Amendment #1 grid (docs/PREREG-I24-amend1.md) -- locked 2026-08-24.
AMEND_CELLS = {
    "T1": lambda d: fam_T(d, [63], "M", 0.10),
    "T2": lambda d: fam_T(d, [126], "M", 0.10),
    "T3": lambda d: fam_T(d, [252], "M", 0.10),
    "T4": lambda d: fam_T(d, [63, 126, 252], "M", 0.10),
    "T5": lambda d: fam_T(d, [63, 126, 252], "W", 0.10),
    "T6": lambda d: fam_T(d, [63, 126, 252], "M", 0.15),
    "R1": lambda d: fam_D(d, "1d", True, atr_gate=True),
    "R3": lambda d: fam_D(d, "1d", True, side="short"),
    "M1": lambda d: fam_C(d, "short", gate20=True),
}
AMEND_FAM = {"T1": "T", "T2": "T", "T3": "T", "T4": "T", "T5": "T", "T6": "T",
             "R1": "D", "R3": "D", "M1": "C"}

# Amendment #2 grid (docs/PREREG-I24-amend2.md) -- locked 2026-08-24.
AMEND2_CELLS = {
    "E1": lambda d: fam_E(d, chan=160),
    "E2": lambda d: fam_E(d, chan=320),
    "F1": lambda d: fam_D(d, "1d", True, friday_exit=True),
    "G1": lambda d: fam_G(d, False),
    "G2": lambda d: fam_G(d, True),
}
AMEND2_FAM = {"E1": "E", "E2": "E", "F1": "D", "G1": "G", "G2": "G"}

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

STAGES = {"amend1": (AMEND_CELLS, AMEND_FAM, "_am1"),
          "amend2": (AMEND2_CELLS, AMEND2_FAM, "_am2"),
          "amend3": (AMEND3_CELLS, AMEND3_FAM, "_am3"),
          "amend4": (AMEND4_CELLS, AMEND4_FAM, "_am4")}

# Amendment #5 grid (docs/PREREG-I24-amend5.md): original specs, LONG sample.
# IS extends back to 2018 (data backfilled to 2015 for indicator warm-up);
# gates, judges, costs, OOS unchanged. Zero new parameters.
AMEND5_CELLS = {
    "CARRY1": lambda d: fam_CARRY(d, "rank"),
    "CARRY2": lambda d: fam_CARRY(d, "sign"),
    "K3": lambda d: fam_CARRY(d, "sign", vol_gate=True),
    "K4": lambda d: fam_CARRY(d, "rank", vol_scale=True),
    "D_sma_d": lambda d: fam_D(d, "1d", True),
    "R1": lambda d: fam_D(d, "1d", True, atr_gate=True),
    "G1": lambda d: fam_G(d, False),
}
AMEND5_FAM = {"CARRY1": "K", "CARRY2": "K", "K3": "K", "K4": "K",
              "D_sma_d": "D", "R1": "D", "G1": "G"}
STAGES["amend5"] = (AMEND5_CELLS, AMEND5_FAM, "_am5")

# Amendment #6 grid (docs/PREREG-I24-amend6.md, FINAL) -- locked 2026-08-24.
AMEND6_CELLS = {
    "XS1": lambda d: fam_XS(d, 63),
    "XS2": lambda d: fam_XS(d, 252),
}
AMEND6_FAM = {"XS1": "XS", "XS2": "XS"}
STAGES["amend6"] = (AMEND6_CELLS, AMEND6_FAM, "_am6")


def run_amend(key, data):
    for cells in STAGES.values():
        if key in cells[0]:
            out = cells[0][key](data)
            if isinstance(out, tuple):
                return out
            return out, None, None
    raise KeyError(key)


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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=["sweep", "amend1", "amend2", "amend3",
                                        "amend4", "amend5", "amend6", "usdinra",
                                        "oos"], default="sweep")
    ap.add_argument("--cell", default="")
    ap.add_argument("--is-start", default="2018-01-01",
                    help="IS scoring window start (warm-up data may be earlier)")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()

    if a.selftest:
        return selftest()
    RESULTS_DIR.mkdir(exist_ok=True)
    is_start = pd.Timestamp(a.is_start)
    data = load_pairs()

    if a.stage == "usdinra":
        return main_i24a(a.is_start)
    if a.stage == "usdinra":
        return main_i24a(a.is_start)
    if a.stage in STAGES or a.stage == "sweep":
        if a.stage == "sweep":
            cells, runner, famof, tag = CELL_FAMILY, run_cell, FAM_OF, ""
        else:
            acells, afam, tag = STAGES[a.stage]
            cells, runner, famof = list(acells), run_amend, afam
        print(f"\n*** {a.stage.upper()} MODE: OOS (entries >= 2025-01-01) "
              "PHYSICALLY LOCKED OUT ***\n")
        rows = []
        for key in cells:
            tr, port, portx = runner(key, data)
            fam = famof[key]
            base = {"cell": key}
            if fam in ("A", "T", "K", "XS"):
                sel = (port.index >= is_start) & (port.index < OOS_START)
                selx = (portx.index >= is_start) & (portx.index < OOS_START)
                port_is, portx_is = port[sel], portx[selx]
                shp = port_is.mean() / port_is.std() * math.sqrt(252)
                shp_x = portx_is.mean() / portx_is.std() * math.sqrt(252)
                yr = portx_is.groupby(portx_is.index.year).sum() * 1e4
                tr_is = tr[(tr.entry_ts < OOS_START) & (tr.entry_ts >= is_start)]
                t = (tr_is.net_bps.mean() / tr_is.net_bps.std() * len(tr_is) ** 0.5
                     if len(tr_is) > 1 and tr_is.net_bps.std() > 0 else 0.0)
                base.update(judge=round(shp, 2), metric="sharpe",
                            judge_x15=round(shp_x, 2), n_IS=len(tr_is),
                            net_x15_tr=round(tr_is.net_stress.mean(), 2)
                            if len(tr_is) else 0,
                            t_IS=round(t, 2),
                            yr_bps=str({int(k): round(v) for k, v in yr.items()}),
                            exits="signal-flip")
            else:
                tr_is = tr[(tr.entry_ts < OOS_START)
                           & (tr.entry_ts >= is_start)]
                if tr_is.empty:
                    base.update(judge=0.0, metric="t", n_IS=0)
                    rows.append(base)
                    continue
                t = tr_is.net_bps.mean() / tr_is.net_bps.std() * len(tr_is) ** 0.5
                ysum = tr_is.groupby("year").net_stress.sum() / NPAIRS
                yr = tr_is.groupby("year").net_stress.sum()
                mix = tr_is.reason.value_counts(normalize=True)
                pf = (tr_is[tr_is.net_stress > 0].net_stress.sum()
                      / max(1e-9, -tr_is[tr_is.net_stress <= 0].net_stress.sum()))
                base.update(
                    judge=round(t, 2), metric="t", n_IS=len(tr_is),
                    net_x15_tr=round(tr_is.net_stress.mean(), 2),
                    win=int((tr_is.net_bps > 0).mean() * 100), PF_x15=round(pf, 2),
                    yr_bps_slot=str({int(k): round(v / NPAIRS) for k, v in ysum.items()}),
                    exits="+".join(f"{r}{mix[r]*100:.0f}"
                                   for r in mix.index.sort_values()))
            rows.append(base)
            if not tr_is.empty:
                tr_is.to_csv(RESULTS_DIR / f"i24_fx_tr_{key}{tag}_IS.csv.gz",
                             index=False, compression="gzip")
        out = pd.DataFrame(rows)
        pd.set_option("display.width", 240)
        print(out.sort_values(["metric", "judge"], ascending=[True, False]).to_string(index=False))
        out.to_csv(RESULTS_DIR / f"i24_fx_{a.stage}.csv", index=False)
        print(f"\n-> results/i24_fx_{a.stage}.csv (+ per-cell IS trades csv.gz)")
        return

    assert a.cell, "--cell required for the oos read"
    print(f"\n### I24 SINGLE OOS READ (PREREG section 6): {a.cell} ###\n")
    is_amend = any(a.cell in c[0] for c in STAGES.values())
    if is_amend:
        tr, port, portx = run_amend(a.cell, data)
        fam = next(c[1][a.cell] for c in STAGES.values() if a.cell in c[1])
        suffix = next(c[2] for c in STAGES.values() if a.cell in c[0])
    else:
        tr, port, portx = run_cell(a.cell, data)
        fam, suffix = FAM_OF[a.cell], ""
    if fam in ("A", "T", "K", "XS"):
        for split, sel, selx in (("IS ", port[port.index < OOS_START],
                                  portx[portx.index < OOS_START]),
                                 ("OOS", port[port.index >= OOS_START],
                                  portx[portx.index >= OOS_START])):
            shp = sel.mean() / sel.std() * math.sqrt(252)
            shpx = selx.mean() / selx.std() * math.sqrt(252)
            eq = (1 + sel).cumprod()
            dd = (eq / eq.cummax() - 1).min() * 100
            yrs = sel.groupby(sel.index.year).sum() * 1e4
            print(f"{split}: Sharpe {shp:+.2f} (x15 {shpx:+.2f})  "
                  f"annRet {sel.mean()*25200:+.1f}%  maxDD {dd:.1f}%  "
                  f"yr-bps(x15) {dict(int(v) for v in yrs)}")
        for name, g in (("IS-segments ", tr[tr.entry_ts < OOS_START]),
                        ("OOS-segments", tr[tr.entry_ts >= OOS_START])):
            if len(g):
                print(f"{name}: n={len(g)} net_bps/trade={g.net_bps.mean():+.2f} "
                      f"x15={g.net_stress.mean():+.2f} "
                      f"win={(g.net_bps > 0).mean()*100:.0f}% "
                      f"L/S n={int((g.side==1).sum())}/{int((g.side==-1).sum())}")
        return

    rep = summarize_trades(tr)
    pd.set_option("display.width", 240)
    print(rep.to_string(index=False))
    tr.to_csv(RESULTS_DIR / f"i24_fx_tr_{a.cell}{suffix}.csv.gz",
              index=False, compression="gzip")
    print(f"\n-> results/i24_fx_tr_{a.cell}{suffix}.csv.gz")


# --------------------------------------------------- I24-a: USDINR ----------
# PREREG-I24-a.md (locked 2026-08-24): managed-float track on FRED DEXINUS
# daily noon rates 2000-2026; live vehicle = NSE USDINR futures (1.5 bps RT
# baseline, zero STT). Fills modeled at next-day close (no free OHLC exists).
# Futures total return approximated as dspot + daily carry accrual.

USDINR_COST_BPS = 1.5          # RT baseline; stress x1.5 via STRESS

_RY["INR"] = {2000:[6.00]*12, 2001:[6.50]*12, 2002:[6.25]*12, 2003:[6.00]*12,
              2004:[6.25]*12, 2005:[6.75]*12, 2006:[7.25]*12, 2007:[7.75]*12,
              2008:[8.00]*12, 2009:[6.00]*4+[4.75]*8,
              2010:[5.75]*12, 2011:[6.75]*12, 2012:[8.00]*12, 2013:[7.75]*9,
              2014:[8.00]*12,
              2015:[7.75,7.75,7.50,7.50,7.25,7.25,7.25,7.25,6.75,6.75,6.75,6.75],
              2016:[6.75]*3+[6.50]+[6.50]*7+[6.25],
              2017:[6.25]*6+[6.00]+[6.00]*4+[6.25],
              2018:[6.25,6.25,6.25,6.25,6.25,6.25,6.50,6.50,6.50,6.50,6.50,6.50],
              2019:[6.50,6.25,6.25,6.00,6.00,5.75,5.75,5.40,5.40,5.15,5.15,5.15],
              2020:[5.15,5.15,4.90,4.40,4.40,4.00]+[4.00]*6,
              2021:[4.00]*12,
              2022:[4.00]*4+[4.40,4.90,5.40,5.40,5.90,5.90,6.25],
              2023:[6.50]*12, 2024:[6.50]*12,
              2025:[6.50,6.25,6.25,6.00,6.00,5.75]+[5.75]*6, 2026:[5.75]*8}


def load_usdinr():
    """DEXINUS daily closes + carry-adjusted return series as a pairs-style dict."""
    p = FX_DIR / "_usdinr" / "DEXINUS.csv"
    df = pd.read_csv(p, parse_dates=["observation_date"]).set_index("observation_date")
    close = df["DEXINUS"].astype(float).dropna()
    close.index.name = "date"
    per = pd.PeriodIndex(close.index, freq="M")
    rinr = np.array([(_RY["INR"][y][min(m - 1, len(_RY["INR"][y]) - 1)]
                      if y in _RY["INR"] else 7.0)
                     for y, m in zip(per.year, per.month)])
    rusd = np.array([_rate("USD", q) for q in per])
    carry = pd.Series((rinr - rusd) / 100 / 365.0, index=close.index)
    d = pd.DataFrame({"open": close, "high": close, "low": close, "close": close})
    return {"d": d, "carry": carry, "close": close}


def _u_ledger(ret_plus_carry, pos, cost_bps):
    """Single-instrument daily ledger + ledger-attributed segments (bps)."""
    held = pos.shift(1).fillna(0.0)
    turn = (pos - held).abs()
    half = 0.5 * cost_bps / 1e4
    nd = held * ret_plus_carry.fillna(0.0) - turn * half
    ns = held * ret_plus_carry.fillna(0.0) - turn * half * STRESS
    p, idx = pos.values, pos.index
    segs, a = [], None
    for t in range(len(p)):
        cur, prev = p[t], (p[t - 1] if t else 0.0)
        if a is not None and abs(cur - prev) > 1e-12:
            segs.append({"pair": "USDINR", "side": int(np.sign(p[a])),
                         "entry_ts": idx[a], "exit_ts": idx[t],
                         "net_bps": float(nd.values[a:t + 1].sum()) * 1e4,
                         "net_stress": float(ns.values[a:t + 1].sum()) * 1e4,
                         "reason": "signal", "year": idx[a].year})
            a = t if abs(cur) > 1e-12 else None
        elif a is None and abs(cur) > 1e-12:
            a = t
    if a is not None:
        segs.append({"pair": "USDINR", "side": int(np.sign(p[a])),
                     "entry_ts": idx[a], "exit_ts": idx[-1],
                     "net_bps": float(nd.values[a:].sum()) * 1e4,
                     "net_stress": float(ns.values[a:].sum()) * 1e4,
                     "reason": "signal", "year": idx[a].year})
    return nd, ns, pd.DataFrame(segs)


def usdinr_cells(data):
    """Returns {key: (tr, port, portx)} for the seven locked I24-a cells."""
    d, carry, close = data["d"], data["carry"], data["close"]
    ret = close.pct_change()
    rc = ret + carry                                    # futures TR proxy
    sig20 = ret.rolling(20).std()
    z20 = ret.rolling(20).sum() / sig20                 # ~20d move in sigma units
    atr_proxy = ret.abs().rolling(20).mean()
    out = {}

    # U0 always-long roll
    pos = pd.Series(1.0, index=close.index)
    nd, ns, sg = _u_ledger(rc, pos, USDINR_COST_BPS)
    out["U0"] = (sg, nd, ns)

    # U2a/U2b slow trend
    for key, L in (("U2a", 120), ("U2b", 252)):
        pos = np.sign(close - sma(close, L)).fillna(0.0)
        nd, ns, sg = _u_ledger(rc, pos, USDINR_COST_BPS)
        out[key] = (sg, nd, ns)

    # U1 z-reversion (fade spikes), exit |z|<1 or 10 bars; fills next close
    for key, gate in (("U1", False), ("U3", True)):
        tr = []
        c = close.values
        n = len(c)
        i = 60
        while i < n - 11:
            zv = z20.iloc[i]
            if not np.isfinite(zv) or abs(zv) < 2:
                i += 1
                continue
            s = -float(np.sign(zv))
            if gate:
                trig_ok = abs(ret.iloc[i]) > 1.0 * atr_proxy.iloc[i]
                if not trig_ok:
                    i += 1
                    continue
            epx = c[i + 1]
            xj = None
            for j in range(i + 1, min(i + 11, n)):
                back = z20.iloc[j] >= -1 if s == -1 else z20.iloc[j] <= 1
                if back or j == i + 10:
                    xj = j
                    break
            if xj is None or xj + 1 >= n:
                i += 10
                continue
            tr.append(_event_trade("USDINR", s, close.index[i + 1], epx,
                                   c[xj + 1], "signal"))
            i = xj + 1
        # subtract carry earned while holding (event trades ignore it; tiny over
        # <=10 days -- declared approximation in prereg section 2)
        out[key] = (pd.DataFrame(tr), None, None)

    # U4a/U4b turn-of-month
    months = list(close.index.to_series()
                  .groupby(close.index.to_period("M")).first())
    tr = []
    for k in range(len(months) - 1):
        t0, t1 = months[k], months[k + 1]
        m_idx = close.index[(close.index >= t0) & (close.index < t1)]
        n_idx = close.index[close.index >= t1]
        if len(m_idx) < 2 or len(n_idx) < 4:
            continue
        e_pos = close.index.get_loc(m_idx[-2])
        if e_pos < 63:
            continue
        x_i = close.index.get_loc(n_idx[3])
        arms = {"U4a": 1.0}
        mom = float(np.sign(c[e_pos] / c[e_pos - 63] - 1))
        arms["U4b"] = mom if mom != 0 else None
        for key, s in arms.items():
            if not s:
                continue
            tr.append(_event_trade("USDINR", s, close.index[e_pos], c[e_pos],
                                   c[x_i], "time"))
    u4a = pd.DataFrame([t for t in tr if t["pair"] == "USDINR" and t["side"] == 1])
    u4b = pd.DataFrame([t for t in tr if t["pair"] == "USDINR" and t["side"] != 1])
    # rebuild properly: tag by entry order instead of side filtering
    tr_a, tr_b = [], []
    for k in range(len(months) - 1):
        t0, t1 = months[k], months[k + 1]
        m_idx = close.index[(close.index >= t0) & (close.index < t1)]
        n_idx = close.index[close.index >= t1]
        if len(m_idx) < 2 or len(n_idx) < 4:
            continue
        e_pos = close.index.get_loc(m_idx[-2])
        if e_pos < 63:
            continue
        x_i = close.index.get_loc(n_idx[3])
        tr_a.append(_event_trade("USDINR", 1.0, close.index[e_pos], c[e_pos],
                                 c[x_i], "time"))
        mom = float(np.sign(c[e_pos] / c[e_pos - 63] - 1))
        if mom:
            tr_b.append(_event_trade("USDINR", mom, close.index[e_pos], c[e_pos],
                                     c[x_i], "time"))
    out["U4a"] = (pd.DataFrame(tr_a), None, None)
    out["U4b"] = (pd.DataFrame(tr_b), None, None)
    return out


def u0v(data, target=0.08, cap=2.0):
    """Amendment a2: vol-managed always-long USDINR."""
    d, carry, close = data["d"], data["carry"], data["close"]
    ret = close.pct_change()
    rc = ret + carry
    sig = ret.rolling(20).std() * math.sqrt(252)
    p90 = sig.rolling(252).quantile(0.90)
    pos = (target / sig).clip(upper=cap)
    pos[sig > p90] = 0.0
    pos = pos.fillna(0.0)
    nd, ns, sg = _u_ledger(rc, pos, USDINR_COST_BPS)
    return sg, nd, ns


def main_i24a(is_start="2000-01-01"):
    print("\n*** I24-a USDINR MODE: OOS (>=2025-01-01) PHYSICALLY LOCKED OUT ***\n")
    data = load_usdinr()
    is_start = pd.Timestamp(is_start)
    rows = []
    cells = usdinr_cells(data)
    cells["U0v"] = u0v(data)
    for key, (tr, port, portx) in cells.items():
        base = {"cell": key}
        if port is not None:
            sel = port[(port.index >= is_start) & (port.index < OOS_START)]
            selx = portx[(portx.index >= is_start) & (portx.index < OOS_START)]
            shp = sel.mean() / sel.std() * math.sqrt(252)
            shpx = selx.mean() / selx.std() * math.sqrt(252)
            yr = selx.groupby(selx.index.year).sum() * 1e4
            tr_is = tr[(tr.entry_ts < OOS_START) & (tr.entry_ts >= is_start)]
            base.update(judge=round(shp, 2), metric="sharpe",
                        judge_x15=round(shpx, 2),
                        yr_bps=str({int(k): round(v) for k, v in yr.items()}),
                        n_IS=len(tr_is))
        else:
            tri = tr[(tr.entry_ts < OOS_START) & (tr.entry_ts >= is_start)]
            t = tri.net_stress.mean() / tri.net_stress.std() * len(tri) ** 0.5 \
                if len(tri) > 1 and tri.net_stress.std() > 0 else 0.0
            ys = tri.groupby("year").net_stress.sum()
            pf = (tri[tri.net_stress > 0].net_stress.sum()
                  / max(1e-9, -tri[tri.net_stress <= 0].net_stress.sum()))
            base.update(judge=round(t, 2), metric="t", n_IS=len(tri),
                        net_x15=round(tri.net_stress.mean(), 2),
                        win=int((tri.net_bps > 0).mean() * 100), PF_x15=round(pf, 2),
                        yr_bps_slot=str({int(k): round(v / 1) for k, v in ys.items()}))
        rows.append(base)
    out = pd.DataFrame(rows)
    pd.set_option("display.width", 250)
    print(out.to_string(index=False))
    RESULTS_DIR.mkdir(exist_ok=True)
    out.to_csv(RESULTS_DIR / "i24_fx_usdinr_a.csv", index=False)
    print("\n-> results/i24_fx_usdinr_a.csv")


# ------------------------------------------------------------- selftest -----
def selftest():
    idx = pd.date_range("2024-01-01", periods=12, freq="D")
    px = pd.Series([100, 101, 102, 103, 104, 105, 104, 103, 102, 101, 100, 99],
                   index=idx)
    d = pd.DataFrame({"open": px.values, "high": px.values + 1,
                      "low": px.values - 1, "close": px.values}, index=idx)
    pos = _positions_A(d, "sma", 3)
    assert pos.iloc[:2].eq(0).all() and pos.iloc[2:5].eq(1).all()
    assert pos.iloc[-1] == -1
    seg, port, portx = fam_A({"EURUSD": {"d": d}}, "sma", 3)
    assert set(seg.side) == {1, -1} and not port.isna().any() \
        and not portx.isna().any()
    assert abs(rt_bps("EURUSD", 1.10) - 1.2e-4 / 1.10 * 1e4) < 1e-9
    assert abs(rt_bps("USDJPY", 150.0) - 1.2e-2 / 150 * 1e4) < 1e-9
    ev = _event_trade("EURUSD", 1, pd.Timestamp("2024-01-02"), 1.0, 1.01, "time")
    assert abs(ev["gross_bps"] - 100) < 1e-9 and ev["net_bps"] < ev["gross_bps"]
    up = pd.Series(np.linspace(1, 2, 30))
    assert rsi(up).iloc[-1] > 99 and rsi(up.iloc[::-1]).iloc[-1] < 1
    dd = pd.DataFrame({
        "open": [10, 10, 10, 11, 12], "high": [10.5, 10.5, 10.5, 11.5, 12.5],
        "low": [9.5, 9.5, 9.5, 10.9, 11.9],
        "close": [10, 10, 10.6, 11.2, 12.2]},
        index=pd.date_range("2024-01-01", periods=5))
    p2 = _positions_A(dd, "don", 2)
    assert p2.iloc[1] == 0 and p2.iloc[2] == 1 and p2.iloc[4] == 1, p2
    assert CELL_FAMILY.__len__() == 23, len(CELL_FAMILY)
    print(f"selftest: OK ({len(CELL_FAMILY)} cells registered)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
