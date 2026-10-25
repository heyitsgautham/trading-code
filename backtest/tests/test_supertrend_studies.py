"""The Supertrend study scripts the st_flip engine signal ports:
st_overnight_bt.py (BUY flip held overnight) and st_clean_bt.py (flip-to-flip
with ADX and confirmation gates).

Run from the repo root: `uv run pytest backtest/tests/test_supertrend_studies.py`
"""

from datetime import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

BT = Path(__file__).resolve().parents[1]


@pytest.fixture
def sto(load_module):
    return load_module("st_overnight_bt_t", BT / "st_overnight_bt.py")


@pytest.fixture
def stc(load_module):
    return load_module("st_clean_bt_t", BT / "st_clean_bt.py")


@pytest.fixture
def csv_path(tmp_path, synth):
    days = [d.date() for d in pd.bdate_range("2024-01-01", "2024-04-30")]
    df = synth.random_walk_ohlc(synth.nse_minutes(days), start=1200.0, sigma=1.2e-3, seed=17)
    df["volume"] = df["volume"] * np.random.default_rng(3).choice([1, 1, 4], len(df))
    path = tmp_path / "STX.csv.gz"
    synth.write_csv_gz(df, path)
    return path


def test_load_tf_keeps_the_session_and_labels_bars_by_their_start(sto, csv_path):
    df = sto.load_tf(csv_path)
    t = df["datetime"].dt.time
    assert t.min() == time(9, 15) and t.max() <= time(15, 25)
    assert (df["datetime"].dt.minute % 15 == 0).all()


def test_futures_charges(sto, stc):
    b, s = 100_000.0, 101_000.0
    brok = 20.0 + 20.0
    want = (
        brok
        + 0.0002 * s
        + 0.0000173 * (b + s)
        + 0.000001 * (b + s)
        + 0.00002 * b
        + 0.18 * (brok + 0.0000173 * (b + s) + 0.000001 * (b + s))
    )
    assert sto.charges_futures(b, s) == pytest.approx(want)
    assert stc.charges_futures(b, s) == pytest.approx(want)
    assert sto.charges_futures(10_000, 10_000) < want  # brokerage is 0.03% under the cap


def test_overnight_arms_enter_after_the_flip_and_exit_next_morning(sto, csv_path):
    from indicators import supertrend

    df = sto.load_tf(csv_path)
    arms = sto.simulate_all("STX", df)
    d = supertrend(df, 10, 3.0, "hl2")[1].to_numpy()
    idx = {str(ts): i for i, ts in enumerate(df["datetime"])}
    vol = df["volume"].to_numpy(float)
    avg = df["volume"].rolling(20).mean().shift(1).to_numpy()
    assert len(arms["A_raw"]) > 5
    for key, rows in arms.items():
        days = set()
        for t in rows:
            ei = idx[str(t["entry_time"])]
            fi = ei - 1  # the flip bar
            assert d[fi] == -1 and d[fi - 1] == 1
            assert pd.Timestamp(t["exit_time"]).time() == time(9, 15)
            assert pd.Timestamp(t["exit_time"]).date() > pd.Timestamp(t["entry_time"]).date()
            assert pd.Timestamp(t["entry_time"]).date() not in days
            days.add(pd.Timestamp(t["entry_time"]).date())
            ft = df["datetime"].iloc[fi].time()
            if key != "A_raw":
                assert time(10, 0) <= ft <= time(14, 30)
            if key == "C_window_vol":
                assert vol[fi] >= 1.5 * avg[fi]
    assert len(arms["C_window_vol"]) <= len(arms["B_window"])


def test_overnight_summary(sto):
    tr = pd.DataFrame(
        {
            "net": [100.0, -50.0, 25.0],
            "gross_bps": [12.0, -3.0, 5.0],
            "net_bps": [10.0, -5.0, 2.5],
            "days": [1.0, 3.0, 1.0],
            "exit_time": pd.to_datetime(["2023-01-03", "2024-01-03", "2024-02-01"]),
        }
    )
    s = sto.summarize(tr)
    assert s["trades"] == 3 and s["profit_factor"] == 2.5
    assert s["by_year_trades"] == {"2023": 1, "2024": 2}
    assert sto.summarize(tr.iloc[:0]) == {"trades": 0}


def arrays(d, close=None):
    n = len(d)
    return {
        "d": np.array(d),
        "close": np.asarray(close if close is not None else np.full(n, 100.0)),
        "adx": np.full(n, 30.0),
        "ema": np.full(n, 90.0),
        "year": np.full(n, 2023),
        "n": n,
    }


def test_clean_flip_to_flip_trades_and_confirmation(stc, monkeypatch):
    monkeypatch.setattr(stc, "WARMUP", 1)
    d = [1, 1, -1, -1, -1, 1, 1, -1, 1, -1, -1, -1, 1]
    close = np.arange(100.0, 113.0)
    a = arrays(d, close)
    raw = stc.simulate("X", a, lambda a, i: True, 0)
    assert len(raw) == 3  # buys at 2, 7, 9; sells at 5, 8, 12
    first = raw[0]
    entry, exit_ = 102 * (1 + stc.SLIP), 105 * (1 - stc.SLIP)
    qty = int(stc.NOTIONAL // entry)
    assert first["gross_bps"] == pytest.approx(1e4 * (exit_ - entry) * qty / (entry * qty))
    cf2 = stc.simulate("X", a, lambda a, i: True, 2)
    assert len(cf2) == 2  # the flip at 7 reverses at 8 and is skipped


def test_clean_gates_are_read_at_the_flip_bar(stc, monkeypatch):
    monkeypatch.setattr(stc, "WARMUP", 1)
    a = arrays([1, 1, -1, -1, 1, 1, -1, -1, 1])
    a["adx"][2] = 10.0
    gate = stc.GATES["adx20"][0]
    trades = stc.simulate("X", a, gate, 0)
    assert len(trades) == 1  # the flip at 2 fails ADX >= 20, the one at 6 passes


def test_seg_and_by_year(stc):
    tr = pd.DataFrame(
        {
            "year": [2022, 2022, 2025],
            "net": [10.0, -5.0, 3.0],
            "net_bps": [1.0, -0.5, 0.3],
            "gross_bps": [2.0, 0.5, 1.0],
        }
    )
    s = stc.seg(tr, [2022])
    assert s["n"] == 2 and s["pf"] == 2.0 and s["win"] == 50.0
    assert stc.seg(tr, [2030])["n"] == 0
    assert stc.by_year(tr, [2022, 2023]) == {2022: 0.2, 2023: None}
