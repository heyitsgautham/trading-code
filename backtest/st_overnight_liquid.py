"""Pressure-test the winning overnight strategy on the LIQUID futures universe
with realistic slippage, and report per-year profit assuming infinite capital
(every signal taken, one position / stock / day, Rs1L notional each).

Strategy (arm C — the max-profit condition set):
  long-only, Supertrend(10,3,hl2) BUY flip, signal in 10:00-14:30 window,
  flip-bar volume >= 1.5x its 20-bar avg -> enter next 15m bar open ->
  hold overnight -> exit next-day open. Futures charges + slippage.

Universe: top-N most liquid F&O names (results/liquid_universe.json is liquidity
-ordered). Slippage swept 2/3/4/5 bp per side to see how much edge survives.
"""
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "alert-system"))
from indicators import supertrend  # noqa: E402

DATA_DIR = HERE / "data" / "1m"
OUT_DIR = HERE / "results"
ST_LENGTH, ST_MULT, ST_SRC = 10, 3.0, "hl2"
WARMUP, VOL_LEN, TF, NOTIONAL = 30, 20, 15, 100000
W0, W1 = pd.Timestamp("10:00").time(), pd.Timestamp("14:30").time()
TOP_N = 50
REALISTIC_SLIP = 0.0003   # 3 bp/side — the featured "realistic" case


def log(m):
    print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)


def charges_futures(buy_val, sell_val):
    brok = min(20.0, 0.0003 * buy_val) + min(20.0, 0.0003 * sell_val)
    stt = 0.0002 * sell_val
    txn = 0.0000173 * (buy_val + sell_val)
    sebi = 0.000001 * (buy_val + sell_val)
    stamp = 0.00002 * buy_val
    gst = 0.18 * (brok + txn + sebi)
    return brok + stt + txn + sebi + stamp + gst


def load_tf(path):
    df = pd.read_csv(path)
    df["datetime"] = pd.to_datetime(df["datetime"])
    g = df.set_index("datetime").resample(f"{TF}min", label="left", closed="left")
    out = pd.DataFrame({
        "open": g["open"].first(), "high": g["high"].max(),
        "low": g["low"].min(), "close": g["close"].last(),
        "volume": g["volume"].sum(),
    }).dropna(subset=["close"]).reset_index()
    t = out["datetime"].dt.time
    keep = (t >= pd.Timestamp("09:15").time()) & (t <= pd.Timestamp("15:25").time())
    return out[keep].reset_index(drop=True)


