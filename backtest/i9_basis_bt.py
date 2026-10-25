#!/usr/bin/env python
"""Cash-and-carry basis trade on Binance: LONG SPOT / SHORT PERP.

Why this shape. The cross-sectional funding book (i8_funding_bt.py) found the
funding-carry leg positive in 6 of 6 cuts (IS and OOS, three universe widths)
while the PRICE leg flipped sign across splits and killed it. So delete the
price leg: hold the same asset long on spot and short on the perp. Directional
exposure nets out, and what remains is the funding stream the short perp
RECEIVES, plus a small basis (perp-spot) spread.

This is a carry trade, not a directional signal - a different animal from
everything else in the registry.

Entry: trailing mean funding over the last L settlements >= THRESH bps.
Exit:  trailing mean funding < 0, or MAXH hours elapsed, whichever first.
Sizing: equal notional per open pair, capped at N concurrent pairs.

Costs: 8bps one-way per leg by default. A pair is 2 legs in + 2 legs out, so a
full round trip is 4 x 8 = 32bps of the pair notional. That is the bar the
carry has to clear, and it is why holds must run long.

Funding accrues to the SHORT perp leg: positive rate = credit to us.
Basis P&L = (perp_ret - spot_ret) with our signs = spot_ret - perp_ret ... see
pair_pnl() for the explicit derivation.

IS 2022-01-01..2024-12-31, OOS 2025-01-01..2026-07-31. Select on IS only.
"""
import argparse
import glob
import json
import os

import numpy as np
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
PERP_DIR = os.path.join(BASE, "data", "crypto_1m")
SPOT_DIR = os.path.join(BASE, "data", "crypto_spot_1h")
FUND_DIR = os.path.join(BASE, "data", "crypto_funding")
RESULTS_DIR = os.path.join(BASE, "results")

IS_START, IS_END = "2022-01-01", "2024-12-31"
OOS_START, OOS_END = "2025-01-01", "2026-07-31"

COST_ONE_WAY = 8.0        # bps per leg per side
LEGS_ROUND_TRIP = 4       # spot in, perp in, spot out, perp out

THRESHOLDS = [0.0, 0.5, 1.0, 2.0]   # bps per 8h, trailing mean
LOOKBACKS = [3, 9, 21]              # settlements
MAX_HOLDS = [72, 240, 720]          # hours


def symbols():
    sp = {os.path.basename(p).replace(".csv.gz", "")
          for p in glob.glob(os.path.join(SPOT_DIR, "*.csv.gz"))}
    pp = {os.path.basename(p).replace(".csv.gz", "")
          for p in glob.glob(os.path.join(PERP_DIR, "*.csv.gz"))}
    fu = {os.path.basename(p).replace(".csv.gz", "")
          for p in glob.glob(os.path.join(FUND_DIR, "*.csv.gz"))}
    return sorted(sp & pp & fu)


def load_all(syms):
    """Hourly spot and perp closes on a common index, plus funding rates."""
    spot, perp, fund = {}, {}, {}
    for s in syms:
        sd = pd.read_csv(os.path.join(SPOT_DIR, f"{s}.csv.gz"),
                         parse_dates=["datetime"])
        spot[s] = sd.set_index("datetime")["close"]
        pd_ = pd.read_csv(os.path.join(PERP_DIR, f"{s}.csv.gz"),
                          usecols=["datetime", "close"], parse_dates=["datetime"])
        perp[s] = (pd_.set_index("datetime")["close"]
                   .resample("1h", label="left", closed="left").last())
        fd = pd.read_csv(os.path.join(FUND_DIR, f"{s}.csv.gz"),
                         parse_dates=["datetime"])
        fund[s] = fd.set_index("datetime")["rate"]
    return (pd.DataFrame(spot).sort_index(),
            pd.DataFrame(perp).sort_index(),
            pd.DataFrame(fund).sort_index())


