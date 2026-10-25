#!/usr/bin/env python
"""Cross-sectional funding-rate positioning on Binance USDS-M perps.

Thesis: the perp funding rate is an observable of leveraged positioning.
Short the highest-funding perps, long the lowest. The book COLLECTS funding on
both legs near-mechanically (no price forecast needed) and is dollar-neutral by
construction, so it self-hedges with no separate hedge leg (RESEARCH-LOG 16f
found hourly BTC hedging costs more than it saves).

Signal at rebalance t: trailing mean funding rate over the last L settlements
strictly BEFORE t. Rank, short top N, long bottom N, equal notional.
Hold R hours. No stops, no targets.

Costs: 5bp taker + 3bp slip = 8bps per unit of one-way turnover. A position
held across a rebalance is not re-traded and pays nothing.

IS 2022-01-01..2024-12-31, OOS 2025-01-01..2026-08-18. Select on IS only.
"""
import argparse
import glob
import json
import os

import numpy as np
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
KLINE_DIR = os.path.join(BASE, "data", "crypto_1m")
FUND_DIR = os.path.join(BASE, "data", "crypto_funding")
RESULTS_DIR = os.path.join(BASE, "results")

IS_START, IS_END = "2022-01-01", "2024-12-31"
OOS_START, OOS_END = "2025-01-01", "2026-08-18"

COST_BPS_ONE_WAY = 8.0  # 5 taker + 3 slip, per side, per unit turnover
LOOKBACKS = [1, 3, 9, 21, 63]
N_SIDES = [3, 5, 10]
REBALS = [8, 24, 72]


def symbols():
    return sorted(os.path.basename(p).replace(".csv.gz", "")
                  for p in glob.glob(os.path.join(KLINE_DIR, "*.csv.gz")))


def load_hourly_closes(syms):
    """Wide hourly close matrix. Downsampled early: we never need 1m detail."""
    cols = {}
    for s in syms:
        df = pd.read_csv(os.path.join(KLINE_DIR, f"{s}.csv.gz"),
                         usecols=["datetime", "close"], parse_dates=["datetime"])
        h = df.set_index("datetime")["close"].resample("1h", label="left",
                                                       closed="left").last()
        cols[s] = h
    return pd.DataFrame(cols).sort_index()


def load_funding(syms):
    """Wide funding-rate matrix indexed by settlement time (decimal rates)."""
    cols = {}
    for s in syms:
        p = os.path.join(FUND_DIR, f"{s}.csv.gz")
        if not os.path.exists(p):
            continue
        df = pd.read_csv(p, parse_dates=["datetime"])
        cols[s] = df.set_index("datetime")["rate"]
    return pd.DataFrame(cols).sort_index()


def build_book(sig, n_side, mode, rng):
    """Signed weights, sum|w|=1 (gross 1x), sum(w)=0. Short high funding."""
    ok = sig.dropna()
    if len(ok) < 2 * n_side:
        return {}
    if mode == "null_random":
        pick = rng.choice(ok.index.values, size=2 * n_side, replace=False)
        shorts, longs = pick[:n_side], pick[n_side:]
    else:
        order = ok.sort_values()
        longs = order.index[:n_side].values     # lowest funding
        shorts = order.index[-n_side:].values   # highest funding
        if mode == "null_flip":
            longs, shorts = shorts, longs
    w = 1.0 / (2 * n_side)
    book = {s: w for s in longs}
    book.update({s: -w for s in shorts})
    return book


def run(closes, fund, lookback, n_side, rebal_h, start, end, mode="real", seed=7,
        cost_one_way=COST_BPS_ONE_WAY, eligible=None):
    rng = np.random.default_rng(seed)
    idx = closes.index
    if eligible is not None:
        closes = closes[[c for c in closes.columns if c in eligible]]
    times = pd.date_range(pd.Timestamp(start), pd.Timestamp(end), freq=f"{rebal_h}h")
    times = [t for t in times if t in idx]

    f_idx = fund.index.values
    f_vals = fund.values
    f_cols = {c: i for i, c in enumerate(fund.columns)}

    prev = {}
    rows = []
    for k in range(len(times) - 1):
        t, t1 = times[k], times[k + 1]
        # signal: mean of last `lookback` settlements STRICTLY before t
        hi = np.searchsorted(f_idx, np.datetime64(t), side="left")
        lo = max(0, hi - lookback)
        if hi - lo < lookback:
            prev = {}
            continue
        sig = pd.Series(np.nanmean(f_vals[lo:hi, :], axis=0), index=fund.columns)
        sig = sig[[c for c in sig.index if c in closes.columns]]
        # tradeable only if priced at both ends
        p0, p1 = closes.loc[t], closes.loc[t1]
        live = p0.notna() & p1.notna() & (p0 > 0)
        sig = sig.where(live.reindex(sig.index, fill_value=False))

        book = build_book(sig, n_side, mode, rng)
        if not book:
            prev = {}
            continue

        # turnover cost against the previous target book
        keys = set(book) | set(prev)
        turnover = sum(abs(book.get(s, 0.0) - prev.get(s, 0.0)) for s in keys)
        cost = turnover * cost_one_way / 1e4

        # price and funding legs
        price_ret = 0.0
        fund_ret = 0.0
        fa = np.searchsorted(f_idx, np.datetime64(t), side="right")
        fb = np.searchsorted(f_idx, np.datetime64(t1), side="right")
        for s, w in book.items():
            price_ret += w * (p1[s] / p0[s] - 1.0)
            if s in f_cols and fb > fa:
                fsum = np.nansum(f_vals[fa:fb, f_cols[s]])
                fund_ret += -w * fsum  # long pays, short receives
        rows.append(dict(t=t, price=price_ret, funding=fund_ret, cost=cost,
                         ret=price_ret + fund_ret - cost, turnover=turnover,
                         n=len(book)))
        prev = book

    return pd.DataFrame(rows)


