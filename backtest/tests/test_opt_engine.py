"""Modelled option premiums (opt_engine.py) behind the stock-option studies.

Historical stock-option chains are unobtainable, so opt_stage_b and its kin
price ATM options with Black-Scholes on realized vol. These tests pin the
pricing identities, the strike and expiry rules, and the cost model.

Run from the repo root: `uv run pytest backtest/tests/test_opt_engine.py`
"""

import math
from datetime import datetime

import numpy as np
import opt_engine as oe
import pandas as pd
import pytest


def test_put_call_parity():
    S, K, T, iv = 1520.0, 1500.0, 20 / 365, 0.32
    call = oe.bs_price(S, K, T, iv, call=True)
    put = oe.bs_price(S, K, T, iv, call=False)
    assert call - put == pytest.approx(S - K * math.exp(-oe.RISK_FREE * T))


def test_known_black_scholes_value():
    # S=K=100, T=1, r=6.5%, vol=20%: d1=0.425, d2=0.225.
    want = 100 * 0.5 * (1 + math.erf(0.425 / math.sqrt(2))) - 100 * math.exp(-0.065) * 0.5 * (
        1 + math.erf(0.225 / math.sqrt(2))
    )
    assert oe.bs_price(100, 100, 1.0, 0.20) == pytest.approx(want)
    assert want == pytest.approx(11.264, abs=1e-3)


def test_expired_option_is_worth_its_intrinsic_value():
    assert oe.bs_price(105, 100, 0, 0.3, call=True) == 5
    assert oe.bs_price(105, 100, 0, 0.3, call=False) == 0
    assert oe.bs_price(95, 100, -1, 0.3, call=False) == 5


def test_premium_rises_with_vol_and_time():
    base = oe.bs_price(100, 100, 0.1, 0.2)
    assert oe.bs_price(100, 100, 0.1, 0.4) > base
    assert oe.bs_price(100, 100, 0.2, 0.2) > base


@pytest.mark.parametrize(
    ("spot", "strike"),
    [(97.3, 97.0), (512.0, 510.0), (1234.0, 1230.0), (2480.0, 2475.0), (24_310.0, 24_250.0)],
)
def test_atm_strike_uses_the_step_nearest_one_percent(spot, strike):
    assert oe.atm_strike(spot) == strike


def test_lot_size_targets_about_17_5_lakh_in_multiples_of_25():
    assert oe.lot_size(1000.0) == 1750
    assert oe.lot_size(2900.0) == 600
    assert oe.lot_size(1e9) == 1
    for s in (150.0, 780.0, 4321.0):
        assert oe.lot_size(s) % 25 == 0


@pytest.mark.parametrize(
    ("year", "month", "day"), [(2024, 2, 29), (2024, 3, 28), (2024, 8, 29), (2023, 11, 30)]
)
def test_last_thursday(year, month, day):
    e = oe.last_thursday(year, month)
    assert (e.day, e.hour, e.minute) == (day, 15, 30)
    assert e.weekday() == 3


def test_expiry_rolls_to_next_month_inside_five_days():
    assert oe.expiry_for(pd.Timestamp("2024-03-04 10:00")) == datetime(2024, 3, 28, 15, 30)
    assert oe.expiry_for(pd.Timestamp("2024-03-24 10:00")) == datetime(2024, 4, 25, 15, 30)
    assert oe.expiry_for(pd.Timestamp("2024-03-29 10:00")) == datetime(2024, 4, 25, 15, 30)
    assert oe.expiry_for(pd.Timestamp("2024-12-30 10:00")) == datetime(2025, 1, 30, 15, 30)


def test_realized_iv_is_lagged_marked_up_and_clipped():
    rng = np.random.default_rng(0)
    close = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.02, 60))))
    iv = oe.realized_iv(close)
    lr = np.log(close / close.shift(1))
    raw = lr.rolling(20).std() * math.sqrt(252) * oe.IV_MARKUP
    assert iv.iloc[:21].isna().all()
    assert iv.iloc[30] == pytest.approx(min(max(raw.iloc[29], 0.18), 0.90))
    flat = oe.realized_iv(pd.Series(np.full(40, 100.0)))
    assert flat.dropna().eq(oe.IV_FLOOR).all()


def test_option_charges():
    v = 50_000.0
    txn = v * 0.0003503
    buy = 15 + txn + v * 1e-6 + v * 3e-5 + 0.18 * (15 + txn)
    sell = 15 + txn + v * 1e-6 + v * 0.0015 + 0.18 * (15 + txn)
    assert oe.opt_charges(v, True) == pytest.approx(buy)
    assert oe.opt_charges(v, False) == pytest.approx(sell)


def test_round_trip_at_the_same_spot_loses_spread_and_charges():
    t0 = pd.Timestamp("2024-03-04 10:15")
    tr = oe.OptionTrade(1000.0, t0, 0.3, call=True)
    assert tr.K == 1000.0
    assert tr.lot == 1750
    fair = oe.bs_price(1000.0, 1000.0, tr.T0, 0.3)
    assert tr.entry_prem == pytest.approx(fair * 1.005)
    net, xp, pct = tr.close(1000.0, t0)
    assert xp == pytest.approx(fair * 0.995)
    spread = (tr.entry_prem - xp) * tr.lot
    costs = tr.entry_cost + oe.opt_charges(xp * tr.lot, False)
    assert net == pytest.approx(-spread - costs)
    assert pct < 0


def test_call_gains_on_an_up_move_and_put_loses():
    t0, t1 = pd.Timestamp("2024-03-04 10:15"), pd.Timestamp("2024-03-04 14:15")
    call = oe.OptionTrade(1000.0, t0, 0.3, call=True)
    put = oe.OptionTrade(1000.0, t0, 0.3, call=False)
    assert call.close(1030.0, t1)[0] > 0
    assert put.close(1030.0, t1)[0] < 0


def test_strike_offset_moves_itm_for_both_sides():
    t0 = pd.Timestamp("2024-03-04 10:15")
    itm_call = oe.OptionTrade(1000.0, t0, 0.3, call=True, strike_offset=-2)
    itm_put = oe.OptionTrade(1000.0, t0, 0.3, call=False, strike_offset=-2)
    assert itm_call.K == 980.0  # step 10 below spot
    assert itm_put.K == 1020.0  # mirrored above spot
