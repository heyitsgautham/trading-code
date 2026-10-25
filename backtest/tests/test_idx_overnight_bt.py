"""Index overnight long (idx_overnight_bt.py): the exit scan, costs and the
per-day candidate table built from synthetic NIFTY and INDIAVIX files.

Run from the repo root: `uv run pytest backtest/tests/test_idx_overnight_bt.py`
"""

from datetime import time

import idx_overnight_bt as ix
import numpy as np
import pandas as pd
import pytest

from engine.costs import futures_rt


def day(prices, start="09:15"):
    """One session of 1m bars; prices maps HH:MM -> (open, high, low)."""
    idx = pd.date_range(f"2024-01-02 {start}", "2024-01-02 15:30", freq="1min")
    df = pd.DataFrame({"time": idx.time, "open": 100.0, "high": 100.05, "low": 99.95})
    for t, (o, h, lo) in prices.items():
        k = df["time"] == pd.Timestamp(t).time()
        df.loc[k, ["open", "high", "low"]] = (o, h, lo)
    return df


def test_gap_below_the_stop_fills_at_the_open():
    d = day({"09:15": (98.0, 98.5, 97.5)})
    assert ix.scan_exit(d, 100.0, 0.01, 0.0025, ix.T_1029, ix.T_1030) == (98.0, "gap_stop")


def test_target_inside_the_window():
    d = day({"09:40": (100.2, 100.3, 100.1)})
    assert ix.scan_exit(d, 100.0, 0.01, 0.0025, ix.T_1029, ix.T_1030) == (
        pytest.approx(100.25),
        "target",
    )


def test_stop_wins_when_it_prints_first_or_on_the_same_bar():
    d = day({"09:30": (99.5, 100.3, 98.9)})
    px, why = ix.scan_exit(d, 100.0, 0.01, 0.0025, ix.T_1029, ix.T_1030)
    assert (px, why) == (pytest.approx(99.0), "stop")


def test_no_trigger_falls_back_to_the_scheduled_open():
    d = day({"10:30": (100.1, 100.15, 100.05), "10:40": (100.9, 101, 100.8)})
    assert ix.scan_exit(d, 100.0, 0.01, 0.0025, ix.T_1029, ix.T_1030) == (100.1, "eod")
    late = day({}, start="10:31")
    assert ix.scan_exit(late, 100.0, 0.01, 0.0025, ix.T_1029, ix.T_1030) is None


def test_hold_variant_has_no_target():
    d = day({"11:00": (101.0, 103.0, 100.9), "15:25": (102.0, 102.1, 101.9)})
    assert ix.scan_exit(d, 100.0, 0.005, None, ix.T_1524, ix.T_1525) == (102.0, "eod")


def test_trade_net_bps_long_and_short():
    qty = ix.NOTIONAL / 100.0
    got = ix.trade_net_bps(100.0, 101.0, 0.0002, "long")
    buy, sell = 100 * 1.0002 * qty, 101 * 0.9998 * qty
    assert got == pytest.approx(1e4 * (sell - buy - futures_rt(buy, sell)) / ix.NOTIONAL)
    short = ix.trade_net_bps(100.0, 99.0, 0.0002, "short")
    sell, buy = 100 * 0.9998 * qty, 99 * 1.0002 * qty
    assert short == pytest.approx(1e4 * (sell - buy - futures_rt(buy, sell)) / ix.NOTIONAL)
    assert ix.trade_net_bps(100.0, None, 0.0, "long") is None


def test_block_summary():
    b = ix.block([10.0, -5.0, 20.0])
    assert b == {
        "n": 3,
        "win_rate_pct": 66.7,
        "avg_net_bps": 8.33,
        "profit_factor": 6.0,
        "t_stat": round(ix._tstat([10.0, -5.0, 20.0]), 2),
    }
    assert ix.block([]) == {"n": 0}


@pytest.fixture
def index_files(tmp_path, monkeypatch):
    """45 sessions; NIFTY drops into the 15:24 print on the last full day."""
    days = pd.bdate_range("2024-01-01", periods=45)
    rows, vrows, daily = [], [], []
    for k, d in enumerate(days):
        ts = pd.date_range(f"{d.date()} 09:15", f"{d.date()} 15:30", freq="1min")
        px = 22000.0 + k
        c = np.full(len(ts), px)
        if k == 43:
            c[ts.time == time(15, 24)] = px - 300  # sharp dip into the entry
        epoch = (ts - pd.Timestamp("1970-01-01")) // pd.Timedelta(1, unit="s") - 19800
        rows.append(
            pd.DataFrame(
                {"timestamp": epoch, "open": px, "high": px + 5, "low": px - 5, "close": c}
            )
        )
        vix = 14.0 + (3.0 if k == 42 else 0.0)  # fear spike the day before
        vrows.append(
            pd.DataFrame({"timestamp": epoch, "open": vix, "high": vix, "low": vix, "close": vix})
        )
        daily.append({"date": str(d.date()), "close": px})
    (tmp_path / "idx_1m").mkdir()
    (tmp_path / "idx").mkdir()
    pd.concat(rows).to_parquet(tmp_path / "idx_1m" / "NIFTY.parquet")
    pd.concat(vrows).to_parquet(tmp_path / "idx_1m" / "INDIAVIX.parquet")
    pd.DataFrame(daily).to_csv(tmp_path / "idx" / "NIFTY_daily.csv.gz", index=False)
    monkeypatch.setattr(ix, "DATA_1M", tmp_path / "idx_1m")
    monkeypatch.setattr(ix, "DATA_DAILY", tmp_path / "idx")
    return days


def test_candidate_table_uses_the_1524_proxy_and_yesterdays_vix(index_files):
    days = index_files
    pos, fear, calm = ix.vix_daily_from_1m()
    tab = ix.build_index_table("NIFTY", pos, fear, calm)
    assert tab["entry_date"].min() >= days[ix.WARMUP].date()
    assert (tab["next_date"] > tab["entry_date"]).all()
    dip = tab[tab["entry_date"] == days[43].date()].iloc[0]
    assert dip["entry_px"] == 22000.0 + 43  # the 15:25 bar's open
    assert dip["cond_down"] and dip["cond_rsi10"] and dip["cond_below_sma5"]
    assert dip["cond_vix_fear"]  # VIX closed above its SMA10 on day 42
    assert dip["exit_a_open0915"] == 22000.0 + 44
    calm_day = tab[tab["entry_date"] == days[40].date()].iloc[0]
    assert not calm_day["cond_down"] and not calm_day["cond_vix_fear"]
    assert set(f"exit_{v}" for v in ix.EXIT_VARIANTS) <= set(tab.columns)
