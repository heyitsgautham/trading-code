"""I23-a/-b engines: three-state (-1/0/+1) simulator, mirrored signals,
funding-z contrarian signal. Same cost/non-repaint conventions as i23_lib."""
import numpy as np
import pandas as pd
from i23_lib import donchian_high, donchian_low, wilder_rsi


def sig_donchian2(df, n, m):
    hi = donchian_high(df, n).to_numpy()
    lo = donchian_low(df, m).to_numpy()
    c = df["close"].to_numpy()
    out = np.zeros(len(df))
    st = 0
    for i in range(len(df)):
        h, l = hi[i], lo[i]
        if st == 1 and not np.isnan(l) and c[i] < l:
            st = 0
        elif st == -1 and not np.isnan(h) and c[i] > h:
            st = 0
        if st == 0:
            if not np.isnan(h) and c[i] > h:
                st = 1
            elif not np.isnan(l) and c[i] < l:
                st = -1
        out[i] = st
    return pd.Series(out, index=df.index)


def sig_sma2(df, l):
    sma = df["close"].rolling(int(l)).mean()
    out = pd.Series(0.0, index=df.index)
    out[df["close"] > sma] = 1.0
    out[df["close"] < sma] = -1.0
    return out


def sig_rsi2(df, w, th):
    r = wilder_rsi(df["close"], w)
    out = pd.Series(np.nan, index=df.index)
    out[r > th] = 1.0
    out[r < 100 - th] = -1.0
    return out.ffill().fillna(0.0)


def _weekly_signed(df, lw):
    s = df.set_index("datetime")["close"]
    wk = s.resample("W-SUN").last()
    wr = wk.pct_change()
    sgn = np.sign(wr.rolling(int(lw)).sum())
    eff = sgn.shift(1)
    eff.index = wk.index - pd.Timedelta(6, unit="D")
    daily = eff.reindex(df["datetime"], method="ffill").fillna(0.0)
    return pd.Series(daily.to_numpy(), index=df.index)


def sig_fundz(df, fund_settlements, L, Z, maxh):
    """LONG when trailing-mean funding z <= -Z, SHORT when >= +Z; exit when
    |z| < Z/2 or after maxh days held."""
    f = fund_settlements.copy()
    f = f.set_index("datetime")["rate"]
    roll_mean = f.rolling(int(L)).mean()
    mu = f.rolling(180).mean()
    sd = f.rolling(180).std()
    z = (roll_mean - mu) / sd
    z_d = z.groupby(z.index.normalize()).last()
    # A day without a z (warmup, or no settlements that day) carries the last
    # known value forward. Back-filling it would read a later settlement.
    zd = z_d.reindex(pd.to_datetime(df["datetime"]).dt.normalize()).ffill().fillna(0.0).to_numpy()
    out = np.zeros(len(df))
    texit_dates = []
    st = 0
    days_held = 0
    for i in range(len(df)):
        zz = zd[i]
        if st != 0:
            days_held += 1
            if abs(zz) < Z / 2 or days_held >= int(maxh):
                if days_held >= int(maxh) and abs(zz) >= Z / 2:
                    texit_dates.append(pd.Timestamp(df["datetime"].iloc[i + 1])
                                       if i + 1 < len(df) else pd.Timestamp(df["datetime"].iloc[i]))
                st = 0
                days_held = 0
        if st == 0:
            if zz <= -Z:
                st = 1
                days_held = 0
            elif zz >= Z:
                st = -1
                days_held = 0
        out[i] = st
    s = pd.Series(out, index=df.index)
    s.attrs["time_exit_dates"] = texit_dates
    return s


def simulate2(df, pos, funding_daily=None, cost_rt_bps=16.0):
    o = df["open"].to_numpy()
    c = df["close"].to_numpy()
    dt = pd.to_datetime(df["datetime"])
    p = pos.to_numpy() if hasattr(pos, "to_numpy") else np.asarray(pos)
    n = len(df)
    leg = cost_rt_bps / 2.0 / 1e4
    fd = (funding_daily.reindex(dt).fillna(0.0).to_numpy()
          if funding_daily is not None else np.zeros(n))

    r = np.zeros(n)
    held = 0.0
    fills = []
    for t in range(1, n):
        tgt = p[t - 1]
        if tgt != held:
            r[t] = (held * (o[t] / c[t - 1] - 1.0)
                    + tgt * (c[t] / o[t] - 1.0)
                    - leg * abs(tgt - held))
            fills.append((dt.iloc[t], held, tgt))
            held = tgt
        else:
            r[t] = tgt * (c[t] / c[t - 1] - 1.0)
        if tgt != 0:
            r[t] -= fd[t] * tgt
    eq = np.cumprod(1 + r)

    texit = set()
    if hasattr(pos, "attrs") and "time_exit_dates" in getattr(pos, "attrs", {}):
        texit = {pd.Timestamp(d) for d in pos.attrs["time_exit_dates"]}
    trades = _trades_from_fills(fills, o, c, dt, fd, leg, cost_rt_bps, texit)
    return {"r": pd.Series(r, index=dt), "equity": pd.Series(eq, index=dt),
            "fills": fills, "trades": trades}


def _trades_from_fills(fills, o, c, dt, fd, leg, cost_rt_bps, texit):
    """Maximal constant-sign runs; exact price-path returns independent of the
    daily-r decomposition."""
    if not fills:
        return []
    bounds = [pd.Timestamp(f[0]) for f in fills]
    trades = []
    for k, f in enumerate(fills):
        v = f[2]
        if v == 0.0:
            continue
        i0 = int(np.searchsorted(dt, pd.Timestamp(f[0])))
        has_next = k + 1 < len(fills)
        i1 = int(np.searchsorted(dt, bounds[k + 1])) if has_next else len(dt)
        end_px = o[i1] if has_next else c[-1]
        px_factor = end_px / o[i0]
        gross = (px_factor - 1.0) if v == 1.0 else (1.0 - px_factor)
        fund = float(fd[i0:i1].sum())
        ex_date = bounds[k + 1] if has_next else None
        trades.append({"entry": bounds[k], "exit": ex_date,
                       "ret_net": round(gross - 2 * leg - fund * v, 6),
                       "side": int(v),
                       "days": int(i1 - i0),
                       "time_exit": ex_date in texit})
    return trades