def arm_c_trades(sym, df, slip):
    _st, direction = supertrend(df, ST_LENGTH, ST_MULT, ST_SRC)
    d = direction.to_numpy()
    n = len(df)
    op = df["open"].to_numpy(dtype=float)
    vol = df["volume"].to_numpy(dtype=float)
    vol_avg = df["volume"].rolling(VOL_LEN).mean().shift(1).to_numpy()
    dt = df["datetime"]
    dates = dt.dt.date.to_numpy()
    times = dt.dt.time.to_numpy()
    day_first = {}
    for i in range(n):
        day_first.setdefault(dates[i], i)
    days_sorted = sorted(day_first)
    nxt = {a: day_first[b] for a, b in zip(days_sorted, days_sorted[1:])}

    out, used = [], set()
    for i in range(max(WARMUP, 1), n - 1):
        if not (d[i] == -1 and d[i - 1] == 1):
            continue
        if not (W0 <= times[i] <= W1):
            continue
        if np.isnan(vol_avg[i]) or vol[i] < 1.5 * vol_avg[i]:
            continue
        ei = i + 1
        if dates[ei] != dates[i]:
            continue
        edate = dates[i]
        if edate in used:
            continue
        xi = nxt.get(edate)
        if xi is None:
            continue
        entry = op[ei] * (1 + slip)
        exit_ = op[xi] * (1 - slip)
        qty = int(NOTIONAL // entry)
        if qty <= 0:
            continue
        bv, sv = entry * qty, exit_ * qty
        gross = sv - bv
        net = gross - charges_futures(bv, sv)
        out.append({"symbol": sym, "year": dt.iloc[xi].year,
                    "gross_bps": 1e4 * gross / bv, "net_bps": 1e4 * net / bv,
                    "gross": gross, "net": net})
        used.add(edate)
    return out


def per_year(tr):
    rows = []
    for y, g in tr.groupby("year"):
        rows.append({"year": y, "trades": len(g),
                     "gross_bps": round(g["gross_bps"].mean(), 1),
                     "net_bps": round(g["net_bps"].mean(), 1),
                     "total_gross": round(g["gross"].sum()),
                     "total_net": round(g["net"].sum())})
    tot = {"year": "ALL", "trades": len(tr),
           "gross_bps": round(tr["gross_bps"].mean(), 1),
           "net_bps": round(tr["net_bps"].mean(), 1),
           "total_gross": round(tr["gross"].sum()),
           "total_net": round(tr["net"].sum())}
    return rows, tot


def main():
    liq = json.load(open(OUT_DIR / "liquid_universe.json"))[:TOP_N]
    files = [DATA_DIR / f"{s}.csv.gz" for s in liq if (DATA_DIR / f"{s}.csv.gz").exists()]
    log(f"liquid pressure-test: top {TOP_N} names, {len(files)} with data")

    dfs = {}
    for f in files:
        try:
            df = load_tf(f)
            if len(df) >= WARMUP * 2:
                dfs[f.name.replace(".csv.gz", "")] = df
        except Exception as e:
            log(f"  {f.name}: {e}")

    # ---- featured per-year table at the realistic slippage --------------
    pool = []
    for sym, df in dfs.items():
        pool += arm_c_trades(sym, df, REALISTIC_SLIP)
    tr = pd.DataFrame(pool)
    tr.to_csv(OUT_DIR / "st_overnight_liquid_c.csv.gz", index=False)
    rows, tot = per_year(tr)

    print("\n" + "=" * 92)
    print(f"  ARM C on TOP-{TOP_N} LIQUID FUTURES  |  slippage {REALISTIC_SLIP*1e4:.0f} bp/side (realistic)")
    print(f"  long-only ST BUY flip, 10:00-14:30, vol>=1.5x -> overnight -> next-day open")
    print(f"  PER-YEAR PURE PROFIT, INFINITE CAPITAL (every signal, Rs1,00,000 / trade)")
    print("=" * 92)
    print(f"  {'Year':<6}{'Trades':>8}{'Gross/tr':>11}{'Net/tr':>10}{'Total GROSS':>16}{'Total NET':>16}")
    print("  " + "-" * 88)
    for r in rows:
        print(f"  {str(r['year']):<6}{r['trades']:>8}{r['gross_bps']:>+9.1f}bp{r['net_bps']:>+8.1f}bp"
              f"{'Rs'+format(r['total_gross'],'+,'):>16}{'Rs'+format(r['total_net'],'+,'):>16}")
    print("  " + "-" * 88)
    print(f"  {tot['year']:<6}{tot['trades']:>8}{tot['gross_bps']:>+9.1f}bp{tot['net_bps']:>+8.1f}bp"
          f"{'Rs'+format(tot['total_gross'],'+,'):>16}{'Rs'+format(tot['total_net'],'+,'):>16}")

    # ---- slippage sensitivity ------------------------------------------
    print("\n" + "=" * 92)
    print(f"  SLIPPAGE SENSITIVITY (arm C, top-{TOP_N} liquid, all years)")
    print("=" * 92)
    print(f"  {'Slip/side':>10}{'Net/tr':>10}{'Total NET':>16}{'PF':>7}{'+ve years':>12}")
    print("  " + "-" * 88)
    for slip in (0.0002, 0.0003, 0.0004, 0.0005):
        pool = []
        for sym, df in dfs.items():
            pool += arm_c_trades(sym, df, slip)
        t = pd.DataFrame(pool)
        wins = t[t["net"] > 0]["net"].sum()
        loss = -t[t["net"] <= 0]["net"].sum()
        pf = wins / max(1e-9, loss)
        pos_years = sum(g["net"].sum() > 0 for _, g in t.groupby("year"))
        ny = t["year"].nunique()
        print(f"  {slip*1e4:>8.0f}bp{t['net_bps'].mean():>+8.1f}bp"
              f"{'Rs'+format(round(t['net'].sum()),'+,'):>16}{pf:>7.2f}{f'{pos_years}/{ny}':>12}")
    print()


if __name__ == "__main__":
    main()