def pair_pnl(sp0, sp1, pp0, pp1, fsum):
    """Return of one equal-notional long-spot / short-perp pair, in decimal.

    Long spot leg  : +(sp1/sp0 - 1)
    Short perp leg : -(pp1/pp0 - 1)
    Funding        : short perp RECEIVES the rate sum when rates are positive.
    Notional is 1 unit on EACH leg, so the pair uses 2 units of gross exposure;
    we report return per unit of gross, hence the /2.
    """
    spot_ret = sp1 / sp0 - 1.0
    perp_ret = pp1 / pp0 - 1.0
    return (spot_ret - perp_ret + fsum) / 2.0


def run(spot, perp, fund, lookback, thresh_bps, max_hold_h, n_max,
        start, end, mode="real", seed=7, cost_one_way=COST_ONE_WAY):
    """Hourly sweep. Open pairs when carry signal fires, close on rule."""
    rng = np.random.default_rng(seed)
    idx = spot.index[(spot.index >= pd.Timestamp(start)) &
                     (spot.index <= pd.Timestamp(end))]
    syms = list(spot.columns)
    f_idx = fund.index.values
    f_col = {c: i for i, c in enumerate(fund.columns)}
    f_val = fund.values
    thresh = thresh_bps / 1e4

    open_pos = {}   # sym -> dict(t0, sp0, pp0)
    trades = []
    # only evaluate every 8h (funding cadence); cheap and matches the mechanism
    for t in idx[::8]:
        hi = np.searchsorted(f_idx, np.datetime64(t), side="left")
        lo = max(0, hi - lookback)
        if hi - lo < lookback:
            continue
        sig = np.nanmean(f_val[lo:hi, :], axis=0)   # strictly before t
        sig = pd.Series(sig, index=fund.columns)

        sp_now, pp_now = spot.loc[t], perp.loc[t]

        # ---- exits first, so a closing slot frees up for a new entry
        for s in list(open_pos):
            p = open_pos[s]
            held_h = (t - p["t0"]) / pd.Timedelta(1, unit="h")
            sig_s = sig.get(s, np.nan)
            expired = held_h >= max_hold_h
            turned = (not np.isnan(sig_s)) and sig_s < 0
            if not (expired or turned):
                continue
            if np.isnan(sp_now.get(s, np.nan)) or np.isnan(pp_now.get(s, np.nan)):
                continue
            fa = np.searchsorted(f_idx, np.datetime64(p["t0"]), side="right")
            fb = np.searchsorted(f_idx, np.datetime64(t), side="right")
            fsum = np.nansum(f_val[fa:fb, f_col[s]]) if s in f_col else 0.0
            gross = pair_pnl(p["sp0"], sp_now[s], p["pp0"], pp_now[s], fsum)
            cost = LEGS_ROUND_TRIP * cost_one_way / 1e4 / 2.0  # per gross unit
            trades.append(dict(sym=s, t0=p["t0"], t1=t, hold_h=held_h,
                               gross=gross, funding=fsum / 2.0,
                               basis=(sp_now[s] / p["sp0"] - pp_now[s] / p["pp0"]) / 2.0,
                               cost=cost, net=gross - cost))
            del open_pos[s]

        # ---- entries
        room = n_max - len(open_pos)
        if room <= 0:
            continue
        elig = [s for s in syms
                if s not in open_pos
                and not np.isnan(sig.get(s, np.nan))
                and not np.isnan(sp_now.get(s, np.nan))
                and not np.isnan(pp_now.get(s, np.nan))]
        if mode == "null_random":
            cand = list(rng.permutation(elig))[:room]
        elif mode == "null_flip":
            # invert the rule: enter the LOWEST carry names (should lose)
            cand = sorted([s for s in elig if sig[s] <= -thresh],
                          key=lambda s: sig[s])[:room]
        else:
            cand = sorted([s for s in elig if sig[s] >= thresh],
                          key=lambda s: -sig[s])[:room]
        for s in cand:
            open_pos[s] = dict(t0=t, sp0=sp_now[s], pp0=pp_now[s])

    return pd.DataFrame(trades)


