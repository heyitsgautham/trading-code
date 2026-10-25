"""I23 harness: daily-bar long/cash simulator for BTC/ETH perps.

Conventions locked in docs/PREREG-I23.md: signals on closed bars, fills at
next open, 16 bp RT default (8 bp per leg), real funding paid daily while
held, no leverage. All statistics functions take an already-sliced DataFrame.
"""
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[2]
DATA = REPO / "backtest" / "data"
RES = REPO / "backtest" / "results" / "i23"

DAILY_DIR = DATA / "crypto_daily_majors"
FUNDING_WIDE = DATA / "crypto_funding_wide"


def load_daily(sym):
    df = pd.read_csv(DAILY_DIR / f"{sym}.csv.gz", parse_dates=["datetime"])
    df = df.sort_values("datetime").reset_index(drop=True)
    return df[["datetime", "open", "high", "low", "close"]]


def load_funding_daily(sym):
    f = pd.read_csv(FUNDING_WIDE / f"{sym}.csv.gz", parse_dates=["datetime"])
    f["date"] = f["datetime"].dt.normalize()
    g = f.groupby("date")["rate"].sum()
    g.index.name = "datetime"
    return g


def wilder_rsi(close, w):
    w = int(w)
    d = close.diff()
    up = d.clip(lower=0.0)
    dn = (-d).clip(lower=0.0)
    au = up.ewm(alpha=1 / w, min_periods=w, adjust=False).mean()
    ad = dn.ewm(alpha=1 / w, min_periods=w, adjust=False).mean()
    rs = au / ad.replace(0.0, np.nan)
    return 100 - 100 / (1 + rs)


def donchian_high(df, n):
    return df["high"].rolling(int(n)).max().shift(1)


def donchian_low(df, m):
    return df["low"].rolling(int(m)).min().shift(1)


def sig_donchian(df, n, m):
    hi = donchian_high(df, n)
    lo = donchian_low(df, m)
    pos = pd.Series(np.nan, index=df.index)
    pos[df["close"] > hi] = 1.0
    pos[df["close"] < lo] = 0.0
    return pos.ffill().fillna(0.0)


def sig_sma(df, l):
    sma = df["close"].rolling(int(l)).mean()
    return (df["close"] > sma).astype(float).where(sma.notna(), 0.0)


def sig_rsi(df, w, th):
    r = wilder_rsi(df["close"], w)
    return (r > th).astype(float).where(r.notna(), 0.0)


def sig_weekly_tsmom(df, lw):
    lw = int(lw)
    s = df.set_index("datetime")["close"]
    wk = s.resample("W-SUN").last()
    wr = wk.pct_change()
    sig_wk = (wr.rolling(lw).sum() > 0).astype(float)
    eff = sig_wk.shift(1)
    mondays = wk.index - pd.Timedelta(6, unit="D")
    eff.index = mondays
    daily = eff.reindex(df["datetime"], method="ffill").fillna(0.0)
    return pd.Series(daily.to_numpy(), index=df.index)


FAMILIES = {
    "F1_donchian": {"fn": lambda df, p: sig_donchian(df, p["n"], p["m"]),
                    "grid": [{"n": n, "m": m} for n in (10, 20, 55) for m in (5, 10, 20)],
                    "primary": {"n": 20, "m": 10}},
    "F2_sma": {"fn": lambda df, p: sig_sma(df, p["l"]),
               "grid": [{"l": l} for l in (100, 150, 200, 300)],
               "primary": {"l": 200}},
    "F3_rsi": {"fn": lambda df, p: sig_rsi(df, p["w"], p["th"]),
               "grid": [{"w": w, "th": th} for w in (7, 14) for th in (40, 50, 60)],
               "primary": {"w": 14, "th": 50}},
    "F4_wtsmom": {"fn": lambda df, p: sig_weekly_tsmom(df, p["lw"]),
                  "grid": [{"lw": lw} for lw in (1, 2, 4)],
                  "primary": {"lw": 1}},
}


