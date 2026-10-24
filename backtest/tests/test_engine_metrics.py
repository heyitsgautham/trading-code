"""Run metrics in backtest/engine/metrics.py."""

import pandas as pd
import pytest

from engine import metrics

CFG = {"notional": 100_000, "window": {"oos": ["2025-01-01", "2026-12-31"]}}


def trade(entry, exit_, net, sym="TCS", d="LONG", px=1000.0, qty=100, costs=20.0):
    return {
        "symbol": sym,
        "dir": d,
        "entry_time": entry,
        "exit_time": exit_,
        "entry_px": px,
        "qty": qty,
        "gross": net + costs,
        "costs": costs,
        "net": net,
    }


@pytest.fixture
def trades():
    return pd.DataFrame(
        [
            trade("2024-01-02 10:00", "2024-01-02 15:15", 300.0),
            trade("2024-01-03 10:00", "2024-01-03 15:15", -100.0, sym="INFY"),
            trade("2024-01-04 10:00", "2024-01-04 15:15", -200.0, d="SHORT"),
            trade("2025-02-03 10:00", "2025-02-03 15:15", 500.0),
        ]
    )


def test_headline_numbers(trades):
    h = metrics.summarize(trades, CFG)["headline"]
    assert h["trades"] == 4
    assert h["win_rate_pct"] == 50.0
    assert h["profit_factor"] == round(800 / 300, 3)
    assert h["total_net"] == 500 and h["total_costs"] == 80
    assert h["avg_net_bps"] == 12.5  # mean net 125 on Rs 1L notional
    assert h["long_trades"] == 3 and h["short_trades"] == 1
    assert h["turnover"] == 4 * 1000 * 100 * 2


def test_max_drawdown_follows_daily_equity(trades):
    # equity by day: 300, 200, 0, 500 -> worst dip is 300 below the peak
    assert metrics.summarize(trades, CFG)["headline"]["max_drawdown"] == -300


def test_is_oos_split_on_entry_time(trades):
    s = metrics.summarize(trades, CFG)
    assert s["is"]["trades"] == 3 and s["oos"]["trades"] == 1
    assert set(s["per_year"]) == {"2024", "2025"}


def test_bootstrap_pf_interval_is_seeded(trades):
    a = metrics.summarize(trades, CFG)["headline"]["pf_ci95"]
    b = metrics.summarize(trades, CFG)["headline"]["pf_ci95"]
    assert a == b and a[0] <= a[1]


def test_symbol_contribution_and_equity_curve(trades):
    s = metrics.summarize(trades, CFG)
    assert s["symbols_top10"]["TCS"] == 600 and s["symbols_bottom10"]["INFY"] == -100
    assert s["equity"]["cum_net"] == [300, 200, 0, 500]


def test_empty_run_reports_zero_trades():
    assert metrics.summarize(pd.DataFrame(), CFG) == {"headline": {"trades": 0}}


def test_profit_factor_undefined_without_losses():
    t = pd.DataFrame([trade("2024-01-02", "2024-01-02", 10.0)])
    assert metrics.summarize(t, CFG)["headline"]["profit_factor"] is None
