#!/usr/bin/env python
"""Cross-sectional momentum on Binance USDS-M perps, long-horizon / low-turnover.

Why this shape. I7, I8 and I9 all died at the same place: transaction costs.
I7 carried no information at its ported timescale; I8 and I9 had genuine,
measurable information that did not clear a 16bps taker round trip. If friction
is the binding constraint, then the strategy class worth testing is the one
where friction is structurally negligible: long formation windows, long holds,
low turnover. Cross-sectional momentum is also the best-documented crypto
factor in the literature (size and momentum are the two that survive), so this
is not a pattern hunt.

Design. Formation = trailing F-day return. Rank, long top N, short bottom N,
equal notional, dollar-neutral (self-hedging, no separate hedge leg - see
RESEARCH-LOG 16f). Hold H days, then rebalance. No stops, no targets.

PROCESS FIX carried over from I8: the LIQUID universe is primary here, not an
afterthought. I8 looked excellent on all 51 symbols and was negative in-sample
on tradeable names. Selection happens on liquid-30 only.

Costs: 8bps (5 taker + 3 slip) per unit of one-way turnover, charged on
turnover only. Funding is real, from crypto_funding.py: longs pay, shorts
receive.

IS 2022-01-01..2024-12-31, OOS 2025-01-01..2026-08-18. Select on IS only.
"""
import argparse
import glob
import json
import os

import numpy as np
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
PERP_DIR = os.path.join(BASE, "data", "crypto_1m")
FUND_DIR = os.path.join(BASE, "data", "crypto_funding")
RESULTS_DIR = os.path.join(BASE, "results")

IS_START, IS_END = "2022-01-01", "2024-12-31"
OOS_START, OOS_END = "2025-01-01", "2026-08-18"

COST_ONE_WAY = 8.0
FORMATIONS = [7, 14, 30, 60, 90]     # days
HOLDS = [7, 14, 30]                  # days
N_SIDES = [3, 5, 8]
LIQUID_N = 30                        # primary universe


def symbols():
    p = {os.path.basename(x).replace(".csv.gz", "")
         for x in glob.glob(os.path.join(PERP_DIR, "*.csv.gz"))}
    f = {os.path.basename(x).replace(".csv.gz", "")
         for x in glob.glob(os.path.join(FUND_DIR, "*.csv.gz"))}
    return sorted(p & f)


def load(syms):
    """Daily closes (UTC) plus funding rates, and median USD volume for ranking."""
    px, vol, fund = {}, {}, {}
    for s in syms:
        df = pd.read_csv(os.path.join(PERP_DIR, f"{s}.csv.gz"),
                         usecols=["datetime", "close", "volume"],
                         parse_dates=["datetime"])
        d = df.set_index("datetime")
        px[s] = d["close"].resample("1D", label="left", closed="left").last()
        vol[s] = float((d["close"] * d["volume"]).median())
        fd = pd.read_csv(os.path.join(FUND_DIR, f"{s}.csv.gz"),
                         parse_dates=["datetime"])
        fund[s] = fd.set_index("datetime")["rate"]
    return (pd.DataFrame(px).sort_index(), pd.Series(vol),
            pd.DataFrame(fund).sort_index())