def metrics(tr, n_max, start, end):
    if tr.empty:
        return dict(n=0)
    yrs = (pd.Timestamp(end) - pd.Timestamp(start)) / pd.Timedelta(365.25, unit="D")
    net = tr["net"].values
    sd = net.std(ddof=1)
    # portfolio: capital split across n_max slots, returns compound per slot
    tot = net.sum() / n_max
    out = dict(
        n=int(len(tr)),
        years=round(float(yrs), 2),
        net_bps_per_trade=round(float(net.mean() * 1e4), 2),
        gross_bps_per_trade=round(float(tr["gross"].mean() * 1e4), 2),
        funding_bps_per_trade=round(float(tr["funding"].mean() * 1e4), 2),
        basis_bps_per_trade=round(float(tr["basis"].mean() * 1e4), 2),
        cost_bps_per_trade=round(float(tr["cost"].mean() * 1e4), 2),
        tstat=round(float(net.mean() / (sd / np.sqrt(len(net)))), 2) if sd > 0 else None,
        frac_pos=round(float((net > 0).mean()), 3),
        avg_hold_h=round(float(tr["hold_h"].mean()), 1),
        simple_return_pct=round(float(tot * 100), 2),
        simple_cagr_pct=round(float(tot / yrs * 100), 2),
        pf=round(float(net[net > 0].sum() / -net[net < 0].sum()), 3)
        if (net < 0).any() else None,
        n_symbols_pos=int(sum(1 for _, g in tr.groupby("sym")
                              if g["net"].mean() > 0)),
        n_symbols=int(tr["sym"].nunique()),
    )
    yr = tr.assign(y=tr["t1"].dt.year).groupby("y")["net"]
    out["per_year_bps"] = {int(k): round(float(v.mean() * 1e4), 2) for k, v in yr}
    out["per_year_n"] = {int(k): int(len(v)) for k, v in yr}
    return out


