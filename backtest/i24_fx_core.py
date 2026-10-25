"""I24 forex track, shared core: pair table, cached 1m loader, indicators,
cost model, family A/T/B/C/D signal logic and trade summaries.

Moved out of i24_fx_bt.py unchanged; i24_fx_bt re-exports every name.
See docs/PREREG-I24.md for the locked rules these implement."""

import math
import os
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


USDINR_COST_BPS = 1.5          # I24-a USDINR RT baseline; stress x1.5 via STRESS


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
    EXACTLY from the baseline ledger. One source of truth -- printed
    Sharpes/year figures and trade stats cannot disagree.

    A segment opened at the close of day a and closed at the close of day t
    earns its position's return on days a+1..t. Each boundary day's turnover
    cost is split: all of it to the segment when the other side is flat, half
    to each segment when one position replaces another (a flip or a resize).
    So the segments' net sums to the ledger's net, day for day."""
    held = pos.shift(1).fillna(0.0)
    ret = d["close"].pct_change().fillna(0.0)
    turn = (pos - held).abs()
    half = 0.5 * rt_bps(pair, d["close"]) / 1e4
    net_daily = held * ret - turn * half
    net_daily_x15 = held * ret - turn * half * STRESS
    p = pos.values
    pnl = (held * ret).values
    cost = (turn * half).values
    idx = d.index
    segs = []
    a = None

    def share(t, other):
        return cost[t] if abs(other) <= 1e-12 else 0.5 * cost[t]

    def close_seg(t, exit_cost):
        s = int(np.sign(p[a]))
        prev = p[a - 1] if a else 0.0
        c = share(a, prev) + exit_cost
        gross = float(pnl[a + 1:t + 1].sum())
        segs.append({
            "pair": pair, "side": s, "entry_ts": idx[a],
            "exit_ts": idx[t], "net_bps": (gross - c) * 1e4,
            "net_stress": (gross - c * STRESS) * 1e4,
            "reason": "signal", "year": idx[a].year})

    for t in range(len(p)):
        cur, prev = p[t], (p[t - 1] if t else 0.0)
        if a is not None and abs(cur - prev) > 1e-12:
            close_seg(t, share(t, cur))
            a = t if abs(cur) > 1e-12 else None
        elif a is None and abs(cur) > 1e-12:
            a = t
    if a is not None:
        close_seg(len(p) - 1, 0.0)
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
                pair, s, pd.Timestamp(day) + pd.Timedelta(8, unit="h"),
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
                pair, s, pd.Timestamp(day) + pd.Timedelta(nxt, unit="h"),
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