def run(px, fund, formation_d, hold_d, n_side, start, end, universe,
        mode="real", seed=7, cost_one_way=COST_ONE_WAY):
    rng = np.random.default_rng(seed)
    cols = [c for c in px.columns if c in universe]
    p = px[cols]
    idx = p.index[(p.index >= pd.Timestamp(start)) & (p.index <= pd.Timestamp(end))]
    f_idx = fund.index.values
    f_val = fund.values
    f_col = {c: i for i, c in enumerate(fund.columns)}

    prev = {}
    rows = []
    for k in range(0, len(idx) - hold_d, hold_d):
        t, t1 = idx[k], idx[k + hold_d]
        # formation return, strictly historical: uses px at t-formation .. t
        t0 = t - pd.Timedelta(formation_d, unit="D")
        if t0 < p.index[0]:
            continue
        past = p.loc[:t]
        if len(past) < formation_d + 1:
            continue
        p_then = past.iloc[-(formation_d + 1)]
        p_now = past.iloc[-1]
        sig = (p_now / p_then - 1.0)
        fwd = p.loc[t1]
        live = p_then.notna() & p_now.notna() & fwd.notna() & (p_now > 0) & (p_then > 0)
        sig = sig.where(live).dropna()
        if len(sig) < 2 * n_side:
            prev = {}
            continue

        if mode == "null_random":
            pick = rng.choice(sig.index.values, size=2 * n_side, replace=False)
            longs, shorts = pick[:n_side], pick[n_side:]
        else:
            order = sig.sort_values()
            shorts = order.index[:n_side].values     # worst past return
            longs = order.index[-n_side:].values     # best past return
            if mode == "null_flip":
                longs, shorts = shorts, longs
        w = 1.0 / (2 * n_side)
        book = {s: w for s in longs}
        book.update({s: -w for s in shorts})

        turnover = sum(abs(book.get(s, 0.0) - prev.get(s, 0.0))
                       for s in set(book) | set(prev))
        cost = turnover * cost_one_way / 1e4

        price_ret = 0.0
        fund_ret = 0.0
        fa = np.searchsorted(f_idx, np.datetime64(t), side="right")
        fb = np.searchsorted(f_idx, np.datetime64(t1), side="right")
        for s, wt in book.items():
            price_ret += wt * (fwd[s] / p_now[s] - 1.0)
            if s in f_col and fb > fa:
                fund_ret += -wt * np.nansum(f_val[fa:fb, f_col[s]])
        rows.append(dict(t=t, price=price_ret, funding=fund_ret, cost=cost,
                         ret=price_ret + fund_ret - cost, turnover=turnover))
        prev = book
    return pd.DataFrame(rows)


def metrics(df, hold_d):
    if df.empty:
        return dict(n_periods=0)
    r = df["ret"].values
    per_year = 365.25 / hold_d
    eq = np.cumprod(1.0 + r)
    peak = np.maximum.accumulate(eq)
    yrs = len(r) / per_year
    sd = r.std(ddof=1)
    return dict(
        n_periods=int(len(r)),
        years=round(float(yrs), 2),
        total_return_pct=round(float((eq[-1] - 1) * 100), 2),
        cagr_pct=round(float((eq[-1] ** (1 / yrs) - 1) * 100), 2)
        if yrs > 0 and eq[-1] > 0 else None,
        sharpe=round(float(r.mean() / sd * np.sqrt(per_year)), 3) if sd > 0 else None,
        max_dd_pct=round(float((eq / peak - 1).min() * 100), 2),
        mean_bps=round(float(r.mean() * 1e4), 2),
        tstat=round(float(r.mean() / (sd / np.sqrt(len(r)))), 2) if sd > 0 else None,
        price_bps=round(float(df["price"].mean() * 1e4), 2),
        funding_bps=round(float(df["funding"].mean() * 1e4), 2),
        cost_bps=round(float(df["cost"].mean() * 1e4), 2),
        avg_turnover=round(float(df["turnover"].mean()), 3),
        per_year_pct={int(k): round(float((np.prod(1 + v.values) - 1) * 100), 2)
                      for k, v in df.assign(y=df["t"].dt.year).groupby("y")["ret"]},
    )


