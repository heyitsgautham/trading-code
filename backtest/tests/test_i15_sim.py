"""I15 crypto quarterly term carry (i15_sim.py): entries, settlement, basis
collapse, rolls, the flip null and the cost model.

Contracts are built by hand and stitched with i15_data.build_front_next(), the
loader the real run uses, so front and next behave as they do on the archive.

Run from the repo root: `uv run pytest backtest/tests/test_i15_sim.py`
"""

import warnings

import i15_data as D
import i15_sim as S
import numpy as np
import pandas as pd
import pytest

HOURS = pd.date_range("2024-01-01", periods=24 * 40 + 1, freq="h")
A_EXP, B_EXP = pd.Timestamp("2024-01-11"), pd.Timestamp("2024-02-10")


@pytest.fixture(autouse=True)
def no_funding(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "FUND_WIDE_DIR", str(tmp_path))
    warnings.filterwarnings("ignore", message="crypto_funding: no funding data")


def contract(name, expiry, start_px, end_px):
    idx = HOURS[HOURS <= expiry]
    return {
        "name": name,
        "expiry": expiry,
        "close": pd.Series(np.linspace(start_px, end_px, len(idx)), index=idx),
    }


def market(a=(101.0, 100.0), b=(103.0, 100.0)):
    perp = pd.Series(100.0, index=HOURS)
    contracts = [contract("A", A_EXP, *a), contract("B", B_EXP, *b)]
    front, nxt = D.build_front_next("BTCUSDT", contracts, perp)
    return front, nxt, perp


def run(
    front, nxt, perp, T=5.0, T_exit=0.0, roll=False, dte_min=5, direction="long-basis", flip=False
):
    return S.simulate_symbol("BTCUSDT", front, nxt, perp, T, T_exit, roll, dte_min, direction, flip)


def test_long_basis_holds_to_settlement_and_earns_the_convergence():
    front, nxt, perp = market()
    first, *_ = run(front, nxt, perp)
    assert (first["t0"], first["t1"]) == (HOURS[0], A_EXP)
    # Short the quarterly at 101, it settles at 100; perp leg flat.
    assert first["price_bps"] == pytest.approx((1 - 100 / 101) / 2 * 1e4, abs=1e-3)
    assert first["n_hops"] == 1 and first["entry_contract"] == "A"


def test_entry_needs_the_dte_floor():
    front, nxt, perp = market()
    trades = run(front, nxt, perp, dte_min=20)
    assert all(t["entry_contract"] == "B" for t in trades)


def test_basis_collapse_exit_inside_the_band():
    front, nxt, perp = market()
    # A converges onto the perp by day 5, so its basis collapses to zero.
    days = (front.index - HOURS[0]) / pd.Timedelta(1, unit="D")
    front.loc[front["name"] == "A", "close"] = np.maximum(100.0, 101.0 - days / 5)[
        (front["name"] == "A").to_numpy()
    ]
    front["ann_basis"] = (front["close"] / perp - 1) * 365 / front["dte"].replace(0, np.nan) * 100
    (first, *_) = run(front, nxt, perp, T_exit=2.0)
    assert first["t1"] < A_EXP
    ab = front.loc[first["t1"], "ann_basis"]
    assert -2.0 <= ab <= 2.0


def test_roll_chains_the_position_into_the_next_quarter():
    """A rolled trade used to be dropped the hour after the roll, because the
    old front still printed and no longer matched the position's contract."""
    front, nxt, perp = market()
    (tr,) = run(front, nxt, perp, roll=True)
    assert tr["n_hops"] == 2
    assert (tr["t0"], tr["t1"]) == (HOURS[0], B_EXP)
    roll_t = A_EXP - pd.Timedelta(D.ROLL_CUTOFF_DAYS, unit="D")
    a_leg = 1 - front.loc[roll_t, "close"] / 101.0
    b_leg = 1 - 100.0 / nxt.loc[roll_t, "close"]
    assert tr["price_bps"] == pytest.approx((a_leg + b_leg) / 2 * 1e4, abs=1e-3)


def test_roll_is_skipped_when_the_next_basis_does_not_clear_t():
    front, nxt, perp = market(b=(100.05, 100.0))
    trades = run(front, nxt, perp, roll=True)
    assert trades[0]["n_hops"] == 1 and trades[0]["t1"] == A_EXP  # rides to settlement


def test_short_basis_and_the_flip_null_invert_the_exposure():
    front, nxt, perp = market(a=(99.0, 100.0), b=(97.0, 100.0))
    (real, *_) = run(front, nxt, perp, direction="short-basis")
    (flip, *_) = run(front, nxt, perp, direction="short-basis", flip=True)
    assert (real["t0"], real["t1"]) == (flip["t0"], flip["t1"])
    assert real["price_bps"] > 0
    assert flip["price_bps"] == pytest.approx(-real["price_bps"])


def test_net_bps_charges_two_legs_per_hop():
    trades = [{"gross": 0.01, "n_hops": 1}, {"gross": 0.02, "n_hops": 2}]
    np.testing.assert_allclose(S.net_bps(trades, 8.0), [100 - 16, 200 - 24])


def test_cell_metrics_and_regime_split():
    front, nxt, perp = market()
    trades = run(front, nxt, perp)
    m = S.cell_metrics(trades)
    assert m["n"] == len(trades) == 2
    assert m["n_symbols"] == 1
    assert m["per_year"][2024]["n"] == 2
    rmap = {"2024-01-01": "BULL"}
    split = S.regime_split(trades, rmap)
    assert split["BULL"]["n"] == 1 and split["_unmapped_n"] == 1
    assert S.cell_metrics([]) == {"n": 0}