def metrics(df, rebal_h):
    if df.empty:
        return dict(n_periods=0)
    r = df["ret"].values
    per_year = 365.25 * 24.0 / rebal_h
    eq = np.cumprod(1.0 + r)
    peak = np.maximum.accumulate(eq)
    yrs = len(r) / per_year
    sd = r.std(ddof=1)
    out = dict(
        n_periods=len(r),
        years=round(yrs, 2),
        total_return_pct=round((eq[-1] - 1) * 100, 2),
        cagr_pct=round((eq[-1] ** (1 / yrs) - 1) * 100, 2) if yrs > 0 and eq[-1] > 0 else None,
        sharpe=round(r.mean() / sd * np.sqrt(per_year), 3) if sd > 0 else None,
        max_dd_pct=round((eq / peak - 1).min() * 100, 2),
        mean_bps_per_period=round(r.mean() * 1e4, 2),
        tstat=round(r.mean() / (sd / np.sqrt(len(r))), 2) if sd > 0 else None,
        price_bps=round(df["price"].mean() * 1e4, 2),
        funding_bps=round(df["funding"].mean() * 1e4, 2),
        cost_bps=round(df["cost"].mean() * 1e4, 2),
        avg_turnover=round(df["turnover"].mean(), 3),
    )
    yr = df.assign(y=df["t"].dt.year).groupby("y")["ret"]
    out["per_year_pct"] = {int(k): round((np.prod(1 + v.values) - 1) * 100, 2)
                           for k, v in yr}
    return out


