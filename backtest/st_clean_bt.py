"""Clean the Supertrend flip signals: test principled anti-whipsaw filters and
prove (or disprove) them OUT-OF-SAMPLE, net of costs.

Base signal = raw ST(10,3,hl2) flip-to-flip, LONG ONLY (buy at BUY flip, exit at
next SELL flip) — exactly the chart's "buy at BUY, sell at SELL". Supertrend
whipsaws in RANGING markets, so every filter here gates for trend strength /
direction (all knowable at signal time, no hindsight):

  raw        every BUY flip
  adx20      ADX(14) >= 20 at the flip bar        (skip the chop "dead zone")
  adx25      ADX(14) >= 25                        (stronger trend only)
  ema200     close > EMA(200) at the flip bar     (long only in an uptrend)
  combo      ADX(14) >= 25 AND close > EMA(200)
  confirm2   enter 2 bars after the flip if trend still up (persistence)
  combo+cf2  combo AND 2-bar confirmation

Exit is always the bare next SELL flip (fast exit protects the long). Futures
cost model + 2bp/side slip (the only viable execution for a multi-day hold;
cash delivery STT kills all of them regardless — shown once for reference).

Split: IS = entries 2022-2024, OOS = entries 2025-2026. A filter only "works"
if it lifts OOS net/trade AND win-rate vs raw. Prints the comparison table.
"""
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "alert-system"))
from indicators import supertrend  # noqa: E402

DATA_DIR = HERE / "data" / "1m"
ST_LEN, ST_MULT, ST_SRC = 10, 3.0, "hl2"
WARMUP, TF, NOTIONAL, SLIP = 210, 15, 100000, 0.0002   # warmup covers EMA200


def log(m):
    print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)


def charges_futures(bv, sv):
    brok = min(20.0, 0.0003 * bv) + min(20.0, 0.0003 * sv)
    stt = 0.0002 * sv
    txn = 0.0000173 * (bv + sv)
    sebi = 0.000001 * (bv + sv)
    stamp = 0.00002 * bv
    return brok + stt + txn + sebi + stamp + 0.18 * (brok + txn + sebi)


def load_tf(path):
    df = pd.read_csv(path)
    df["datetime"] = pd.to_datetime(df["datetime"])
    g = df.set_index("datetime").resample(f"{TF}min", label="left", closed="left")
    out = pd.DataFrame({"open": g["open"].first(), "high": g["high"].max(),
                        "low": g["low"].min(), "close": g["close"].last(),
                        "volume": g["volume"].sum()}).dropna(subset=["close"]).reset_index()
    t = out["datetime"].dt.time
    keep = (t >= pd.Timestamp("09:15").time()) & (t <= pd.Timestamp("15:25").time())
    return out[keep].reset_index(drop=True)


def wilder(s, n):
    return s.ewm(alpha=1.0 / n, adjust=False).mean()


def adx(df, n=14):
    h, l, c = df["high"], df["low"], df["close"]
    up, dn = h.diff(), -l.diff()
    plus_dm = np.where((up > dn) & (up > 0), up, 0.0)
    minus_dm = np.where((dn > up) & (dn > 0), dn, 0.0)
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    atr = wilder(tr, n)
    pdi = 100 * wilder(pd.Series(plus_dm, index=df.index), n) / atr
    mdi = 100 * wilder(pd.Series(minus_dm, index=df.index), n) / atr
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return wilder(dx.fillna(0), n)


def build(sym):
    df = load_tf(DATA_DIR / f"{sym}.csv.gz")
    if len(df) < WARMUP * 2:
        return None
    _st, direction = supertrend(df, ST_LEN, ST_MULT, ST_SRC)
    return {"d": direction.to_numpy(), "close": df["close"].to_numpy(float),
            "adx": adx(df).to_numpy(), "ema": df["close"].ewm(span=200, adjust=False).mean().to_numpy(),
            "year": df["datetime"].dt.year.to_numpy(), "n": len(df)}


