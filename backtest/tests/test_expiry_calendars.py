"""F&O expiry calendars (scripts/i22_expiry_calendar.py) built from synthetic bhavcopies.

The I22 and I23 expiry-day signals read these calendars, so the month and week
split decides which days a signal can fire on.

Run from the repo root: `uv run pytest backtest/tests/test_expiry_calendars.py`
"""

from pathlib import Path

import pandas as pd
import pytest

BT = Path(__file__).resolve().parents[1]


@pytest.fixture
def cal(load_module, tmp_path, monkeypatch):
    mod = load_module("i22_expiry_calendar", BT / "scripts" / "i22_expiry_calendar.py")
    monkeypatch.setattr(mod, "RES", str(tmp_path / "results"))
    return mod


def bhav(tmp_path, rows, name):
    path = tmp_path / f"{name}.csv"
    pd.DataFrame(rows, columns=["FinInstrmTp", "TckrSymb", "XpryDt"]).to_csv(path, index=False)
    return str(path)


def test_stock_calendar_takes_the_earliest_expiry_in_each_month(cal, tmp_path, capsys):
    files = [
        bhav(
            tmp_path,
            [
                ("STO", "TCS", "2024-01-25"),
                ("STO", "TCS", "2024-02-29"),
                ("STO", "TCS", "2024-03-28"),
                ("FUTSTK", "TCS", "2024-01-01"),
            ],
            "d1",
        ),
        bhav(tmp_path, [("STO", "INFY", "2024-02-29"), ("STO", "INFY", "2025-09-30")], "d2"),
    ]
    cal.build_stock(files)
    out = pd.read_csv(tmp_path / "results" / "i22_stock_expiries.csv")
    assert out["date"].tolist() == ["2024-01-25", "2024-02-29", "2024-03-28", "2025-09-30"]


def index_rows():
    rows = []
    # NIFTY 2024-01: weeklies on Thursdays, the last one is the monthly
    for d in ("2024-01-04", "2024-01-11", "2024-01-18", "2024-01-25"):
        rows.append(("IDO", "NIFTY", d))
    # NIFTY from Sep 2025: Tuesday weeklies, plenty of them for the sanity check
    for d in pd.date_range("2025-09-02", periods=16, freq="7D"):
        rows.append(("IDO", "NIFTY", str(d.date())))
    rows += [
        ("IDO", "BANKNIFTY", "2024-01-31"),
        ("IDO", "BANKNIFTY", "2024-01-10"),
        ("IDO", "FINNIFTY", "2024-01-09"),
        ("STO", "NIFTY", "2024-01-04"),
    ]
    return rows


def test_index_calendar_splits_month_and_week_cycles(cal, tmp_path, capsys):
    cal.build_index([bhav(tmp_path, index_rows(), "idx")])
    out = pd.read_csv(tmp_path / "results" / "i22_index_expiries.csv")
    nifty_jan = out[(out["sym"] == "NIFTY") & out["date"].str.startswith("2024-01")]
    assert nifty_jan[nifty_jan["cycle"] == "MONTH"]["date"].tolist() == ["2024-01-25"]
    assert nifty_jan[nifty_jan["cycle"] == "WEEK"]["date"].tolist() == [
        "2024-01-04",
        "2024-01-11",
        "2024-01-18",
    ]
    bn = out[out["sym"] == "BANKNIFTY"]
    assert bn[bn["cycle"] == "MONTH"]["date"].tolist() == ["2024-01-31"]
    assert set(out["sym"]) == {"NIFTY", "BANKNIFTY"}  # FINNIFTY and STO rows ignored
    weeks = pd.to_datetime(out[(out["sym"] == "NIFTY") & (out["cycle"] == "WEEK")]["date"])
    assert (weeks[weeks >= "2025-09-01"].dt.weekday == 1).all()


def test_index_calendar_refuses_a_split_without_tuesday_weeklies(cal, tmp_path, capsys):
    rows = [r for r in index_rows() if not r[2].startswith("2025")]
    with pytest.raises(AssertionError, match="Tuesday NIFTY weeklies"):
        cal.build_index([bhav(tmp_path, rows, "old")])
