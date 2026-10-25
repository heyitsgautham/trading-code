"""Data layers under the I13 and I14 engines: the hourly crypto panel and z-score
(i13_data.py), and the NIFTY weekly-expiry calendar and DTE buckets (i14_data.py).

Run from the repo root: `uv run pytest backtest/tests/test_i13_i14_data.py`
"""

from datetime import date, time

import i13_data as d13
import i14_data as d14
import numpy as np
import pandas as pd
import pytest


def hourly(start, n, seed):
    idx = pd.date_range(start, periods=n, freq="h")
    c = 100 * np.exp(np.cumsum(np.random.default_rng(seed).normal(0, 0.01, n)))
    return pd.DataFrame({"open": np.r_[100.0, c[:-1]], "close": c}, index=idx)


def test_panels_sit_on_a_continuous_hourly_grid():
    a = hourly("2024-01-01", 48, 1)
    b = hourly("2024-01-01 10:00", 20, 2).drop(pd.Timestamp("2024-01-01 15:00"))
    open_w, close_w, idx = d13.build_panels({"A": a, "B": b})
    assert len(idx) == 48 and (np.diff(idx.values) == np.timedelta64(1, "h")).all()
    assert close_w["B"].isna().sum() == 48 - 19  # not yet listed, a hole, then gone
    assert np.isnan(close_w.loc[pd.Timestamp("2024-01-01 15:00"), "B"])


def test_eligibility_broadcasts_each_years_universe():
    idx = pd.date_range("2023-12-31 22:00", periods=4, freq="h")
    elig = d13.eligibility_mask(idx, ["A", "B"], {2023: ["A"], 2024: ["B", "Z"]})
    assert elig["A"].tolist() == [True, True, False, False]
    assert elig["B"].tolist() == [False, False, True, True]
    assert d13.union_symbols({2023: ["A"], 2024: ["B", "A"]}) == {"A", "B"}


def test_z_is_the_trailing_w_hour_return_over_trailing_hourly_vol(monkeypatch):
    monkeypatch.setattr(d13, "VOL_WINDOW_H", 24)
    close = hourly("2024-01-01", 100, 3)[["close"]]
    vol = d13.compute_vol_h(close)
    assert vol["close"].iloc[:24].isna().all()
    lr = np.log(close["close"] / close["close"].shift(1))
    assert vol["close"].iloc[60] == pytest.approx(lr.iloc[37:61].std(ddof=1))
    z = d13.compute_z(close, vol, 4)
    want = np.log(close["close"].iloc[60] / close["close"].iloc[56]) / vol["close"].iloc[60]
    assert z["close"].iloc[60] == pytest.approx(want)
    # truncating the future leaves every earlier z unchanged
    head = d13.compute_z(close.iloc[:70], d13.compute_vol_h(close.iloc[:70]), 4)
    pd.testing.assert_series_equal(head["close"], z["close"].iloc[:70])


def test_i14_constants_and_timestamps():
    assert d14.lot_size(date(2024, 10, 31)) == 50 and d14.lot_size("2024-11-01") == 75
    assert d14.margin_naked(25_000, 75) == pytest.approx(d14.MARGIN_BASE_NAKED)
    assert d14.margin_ironfly(12_500, 75) == pytest.approx(d14.MARGIN_BASE_IRONFLY / 2)
    ts = d14.ist_to_ts(date(2024, 6, 6), time(9, 15))
    assert pd.to_datetime(ts + d14.IST_OFFSET, unit="s") == pd.Timestamp("2024-06-06 09:15")
    assert d14._wing_fname(5, "CALL") == "ATM+5_CALL.parquet"
    assert d14._wing_fname(-5, "PUT") == "ATM-5_PUT.parquet"
    assert d14._wing_fname(0, "PUT") == "ATM_PUT.parquet"


@pytest.fixture
def bhav(tmp_path, monkeypatch):
    """Bhavcopies for 2-12 Jan 2024; NIFTY weeklies expire on the 4th and 11th."""
    days = pd.bdate_range("2024-01-02", "2024-01-12")
    for d in days:
        rows = [("IDO", "NIFTY", e) for e in ("2024-01-04", "2024-01-11", "2024-01-18")]
        rows.append(("IDO", "BANKNIFTY", "2024-01-03"))
        pd.DataFrame(rows, columns=["FinInstrmTp", "TckrSymb", "XpryDt"]).to_csv(
            tmp_path / f"{d:%Y%m%d}.csv.gz", index=False
        )
    (tmp_path / "README.csv.gz").write_text("not a day")
    monkeypatch.setattr(d14, "BHAV_DIR", tmp_path)
    monkeypatch.setattr(d14, "CACHE_DIR", tmp_path / "cache")
    return [x.date() for x in days]


def test_front_week_expiry_is_the_nearest_on_or_after_the_day(bhav):
    assert d14.nifty_front_week_expiry(date(2024, 1, 2)) == date(2024, 1, 4)
    assert d14.nifty_front_week_expiry(date(2024, 1, 4)) == date(2024, 1, 4)
    assert d14.nifty_front_week_expiry(date(2024, 1, 5)) == date(2024, 1, 11)
    assert d14.nifty_front_week_expiry(date(2024, 1, 13)) is None  # no file


def test_days_are_bucketed_by_trading_days_to_expiry(bhav):
    by_dte, cal, all_days = d14.build_days_by_dte("2024-01-02", "2024-01-11", buffer_days=1)
    assert all_days == bhav
    assert by_dte[0] == [date(2024, 1, 4), date(2024, 1, 11)]
    assert by_dte[2] == [date(2024, 1, 2), date(2024, 1, 9)]
    assert date(2024, 1, 12) not in sum(by_dte.values(), [])  # outside the IS window
    again = d14.build_expiry_calendar(all_days)  # served from the cache file
    assert again == cal
