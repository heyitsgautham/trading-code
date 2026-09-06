#!/usr/bin/env python3.11
"""I24-b multi-market 1-minute sweep -- exactly per docs/PREREG-I24-b.md.

Markets : M-CRYPTO 52 Binance USDT-M perps (data/crypto_1m, 2022-01..2026-08),
          M-FX 10 majors (data/fx_1m, 2015-01..2026-08). Decision bars = 5m
          resampled ONCE per symbol, pickled beside the raw archives.
          M-NSE excluded by citation (RESEARCH-LOG sections 1-18).
Strategy: fixed-hold families A/B/C/E + cross-sectional rotation D (crypto only).
          Signals on CLOSED 5m bars, fill next bar, ONE position per symbol at a
          time (skip-busy). Costs: crypto 16 bps RT (x1.5 = 24 gate stress);
          FX 1.2-2.5 pips RT per pair as base PREREG-I24 section 4.
Splits  : IS entries < 2025-01-01 (crypto) / same for FX; OOS physically locked
          out of sweep mode. Single deliberate read: --stage oos --cell KEY.

Run from backtest/:  python3.11 i24b_micro_bt.py --market crypto [--stage oos --cell KEY]
                     python3.11 i24b_micro_bt.py --selftest
"""

import argparse
import math
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
RESULTS_DIR = HERE / "results"
OOS_START = pd.Timestamp("2025-01-01")
STRESS = 1.5

FX_PAIRS = {  # pair -> RT pips (PREREG-I24 section 4)
    "EURUSD": (1.2, 1e-4), "GBPUSD": (1.5, 1e-4), "USDJPY": (1.2, 1e-2),
    "USDCHF": (1.4, 1e-4), "AUDUSD": (1.5, 1e-4), "USDCAD": (1.6, 1e-4),
    "NZDUSD": (2.0, 1e-4), "EURJPY": (2.0, 1e-2), "EURGBP": (1.8, 1e-4),
    "GBPJPY": (2.5, 1e-2),
}
CRYPTO_COST_BPS = 16.0


# ---------------------------------------------------------------- data ------
def _resample_5m(df):
    o = df.resample("5min").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    return o


def load_crypto():
    """{sym: 5m OHLC DataFrame} with per-symbol pickle cache."""
    src = HERE / "data" / "crypto_1m"
    cache = src / "_cache_i24b"
    cache.mkdir(parents=True, exist_ok=True)
    out = {}
    for gz in sorted(src.glob("*.csv.gz")):
        sym = gz.stem.replace(".csv", "")
        pq = cache / f"{sym}.pkl"
        if pq.exists() and pq.stat().st_mtime >= gz.stat().st_mtime:
            out[sym] = pd.read_pickle(pq)
            continue
        m1 = pd.read_csv(gz, parse_dates=["datetime"]).set_index("datetime")
        d = _resample_5m(m1[["open", "high", "low", "close"]].astype("float32"))
        out[sym] = d
        tmp = pq.with_suffix(f".tmp{os.getpid()}")
        pd.to_pickle(d, tmp)
        os.replace(tmp, pq)
        print(f"  {sym}: {len(m1)}x1m -> {len(d)}x5m", flush=True)
    return out


def load_fx():
    src = HERE / "data" / "fx_1m"
    cache = src / "_cache_i24b"
    cache.mkdir(parents=True, exist_ok=True)
    out = {}
    for pair in FX_PAIRS:
        gz = src / f"{pair}.csv.gz"
        pq = cache / f"{pair}.pkl"
        if pq.exists() and pq.stat().st_mtime >= gz.stat().st_mtime:
            out[pair] = pd.read_pickle(pq)
            continue
        m1 = pd.read_csv(gz, parse_dates=["datetime"]).set_index("datetime")
        d = _resample_5m(m1[["open", "high", "low", "close"]])
        out[pair] = d
        tmp = pq.with_suffix(f".tmp{os.getpid()}")
        pd.to_pickle(d, tmp)
        os.replace(tmp, pq)
        print(f"  {pair}: {len(m1)}x1m -> {len(d)}x5m", flush=True)
    return out


