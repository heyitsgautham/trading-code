"""Shared pytest fixtures.

The real 1-minute archive under backtest/data/ is several GB and lives outside
git, so every test that touches a loader builds a small synthetic archive in a
temp dir and points the loader at it. Tests that can only be checked against
the real archive carry the `needs_data` marker and skip when it is absent.
"""

import gzip
import importlib.util
import socket
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent
BT_DIR = ROOT / "backtest"
REAL_ARCHIVE = BT_DIR / "data" / "1m"

NSE_SESSION = ("09:15", "15:29")


def pytest_collection_modifyitems(config, items):
    if REAL_ARCHIVE.is_dir() and any(REAL_ARCHIVE.glob("*.csv.gz")):
        return
    skip = pytest.mark.skip(reason="needs the real 1m archive in backtest/data/1m")
    for item in items:
        if "needs_data" in item.keywords:
            item.add_marker(skip)


LOOPBACK = {"127.0.0.1", "::1", "localhost"}


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    """Fail loudly if any test reaches past loopback.

    Live code talks to NSE, Alice Blue, Telegram and LLM APIs. A test that
    forgot to mock one of them must not quietly hit the internet. Loopback
    stays open so server tests can drive a real handler on 127.0.0.1.
    """
    real_connect = socket.socket.connect

    def guarded_connect(self, address):
        host = address[0] if isinstance(address, tuple) else address
        if host not in LOOPBACK:
            raise RuntimeError(f"network access to {host!r} in a test; mock the call")
        return real_connect(self, address)

    def no_curl(*args, **kwargs):
        raise RuntimeError("curl_cffi request in a test; mock the session")

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    import curl_cffi.requests

    monkeypatch.setattr(curl_cffi.requests.Session, "request", no_curl)


def nse_minutes(days, session=NSE_SESSION, freq="1min"):
    """Every bar start between session open and close for each day.

    The default is the raw 1m archive. Signal tests pass freq="15min" with a
    ("09:15", "15:15") session to get the bars a strategy sees after resampling.
    """
    a, b = session
    out = []
    for d in days:
        out.append(pd.date_range(f"{d} {a}", f"{d} {b}", freq=freq))
    return pd.DatetimeIndex(np.concatenate([x.values for x in out]))


def random_walk_ohlc(index, start=100.0, sigma=1e-3, seed=0):
    """Deterministic OHLCV random walk on a given DatetimeIndex."""
    rng = np.random.default_rng(seed)
    n = len(index)
    rets = rng.normal(0.0, sigma, n)
    close = start * np.exp(np.cumsum(rets))
    open_ = np.r_[start, close[:-1]]
    wick = np.abs(rng.normal(0.0, sigma / 2, n)) * close
    high = np.maximum(open_, close) + wick
    low = np.minimum(open_, close) - wick
    vol = rng.integers(100, 5000, n).astype(float)
    return pd.DataFrame(
        {
            "datetime": index,
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "volume": vol,
        }
    )


def write_csv_gz(df, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt") as fh:
        df.to_csv(fh, index=False)


@pytest.fixture
def synthetic_archive(tmp_path, monkeypatch):
    """A tiny NSE archive wired into backtest/engine/data.py.

    Symbols:
      FLATCO   plain random walk, 2024-10-28 .. 2024-11-08, includes one
               bogus Muhurat bar on 2024-11-01 like the real archive
      SPLITCO  same window, 1:2 split ex-date 2024-11-04 (raw prices halve)
      NIFTY    index spot parquet only (no csv.gz), epoch seconds UTC
    """
    from engine import data as edata

    days = pd.bdate_range("2024-10-28", "2024-11-08")
    trading = [d.date() for d in days if d.date() != edata.MUHURAT_GLITCH_DATE]
    idx = nse_minutes(trading)

    flat = random_walk_ohlc(idx, start=500.0, seed=1)
    muhurat = flat.iloc[[0]].copy()
    muhurat["datetime"] = pd.Timestamp("2024-11-01 18:15")
    flat = pd.concat([flat, muhurat]).sort_values("datetime").reset_index(drop=True)

    split = random_walk_ohlc(idx, start=1000.0, seed=2)
    ex_date = pd.Timestamp("2024-11-04")
    post = split["datetime"] >= ex_date
    for c in ("open", "high", "low", "close"):
        split.loc[post, c] = split.loc[post, c] / 2
    split.loc[post, "volume"] = split.loc[post, "volume"] * 2

    data_dir = tmp_path / "1m"
    write_csv_gz(flat, data_dir / "FLATCO.csv.gz")
    write_csv_gz(split, data_dir / "SPLITCO.csv.gz")

    ca = tmp_path / "ca_factors.csv"
    pd.DataFrame(
        [
            {"symbol": "SPLITCO", "date": "2024-11-04", "factor": 2.0, "status": "split"},
            {"symbol": "FLATCO", "date": "2024-11-05", "factor": 1.0, "status": "market_event"},
        ]
    ).to_csv(ca, index=False)

    idx_dir = tmp_path / "idx_1m"
    idx_dir.mkdir()
    nifty = random_walk_ohlc(idx, start=24000.0, seed=3)
    epoch = (nifty["datetime"] - pd.Timestamp("1970-01-01")) // pd.Timedelta(1, unit="s")
    nifty = nifty.assign(timestamp=epoch - edata.IST_OFFSET).drop(columns="datetime")
    nifty.sample(frac=1.0, random_state=0).to_parquet(idx_dir / "NIFTY.parquet")

    monkeypatch.setattr(edata, "DATA_DIR", data_dir)
    monkeypatch.setattr(edata, "CACHE_DIR", tmp_path / "cache_1m")
    monkeypatch.setattr(edata, "CA_PATH", ca)
    monkeypatch.setattr(edata, "IDX_DIR", idx_dir)
    monkeypatch.setattr(edata, "_ca_table", None)
    return tmp_path


def load_by_path(name, path):
    """Import a file under a unique module name.

    alert-system, buildup-scanner and option-chain-dashboard each ship a
    `server.py`, so they cannot all be imported as plain `server`.
    """
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def load_module():
    return load_by_path


def load_legacy(name, path):
    """Import a research script that does `from backtest import ...`.

    Those scripts mean backtest/backtest.py, the module beside them. Under
    pytest the repo root is on sys.path, where `backtest` is the folder, so
    the legacy module stands in for the duration of the import only.
    """
    saved = sys.modules.get("backtest")
    sys.modules["backtest"] = load_by_path("legacy_backtest_for_import", BT_DIR / "backtest.py")
    try:
        return load_by_path(name, path)
    finally:
        if saved is None:
            sys.modules.pop("backtest", None)
        else:
            sys.modules["backtest"] = saved


@pytest.fixture(scope="session")
def legacy_module():
    return load_legacy


@pytest.fixture
def synth():
    """Synthetic-data helpers for tests that build their own frames."""
    return SimpleNamespace(
        nse_minutes=nse_minutes,
        random_walk_ohlc=random_walk_ohlc,
        write_csv_gz=write_csv_gz,
    )
