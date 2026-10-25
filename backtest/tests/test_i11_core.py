"""I11 crypto TSMOM core (i11_core.py): loading, the PIT universe, vol and the book simulator.

Run from the repo root: `uv run pytest backtest/tests/test_i11_core.py`
"""

import gzip
import math

import i11_core as core
import numpy as np
import pandas as pd
import pytest


def write(path, df):
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt") as fh:
        df.to_csv(fh, index=False)


def hourly(start, days, px=100.0, qv=1e6):
    ts = pd.date_range(start, periods=24 * days, freq="h")
    return pd.DataFrame(
        {
            "datetime": ts,
            "open": px,
            "high": px + 1,
            "low": px - 1,
            "close": px,
            "volume": 10.0,
            "quote_volume": qv,
        }
    )


@pytest.fixture
def data_root(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "CACHE_DIR", str(tmp_path / "cache"))
    write(tmp_path / "crypto_perp_1h" / "AAAUSDT.csv.gz", hourly("2023-01-01", 3))
    write(tmp_path / "crypto_perp_1h" / "BBBUSDT.csv.gz", hourly("2023-01-01", 2, qv=5e5))
    (tmp_path / "crypto_perp_1h" / "CCCUSDT.csv.gz").write_bytes(b"")  # mid-fetch
    write(tmp_path / "crypto_perp_1h" / "_bookkeeping.csv.gz", hourly("2023-01-01", 1))
    return tmp_path


def test_load_daily_prefers_hourly_and_resamples_to_days(data_root):
    out = core.load_daily(data_root=str(data_root))
    assert set(out) == {"AAAUSDT", "BBBUSDT"}
    assert core.LAST_LOAD_SOURCE == "perp_1h" and core.LAST_LOAD_N_SKIPPED == 1
    a = out["AAAUSDT"]
    assert len(a) == 3
    assert a["volume"].iloc[0] == 240.0 and a["quote_volume"].iloc[0] == 24e6


def test_load_daily_reuses_its_cache(data_root):
    core.load_daily(data_root=str(data_root))
    cached = core.load_daily(symbols={"AAAUSDT"}, data_root=str(data_root))
    assert set(cached) == {"AAAUSDT"}
    assert (data_root / "cache" / "perp_1h__AAAUSDT.csv.gz").exists()


def test_load_daily_falls_back_to_minute_bars(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "CACHE_DIR", str(tmp_path / "cache"))
    m = hourly("2023-01-01", 1).drop(columns="quote_volume")
    write(tmp_path / "crypto_1m" / "XUSDT.csv.gz", m)
    out = core.load_daily(data_root=str(tmp_path))
    assert core.LAST_LOAD_SOURCE == "crypto_1m"
    assert "quote_volume" not in out["XUSDT"].columns


def daily(year, n, qv):
    idx = pd.date_range(f"{year}-01-01", periods=n, freq="D")
    return pd.DataFrame({"close": 10.0, "volume": qv / 10.0, "quote_volume": qv}, index=idx)


def test_pit_universe_ranks_on_the_prior_year_with_a_history_floor():
    d = {
        "BIG": pd.concat([daily(2022, 250, 9e6), daily(2023, 250, 1e3)]),
        "MID": daily(2022, 250, 5e6),
        "NEW": daily(2022, 100, 1e9),  # too little 2022 history
        "LATE": daily(2023, 250, 1e9),  # no 2022 at all
    }
    assert core.pit_universe(d, 2023, n=5) == ["BIG", "MID"]
    assert core.pit_universe(d, 2023, n=1) == ["BIG"]
    assert core.pit_universe(d, 2022, n=5) == []  # no 2021 data, by design


def test_rank_falls_back_to_close_times_volume():
    d = {"A": daily(2022, 250, 1e6).drop(columns="quote_volume"), "B": daily(2022, 250, 2e6)}
    assert core._rank_by_year(d, 2022, 2, 200) == ["B", "A"]


def test_realised_vol_is_annualised_with_365_days():
    r = pd.Series(np.tile([0.01, -0.01], 20))
    v = core.realised_vol(r, 10)
    assert v.iloc[:9].isna().all()
    assert v.iloc[-1] == pytest.approx(r.iloc[-10:].std(ddof=1) * math.sqrt(365))


def test_simulate_book_price_cost_and_funding():
    idx = pd.date_range("2024-01-01", periods=4, freq="D")
    w = pd.DataFrame({"A": [1.0, 1.0, -0.5, 0.0], "B": [0.0, 0.5, 0.5, 0.5]}, index=idx)
    close = pd.DataFrame({"A": [100, 110, 99, 99.0], "B": [50, 50, 55, 55.0]}, index=idx)
    fund = pd.DataFrame(
        {"A": [1e-4, 2e-4, 3e-4]},
        index=pd.to_datetime(["2024-01-01 00:00", "2024-01-01 08:00", "2024-01-02 00:00"]),
    )
    out = core.simulate_book(w, close, funding_wide=fund, cost_one_way=10.0)
    assert list(out.index) == list(idx[1:])
    row = out.iloc[0]  # held A=1 over (Jan 1, Jan 2]
    assert row["price"] == pytest.approx(0.10)
    assert row["turnover"] == pytest.approx(1.0)
    assert row["cost"] == pytest.approx(1e-3)
    assert row["funding"] == pytest.approx(-(2e-4 + 3e-4))  # Jan 1 00:00 is at t, excluded
    assert row["ret"] == pytest.approx(0.10 - 5e-4 - 1e-3)
    row = out.iloc[1]  # held A=1, B=0.5 over (Jan 2, Jan 3]
    assert row["price"] == pytest.approx(99 / 110 - 1 + 0.5 * 0.10)
    assert row["turnover"] == pytest.approx(0.5)
    assert row["gross"] == pytest.approx(1.5)
    assert out.iloc[2]["turnover"] == pytest.approx(1.5)


def test_simulate_book_ignores_later_weights():
    idx = pd.date_range("2024-01-01", periods=5, freq="D")
    rng = np.random.default_rng(0)
    close = pd.DataFrame({"A": 100 * np.cumprod(1 + rng.normal(0, 0.02, 5))}, index=idx)
    w = pd.DataFrame({"A": [1.0, 0.5, -1.0, 0.2, 0.0]}, index=idx)
    full = core.simulate_book(w, close)
    w2 = w.copy()
    w2.iloc[3:] = 9.0
    changed = core.simulate_book(w2, close)
    pd.testing.assert_series_equal(full["price"].iloc[:3], changed["price"].iloc[:3])
    assert core.simulate_book(w.iloc[:1], close).empty


def test_stats_on_a_known_return_series():
    idx = pd.date_range("2024-01-01", periods=4, freq="D")
    df = pd.DataFrame({"ret": [0.01, -0.02, 0.03, 0.0]}, index=idx)
    s = core.stats(df)
    eq = np.cumprod(1 + df["ret"].to_numpy())
    assert s["n_periods"] == 4
    assert s["total_return_pct"] == pytest.approx(round((eq[-1] - 1) * 100, 3))
    assert s["max_dd_pct"] == pytest.approx(round((eq[1] / eq[0] - 1) * 100, 3))
    assert core.stats(None) == {"n_periods": 0}