# ----------------------------------------------------------- simulator ------
def fixed_hold(sym, index, c, mask, H, rt):
    """One-position-at-a-time fixed-hold trades from a +/-1 decision mask.
    Decision at close[t] -> round trip close[t] .. close[t+H]."""
    idx = np.flatnonzero(mask)
    n = len(c)
    out = []
    busy = -1
    for t in idx:
        if t <= busy:
            continue
        x = t + H
        if x >= n:
            break
        s = int(mask[t])
        gross = s * (c[x] / c[t] - 1) * 1e4
        ts = index[t]
        out.append({"pair": sym, "side": s, "entry_ts": ts,
                    "gross_bps": gross, "net_bps": gross - rt,
                    "net_stress": gross - STRESS * rt,
                    "reason": "signal", "year": ts.year})
        busy = x
    return out


def masks_for(d, L_set=(12, 48)):
    """Precomputed per-symbol signal ingredients on 5m bars."""
    c = d["close"]
    ret = c.pct_change()
    out = {"ret": ret, "atr": ret.abs().rolling(48).mean()}
    for L in set(L_set) | {3}:
        out[f"ret{L}"] = c.pct_change(L)
        out[f"z{L}"] = ret_L_z(ret, L)
    return out


def ret_L_z(ret, L):
    sig = ret.rolling(L).std() * math.sqrt(L)
    return ret.rolling(L).sum() / sig


def event_cells(sym, d, rt):
    """Yield (key, trades_list) for A/B/C/E families on one symbol."""
    c = d["close"].values.astype("float64")
    idx = d.index
    ret = d["close"].pct_change()
    atr = ret.abs().rolling(48).mean()
    hi, lo = d["high"].values.astype("float64"), d["low"].values.astype("float64")

    def zser(L):
        sig = ret.rolling(L).std() * math.sqrt(L)
        return (ret.rolling(L).sum() / sig).values

    z12, z48 = zser(12), zser(48)

    def run(key, mask, H):
        yield key, fixed_hold(sym, idx, c, mask, H, rt)

    for L, tag in ((3, "15m"), (12, "1h"), (48, "4h")):
        rl = ret.rolling(L).sum().values
        for H in (3, 12, 48):
            m = np.zeros(len(c), dtype=np.int8)
            m[2 * L:-1] = np.where(np.isfinite(rl[2 * L:-1]),
                                   np.sign(rl[2 * L:-1]), 0).astype(np.int8)
            yield from run(f"A_{tag}_H{H}", m, H)

    for zn, zv in (("12", z12), ("48", z48)):
        for H in (3, 12):
            m = np.zeros(len(c), dtype=np.int8)
            fin = np.isfinite(zv)
            m[fin] = np.where(zv[fin] <= -2, 1, np.where(zv[fin] >= 2, -1, 0)).astype(np.int8)
            yield from run(f"B_z{zn}_H{H}", m, H)

    for dn, D in (("48", 48), ("192", 192)):
        hh = pd.Series(hi).shift(1).rolling(D).max().values
        ll = pd.Series(lo).shift(1).rolling(D).min().values
        buf = 0.25 * ret.abs().rolling(D).mean().shift(1).values
        for H in (12, 48):
            m = np.zeros(len(c), dtype=np.int8)
            fin = np.isfinite(hh) & np.isfinite(buf)
            m[fin] = np.where(c[fin] > hh[fin] + buf[fin], 1,
                              np.where(c[fin] < ll[fin] - buf[fin], -1, 0)).astype(np.int8)
            yield from run(f"C_d{dn}_H{H}", m, H)


