"""Option data access and the option simulator in backtest/engine/options.py,
on synthetic Dhan rolling-series parquet files and bhav_full CSVs.

Run from the repo root: `uv run pytest backtest/tests/test_engine_options.py`
"""

import gzip

import pandas as pd
import pytest

from engine import options as om

DAY = "2023-06-05"


@pytest.fixture
def opt_env(tmp_path, monkeypatch):
    monkeypatch.setattr(om, "OPT_DIR", tmp_path / "dhan")
    monkeypatch.setattr(om, "BHAV_DIR", tmp_path / "bhav")
    monkeypatch.setattr(om, "_bhav_cache", om.OrderedDict())
    (tmp_path / "bhav").mkdir()
    return tmp_path


def write_bhav(root, day, rows):
    f = root / "bhav" / f"{day.replace('-', '')}.csv.gz"
    with gzip.open(f, "wt") as fh:
        pd.DataFrame(rows).to_csv(fh, index=False)


def bhav_row(sym="TCS", expiry="2023-06-29", strike=3300.0, side="CE", close=42.0, tp="STO"):
    return {
        "FinInstrmTp": tp,
        "TckrSymb": sym,
        "XpryDt": expiry,
        "StrkPric": strike,
        "OptnTp": side,
        "ClsPric": close,
    }


def write_series(root, sym, offset, side, rows, flag="MONTH"):
    d = root / "dhan" / sym / flag
    d.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(rows)
    df["ts"] = (pd.to_datetime(df.pop("ist")) - pd.Timestamp("1970-01-01")) // pd.Timedelta(
        1, unit="s"
    ) - om.IST_OFFSET
    df.to_parquet(d / om.SymbolOptions._fname(offset, side))


def prints(day, times, strike, px, spot=3300.0):
    """1m rows: px may be a number or a list aligned with times."""
    pxs = px if isinstance(px, list) else [px] * len(times)
    return [
        {
            "ist": f"{day} {t}",
            "open": p,
            "high": p,
            "low": p,
            "close": p,
            "strike": strike,
            "spot": spot,
        }
        for t, p in zip(times, pxs)
    ]


def test_lot_size_targets_about_17_5_lakh_in_steps_of_25():
    assert om.lot_size(3500.0) == 500
    assert om.lot_size(10_000_000.0) == 1  # never zero


def test_bhav_lookups(opt_env):
    write_bhav(
        opt_env,
        DAY,
        [
            bhav_row(expiry="2023-06-29"),
            bhav_row(expiry="2023-07-27", close=80.0),
            bhav_row(expiry="2023-05-25"),  # already expired, ignored
            bhav_row(side="PE", close=11.0),
            bhav_row(tp="FUTSTK"),  # futures rows are dropped
        ],
    )
    assert om.front_expiry("TCS", DAY) == pd.Timestamp("2023-06-29")
    assert om.front_expiry("INFY", DAY) is None
    assert om.bhav_close("TCS", DAY, 3300.0, "CALL", pd.Timestamp("2023-07-27")) == 80.0
    assert om.bhav_close("TCS", DAY, 3300.0, "PUT", None) == 11.0
    assert om.bhav_close("TCS", DAY, 9999.0, "CALL", None) is None
    assert om.bhav_day("2023-06-06") is None  # holiday / missing file
    assert om.front_expiry("TCS", "2023-06-06") is None


def test_bhav_cache_is_bounded(opt_env):
    for d in range(45):
        om.bhav_day(f"2023-01-{d:02d}")
    assert len(om._bhav_cache) == 40


