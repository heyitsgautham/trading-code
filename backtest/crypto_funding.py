"""Binance USDS-M perpetual funding rate lookup - real cost per trade
instead of a flat guess. Data from backtest/scripts/fetch_binance_funding.py
(backtest/data/crypto_funding/{SYM}.csv.gz, header datetime,rate).

funding_bps(symbol, entry_ts, exit_ts, side) sums every funding settlement
strictly inside (entry_ts, exit_ts] and converts it to a bps cost:
  side=+1 (long):  cost = +sum(rate) * 1e4   (positive rate -> longs pay)
  side=-1 (short): cost = -sum(rate) * 1e4   (positive rate -> shorts receive)
"""
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

DATA_DIR = Path(__file__).resolve().parent / "data" / "crypto_funding"

_cache = {}
_warned = set()


def load(symbol, data_dir=None):
    """Return DataFrame(datetime, rate), sorted ascending - cached per
    (symbol, data_dir). Missing file -> empty DataFrame (no raise)."""
    key = (symbol, str(data_dir) if data_dir else None)
    if key in _cache:
        return _cache[key]
    p = (Path(data_dir) if data_dir else DATA_DIR) / f"{symbol}.csv.gz"
    if p.exists():
        df = pd.read_csv(p, parse_dates=["datetime"]).sort_values("datetime").reset_index(drop=True)
    else:
        df = pd.DataFrame({"datetime": pd.Series(dtype="datetime64[ns]"), "rate": pd.Series(dtype=float)})
    _cache[key] = df
    return df


def funding_bps(symbol, entry_ts, exit_ts, side, data_dir=None):
    """Funding cost in bps of notional for one trade over (entry_ts,
    exit_ts]. Positive = cost to the trader, negative = credit. side: +1
    long, -1 short. 0.0 (with a one-time warning) if the symbol has no
    funding file."""
    df = load(symbol, data_dir)
    if df.empty:
        if symbol not in _warned:
            warnings.warn(f"crypto_funding: no funding data for {symbol}, treating funding cost as 0", stacklevel=2)
            _warned.add(symbol)
        return 0.0
    ts = df["datetime"].to_numpy()
    lo = np.searchsorted(ts, pd.Timestamp(entry_ts).to_datetime64(), side="right")
    hi = np.searchsorted(ts, pd.Timestamp(exit_ts).to_datetime64(), side="right")
    total_rate = df["rate"].to_numpy()[lo:hi].sum()
    return float(total_rate * 1e4) if side > 0 else float(-total_rate * 1e4)


def _self_check():
    sym = "BTCUSDT"
    df = load(sym)
    assert not df.empty, f"self-check needs real {sym} funding data - run fetch_binance_funding.py first"
    dt = df["datetime"]

    # grid: always on the hour/minute/second; hour in {0,8,16} for the
    # overwhelming majority (documented exception: Binance shortens the
    # funding interval on some symbols during extreme volatility, e.g. the
    # 2022 LUNA/FTT stress windows).
    assert (dt.dt.minute == 0).all() and (dt.dt.second == 0).all(), "settlements must land on the hour"
    on_grid = dt.dt.hour.isin([0, 8, 16]).mean()
    assert on_grid >= 0.95, f"expected >=95% of settlements on the 0/8/16 UTC grid, got {on_grid:.3f}"

    # long/short are exact negatives
    e0, e1 = dt.iloc[10], dt.iloc[40]
    long_cost, short_cost = funding_bps(sym, e0, e1, +1), funding_bps(sym, e0, e1, -1)
    assert long_cost != 0.0, "chosen window should span settlements"
    assert abs(long_cost + short_cost) < 1e-9, f"long/short should be exact negatives: {long_cost} vs {short_cost}"

    # hand-computed 24h window matches the helper
    e0 = dt.iloc[100]
    e1 = e0 + pd.Timedelta(24, unit="h")
    hand = df.loc[(dt > e0) & (dt <= e1), "rate"].sum() * 1e4
    assert abs(hand - funding_bps(sym, e0, e1, +1)) < 1e-9, "hand-computed window != helper"

    # empty window (no settlement strictly inside) returns 0.0
    t = dt.iloc[200]
    assert funding_bps(sym, t, t, +1) == 0.0, "empty window should return 0.0"

    print("crypto_funding._self_check: all assertions passed")


if __name__ == "__main__":
    _self_check()