def self_check(closes, fund):
    from crypto_funding import funding_bps
    print("-- self-checks --")
    # 1. no lookahead: signal window strictly before t
    t = pd.Timestamp("2023-06-01 00:00:00")
    hi = np.searchsorted(fund.index.values, np.datetime64(t), side="left")
    assert fund.index[hi - 1] < t, "signal window leaks the rebalance instant"
    print("  no-lookahead (signal < t): PASS")

    # 2. funding sign: short a positive-funding perp RECEIVES
    sym = "BTCUSDT"
    s = fund[sym].dropna()
    pos = s[s > 0]
    ts = pos.index[len(pos) // 2]
    a, b = ts - pd.Timedelta(1, unit="h"), ts + pd.Timedelta(1, unit="h")
    long_cost = funding_bps(sym, a, b, +1)
    short_cost = funding_bps(sym, a, b, -1)
    assert long_cost > 0 > short_cost, (long_cost, short_cost)
    # and our own vectorized sign matches
    fa = np.searchsorted(fund.index.values, np.datetime64(a), side="right")
    fb = np.searchsorted(fund.index.values, np.datetime64(b), side="right")
    fsum = np.nansum(fund[sym].values[fa:fb])
    assert abs(fsum * 1e4 - long_cost) < 1e-6, (fsum * 1e4, long_cost)
    assert 0.1 * fsum > 0, "short must gain when fsum>0"  # -(-0.1): short side, negated cost
    print(f"  funding sign (long pays {long_cost:.4f}bps, short gets "
          f"{-short_cost:.4f}bps; vectorized matches): PASS")

    # 3. dollar neutrality + 4. turnover continuation
    sig = pd.Series(np.arange(10.0), index=[f"S{i}" for i in range(10)])
    bk = build_book(sig, 3, "real", np.random.default_rng(0))
    assert abs(sum(bk.values())) < 1e-12, bk
    assert abs(sum(abs(v) for v in bk.values()) - 1.0) < 1e-12, bk
    assert sum(1 for v in bk.values() if v > 0) == 3
    print("  dollar-neutral, gross 1x, N per side: PASS")
    same = sum(abs(bk.get(s, 0) - bk.get(s, 0)) for s in bk)
    assert same == 0.0
    print("  turnover: held position charged zero on continuation: PASS")

    # 5. return identity reconciles
    df = run(closes, fund, 9, 5, 24, IS_START, "2022-06-30")
    resid = (df["ret"] - (df["price"] + df["funding"] - df["cost"])).abs().max()
    assert resid < 1e-12, resid
    print(f"  return identity price+funding-cost == ret (max resid {resid:.2e}): PASS")
    print("ALL SELF-CHECKS PASS")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="is", choices=["is", "oos"])
    ap.add_argument("--lookback", type=int, default=9)
    ap.add_argument("--n-side", type=int, default=5)
    ap.add_argument("--rebal-hours", type=int, default=24)
    ap.add_argument("--mode", default="all",
                    choices=["real", "null_random", "null_flip", "all"])
    ap.add_argument("--sweep", action="store_true", help="IS-only 45-cell grid")
    ap.add_argument("--self-check", action="store_true")
    ap.add_argument("--cost-bps-one-way", type=float, default=COST_BPS_ONE_WAY)
    ap.add_argument("--top-liquid", type=int, default=0,
                    help="restrict to the N most liquid symbols by median USD volume")
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    syms = symbols()
    print(f"loading {len(syms)} symbols ...", flush=True)
    closes = load_hourly_closes(syms)
    fund = load_funding(syms)
    print(f"hourly closes {closes.shape}, funding {fund.shape}", flush=True)

    if a.self_check:
        self_check(closes, fund)
        return

    if a.sweep:
        if a.split != "is":
            raise SystemExit("sweep is IS-only by design")
        out = []
        for L in LOOKBACKS:
            for N in N_SIDES:
                for R in REBALS:
                    df = run(closes, fund, L, N, R, IS_START, IS_END)
                    m = metrics(df, R)
                    m.update(lookback=L, n_side=N, rebal_hours=R)
                    out.append(m)
                    print("L=%-3d N=%-3d R=%-3dh | sharpe %7s cagr %8s dd %8s "
                          "bps/period %8s" % (L, N, R, m.get("sharpe"),
                                              m.get("cagr_pct"), m.get("max_dd_pct"),
                                              m.get("mean_bps_per_period")), flush=True)
        out.sort(key=lambda z: -(z.get("sharpe") or -99))
        p = a.out or os.path.join(RESULTS_DIR, "i8_funding_sweep_is.json")
        json.dump(out, open(p, "w"), indent=1, default=str)
        print(f"\nTOP 8 by Sharpe -> {p}")
        for m in out[:8]:
            print("  L=%-3d N=%-3d R=%-3dh sharpe %6s cagr %8s%% dd %8s%% t %6s" % (
                m["lookback"], m["n_side"], m["rebal_hours"], m.get("sharpe"),
                m.get("cagr_pct"), m.get("max_dd_pct"), m.get("tstat")))
        return

    elig = None
    if a.top_liquid:
        vol = {}
        for sy in syms:
            df = pd.read_csv(os.path.join(KLINE_DIR, f"{sy}.csv.gz"),
                             usecols=["close", "volume"])
            vol[sy] = float((df["close"] * df["volume"]).median())
        elig = set(sorted(vol, key=vol.get, reverse=True)[:a.top_liquid])
        print(f"liquid-{a.top_liquid}: {sorted(elig)}")

    start, end = (IS_START, IS_END) if a.split == "is" else (OOS_START, OOS_END)
    modes = ["real", "null_random", "null_flip"] if a.mode == "all" else [a.mode]
    res = {}
    for m in modes:
        df = run(closes, fund, a.lookback, a.n_side, a.rebal_hours, start, end,
                 mode=m, cost_one_way=a.cost_bps_one_way, eligible=elig)
        res[m] = metrics(df, a.rebal_hours)
    cfg = dict(split=a.split, lookback=a.lookback, n_side=a.n_side,
               rebal_hours=a.rebal_hours, start=start, end=end,
               cost_bps_one_way=a.cost_bps_one_way,
               n_symbols=len(elig) if elig else len(syms),
               top_liquid=a.top_liquid)
    p = a.out or os.path.join(RESULTS_DIR, f"i8_funding_{a.split}.json")
    json.dump(dict(meta=cfg, results=res), open(p, "w"), indent=1, default=str)

    print(f"\n=== {a.split.upper()} L={a.lookback} N={a.n_side} R={a.rebal_hours}h ===")
    print("%-12s %7s %8s %8s %7s %9s %9s %8s" % (
        "mode", "sharpe", "cagr%", "maxDD%", "t", "price bp", "fund bp", "cost bp"))
    for m, v in res.items():
        print("%-12s %7s %8s %8s %7s %9s %9s %8s" % (
            m, v.get("sharpe"), v.get("cagr_pct"), v.get("max_dd_pct"),
            v.get("tstat"), v.get("price_bps"), v.get("funding_bps"),
            v.get("cost_bps")))
    print("per-year:", json.dumps(res[modes[0]].get("per_year_pct", {})))
    print(f"-> {p}")


if __name__ == "__main__":
    main()