def simulate(df, pos, funding_daily=None, cost_rt_bps=16.0):
    o = df["open"].to_numpy()
    c = df["close"].to_numpy()
    dt = df["datetime"].to_numpy()
    p = pos.to_numpy() if hasattr(pos, "to_numpy") else np.asarray(pos)
    n = len(df)
    leg = cost_rt_bps / 2.0 / 1e4
    fd = funding_daily.reindex(pd.to_datetime(dt)).fillna(0.0).to_numpy() \
        if funding_daily is not None else np.zeros(n)

    r = np.zeros(n)
    held_prev = 0.0
    fills = []
    fund_paid = np.zeros(n)
    for t in range(1, n):
        tgt = p[t - 1]
        if tgt != held_prev:
            r[t] += held_prev * (o[t] / c[t - 1] - 1.0)
            r[t] += tgt * (c[t] / o[t] - 1.0)
            r[t] -= leg * abs(tgt - held_prev)
            fills.append((dt[t], held_prev, tgt))
            held_prev = tgt
        else:
            r[t] += tgt * (c[t] / c[t - 1] - 1.0)
        if tgt > 0:
            fund_paid[t] = fd[t]
            r[t] -= fd[t]

    try:
        trades = _trade_returns(fills, dt, c, o, leg, fd)
    except AssertionError:
        trades = []
    eq = np.cumprod(1.0 + r)
    return {
        "r": pd.Series(r, index=pd.to_datetime(dt)),
        "equity": pd.Series(eq, index=pd.to_datetime(dt)),
        "fills": fills,
        "funding_drag_total": float(fund_paid.sum()),
        "n_fills": len(fills),
        "trades": trades,
    }


def _trade_returns(fills, dt, c, o, leg, fd):
    """Per-trade net return: compounded daily contributions between an
    entry-fill and its paired exit-fill."""
    if not fills:
        return []
    ts = pd.to_datetime(dt)
    trades = []
    k = 0
    while k < len(fills):
        t_in, frm, to = fills[k]
        assert to == 1.0, f"unexpected fill sequence at {t_in}"
        t_out = None
        for j in range(k + 1, len(fills)):
            if fills[j][2] == 0.0:
                t_out = fills[j][0]
                break
        mask = (ts >= t_in) & (ts <= (t_out if t_out is not None else ts[-1]))
        idx = np.where(mask)[0]
        gross = np.prod(1.0 + _daily_contrib(idx, fills[k], t_out, ts, c, o)) - 1.0
        legs = leg * 2.0
        # Funding is paid on days the position is held at the close, the same
        # days simulate() charges; the exit fill at the open pays none.
        paid = idx[ts[idx] != t_out] if t_out is not None else idx
        fund = float(fd[paid].sum()) if len(paid) else 0.0
        trades.append({"entry": t_in, "exit": t_out,
                       "ret_net": gross - legs - fund,
                       "days_held": int(len(idx)),
                       "fund_paid": fund})
        if t_out is None:
            break
        k = j + 1
    return trades


def _daily_contrib(idx, entry_fill, t_out, ts, c, o):
    contrib = np.zeros(len(idx))
    for a, i in enumerate(idx):
        if i == 0:
            continue
        if ts[i] == entry_fill[0]:
            contrib[a] = c[i] / o[i] - 1.0
        elif t_out is not None and ts[i] == t_out:
            contrib[a] = o[i] / c[idx[a - 1]] - 1.0
        else:
            contrib[a] = c[i] / c[idx[a - 1]] - 1.0
    return contrib


