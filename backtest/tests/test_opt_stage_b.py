"""CE momentum study (opt_stage_b.py) and its engine port (strategies/signals/ce_trigger.py).

ce_trigger.py says it ports gen_trades()' trigger. On a synthetic archive the
study's trades must enter exactly one bar after each bar the port fires on,
in the same direction, on the days the study can price an option.

Run from the repo root: `uv run pytest backtest/tests/test_opt_stage_b.py`
"""

from datetime import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from engine.signals import load_signal

BT = Path(__file__).resolve().parents[1]
osb = None


@pytest.fixture(autouse=True, scope="module")
def _load(legacy_module):
    global osb
    osb = legacy_module("opt_stage_b_under_test", BT / "opt_stage_b.py")


@pytest.fixture
def archive(tmp_path, monkeypatch, synth):
    days = [d.date() for d in pd.bdate_range("2024-01-01", "2024-05-31")]
    df = synth.random_walk_ohlc(synth.nse_minutes(days), start=800.0, sigma=6e-4, seed=29)
    # Every third day from day 30 opens with a 3% gap-and-go on heavy morning
    # volume, alternating up and down, so the 10:15 trigger has work to do.
    t = df["datetime"].dt.time
    for k, d in enumerate(days[30::3]):
        on_day = df["datetime"].dt.date == d
        sign = 1 if k % 2 == 0 else -1
        late = on_day & (t >= time(9, 20))
        for c in ("open", "high", "low", "close"):
            df.loc[late, c] *= 1 + sign * 0.03
        df.loc[on_day & (t <= time(11, 15)), "volume"] *= 4
        later = df["datetime"].dt.date > d
        for c in ("open", "high", "low", "close"):
            df.loc[later, c] *= 1 + sign * 0.03
    synth.write_csv_gz(df, tmp_path / "CEX.csv.gz")
    monkeypatch.setitem(osb.load_1m.__globals__, "DATA_DIR", tmp_path)
    return tmp_path


def test_study_trades_follow_the_engine_trigger_one_bar_later(archive):
    trades = osb.gen_trades("CEX")
    assert len(trades) >= 5 * len(osb.VARIANTS)
    entries = {(t["entry_time"], t["dir"]) for t in trades}

    bars = osb.resample(osb.load_1m("CEX"), 15)
    fire = load_signal("signals/ce_trigger.py::entries", BT / "strategies")(
        bars, {"direction": "both"}
    )["esig"]
    daily = bars.groupby(bars["datetime"].dt.date)["close"].last()
    iv = osb.realized_iv(daily)
    want = set()
    for i in np.flatnonzero(fire):
        day = bars["datetime"].iloc[i].date()
        if pd.isna(iv.get(day)):
            continue  # the study needs a realized-vol IV to price the option
        want.add((str(bars["datetime"].iloc[i + 1]), "CE" if fire[i] > 0 else "PE"))
    assert entries == want


def test_every_variant_exits_by_the_square_off_bar(archive):
    trades = osb.gen_trades("CEX")
    assert trades
    for t in trades:
        assert t["variant"] in osb.VARIANTS
        entry, exit_ = pd.Timestamp(t["entry_time"]), pd.Timestamp(t["exit_time"])
        assert exit_.date() == entry.date() and exit_ >= entry
        assert exit_.time() <= time(15, 15)
        assert t["exit_reason"] in {"eod", "stop", "target", "trail"}
        if t["variant"] == "eod":
            assert t["exit_reason"] == "eod"


def test_stats_line():
    tdf = pd.DataFrame(
        {"net": [100.0, -50.0, 30.0], "pct_prem": [10.0, -5.0, 3.0], "outlay": [40_000] * 3}
    )
    s = osb.stats(tdf)
    assert s["trades"] == 3 and s["pf"] == pytest.approx(2.6)
    assert osb.stats(None) == {"trades": 0}
