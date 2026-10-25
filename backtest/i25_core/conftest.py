"""Shared fixtures for the i25 sweep-engine tests."""

import gzip
import os
import sys

import numpy as np
import pandas as pd
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))

import i25_data as D  # noqa: E402

from engine import data as edata  # noqa: E402


def _walk(dt, start, sigma, seed):
    rng = np.random.default_rng(seed)
    c = start * np.exp(np.cumsum(rng.normal(0.0, sigma, len(dt))))
    o = np.r_[start, c[:-1]]
    wick = np.abs(rng.normal(0.0, sigma / 2, len(dt))) * c
    return pd.DataFrame({"datetime": dt, "open": o, "high": np.maximum(o, c) + wick,
                         "low": np.minimum(o, c) - wick, "close": c,
                         "volume": rng.integers(100, 5000, len(dt)).astype(float)})


def _write(df, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with gzip.open(path, "wt") as fh:
        df.to_csv(fh, index=False)


@pytest.fixture(scope="module")
def i25_markets(tmp_path_factory):
    """Synthetic EURUSD and RELIANCE 1m archives wired into i25_data and engine.data."""
    root = tmp_path_factory.mktemp("i25")
    days = pd.bdate_range("2024-01-01", periods=90)
    fx_dt = pd.DatetimeIndex(np.concatenate(
        [pd.date_range(d, periods=1440, freq="1min").values for d in days]))
    _write(_walk(fx_dt, 1.08, 1.5e-4, seed=11), str(root / "fx_1m" / "EURUSD.csv.gz"))

    nse_days = pd.bdate_range("2023-01-02", "2023-03-31")
    nse_dt = pd.DatetimeIndex(np.concatenate(
        [pd.date_range(f"{d.date()} 09:15", f"{d.date()} 15:29", freq="1min").values
         for d in nse_days]))
    _write(_walk(nse_dt, 2500.0, 8e-4, seed=12), str(root / "1m" / "RELIANCE.csv.gz"))
    ca = root / "ca_factors.csv"
    ca.write_text("symbol,date,factor,status\n")

    with pytest.MonkeyPatch.context() as mp:
        mp.setitem(D.MARKETS["fx"], "dir", str(root / "fx_1m"))
        mp.setattr(D, "CACHE", str(root / "cache"))
        mp.setattr(edata, "DATA_DIR", root / "1m")
        mp.setattr(edata, "CACHE_DIR", root / "cache_1m")
        mp.setattr(edata, "CA_PATH", ca)
        mp.setattr(edata, "_ca_table", None)
        yield root


@pytest.fixture(scope="module")
def i25_crypto(tmp_path_factory):
    """Three synthetic 24/7 perps over Jan-Feb 2024 sharing a market factor, with
    regular wick sweeps."""
    root = tmp_path_factory.mktemp("i25_crypto")
    dt = pd.date_range("2024-01-01", "2024-03-01", freq="1min", inclusive="left")
    rng = np.random.default_rng(21)
    common = rng.normal(0.0, 6e-4, len(dt))
    for i, (sym, px) in enumerate((("BTCUSDT", 42000.0), ("ETHUSDT", 2300.0), ("SOLUSDT", 100.0))):
        own = np.random.default_rng(30 + i).normal(0.0, 6e-4, len(dt))
        c = px * np.exp(np.cumsum(common + own))
        o = np.r_[px, c[:-1]]
        wick = np.abs(own) * c
        hi, lo = np.maximum(o, c) + wick, np.minimum(o, c) - wick
        # liquidity sweeps: a 2.5% wick through the range every ~7 hours,
        # alternating sides, so the sweep detector has events to trade
        k = np.arange(700 + 60 * i, len(dt), 400)
        hi[k[::2]] *= 1.025
        lo[k[1::2]] *= 0.975
        df = pd.DataFrame({"datetime": dt, "open": o, "high": hi, "low": lo, "close": c,
                           "volume": 1.0})
        _write(df, str(root / "crypto_1m" / f"{sym}.csv.gz"))
    with pytest.MonkeyPatch.context() as mp:
        mp.setitem(D.MARKETS["crypto"], "dir", str(root / "crypto_1m"))
        mp.setattr(D, "CACHE", str(root / "cache"))
        yield root
