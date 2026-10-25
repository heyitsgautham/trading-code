"""The I16 daily panel builder (i16_panel.py): per-session clock prices and the monthly beta.

PREREG-I16 stakes its no-look-ahead promise on these columns: a px_HHMM is the
open of the first bar at or after that clock time, its volume stops before
that bar, and beta60 for month M only reads data from before M.

Run from the repo root: `uv run pytest backtest/tests/test_i16_panel.py`
"""

import i16_panel as ip
import numpy as np
import pandas as pd
import pytest


def minutes(day, start="09:15", end="15:29", **over):
    ts = pd.date_range(f"{day} {start}", f"{day} {end}", freq="1min")
    df = pd.DataFrame(
        {
            "datetime": ts,
            "open": np.arange(len(ts), dtype=float) + 100,
            "high": 0.0,
            "low": 0.0,
            "close": 0.0,
            "volume": 10.0,
        }
    )
    df["high"], df["low"], df["close"] = df["open"] + 1, df["open"] - 1, df["open"] + 0.5
    return df


def test_clock_prices_are_the_first_bar_at_or_after_the_time():
    df = pd.concat([minutes("2024-03-04"), minutes("2024-03-05", start="11:30")], ignore_index=True)
    s = ip._session_frame(df)
    d1, d2 = s.iloc[0], s.iloc[1]
    k = 120  # 11:15 is the 121st bar of a 09:15 session
    assert d1["px_1115"] == 100 + k
    assert d1["ts_1115"] == pd.Timestamp("2024-03-04 11:15")
    assert d1["vol_1115"] == 10.0 * k  # volume BEFORE the 11:15 bar
    assert d1["n_bars"] == 375
    # A late-opening session: the 11:15 price is the first bar that exists.
    assert d2["ts_1115"] == pd.Timestamp("2024-03-05 11:30")
    assert d2["vol_1115"] == 0.0
    assert d2["prev_close"] == d1["day_close"]
    assert d1["next_open"] == d2["open_0915"]
    assert np.isnan(d2["next_open"])


def test_a_time_after_the_last_bar_is_missing():
    s = ip._session_frame(minutes("2024-03-04", end="12:00"))
    assert np.isnan(s.iloc[0]["px_1515"]) and pd.isna(s.iloc[0]["ts_1515"])
    assert np.isnan(s.iloc[0]["vol_1515"])


@pytest.fixture
def returns():
    dates = pd.bdate_range("2023-01-02", "2023-07-31")
    rng = np.random.default_rng(16)
    n = rng.normal(0, 0.01, len(dates))
    nifty = pd.Series(10000 * np.exp(np.cumsum(n)), index=dates)
    stock = 500 * np.exp(np.cumsum(1.4 * n + rng.normal(0, 0.002, len(dates))))
    return dates, stock, nifty


def test_beta_is_held_constant_within_each_month_from_prior_data(returns):
    dates, stock, nifty = returns
    beta = ip._monthly_beta(dates, stock, nifty)
    months = pd.PeriodIndex(dates, freq="M")
    assert beta[months <= pd.Period("2023-03", "M")].isna().all()  # fewer than 60 prior days
    for mo in months.unique()[3:]:
        vals = beta[months == mo].unique()
        assert len(vals) == 1 and 1.2 < vals[0] < 1.6
    # Changing prices inside July cannot move July's beta.
    bumped = stock.copy()
    bumped[months == pd.Period("2023-07", "M")] *= 1.3
    again = ip._monthly_beta(dates, bumped, nifty)
    july = months == pd.Period("2023-07", "M")
    np.testing.assert_allclose(again[july], beta[july])


def test_beta_is_winsorised(returns):
    dates, _, nifty = returns
    wild = 500 * np.exp(np.cumsum(6 * np.log(nifty / nifty.shift(1)).fillna(0).to_numpy()))
    beta = ip._monthly_beta(dates, wild, nifty).dropna()
    assert (beta == 2.5).all()
