"""Crypto cost schedules (crypto_costs.py) and the funding lookup (crypto_funding.py).

Run from the repo root: `uv run pytest backtest/tests/test_crypto_costs.py`
"""

import gzip
import warnings

import crypto_costs as cc
import crypto_funding as cf
import pandas as pd
import pytest


def test_self_check_passes(capsys):
    cc._selfcheck()
    assert "PASS" in capsys.readouterr().out


def test_house_round_trip_is_16bp_for_every_shape():
    assert cc.directional_round_trip(cc.HOUSE_PER_LEG) == 16.0
    assert cc.pair_round_trip(cc.HOUSE_PER_LEG, cc.HOUSE_PER_LEG) == 16.0


@pytest.mark.parametrize(
    ("kind", "bnb", "want"),
    [
        ("perp", True, [16.0, 3.6, 9.0]),
        ("perp", False, [16.0, 4.0, 10.0]),
        ("spot_perp", True, [16.0, 9.3, 12.0]),
        ("spot_perp", False, [16.0, 12.0, 15.0]),
        ("perp_perp", True, [16.0, 3.6, 9.0]),
        ("perp_perp", False, [16.0, 4.0, 10.0]),
    ],
)
def test_fee_rows(kind, bnb, want):
    rows = cc.fee_rows(kind, use_bnb=bnb)
    assert [r[1] for r in rows] == want
    assert [r[2] for r in rows] == [False, True, False]  # only maker is unvalidated
    labels = [r[0] for r in rows]
    assert labels[0] == "house 8bp/leg"
    assert labels[1].endswith(" +BNB") == bnb


def test_fee_rows_rejects_an_unknown_shape():
    with pytest.raises(ValueError, match="unknown kind"):
        cc.fee_rows("spot")


@pytest.fixture
def funding_dir(tmp_path):
    ts = pd.date_range("2024-01-01", periods=9, freq="8h")
    df = pd.DataFrame(
        {"datetime": ts, "rate": [1e-4, 2e-4, -1e-4, 3e-4, 1e-4, 0, 1e-4, 1e-4, 1e-4]}
    )
    with gzip.open(tmp_path / "BTCUSDT.csv.gz", "wt") as fh:
        df.sample(frac=1.0, random_state=1).to_csv(fh, index=False)  # unsorted on disk
    cf._cache.clear()
    cf._warned.clear()
    return tmp_path


def test_funding_window_excludes_entry_and_includes_exit(funding_dir):
    # Settlements at 08:00, 16:00 and 00:00 fall in (00:00, 00:00 next day].
    got = cf.funding_bps("BTCUSDT", "2024-01-01 00:00", "2024-01-02 00:00", +1, funding_dir)
    assert got == pytest.approx((2e-4 - 1e-4 + 3e-4) * 1e4)


def test_short_receives_what_long_pays(funding_dir):
    a, b = "2024-01-01 04:00", "2024-01-03 20:00"
    long_ = cf.funding_bps("BTCUSDT", a, b, +1, funding_dir)
    assert long_ > 0
    assert cf.funding_bps("BTCUSDT", a, b, -1, funding_dir) == pytest.approx(-long_)


def test_window_with_no_settlement_is_free(funding_dir):
    assert cf.funding_bps("BTCUSDT", "2024-01-01 01:00", "2024-01-01 07:59", +1, funding_dir) == 0


def test_missing_symbol_warns_once_and_costs_nothing(funding_dir):
    with pytest.warns(UserWarning, match="no funding data for ETHUSDT"):
        assert cf.funding_bps("ETHUSDT", "2024-01-01", "2024-01-02", +1, funding_dir) == 0.0
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert cf.funding_bps("ETHUSDT", "2024-01-01", "2024-01-02", -1, funding_dir) == 0.0


def test_loaded_series_is_sorted_and_cached(funding_dir):
    df = cf.load("BTCUSDT", funding_dir)
    assert df["datetime"].is_monotonic_increasing
    assert cf.load("BTCUSDT", funding_dir) is df
