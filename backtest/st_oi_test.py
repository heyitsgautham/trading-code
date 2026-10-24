"""Does a daily OI-buildup filter help the winner? Tests OI (rising futures open
interest, prev-day EOD, no look-ahead) as an extra gate on the long-only 15m
signal, OOS 2025-26 (where we have OI). Daily OI only (intraday not free)."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "alert-system"))
from indicators import supertrend
from st_clean_bt import adx, charges_futures

DATA_DIR = HERE / "data" / "1m"
SLIP, NOTIONAL, WARMUP = 0.0002, 100000, 60

oi = pd.read_csv(HERE / "data" / "fut_oi.csv")
oi["date"] = pd.to_datetime(oi["date"]).dt.date
OI = {s: g.sort_values("date") for s, g in oi.groupby("symbol")}


def load15(path):
    df = pd.read_csv(path); df["datetime"] = pd.to_datetime(df["datetime"])
    df = df[df["datetime"] >= "2024-06-01"]           # OI history starts 2024
    g = df.set_index("datetime").resample("15min", label="left", closed="left")
    out = pd.DataFrame({"open": g["open"].first(), "high": g["high"].max(), "low": g["low"].min(),
                        "close": g["close"].last(), "volume": g["volume"].sum()}).dropna(subset=["close"]).reset_index()
    t = out["datetime"].dt.time
    return out[(t >= pd.Timestamp("09:15").time()) & (t <= pd.Timestamp("15:25").time())].reset_index(drop=True)


def oi_up_array(sym, bar_dates):
    if sym not in OI:
        return np.zeros(len(bar_dates), dtype=bool)
    g = OI[sym]
    od = np.array(g["date"]); ov = g["fut_oi"].to_numpy(float)
    rising = np.zeros(len(ov), dtype=bool)
    rising[3:] = ov[3:] > ov[:-3]                     # OI rose vs 3 trading days ago
    out = np.zeros(len(bar_dates), dtype=bool)
    for i, d in enumerate(bar_dates):
        k = np.searchsorted(od, d, side="left")       # # of oi dates strictly < d
        if k >= 1:
            out[i] = rising[k - 1]                      # prev-day EOD state
    return out


def run(arms):
    files = sorted(DATA_DIR.glob("*.csv.gz"))
    pool = {k: [] for k in arms}
    for f in files:
        sym = f.name.replace(".csv.gz", "")
        try:
            df = load15(f)
            if len(df) < 120:
                continue
            _s, direction = supertrend(df, 10, 3.0, "hl2"); d = direction.to_numpy()
            close = df["close"].to_numpy(float); vol = df["volume"].to_numpy(float)
            va = df["volume"].rolling(20).mean().shift(1).to_numpy()
            ax = adx(df).to_numpy(); yr = df["datetime"].dt.year.to_numpy()
            oiu = oi_up_array(sym, df["datetime"].dt.date.to_numpy()); n = len(df)
            gates = {"adx": lambda i: ax[i] >= 20,
                     "vol": lambda i: (not np.isnan(va[i])) and vol[i] >= 1.5 * va[i],
                     "oi":  lambda i: oiu[i]}
            for name, (keys, cf) in arms.items():
                fns = [gates[k] for k in keys]; pos = None
                for i in range(WARMUP, n):
                    if d[i] == d[i - 1]:
                        continue
                    if d[i] == -1:
                        if pos is None:
                            ei = i + cf
                            if ei < n and all(d[j] == -1 for j in range(i, ei + 1)) and all(fn(i) for fn in fns):
                                pos = ei
                    elif pos is not None:
                        e, x = close[pos] * (1 + SLIP), close[i] * (1 - SLIP); q = int(NOTIONAL // e)
                        if q > 0:
                            bv, sv = e * q, x * q
                            pool[name].append((yr[pos], 1e4 * ((sv - bv) - charges_futures(bv, sv)) / bv))
                        pos = None
        except Exception:
            pass
    return pool


arms = {"clean+vol": (["adx", "vol"], 2), "clean+vol+oi": (["adx", "vol", "oi"], 2),
        "clean+oi": (["adx", "oi"], 2), "raw+oi": (["oi"], 0), "raw": ([], 0)}
pool = run(arms)
print("\nOI FILTER TEST | 15m | all 210 | futures 2bp | OI = futures OI rose vs 3d ago (prev-day)")
print("=" * 84)
print(f"  {'arm':<15}| {'2025 n':>7}{'2025 net':>10} | {'2026 n':>7}{'2026 net':>10} | {'OOS net':>9}")
print("  " + "-" * 80)
for name in arms:
    r = pool[name]
    def st(y):
        v = [b for yy, b in r if yy == y]
        return len(v), (round(np.mean(v), 1) if v else None)
    n25, m25 = st(2025); n26, m26 = st(2026)
    oosv = [b for yy, b in r if yy >= 2025]
    print(f"  {name:<15}| {n25:>7}{str(m25):>10} | {n26:>7}{str(m26):>10} | {round(np.mean(oosv),1) if oosv else None:>9}")
print()
