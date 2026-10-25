"""Market-regime classification over the 1m archive range (bull/bear/flat).

Benchmark = NIFTY daily close (broad market). Regime per day from position vs a
50-day SMA + the SMA's 21-trading-day (~1 month) slope, with a +/-2% flat band:
  BULL  close > SMA and SMA slope > +2%
  BEAR  close < SMA and SMA slope < -2%
  FLAT  otherwise (chop / transition)

Reports: % of days in each regime, per-year split, and the single longest
continuous episode of each. Reproducible: prices from data/idx_1m/NIFTY.parquet.

Run: PYTHONPATH=backtest python3.11 backtest/scripts/regime_analysis.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from engine.data import DATA_DIR  # noqa: E402

SLOPE_BAND = 0.02          # +/-2% monthly SMA slope = the flat deadzone
START = "2022-01-03"       # align to the 1m stock archive


def nifty_daily():
    df = pd.read_parquet(DATA_DIR.parent / "idx_1m" / "NIFTY.parquet")
    df["dt"] = pd.to_datetime(df["timestamp"], unit="s") + pd.Timedelta(330, unit="min")
    daily = df.set_index("dt")["close"].resample("1D").last().dropna()
    return daily[daily.index >= START]


def classify(close):
    sma = close.rolling(50).mean()
    slope = sma.pct_change(21)                       # SMA change over ~1 month
    reg = pd.Series("FLAT", index=close.index)
    reg[(close > sma) & (slope > SLOPE_BAND)] = "BULL"
    reg[(close < sma) & (slope < -SLOPE_BAND)] = "BEAR"
    reg[sma.isna()] = np.nan                         # warmup
    return reg.dropna()


def longest_runs(reg):
    """Longest continuous episode of each regime -> {reg: (start, end, ndays)}."""
    grp = (reg != reg.shift()).cumsum()
    best = {}
    for _, run in reg.groupby(grp):
        r = run.iloc[0]
        span = (r, run.index[0].date(), run.index[-1].date(), len(run))
        if r not in best or len(run) > best[r][3]:
            best[r] = span
    return best


def main():
    close = nifty_daily()
    reg = classify(close)
    n = len(reg)
    print(f"NIFTY regime {reg.index[0].date()} -> {reg.index[-1].date()}  "
          f"({n} trading days classified)\n")

    counts = reg.value_counts()
    print("Overall split:")
    for k in ("BULL", "BEAR", "FLAT"):
        c = int(counts.get(k, 0))
        print(f"  {k:5} {c:4d} days  {100*c/n:5.1f}%")

    print("\nPer-year (% of that year's days):")
    yr = reg.groupby(reg.index.year)
    hdr = f"  {'year':6}{'BULL%':>7}{'BEAR%':>7}{'FLAT%':>7}  net_return"
    print(hdr)
    for y, g in yr:
        m = len(g)
        b = 100 * (g == "BULL").sum() / m
        be = 100 * (g == "BEAR").sum() / m
        f = 100 * (g == "FLAT").sum() / m
        cy = close[close.index.year == y]
        ret = 100 * (cy.iloc[-1] / cy.iloc[0] - 1)
        print(f"  {y:<6}{b:7.1f}{be:7.1f}{f:7.1f}  {ret:+6.1f}%")

    print("\nLongest continuous episode of each regime:")
    for r, (_, s, e, d) in sorted(longest_runs(reg).items()):
        print(f"  {r:5} {s} -> {e}  ({d} trading days)")

    total_ret = 100 * (close.iloc[-1] / close.iloc[0] - 1)
    peak = close.cummax()
    maxdd = 100 * ((close - peak) / peak).min()
    print(f"\nFull-range NIFTY: {total_ret:+.1f}% total, max drawdown {maxdd:.1f}%")


if __name__ == "__main__":
    main()