AFAMILIES = {
    "A-F1_donchian2": {"fn": lambda df, p, **k: sig_donchian2(df, p["n"], p["m"]),
                       "grid": [{"n": n, "m": m} for n in (10, 20, 55) for m in (5, 10, 20)],
                       "primary": {"n": 20, "m": 10}},
    "A-F2_sma2": {"fn": lambda df, p, **k: sig_sma2(df, p["l"]),
                  "grid": [{"l": l} for l in (100, 150, 200, 300)],
                  "primary": {"l": 200}},
    "A-F3_rsi2": {"fn": lambda df, p, **k: sig_rsi2(df, p["w"], p["th"]),
                  "grid": [{"w": w, "th": th} for w in (7, 14) for th in (40, 50, 60)],
                  "primary": {"w": 14, "th": 50}},
    "A-F4_wtsmom2": {"fn": lambda df, p, **k: _weekly_signed(df, p["lw"]),
                     "grid": [{"lw": lw} for lw in (1, 2, 4)],
                     "primary": {"lw": 1}},
}

BFAMILIES = {
    "B-fundz": {"fn": lambda df, p, fund=None: sig_fundz(df, fund, p["L"], p["Z"], p["maxh"]),
                "grid": [{"L": L, "Z": z, "maxh": h}
                         for L in (21, 63) for z in (1.5, 2.0, 2.5) for h in (10, 30)],
                "primary": {"L": 63, "Z": 2.0, "maxh": 30}},
}


def metrics2(res):
    r = res["r"]
    eq = res["equity"]
    yrs = (eq.index[-1] - eq.index[0]).days / 365.25
    end = eq.iloc[-1]
    cagr = end ** (1 / yrs) - 1 if end > 0 else -1.0
    mu, sd = r.mean(), r.std(ddof=1)
    sharpe = mu / sd * np.sqrt(365.25) if sd > 0 else 0.0
    dd = (eq / eq.cummax() - 1).min()
    mar = cagr / abs(dd) if dd < 0 else np.nan
    tstat = mu / sd * np.sqrt(len(r)) if sd > 0 else 0.0
    tr = res["trades"]
    closed = [t for t in tr if t["exit"] is not None]
    wins = [t["ret_net"] for t in closed if t["ret_net"] > 0]
    losses = [t["ret_net"] for t in closed if t["ret_net"] <= 0]
    pf = sum(wins) / abs(sum(losses)) if losses else np.inf
    per_year = (1 + r).groupby(r.index.year).prod() - 1
    longs = [t for t in closed if t["side"] == 1]
    shorts = [t for t in closed if t["side"] == -1]
    time_ex = sum(1 for t in closed if t["time_exit"])
    exposure = _exposure_from_trades(tr, len(r))
    return {
        "cagr": round(float(cagr), 4), "sharpe": round(float(sharpe), 2),
        "maxdd": round(float(dd), 4),
        "mar": round(float(mar), 2) if mar == mar else None,
        "pf": round(float(pf), 2) if pf != np.inf else None,
        "n_trades": len(closed),
        "n_long": len(longs), "n_short": len(shorts),
        "net_long": round(sum(t["ret_net"] for t in longs), 4),
        "net_short": round(sum(t["ret_net"] for t in shorts), 4),
        "time_exit_pct": round(time_ex / max(1, len(closed)), 3),
        "t_stat": round(float(tstat), 2),
        "per_year": {int(k): round(float(v), 4) for k, v in per_year.items()},
    }


def _exposure_from_trades(trades, n_days):
    d = 0
    for t in trades:
        d += t["days"]
    return min(1.0, d / n_days)


def random_null2(df, n_target_fills, n_draws=200, seed0=7, cost_rt_bps=16.0,
                 funding_daily=None):
    rng = np.random.default_rng(seed0)
    n = len(df)
    o = df["open"].to_numpy()
    c = df["close"].to_numpy()
    dt = pd.to_datetime(df["datetime"])
    fd = (funding_daily.reindex(dt).fillna(0.0).to_numpy()
          if funding_daily is not None else np.zeros(n))
    leg = cost_rt_bps / 2.0 / 1e4
    days = (dt.iloc[-1] - dt.iloc[0]).days
    cagrs = []
    for _ in range(n_draws):
        held = 0.0
        r = np.zeros(n)
        sw = set(rng.choice(np.arange(1, n), size=min(n_target_fills, n - 1),
                            replace=False))
        for t in range(1, n):
            if t in sw:
                tgt = rng.choice([1.0, -1.0])
                r[t] = (held * (o[t] / c[t - 1] - 1.0)
                        + tgt * (c[t] / o[t] - 1.0) - leg)
                held = tgt
            else:
                r[t] = held * (c[t] / c[t - 1] - 1.0)
                if held != 0:
                    r[t] -= fd[t] * held
        eq = np.prod(1 + r)
        cagrs.append(eq ** (365.25 / days) - 1 if eq > 0 else -1.0)
    arr = np.array(cagrs)
    return {"median_cagr": round(float(np.median(arr)), 4),
            "q05": round(float(np.quantile(arr, .05)), 4),
            "q95": round(float(np.quantile(arr, .95)), 4)}