def xs_rotation(data, L, R=288, topk=5):
    """Cross-sectional momentum, crypto-only (family D of prereg): monthly-
    approx = every R 5m bars (1 day), rank trailing L-bar return, long top-k /
    short bottom-k, equal units, slot-averaged by universe size."""
    closes = pd.DataFrame({s: dd["close"] for s, dd in data.items()})
    rets = closes.pct_change()
    mom = closes.pct_change(L)
    syms = list(data)
    nslot = len(syms)
    half = {s: 0.5 * CRYPTO_COST_BPS / 1e4 for s in syms}
    cols, colsx = [], []
    pos = pd.DataFrame(0.0, index=closes.index, columns=syms)
    arr_mom = mom.values
    reb_idx = np.arange(0, len(closes), R)
    cur = np.zeros(len(syms))
    for k, t in enumerate(reb_idx):
        if t < L + 1:
            continue
        row = arr_mom[t]
        fin = np.isfinite(row)
        order = np.argsort(-np.where(fin, row, np.nan))[:len(fin)]
        valid = [i for i in order if fin[i]]
        if len(valid) < 2 * topk:
            continue
        lo = valid[-topk:]
        hi = valid[:topk]
        new = np.zeros(len(syms))
        new[hi] = 1.0
        new[lo] = -1.0
        t_end = reb_idx[k + 1] if k + 1 < len(reb_idx) else len(closes)
        pos.iloc[t:t_end] = new[np.newaxis, :]
        cur = new
    held = pos.shift(1).fillna(0.0)
    turn = (pos - held).abs()
    gross = (held * rets.fillna(0)).sum(axis=1)
    cost = sum(turn[s] * half[s] for s in syms)
    nd = (gross - cost) / nslot
    ns = (gross - cost * STRESS) / nslot
    tr_rows = []
    seg_a = None
    sign_arr = np.sign(pos.sum(axis=1).values)
    p = pos.values
    for t in range(1, len(p)):
        if not np.array_equal(p[t], p[t - 1]):
            if seg_a is not None:
                net = float(nd.iloc[seg_a:t].sum()) * 1e4
                trx = float(ns.iloc[seg_a:t].sum()) * 1e4
                tr_rows.append({"pair": "XSBOOK", "side": 0, "entry_ts": closes.index[seg_a],
                                "exit_ts": closes.index[t], "gross_bps": net,
                                "net_bps": net, "net_stress": trx,
                                "reason": "rebal",
                                "year": closes.index[seg_a].year})
            seg_a = t
    if seg_a is not None:
        net = float(nd.iloc[seg_a:].sum()) * 1e4
        tr_rows.append({"pair": "XSBOOK", "side": 0, "entry_ts": closes.index[seg_a],
                        "exit_ts": closes.index[-1], "gross_bps": net,
                        "net_bps": net, "net_stress": float(ns.iloc[seg_a:].sum()) * 1e4,
                        "reason": "rebal", "year": closes.index[seg_a].year})
    return nd, ns, pd.DataFrame(tr_rows)


# --------------------------------------------------------------- metrics ----
def summarize(cells_rows, market):
    rows = []
    for key, df in cells_rows.items():
        tri = df[df.entry_ts < OOS_START]
        if tri.empty:
            rows.append({"cell": key, "judge": 0.0, "n_IS": 0})
            continue
        t = tri.net_stress.mean() / tri.net_stress.std() * len(tri) ** 0.5 \
            if tri.net_stress.std() > 0 else 0.0
        ysum = tri.groupby("year").net_stress.mean()
        pf = (tri[tri.net_stress > 0].net_stress.sum()
              / max(1e-9, -tri[tri.net_stress <= 0].net_stress.sum()))
        rows.append({
            "cell": key, "judge": round(t, 2), "n_IS": len(tri),
            "net_x15": round(tri.net_stress.mean(), 2),
            "win%": int((tri.net_bps > 0).mean() * 100), "PF_x15": round(pf, 2),
            "best_yr": f"{ysum.idxmax()}:{round(ysum.max(), 1)}",
            "worst_yr": f"{ysum.idxmin()}:{round(ysum.min(), 1)}",
            "pos_yrs": f"{sum(1 for v in ysum if v > 0)}/{len(ysum)}"})
    out = pd.DataFrame(rows)
    pd.set_option("display.width", 220)
    print(out.sort_values("judge", ascending=False).to_string(index=False))
    RESULTS_DIR.mkdir(exist_ok=True)
    out.to_csv(RESULTS_DIR / f"i24b_{market}_sweep.csv", index=False)
    print(f"\n-> results/i24b_{market}_sweep.csv")


