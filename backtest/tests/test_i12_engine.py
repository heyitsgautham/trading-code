"""I12 crypto cash-and-carry engine (i12_engine.py): pair P&L, the book run and metrics.

Each test builds hourly spot and perp prices and 8-hourly funding prints for
three coins, so every entry, exit and funding sum can be checked by hand.

Run from the repo root: `uv run pytest backtest/tests/test_i12_engine.py`
"""

import i12_engine as eng
import pandas as pd
import pytest

SYMS = ["AAA", "BBB", "CCC"]


def test_pair_pnl_is_basis_plus_funding_per_unit_gross():
    total, basis, funding = eng.pair_pnl(100, 110, 100, 108, 0.004)
    assert basis == pytest.approx(((0.10) - (0.08)) / 2)
    assert funding == pytest.approx(0.002)
    assert total == pytest.approx(basis + funding)
    # A perfectly hedged pair earns only its funding.
    assert eng.pair_pnl(100, 90, 100, 90, 0.01)[0] == pytest.approx(0.005)


@pytest.fixture
def market():
    hours = pd.date_range("2024-01-01", periods=24 * 12, freq="h")
    spot = pd.DataFrame(100.0, index=hours, columns=SYMS)
    perp = spot.copy()
    settle = hours[hours.hour % 8 == 0]
    fund = pd.DataFrame(0.0, index=settle, columns=SYMS)
    fund.loc[:, "AAA"] = 5e-4  # rich carry throughout
    fund.loc[:, "BBB"] = -1e-5
    fund.loc[:"2024-01-06", "BBB"] = 3e-4  # rich, then slightly negative
    fund.loc[:, "CCC"] = -2e-4  # negative carry
    return spot, perp, fund


def run(market, **kw):
    spot, perp, fund = market
    args = dict(
        lookback=3,
        thresh_bps=2.0,
        max_hold_h=24 * 30,
        n_pairs=2,
        start="2024-01-01",
        end="2024-01-12 23:00",
        universe_by_year={2024: SYMS},
    )
    args.update(kw)
    return eng.run(spot, perp, fund, **args)


def test_entries_wait_for_a_full_lookback_strictly_before_the_decision(market):
    tr = run(market)
    assert set(tr["sym"]) == {"BBB"}  # AAA is still open at the end
    first = tr["t0"].min()
    # Three settlements (00, 08, 16 on Jan 1) must print before the first decision.
    assert first == pd.Timestamp("2024-01-02 00:00")


def test_signal_turning_off_closes_on_the_threshold_rule(market):
    tr = run(market)
    bbb = tr[tr["sym"] == "BBB"].iloc[0]
    assert bbb["exit_reason"] == "threshold"
    # BBB's last positive print is Jan 6 16:00, so the 3-print mean goes
    # below the 0 exit threshold only once all three are negative.
    assert bbb["t1"] == pd.Timestamp("2024-01-08 00:00")
    assert bbb["entry_sig_bps"] == pytest.approx(3.0)


def test_funding_accrues_after_entry_through_the_exit_print(market):
    tr = run(market)
    bbb = tr[tr["sym"] == "BBB"].iloc[0]
    _, _, fund = market
    window = fund.loc[(fund.index > bbb["t0"]) & (fund.index <= bbb["t1"]), "BBB"]
    assert bbb["n_settlements"] == len(window)
    assert bbb["funding"] == pytest.approx(window.sum() / 2)
    assert bbb["cost"] == pytest.approx(4 * 8.0 / 1e4 / 2)
    assert bbb["net"] == pytest.approx(bbb["gross"] - bbb["cost"])


def test_max_hold_closes_and_reports_its_reason(market):
    tr = run(market, max_hold_h=48)
    aaa = tr[tr["sym"] == "AAA"]
    assert (aaa["hold_h"] >= 48).all()
    assert set(aaa["exit_reason"]) <= {"maxh", "both_maxh_priority"}
    assert len(aaa) > 1  # re-enters after each forced exit


def test_book_is_capped_and_ranked_richest_first(market):
    tr = run(market, n_pairs=1, max_hold_h=48)
    assert set(tr["sym"]) == {"AAA"}  # AAA (5 bps) always outranks BBB (3 bps)
    opened = tr.sort_values("t0")
    for a, b in zip(opened.itertuples(), opened.iloc[1:].itertuples()):
        assert b.t0 >= a.t1  # one pair at a time


def test_negative_carry_is_never_entered_but_the_flip_null_takes_it(market):
    assert "CCC" not in set(run(market)["sym"])
    flipped = run(market, mode="null_flip")
    assert set(flipped["sym"]) == {"CCC"}


def test_random_null_is_seeded(market):
    a = run(market, mode="null_random", n_pairs=1, max_hold_h=24)
    b = run(market, mode="null_random", n_pairs=1, max_hold_h=24)
    pd.testing.assert_frame_equal(a, b)


def test_positions_still_open_at_the_end_are_not_reported(market):
    tr = run(market)
    assert "AAA" not in set(tr["sym"])


def test_universe_gate(market):
    tr = run(market, universe_by_year={2024: ["BBB"]})
    assert set(tr["sym"]) == {"BBB"}


def test_metrics_and_p1_bucket(market):
    tr = run(market, max_hold_h=48)
    m = eng.metrics(tr, 2, "2024-01-01", "2024-01-12")
    assert m["n"] == len(tr)
    assert m["funding_bps_per_trade"] == pytest.approx(round(tr["funding"].mean() * 1e4, 2))
    assert m["per_year_n"] == {2024: len(tr)}
    assert eng.metrics(tr.iloc[:0], 2, "2024-01-01", "2024-01-12") == {"n": 0}
    p1 = eng.p1_bucket(tr, 2.0)
    assert p1["n"] == len(tr)
    assert p1["mean_trailing_funding_at_entry_bps"] == pytest.approx(
        round(tr["entry_sig_bps"].mean(), 3)
    )
    assert eng.p1_bucket(tr.iloc[:0], 2.0) == {"threshold_bps": 2.0, "n": 0}