def self_check(spot, perp, fund):
    print("-- self-checks --")
    t = pd.Timestamp("2023-06-01 00:00:00")
    hi = np.searchsorted(fund.index.values, np.datetime64(t), side="left")
    assert fund.index[hi - 1] < t
    print("  no-lookahead (signal window strictly < t): PASS")

    # pair identity: if spot and perp move identically, P&L is pure funding
    r = pair_pnl(100.0, 110.0, 200.0, 220.0, 0.0)
    assert abs(r) < 1e-12, r
    print("  delta-neutral: identical spot/perp move nets to zero: PASS")
    r = pair_pnl(100.0, 100.0, 200.0, 200.0, 0.0030)
    assert abs(r - 0.0015) < 1e-12, r
    print("  funding accrues to short perp leg (30bps -> 15bps/gross): PASS")

    # a spot rally with perp flat is a gain; perp rally with spot flat is a loss
    assert pair_pnl(100, 101, 200, 200, 0) > 0
    assert pair_pnl(100, 100, 200, 202, 0) < 0
    print("  basis signs correct (long spot, short perp): PASS")

    # cost: 4 legs at 8bps over 2 gross units = 16bps per gross unit
    assert abs(LEGS_ROUND_TRIP * COST_ONE_WAY / 2.0 - 16.0) < 1e-12
    print("  round-trip cost = 4 legs x 8bps / 2 gross = 16bps: PASS")

    tr = run(spot, perp, fund, 9, 1.0, 240, 10, IS_START, "2022-06-30")
    assert not tr.empty
    resid = (tr["net"] - (tr["gross"] - tr["cost"])).abs().max()
    assert resid < 1e-12, resid
    print(f"  net == gross - cost (max resid {resid:.2e}): PASS")
    assert (tr["hold_h"] > 0).all() and (tr["t1"] > tr["t0"]).all()
    print("  every trade has positive hold and t1 > t0: PASS")
    print("ALL SELF-CHECKS PASS")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="is", choices=["is", "oos"])
    ap.add_argument("--lookback", type=int, default=9)
    ap.add_argument("--thresh-bps", type=float, default=1.0)
    ap.add_argument("--max-hold-h", type=int, default=240)
    ap.add_argument("--n-max", type=int, default=10)
    ap.add_argument("--mode", default="all",
                    choices=["real", "null_random", "null_flip", "all"])
    ap.add_argument("--cost-one-way", type=float, default=COST_ONE_WAY)
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--self-check", action="store_true")
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    syms = symbols()
    print(f"loading {len(syms)} symbols with spot+perp+funding ...", flush=True)
    spot, perp, fund = load_all(syms)
    common = spot.index.intersection(perp.index)
    spot, perp = spot.loc[common], perp.loc[common]
    print(f"spot {spot.shape} perp {perp.shape} fund {fund.shape}", flush=True)

    if a.self_check:
        self_check(spot, perp, fund)
        return

    if a.sweep:
        if a.split != "is":
            raise SystemExit("sweep is IS-only by design")
        rows = []
        for L in LOOKBACKS:
            for th in THRESHOLDS:
                for mh in MAX_HOLDS:
                    tr = run(spot, perp, fund, L, th, mh, a.n_max, IS_START, IS_END)
                    m = metrics(tr, a.n_max, IS_START, IS_END)
                    m.update(lookback=L, thresh_bps=th, max_hold_h=mh)
                    rows.append(m)
                    print("L=%-3d th=%-4s maxH=%-4d | n=%-5s net %7s t %6s "
                          "cagr %7s%%" % (L, th, mh, m.get("n"),
                                          m.get("net_bps_per_trade"),
                                          m.get("tstat"),
                                          m.get("simple_cagr_pct")), flush=True)
        rows.sort(key=lambda z: -(z.get("simple_cagr_pct") or -1e9))
        p = a.out or os.path.join(RESULTS_DIR, "i9_basis_sweep_is.json")
        json.dump(rows, open(p, "w"), indent=1, default=str)
        print(f"\nTOP 8 by simple CAGR -> {p}")
        for m in rows[:8]:
            print("  L=%-3d th=%-4s maxH=%-4d n=%-5s net %7sbps t %6s cagr %7s%% "
                  "hold %6sh" % (m["lookback"], m["thresh_bps"], m["max_hold_h"],
                                 m.get("n"), m.get("net_bps_per_trade"),
                                 m.get("tstat"), m.get("simple_cagr_pct"),
                                 m.get("avg_hold_h")))
        return

    start, end = (IS_START, IS_END) if a.split == "is" else (OOS_START, OOS_END)
    modes = ["real", "null_random", "null_flip"] if a.mode == "all" else [a.mode]
    res = {}
    for m in modes:
        tr = run(spot, perp, fund, a.lookback, a.thresh_bps, a.max_hold_h,
                 a.n_max, start, end, mode=m, cost_one_way=a.cost_one_way)
        res[m] = metrics(tr, a.n_max, start, end)
    meta = dict(split=a.split, lookback=a.lookback, thresh_bps=a.thresh_bps,
                max_hold_h=a.max_hold_h, n_max=a.n_max, start=start, end=end,
                cost_one_way=a.cost_one_way, n_symbols=len(syms))
    p = a.out or os.path.join(RESULTS_DIR, f"i9_basis_{a.split}.json")
    json.dump(dict(meta=meta, results=res), open(p, "w"), indent=1, default=str)

    print(f"\n=== {a.split.upper()} L={a.lookback} th={a.thresh_bps}bps "
          f"maxH={a.max_hold_h}h N={a.n_max} cost={a.cost_one_way}bps/leg ===")
    print("%-12s %6s %9s %8s %6s %8s %9s %8s %8s" % (
        "mode", "n", "net bps", "t", "PF", "fund bp", "basis bp", "cagr%", "hold h"))
    for m, v in res.items():
        print("%-12s %6s %9s %8s %6s %8s %9s %8s %8s" % (
            m, v.get("n"), v.get("net_bps_per_trade"), v.get("tstat"),
            v.get("pf"), v.get("funding_bps_per_trade"),
            v.get("basis_bps_per_trade"), v.get("simple_cagr_pct"),
            v.get("avg_hold_h")))
    r0 = res[modes[0]]
    print("per-year net bps:", json.dumps(r0.get("per_year_bps", {})))
    print("symbols positive: %s/%s" % (r0.get("n_symbols_pos"), r0.get("n_symbols")))
    print(f"-> {p}")


if __name__ == "__main__":
    main()