# ------------------------------------------------------------------ main ----
CELL_KEYS = ([f"A_{t}_H{h}" for t in ("15m", "1h", "4h") for h in (3, 12, 48)]
             + [f"B_z{z}_H{h}" for z in ("12", "48") for h in (3, 12)]
             + [f"C_d{d}_H{h}" for d in (48, 192) for h in (12, 48)]
             + ["XS_L63", "XS_L288"])


def collect(market):
    data = load_crypto() if market == "crypto" else load_fx()
    buckets = {k: [] for k in CELL_KEYS if not k.startswith("XS")}
    rt_map = ({s: CRYPTO_COST_BPS for s in data} if market == "crypto"
              else {p: pips * pip / float(dd["close"].median()) * 1e4
                    for p, (pips, pip) in FX_PAIRS.items()
                    for dd in [data[p]]})
    for sym, d in data.items():
        rt = rt_map[sym]
        for key, trades in event_cells(sym, d, rt):
            buckets[key].extend(trades)
    cells = {k: pd.DataFrame(v) for k, v in buckets.items() if v}
    if market == "crypto":
        for L in (12, 48, 288):
            for R in (12, 48):
                nd, ns, tr = xs_rotation(data, L, R)
                cells[f"XS_L{L}_R{R}"] = tr
    return cells, data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--market", choices=["crypto", "fx"], default="crypto")
    ap.add_argument("--stage", choices=["sweep", "oos"], default="sweep")
    ap.add_argument("--cell", default="")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()

    if a.selftest:
        return selftest()

    if a.stage == "sweep":
        print(f"\n*** I24-b {a.market.upper()} SWEEP: OOS LOCKED OUT ***\n")
        cells, _ = collect(a.market)
        summarize(cells, a.market)
        return

    assert a.cell, "--cell required"
    print(f"\n### I24-b SINGLE OOS READ: {a.cell} ({a.market}) ###\n")
    cells, _ = collect(a.market)
    tr = cells[a.cell]
    for name, g in (("IS ", tr[tr.entry_ts < OOS_START]),
                    ("OOS", tr[tr.entry_ts >= OOS_START])):
        if g.empty:
            print(f"{name}: empty"); continue
        t = g.net_stress.mean() / g.net_stress.std() * len(g) ** .5
        pf = g[g.net_stress > 0].net_stress.sum() / max(1e-9, -g[g.net_stress <= 0].net_stress.sum())
        ys = g.groupby("year").net_stress.mean()
        print(f"{name}: n={len(g)} win={(g.net_bps>0).mean()*100:.0f}% "
              f"net_x15={g.net_stress.mean():+.2f} t={t:+.2f} PF={pf:.2f} "
              f"yrs={{{', '.join(f'{int(k)}:{v:+.0f}' for k,v in ys.items())}}}")


def selftest():
    idx = pd.date_range("2024-01-01", periods=40, freq="5min")
    px = np.concatenate([np.full(10, 100.0), np.linspace(100, 102, 20),
                         np.full(10, 102.0)])
    d = pd.DataFrame({"open": px, "high": px, "low": px, "close": px}, index=idx)
    mask = np.zeros(40, dtype=np.int8)
    mask[5] = 1                      # enter at close[5], exit close[5+10]=close[15]
    mask[7] = 1                      # skipped: busy
    tr = fixed_hold("T", idx, px, mask, 10, 10.0)
    assert len(tr) == 1 and tr[0]["pair"] == "T"
    exp_gross = (px[15] / px[5] - 1) * 1e4
    assert abs(tr[0]["gross_bps"] - exp_gross) < 1e-9
    assert abs(tr[0]["net_bps"] - (exp_gross - 10.0)) < 1e-9
    assert tr[0]["net_stress"] < tr[0]["net_bps"]
    print("selftest: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