def simulate(sym, a, gate, confirm=0):
    d, close, n = a["d"], a["close"], a["n"]
    trades, pos = [], None
    for i in range(WARMUP, n):
        if d[i] == d[i - 1]:
            continue
        if d[i] == -1:                                   # BUY flip
            if pos is None:
                ei = i + confirm
                if ei < n and all(d[j] == -1 for j in range(i, ei + 1)) and gate(a, i):
                    pos = ei
        elif pos is not None:                            # SELL flip -> exit
            xi = i
            entry = close[pos] * (1 + SLIP)
            exit_ = close[xi] * (1 - SLIP)
            qty = int(NOTIONAL // entry)
            if qty > 0:
                bv, sv = entry * qty, exit_ * qty
                net = (sv - bv) - charges_futures(bv, sv)
                trades.append({"year": a["year"][pos], "gross_bps": 1e4 * (sv - bv) / bv,
                               "net_bps": 1e4 * net / bv, "net": net})
            pos = None
    return trades


GATES = {
    "raw":        (lambda a, i: True, 0),
    "adx20":      (lambda a, i: a["adx"][i] >= 20, 0),
    "confirm2":   (lambda a, i: True, 2),
    "confirm3":   (lambda a, i: True, 3),
    "adx20+cf2":  (lambda a, i: a["adx"][i] >= 20, 2),
    "adx20+cf3":  (lambda a, i: a["adx"][i] >= 20, 3),
    "adx25+cf2":  (lambda a, i: a["adx"][i] >= 25, 2),
}


def seg(tr, years):
    t = tr[tr["year"].isin(years)]
    if t.empty:
        return dict(n=0, win=0, pf=0, net=0.0, gross=0.0, total=0)
    w = t[t["net"] > 0]["net"].sum(); l = -t[t["net"] <= 0]["net"].sum()
    return dict(n=len(t), win=round(100 * (t["net"] > 0).mean(), 1),
                pf=round(w / max(1e-9, l), 2), net=round(t["net_bps"].mean(), 1),
                gross=round(t["gross_bps"].mean(), 1), total=round(t["net"].sum()))


def by_year(tr, years):
    return {y: round(tr[tr["year"] == y]["net_bps"].mean(), 1) if (tr["year"] == y).any() else None
            for y in years}


def main():
    syms = sorted(p.name.replace(".csv.gz", "") for p in DATA_DIR.glob("*.csv.gz"))
    log(f"cleaning test: {len(syms)} symbols")
    pool = {k: [] for k in GATES}
    for k, sym in enumerate(syms, 1):
        try:
            a = build(sym)
            if a is None:
                continue
            for name, (gate, cf) in GATES.items():
                pool[name] += simulate(sym, a, gate, cf)
        except Exception as e:
            log(f"  {sym}: {e}")
        if k % 40 == 0:
            log(f"  {k}/{len(syms)}")

    IS, OOS = [2022, 2023, 2024], [2025, 2026]
    print("\n" + "=" * 104)
    print("  CLEANING THE ST FLIP SIGNALS  |  long-only flip-to-flip  |  futures costs  |  15m  |  210 F&O")
    print("  IS = 2022-2024 (pick filter)   OOS = 2025-2026 (validate)     net/gross in bps per trade")
    print("=" * 104)
    hdr = f"  {'filter':<10}| {'IS n':>6} {'IS win':>7} {'IS PF':>6} {'IS net':>7} | {'OOS n':>6} {'OOS win':>8} {'OOS PF':>7} {'OOS gross':>10} {'OOS net':>8}"
    print(hdr); print("  " + "-" * 100)
    rows = {}
    for name in GATES:
        tr = pd.DataFrame(pool[name])
        i_s, o_s = seg(tr, IS), seg(tr, OOS)
        rows[name] = (i_s, o_s)
        print(f"  {name:<10}| {i_s['n']:>6} {i_s['win']:>6}% {i_s['pf']:>6} {i_s['net']:>+6}b | "
              f"{o_s['n']:>6} {o_s['win']:>7}% {o_s['pf']:>7} {o_s['gross']:>+9}b {o_s['net']:>+7}b")
    print("  " + "-" * 100)
    r = rows["raw"][1]
    print(f"\n  READ: does the filter beat RAW out-of-sample? RAW OOS = {r['net']:+}bps net, {r['win']}% win, PF {r['pf']}")

    print("\n  OOS net bps/trade BY YEAR (robustness — want positive both years):")
    for name in GATES:
        tr = pd.DataFrame(pool[name])
        yb = by_year(tr, [2022, 2023, 2024, 2025, 2026])
        print(f"    {name:<10} {yb}")
    print()


if __name__ == "__main__":
    main()