def metrics(res, dt_index, bench_bh=None):
    r = res["r"]
    eq = res["equity"]
    days = (eq.index[-1] - eq.index[0]).days
    yrs = days / 365.25
    cagr = eq.iloc[-1] ** (1 / yrs) - 1 if eq.iloc[-1] > 0 else -1.0
    mu, sd = r.mean(), r.std(ddof=1)
    sharpe = mu / sd * np.sqrt(365.25) if sd > 0 else 0.0
    dd = (eq / eq.cummax() - 1).min()
    mar = cagr / abs(dd) if dd < 0 else np.nan
    tr = res["trades"]
    wins = [t["ret_net"] for t in tr if t["ret_net"] > 0]
    losses = [t["ret_net"] for t in tr if t["ret_net"] <= 0]
    pf = sum(wins) / abs(sum(losses)) if losses and sum(losses) != 0 else np.inf
    tstat = mu / sd * np.sqrt(len(r)) if sd > 0 else 0.0
    exposure = sum(1 for f in res["fills"]) and _exposure(res, dt_index)
    per_year = (1 + r).groupby(r.index.year).prod() - 1
    return {
        "cagr": round(cagr, 4), "sharpe": round(sharpe, 2),
        "maxdd": round(dd, 4), "mar": round(mar, 2) if mar == mar else None,
        "pf": round(pf, 2) if pf != np.inf else None,
        "n_trades": len(tr), "exposure": round(exposure, 3),
        "t_stat": round(tstat, 2),
        "fund_drag": round(res["funding_drag_total"], 4),
        "per_year": {int(k): round(v, 4) for k, v in per_year.items()},
    }


def _exposure(res, dt_index):
    held = 0.0
    n_held = 0
    fills = dict((pd.Timestamp(f[0]), f[2]) for f in res["fills"])
    for ts in dt_index:
        if ts in fills:
            held = fills[ts]
        n_held += held > 0
    return n_held / len(dt_index)


def bh_baseline(df, cost_rt_bps=16.0):
    r = df["close"].pct_change().fillna(0).to_numpy().copy()
    r[0] = df["close"].iloc[0] / df["open"].iloc[0] - 1 - cost_rt_bps / 2 / 1e4
    r[-1] += -cost_rt_bps / 2 / 1e4
    eq = np.cumprod(1 + r)
    days = (df["datetime"].iloc[-1] - df["datetime"].iloc[0]).days
    yrs = days / 365.25
    cagr = eq[-1] ** (1 / yrs) - 1
    dd = (eq / np.maximum.accumulate(eq) - 1).min()
    mu, sd = r[1:].mean(), r[1:].std(ddof=1)
    return {"cagr": round(cagr, 4), "mar": round(cagr / abs(dd), 2),
            "sharpe": round(mu / sd * np.sqrt(365.25), 2), "maxdd": round(dd, 4)}


def random_null(df, n_target_fills, n_draws=200, seed0=42, cost_rt_bps=16.0,
                funding_daily=None):
    """Random-entry long/cash nulls with ~matched one-way fill count."""
    rng = np.random.default_rng(seed0)
    n = len(df)
    o = df["open"].to_numpy()
    c = df["close"].to_numpy()
    dts = pd.to_datetime(df["datetime"])
    fd = (funding_daily.reindex(dts).fillna(0.0).to_numpy()
          if funding_daily is not None else np.zeros(n))
    leg = cost_rt_bps / 2.0 / 1e4
    cagrs = []
    days = (dts.iloc[-1] - dts.iloc[0]).days
    for d in range(n_draws):
        held = 0.0
        r = np.zeros(n)
        switches = rng.choice(np.arange(1, n), size=min(n_target_fills, n - 1),
                              replace=False)
        sset = set(switches)
        for t in range(1, n):
            if t in sset:
                tgt = 1.0 - held
                r[t] += held * (o[t] / c[t - 1] - 1.0)
                r[t] += tgt * (c[t] / o[t] - 1.0) - leg
                held = tgt
            else:
                r[t] += held * (c[t] / c[t - 1] - 1.0)
                if held > 0:
                    r[t] -= fd[t]
        eq = np.prod(1 + r)
        cagrs.append(eq ** (365.25 / days) - 1 if eq > 0 else -1.0)
    arr = np.array(cagrs)
    return {"median_cagr": round(float(np.median(arr)), 4),
            "q05": round(float(np.quantile(arr, .05)), 4),
            "q95": round(float(np.quantile(arr, .95)), 4)}