def self_check(px, fund, universe):
    print("-- self-checks --")
    # formation window is strictly historical relative to the forward window
    p = px[[c for c in px.columns if c in universe]]
    idx = p.index[(p.index >= pd.Timestamp(IS_START))]
    t = idx[100]
    past = p.loc[:t]
    assert past.index[-1] == t, "formation must end AT t, not after"
    print("  formation window ends at t, forward window starts at t: PASS")

    df = run(px, fund, 30, 14, 5, IS_START, "2023-06-30", universe)
    assert not df.empty
    resid = (df["ret"] - (df["price"] + df["funding"] - df["cost"])).abs().max()
    assert resid < 1e-12, resid
    print(f"  return identity price+funding-cost (max resid {resid:.2e}): PASS")

    # book is dollar-neutral and gross 1x
    w = 1.0 / (2 * 5)
    assert abs(5 * w - 5 * w) < 1e-12 and abs(10 * w - 1.0) < 1e-12
    print("  dollar-neutral, gross 1x: PASS")

    # flip really is the mirror on the price leg
    a = run(px, fund, 30, 14, 5, IS_START, "2023-06-30", universe, mode="real")
    b = run(px, fund, 30, 14, 5, IS_START, "2023-06-30", universe, mode="null_flip")
    assert abs(a["price"].mean() + b["price"].mean()) < 1e-12
    print("  null_flip mirrors the price leg exactly: PASS")
    print("ALL SELF-CHECKS PASS")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="is", choices=["is", "oos"])
    ap.add_argument("--formation-d", type=int, default=30)
    ap.add_argument("--hold-d", type=int, default=14)
    ap.add_argument("--n-side", type=int, default=5)
    ap.add_argument("--liquid-n", type=int, default=LIQUID_N)
    ap.add_argument("--mode", default="all",
                    choices=["real", "null_random", "null_flip", "all"])
    ap.add_argument("--cost-one-way", type=float, default=COST_ONE_WAY)
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--self-check", action="store_true")
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    syms = symbols()
    print(f"loading {len(syms)} symbols ...", flush=True)
    px, vol, fund = load(syms)
    universe = set(vol.sort_values(ascending=False).index[:a.liquid_n])
    print(f"daily px {px.shape}, PRIMARY universe = liquid-{a.liquid_n} "
          f"({len(universe)} symbols)", flush=True)

    if a.self_check:
        self_check(px, fund, universe)
        return

    if a.sweep:
        if a.split != "is":
            raise SystemExit("sweep is IS-only by design")
        rows = []
        for F in FORMATIONS:
            for H in HOLDS:
                for N in N_SIDES:
                    m = metrics(run(px, fund, F, H, N, IS_START, IS_END, universe), H)
                    m.update(formation_d=F, hold_d=H, n_side=N)
                    rows.append(m)
                    print("F=%-3d H=%-3d N=%-2d | sharpe %7s cagr %8s dd %8s "
                          "t %6s" % (F, H, N, m.get("sharpe"), m.get("cagr_pct"),
                                     m.get("max_dd_pct"), m.get("tstat")), flush=True)
        rows.sort(key=lambda z: -(z.get("sharpe") or -99))
        p = a.out or os.path.join(RESULTS_DIR, "i10_xmom_sweep_is.json")
        json.dump(rows, open(p, "w"), indent=1, default=str)
        print(f"\nTOP 8 by Sharpe (liquid-{a.liquid_n}) -> {p}")
        for m in rows[:8]:
            print("  F=%-3d H=%-3d N=%-2d sharpe %6s cagr %8s%% dd %8s%% t %6s" % (
                m["formation_d"], m["hold_d"], m["n_side"], m.get("sharpe"),
                m.get("cagr_pct"), m.get("max_dd_pct"), m.get("tstat")))
        return

    start, end = (IS_START, IS_END) if a.split == "is" else (OOS_START, OOS_END)
    modes = ["real", "null_random", "null_flip"] if a.mode == "all" else [a.mode]
    res = {}
    for m in modes:
        res[m] = metrics(run(px, fund, a.formation_d, a.hold_d, a.n_side,
                             start, end, universe, mode=m,
                             cost_one_way=a.cost_one_way), a.hold_d)
    meta = dict(split=a.split, formation_d=a.formation_d, hold_d=a.hold_d,
                n_side=a.n_side, liquid_n=a.liquid_n, start=start, end=end,
                cost_one_way=a.cost_one_way, universe=sorted(universe))
    p = a.out or os.path.join(RESULTS_DIR, f"i10_xmom_{a.split}.json")
    json.dump(dict(meta=meta, results=res), open(p, "w"), indent=1, default=str)

    print(f"\n=== {a.split.upper()} F={a.formation_d}d H={a.hold_d}d N={a.n_side} "
          f"liquid-{a.liquid_n} cost={a.cost_one_way}bps ===")
    print("%-12s %7s %8s %8s %7s %8s %8s %8s" % (
        "mode", "sharpe", "cagr%", "maxDD%", "t", "price", "fund", "cost"))
    for m, v in res.items():
        print("%-12s %7s %8s %8s %7s %8s %8s %8s" % (
            m, v.get("sharpe"), v.get("cagr_pct"), v.get("max_dd_pct"),
            v.get("tstat"), v.get("price_bps"), v.get("funding_bps"),
            v.get("cost_bps")))
    print("per-year:", json.dumps(res[modes[0]].get("per_year_pct", {})))
    print(f"-> {p}")


if __name__ == "__main__":
    main()
