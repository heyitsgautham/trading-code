"""I13 crypto reversal engine (i13_engine.py): candidates, the K-slot scheduler,
funding accrual, trade assembly and cell metrics.

Run from the repo root: `uv run pytest backtest/tests/test_i13_engine.py`
"""

import i13_engine as eng
import numpy as np
import pandas as pd
import pytest


def test_candidates_enter_on_the_bar_after_the_event():
    z = pd.DataFrame({"A": [0.0, -3.5, 0.0, 4.0, 0.0], "B": [-3.1, 0.0, 0.0, -2.0, 0.0]})
    elig = pd.DataFrame(True, index=z.index, columns=["B", "A"])  # column order differs
    entry, cols, absz = eng.extract_candidates(z, elig, 3.0, "long", 0, 10)
    assert sorted(zip(entry.tolist(), cols.tolist())) == [(1, 1), (2, 0)]
    assert sorted(absz.tolist()) == [3.1, 3.5]
    entry, cols, _ = eng.extract_candidates(z, elig, 3.0, "short", 0, 10)
    assert (entry.tolist(), cols.tolist()) == ([4], [0])


def test_candidates_respect_eligibility_and_the_window():
    z = pd.DataFrame({"A": [-4.0, -4.0, -4.0, -4.0]})
    elig = pd.DataFrame({"A": [True, False, True, True]})
    entry, _, _ = eng.extract_candidates(z, elig, 3.0, "long", 2, 3)
    assert entry.tolist() == [3]  # event bar 1 is ineligible, bar 3's entry is past the window


def test_scheduler_caps_concurrency_and_prefers_extreme_z():
    entry = np.array([5, 5, 5, 6])
    sym = np.array([0, 1, 2, 3])
    absz = np.array([3.1, 4.0, 3.5, 5.0])
    e, x, s = eng.schedule_trades(entry, sym, absz, H=4, is_end_i=100, K=2)
    assert list(zip(e, s)) == [(5, 1), (5, 2)]  # bar 6 has no free slot
    assert (x == e + 4).all()


def test_scheduler_reuses_a_slot_on_its_exit_bar():
    entry = np.array([0, 4, 5])
    e, x, s = eng.schedule_trades(entry, np.array([0, 1, 2]), np.ones(3), H=4, is_end_i=100, K=1)
    assert e.tolist() == [0, 4]


def test_scheduler_drops_trades_that_would_exit_past_the_window():
    e, x, s = eng.schedule_trades(np.array([90, 97]), np.array([0, 1]), np.ones(2), 4, 100)
    assert e.tolist() == [90]
    empty = eng.schedule_trades(np.array([99]), np.array([0]), np.ones(1), 4, 100)
    assert all(len(a) == 0 for a in empty)


def test_concurrent_series_counts_open_positions_per_hour():
    conc = eng.concurrent_series(np.array([0, 1]), np.array([3, 2]), 0, 4)
    assert conc.tolist() == [1, 2, 1, 0, 0]
    assert eng.concurrent_series(np.array([], int), np.array([], int), 0, 2).tolist() == [0, 0, 0]


def test_funding_window_is_open_at_entry_and_closed_at_exit():
    grid = pd.DataFrame({"A": [1e-4, 0, 0, 0, 0, 0, 0, 0, 2e-4, 0, 0, 0]})
    cs = eng.funding_cumsum_grid(grid).to_numpy()
    long_ = eng.funding_frac_for_trades(cs, np.array([0]), np.array([8]), np.array([0]), 1.0)
    assert long_.tolist() == [pytest.approx(2e-4)]  # bar 0's print excluded, bar 8's included
    short = eng.funding_frac_for_trades(cs, np.array([0]), np.array([8]), np.array([0]), -1.0)
    assert short.tolist() == [pytest.approx(-2e-4)]


def test_build_trades_prices_open_to_open_net_of_costs_and_funding():
    idx = pd.date_range("2024-01-01", periods=10, freq="h")
    opens = np.array([[100.0, 50.0]] * 10)
    opens[5] = [102.0, np.nan]
    fund = np.zeros((10, 2))
    fund[3, 0] = 1e-4
    cs = np.cumsum(fund, axis=0)
    tr, n_bad = eng.build_trades(
        np.array([1, 1]),
        np.array([5, 5]),
        np.array([0, 1]),
        ["A", "B"],
        opens,
        idx,
        "long",
        cs,
        5.0,
    )
    assert n_bad == 1  # B has no exit print
    (row,) = tr.itertuples()
    assert row.gross == pytest.approx(0.02)
    assert row.cost == pytest.approx(10 / 1e4)
    assert row.funding == pytest.approx(1e-4)
    assert row.net == pytest.approx(0.02 - 10 / 1e4 - 1e-4)
    assert row.t0 == idx[1] and row.hold_h == 4
    short, _ = eng.build_trades(
        np.array([1]), np.array([5]), np.array([0]), ["A", "B"], opens, idx, "short", cs, 5.0
    )
    assert short["gross"].iloc[0] == pytest.approx(-0.02)
    assert short["funding"].iloc[0] == pytest.approx(-1e-4)  # shorts collect positive funding


def test_cell_metrics_on_a_small_trade_set():
    t0 = pd.to_datetime(["2023-03-01", "2023-04-01", "2024-02-01"])
    tr = pd.DataFrame(
        {
            "entry_bar": [0, 10, 20],
            "exit_bar": [4, 14, 24],
            "t1": t0,
            "net": [0.01, -0.005, 0.002],
            "gross": [0.012, -0.003, 0.004],
            "cost": [0.001] * 3,
            "funding": [0.001] * 3,
        }
    )
    m = eng.cell_metrics(tr, 24, 3.0, 4, "long", 0, 30)
    assert m["n"] == 3
    assert m["net_bps_per_trade"] == pytest.approx(round((0.01 - 0.005 + 0.002) / 3 * 1e4, 3))
    assert m["max_concurrent"] == 1
    assert m["per_year_n"] == {2023: 2, 2024: 1}
    assert m["pf"] == pytest.approx(round(0.012 / 0.005, 3))
    empty = eng.cell_metrics(tr.iloc[:0], 24, 3.0, 4, "long", 0, 30)
    assert empty["n"] == 0 and empty["eff_n"] == round(eng.IS_HOURS / 4, 2)


def test_bar_index():
    idx = pd.date_range("2024-01-01", periods=5, freq="h")
    assert eng.bar_index(idx, "2024-01-01 02:00") == 2