def test_symbol_options_tracks_one_strike_across_offset_files(opt_env):
    write_series(opt_env, "TCS", 0, "CALL", prints(DAY, ["10:00", "10:01"], 3300.0, 40.0))
    # an hour later spot moved, so the 3300 strike now sits in the ATM-1 file
    write_series(
        opt_env,
        "TCS",
        -1,
        "CALL",
        prints(DAY, ["10:01", "11:00"], 3300.0, 45.0) + prints(DAY, ["11:00"], 3250.0, 70.0),
    )
    o = om.SymbolOptions("TCS")
    assert o.frame(2, "CALL") is None
    row = o.row_at(pd.Timestamp(f"{DAY} 10:00"), 0, "CALL")
    assert row["strike"] == 3300.0 and row["open"] == 40.0
    assert o.row_at(pd.Timestamp(f"{DAY} 12:00"), 0, "CALL") is None
    assert om.SymbolOptions("NOSUCH").row_at(pd.Timestamp(f"{DAY} 10:00"), 0, "CALL") is None

    path = o.contract_rows(
        3300.0, "CALL", pd.Timestamp(f"{DAY} 09:00"), pd.Timestamp(f"{DAY} 15:30")
    )
    assert list(path["ist"].dt.strftime("%H:%M")) == ["10:00", "10:01", "11:00"]  # deduped
    assert set(path["strike"]) == {3300.0}
    assert o.contract_rows(1.0, "CALL", pd.Timestamp(DAY), pd.Timestamp(DAY)).empty


def spot_bars(day, signal_at="09:45"):
    t = pd.date_range(f"{day} 09:15", f"{day} 15:15", freq="15min")
    df = pd.DataFrame(
        {
            "datetime": t,
            "open": 3300.0,
            "high": 3301.0,
            "low": 3299.0,
            "close": 3300.0,
            "volume": 1.0,
        }
    )
    df["signal"] = 0
    df["esig"] = (df["datetime"].dt.strftime("%H:%M") == signal_at).astype(int)
    return df


def sim(opt_env, exit_type="prem_sl_tp", **over):
    logs = []
    p = {
        "side": "CALL",
        "exit_type": exit_type,
        "sl": 0.3,
        "tp": 0.5,
        "min_premium": 0.5,
        "sq_time": pd.Timestamp("15:15").time(),
        "rt_costs": lambda bv, sv: 0.0,
        "log": logs.append,
        "slip": 0.0,
        "opts": om.SymbolOptions("TCS"),
    }
    p.update(over)
    return om.simulate_option_intraday("TCS", spot_bars(DAY), p), logs


def test_premium_target_exit_on_a_15m_close(opt_env):
    times = ["10:00", "10:14", "10:29", "15:20"]
    write_series(opt_env, "TCS", 0, "CALL", prints(DAY, times, 3300.0, [40.0, 50.0, 61.0, 30.0]))
    (t,), _ = sim(opt_env)
    assert t["exit_reason"] == "target" and t["exit_px"] == 61.0
    assert t["exit_time"].endswith("10:30:00")  # bar close, not the print minute
    assert t["qty"] == om.lot_size(3300.0) and t["net"] == pytest.approx((61 - 40) * t["qty"])


def test_premium_stop_exit(opt_env):
    write_series(
        opt_env,
        "TCS",
        0,
        "CALL",
        prints(DAY, ["10:00", "10:20", "15:20"], 3300.0, [40.0, 27.0, 50.0]),
    )
    (t,), _ = sim(opt_env)
    assert t["exit_reason"] == "stop" and t["exit_px"] == 27.0


def test_squareoff_uses_first_print_after_cutoff_else_last(opt_env):
    write_series(
        opt_env,
        "TCS",
        0,
        "CALL",
        prints(DAY, ["10:00", "12:00", "15:16", "15:20"], 3300.0, [40.0, 41.0, 42.0, 43.0]),
    )
    (t,), _ = sim(opt_env, exit_type="eod")
    assert t["exit_reason"] == "squareoff" and t["exit_px"] == 42.0


def test_thin_series_squares_off_at_last_print(opt_env):
    write_series(opt_env, "TCS", 0, "CALL", prints(DAY, ["10:00", "12:00"], 3300.0, [40.0, 44.0]))
    (t,), _ = sim(opt_env, exit_type="eod")
    assert t["exit_px"] == 44.0 and t["exit_time"].endswith("12:00:00")


def test_unfillable_premium_is_refused_and_logged(opt_env):
    write_series(opt_env, "TCS", 0, "CALL", prints(DAY, ["10:00", "12:00"], 3300.0, 0.2))
    trades, logs = sim(opt_env)
    assert trades == [] and "1 signals skipped" in logs[0]


def test_missing_entry_minute_is_refused(opt_env):
    write_series(opt_env, "TCS", 0, "CALL", prints(DAY, ["10:05"], 3300.0, 40.0))
    trades, logs = sim(opt_env)
    assert trades == [] and logs
