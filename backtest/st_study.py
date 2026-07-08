"""Comprehensive filter study for the long-only Supertrend flip-to-flip signal.

Ranks raw vs cleaned vs every filter combination by ROBUSTNESS (out-of-sample
2025-26 edge + positive recent years), the objective the user picked. All
filters are conditions knowable AT the signal bar (no hindsight). Exit is always
the bare SELL flip; futures cost model; entry-at-close (same for all arms so the
comparison is fair). Discover on all 210; the winner is re-validated on liquid-50
by st_study_liquid.py.

Filters (gate the long BUY entry):
  adx    ADX(14) >= 20                      trend strength (skip chop)
  cf2    up-flip persists 2 bars            confirmation
  vol    vol >= 1.5x 20-bar avg             participation
  macd   MACD line > signal (12/26/9)       momentum
  vwap   close > session VWAP               intraday location
  hi52   close >= 0.90 x 252-day high       near 52-week high (strength)
  htf    daily Supertrend up (prev day)     higher-timeframe trend agreement

Usage: python st_study.py [--tf 15]
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "alert-system"))
from indicators import supertrend, session_vwap  # noqa: E402
from st_clean_bt import adx, charges_futures       # noqa: E402

DATA_DIR = HERE / "data" / "1m"
ST_LEN, ST_MULT, ST_SRC = 10, 3.0, "hl2"
WARMUP, NOTIONAL, SLIP = 260, 100000, 0.0002


def log(m):
    print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)


def load_tf(path, tf):
    df = pd.read_csv(path)
    df["datetime"] = pd.to_datetime(df["datetime"])
    g = df.set_index("datetime").resample(f"{tf}min", label="left", closed="left")
    out = pd.DataFrame({"open": g["open"].first(), "high": g["high"].max(),
                        "low": g["low"].min(), "close": g["close"].last(),
                        "volume": g["volume"].sum()}).dropna(subset=["close"]).reset_index()
    t = out["datetime"].dt.time
    return out[(t >= pd.Timestamp("09:15").time()) & (t <= pd.Timestamp("15:25").time())].reset_index(drop=True)


def build(path, tf):
    df = load_tf(path, tf)
    if len(df) < WARMUP * 2:
        return None
    _st, direction = supertrend(df, ST_LEN, ST_MULT, ST_SRC)
    macd = df["close"].ewm(span=12, adjust=False).mean() - df["close"].ewm(span=26, adjust=False).mean()
    macd_sig = macd.ewm(span=9, adjust=False).mean()
    vwap = session_vwap(df).to_numpy()
    volavg = df["volume"].rolling(20).mean().shift(1).to_numpy()

    # daily-derived context (previous completed day -> no look-ahead)
    dd = df.set_index("datetime").resample("1D").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna(subset=["close"]).reset_index()
    dd_dates = dd["datetime"].dt.date.to_numpy()
    if len(dd) > 40:
        _s, dstdir = supertrend(dd, ST_LEN, ST_MULT, ST_SRC)
        dstdir = dstdir.to_numpy()
        hi252 = dd["high"].rolling(252, min_periods=20).max().to_numpy()
    else:
        dstdir = np.ones(len(dd)); hi252 = np.full(len(dd), np.nan)
    prev_dir = {dd_dates[k]: (dstdir[k - 1] if k > 0 else 1) for k in range(len(dd))}
    prev_hi = {dd_dates[k]: (hi252[k - 1] if k > 0 else np.nan) for k in range(len(dd))}
    bar_dates = df["datetime"].dt.date.to_numpy()

    return {"d": direction.to_numpy(), "close": df["close"].to_numpy(float),
            "adx": adx(df).to_numpy(), "macd": macd.to_numpy(), "macdsig": macd_sig.to_numpy(),
            "vwap": vwap, "vol": df["volume"].to_numpy(float), "volavg": volavg,
            "dst": np.array([prev_dir.get(x, 1) for x in bar_dates]),
            "hi252": np.array([prev_hi.get(x, np.nan) for x in bar_dates]),
            "year": df["datetime"].dt.year.to_numpy(), "n": len(df)}


# ---- filter primitives (True = pass) ----
F = {
    "adx":  lambda a, i: a["adx"][i] >= 20,
    "vol":  lambda a, i: (not np.isnan(a["volavg"][i])) and a["vol"][i] >= 1.5 * a["volavg"][i],
    "macd": lambda a, i: a["macd"][i] > a["macdsig"][i],
    "vwap": lambda a, i: a["close"][i] > a["vwap"][i],
    "hi52": lambda a, i: (not np.isnan(a["hi252"][i])) and a["close"][i] >= 0.90 * a["hi252"][i],
    "htf":  lambda a, i: a["dst"][i] == -1,
}

# arm -> (list of filter keys, confirm_bars)
ARMS = {
    "raw":              ([], 0),
    "clean(adx+cf2)":   (["adx"], 2),
    "clean+vol":        (["adx", "vol"], 2),
    "clean+macd":       (["adx", "macd"], 2),
    "clean+vwap":       (["adx", "vwap"], 2),
    "clean+hi52":       (["adx", "hi52"], 2),
    "clean+htf":        (["adx", "htf"], 2),
    "clean+htf+macd":   (["adx", "htf", "macd"], 2),
    "clean+htf+hi52":   (["adx", "htf", "hi52"], 2),
    "raw+htf":          (["htf"], 0),
    "raw+macd":         (["macd"], 0),
    "raw+hi52":         (["hi52"], 0),
    "raw+vol":          (["vol"], 0),
}


def simulate(a, keys, confirm):
    d, close, n = a["d"], a["close"], a["n"]
    fns = [F[k] for k in keys]
    trades, pos = [], None
    for i in range(WARMUP, n):
        if d[i] == d[i - 1]:
            continue
        if d[i] == -1:
            if pos is None:
                ei = i + confirm
                if ei < n and all(d[j] == -1 for j in range(i, ei + 1)) and all(f(a, i) for f in fns):
                    pos = ei
        elif pos is not None:
            entry, exit_ = close[pos] * (1 + SLIP), close[i] * (1 - SLIP)
            q = int(NOTIONAL // entry)
            if q > 0:
                bv, sv = entry * q, exit_ * q
                net = (sv - bv) - charges_futures(bv, sv)
                trades.append((a["year"][pos], 1e4 * net / bv, net))
            pos = None
    return trades


def summ(rows, years):
    r = [x for x in rows if x[0] in years]
    if not r:
        return dict(n=0, win=0, net=0.0, total=0)
    nets = np.array([x[2] for x in r]); bps = np.array([x[1] for x in r])
    return dict(n=len(r), win=round(100 * (nets > 0).mean(), 1),
                net=round(bps.mean(), 1), total=round(nets.sum()))


def by_year(rows):
    out = {}
    for y in (2022, 2023, 2024, 2025, 2026):
        r = [x[1] for x in rows if x[0] == y]
        out[y] = round(float(np.mean(r)), 1) if r else None
    return out


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--tf", type=int, default=15)
    tf = ap.parse_args().tf
    files = sorted(DATA_DIR.glob("*.csv.gz"))
    log(f"study tf={tf}m, {len(files)} symbols, {len(ARMS)} arms")
    pool = {k: [] for k in ARMS}
    for k, f in enumerate(files, 1):
        try:
            a = build(f, tf)
            if a is None:
                continue
            for name, (keys, cf) in ARMS.items():
                pool[name] += simulate(a, keys, cf)
        except Exception as e:
            log(f"  {f.name}: {e}")
        if k % 40 == 0:
            log(f"  {k}/{len(files)}")

    IS, OOS = [2022, 2023, 2024], [2025, 2026]
    res = {}
    for name in ARMS:
        res[name] = {"IS": summ(pool[name], IS), "OOS": summ(pool[name], OOS), "yr": by_year(pool[name])}
    (HERE / "results" / f"st_study_{tf}m.json").write_text(json.dumps(res, indent=1, default=str))

    # rank by OOS net bps
    order = sorted(ARMS, key=lambda k: res[k]["OOS"]["net"], reverse=True)
    print("\n" + "=" * 118)
    print(f"  FILTER STUDY  tf={tf}m  |  long-only flip-to-flip  |  210 F&O  |  futures costs  |  ranked by OOS(2025-26) net/trade")
    print("=" * 118)
    print(f"  {'arm':<17}| {'IS n':>6} {'IS win':>7} {'IS net':>7} | {'OOS n':>6} {'OOS win':>8} {'OOS net':>8} | {'2025':>6} {'2026':>6}  {'2022/23/24':>16}")
    print("  " + "-" * 114)
    for name in order:
        r = res[name]; y = r["yr"]
        print(f"  {name:<17}| {r['IS']['n']:>6} {r['IS']['win']:>6}% {r['IS']['net']:>+6}b | "
              f"{r['OOS']['n']:>6} {r['OOS']['win']:>7}% {r['OOS']['net']:>+7}b | "
              f"{str(y[2025]):>6} {str(y[2026]):>6}  {f'{y[2022]}/{y[2023]}/{y[2024]}':>16}")
    print("  " + "-" * 114)
    print(f"\n  robustness read: want OOS net > raw, positive 2025 AND 2026. raw OOS = {res['raw']['OOS']['net']}b, 2026 = {res['raw']['yr'][2026]}b\n")


if __name__ == "__main__":
    main()
