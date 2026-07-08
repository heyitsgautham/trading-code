"""Does a raw Supertrend BUY flip carry the overnight-continuation edge?

Long-only. On a Supertrend(10,3,hl2) flip to uptrend (confirmed on candle close),
enter at the NEXT 15m bar's open (same session), hold overnight, exit at the OPEN
of the next trading day. Futures cost model + 2bp/side slippage (spot used as a
futures proxy — no basis/rollover, matching overnight_bt.py). One trade / stock /
day. Supertrend computed once per symbol; three entry-condition arms share it:

  A raw         — every BUY flip, any time of day
  B window      — BUY flips only in the 10:00-14:30 signal window
  C window+vol  — B, and flip-bar volume >= 1.5x its 20-bar average

Full 2022-2026 with a by-year breakdown, because the whole point is regime
robustness (the only durable edge found — 4-condition fresh BUY -> next-day open,
futures = +9-16bps, positive every year). Question: does the bare Supertrend BUY
flip show the same, and which conditions maximize it?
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
WARMUP = 3 * ST_LENGTH
VOL_LEN = 20
TF = 15
NOTIONAL = 100000
SLIP = 0.0002
W0, W1 = pd.Timestamp("10:00").time(), pd.Timestamp("14:30").time()


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def charges_futures(buy_val, sell_val):
    """Stock-futures round-trip charges (INR): STT 0.02% sell-side only, no DP."""
    brok = min(20.0, 0.0003 * buy_val) + min(20.0, 0.0003 * sell_val)
    stt = 0.0002 * sell_val
    txn = 0.0000173 * (buy_val + sell_val)     # NSE futures ~0.00173%
    sebi = 0.000001 * (buy_val + sell_val)
    stamp = 0.00002 * buy_val                  # 0.002% on buy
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


def simulate_all(sym, df):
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

    arms = {"A_raw": [], "B_window": [], "C_window_vol": []}
    used = {k: set() for k in arms}

    def mk(ei, xi):
        entry = op[ei] * (1 + SLIP)
        exit_ = op[xi] * (1 - SLIP)
        qty = int(NOTIONAL // entry)
        if qty <= 0:
            return None
        bv, sv = entry * qty, exit_ * qty
        gross = sv - bv
        net = gross - charges_futures(bv, sv)
        return {"symbol": sym, "entry_time": dt.iloc[ei], "exit_time": dt.iloc[xi],
                "gross_bps": round(1e4 * gross / bv, 2),
                "net_bps": round(1e4 * net / bv, 2),
                "net": round(net, 2), "gross": round(gross, 2),
                "days": round((dt.iloc[xi] - dt.iloc[ei]).total_seconds() / 86400, 2)}

    for i in range(max(WARMUP, 1), n - 1):
        if not (d[i] == -1 and d[i - 1] == 1):      # BUY flip only
            continue
        ei = i + 1
        if dates[ei] != dates[i]:                   # flip on last bar -> no same-day entry
            continue
        edate = dates[i]
        xi = nxt.get(edate)                         # next trading day's first bar
        if xi is None:
            continue
        in_window = W0 <= times[i] <= W1
        vol_ok = (not np.isnan(vol_avg[i])) and vol[i] >= 1.5 * vol_avg[i]

        if edate not in used["A_raw"]:
            t = mk(ei, xi)
            if t:
                arms["A_raw"].append(t); used["A_raw"].add(edate)
        if in_window and edate not in used["B_window"]:
            t = mk(ei, xi)
            if t:
                arms["B_window"].append(t); used["B_window"].add(edate)
        if in_window and vol_ok and edate not in used["C_window_vol"]:
            t = mk(ei, xi)
            if t:
                arms["C_window_vol"].append(t); used["C_window_vol"].add(edate)
    return arms


def summarize(tr):
    if tr.empty:
        return {"trades": 0}
    wins = tr[tr["net"] > 0]
    losses = tr[tr["net"] <= 0]
    return {
        "trades": len(tr),
        "win_rate_pct": round(100 * len(wins) / len(tr), 1),
        "profit_factor": round(wins["net"].sum() / max(1e-9, -losses["net"].sum()), 2),
        "avg_gross_bps": round(tr["gross_bps"].mean(), 1),
        "avg_net_bps": round(tr["net_bps"].mean(), 1),
        "t_stat": round(tr["net_bps"].mean() / (tr["net_bps"].std() / np.sqrt(len(tr))), 1),
        "total_net": round(tr["net"].sum()),
        "avg_hold_days": round(tr["days"].mean(), 2),
        "by_year_net_bps": {str(y): round(g["net_bps"].mean(), 1)
                            for y, g in tr.groupby(tr["exit_time"].dt.year)},
        "by_year_trades": {str(y): len(g)
                           for y, g in tr.groupby(tr["exit_time"].dt.year)},
    }


def main():
    files = sorted(DATA_DIR.glob("*.csv.gz"))
    log(f"ST BUY-flip overnight (long, futures) | {len(files)} symbols, tf={TF}m, "
        f"notional={NOTIONAL}, slip={SLIP}")
    pool = {"A_raw": [], "B_window": [], "C_window_vol": []}
    for k, f in enumerate(files, 1):
        sym = f.name.replace(".csv.gz", "")
        try:
            df = load_tf(f)
            if len(df) < WARMUP * 2:
                continue
            arms = simulate_all(sym, df)
            for key in pool:
                pool[key] += arms[key]
        except Exception as e:
            log(f"  {sym}: FAILED {e}")
        if k % 40 == 0:
            log(f"  {k}/{len(files)} symbols ({sum(len(v) for v in pool.values())} trades)")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = {"strategy": "ST BUY flip -> next-day open, long, futures", "tf": f"{TF}m",
           "period": "2022-2026 (by year)", "arms": {}}
    for key, rows in pool.items():
        tr = pd.DataFrame(rows)
        tr.to_csv(OUT_DIR / f"st_overnight_{key}.csv.gz", index=False)
        out["arms"][key] = summarize(tr)
    (OUT_DIR / "st_overnight_summary.json").write_text(json.dumps(out, indent=1))

    print("\n" + "=" * 116)
    print(f"  SUPERTREND BUY FLIP -> HOLD OVERNIGHT -> EXIT NEXT-DAY OPEN  |  long-only  |  "
          f"futures costs  |  {len(files)} F&O  |  {TF}m")
    print("=" * 116)
    label = {"A_raw": "A raw (any time)", "B_window": "B window 10-14:30",
             "C_window_vol": "C window + vol>=1.5x"}
    for key in ("A_raw", "B_window", "C_window_vol"):
        s = out["arms"][key]
        if not s.get("trades"):
            print(f"  {label[key]:<22} | no trades"); continue
        print(f"  {label[key]:<22} | n={s['trades']:>6}  win={s['win_rate_pct']:>4}%  "
              f"PF={s['profit_factor']:>4}  gross={s['avg_gross_bps']:>+6.1f}bps  "
              f"NET={s['avg_net_bps']:>+6.1f}bps  t={s['t_stat']:>+5}  "
              f"total=Rs{s['total_net']:>+12,}  hold={s['avg_hold_days']:.1f}d")
        print(f"  {'':<22} | net bps by year: {s['by_year_net_bps']}")
        print(f"  {'':<22} | trades by year : {s['by_year_trades']}")
        print("-" * 116)
    print()


if __name__ == "__main__":
    main()
