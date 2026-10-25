"""The original walk-forward grid (research.py) and the NIFTY regime labels
(scripts/regime_analysis.py) that later studies split their results by.

Run from the repo root: `uv run pytest backtest/tests/test_research_grid.py`
"""

import math
from datetime import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

BT = Path(__file__).resolve().parents[1]
rs = None


@pytest.fixture(autouse=True, scope="module")
def _load(legacy_module):
    global rs
    rs = legacy_module("research_under_test", BT / "research.py")


def test_grid_sizes_match_the_docstring():
    assert len(rs.ENTRY_GRID) == 36  # Stage A
    assert len(rs.EXIT_GRID) == 11  # Stage B
    assert rs.BASELINE_ENTRY == {
        "fresh": False,
        "vol_mult": 1.0,
        "hist": False,
        "window": ("09:15", "14:30"),
    }
    assert len({rs.ekey(e) for e in rs.ENTRY_GRID}) == 36
    assert len({rs.xkey(x) for x in rs.EXIT_GRID}) == 11


def test_keys_and_params():
    e = {
        "fresh": True,
        "vol_mult": 1.5,
        "hist": False,
        "window": ("10:00", "14:30"),
        "max_per_day": 1,
        "direction": "long",
        "fade": True,
    }
    assert rs.ekey(e) == "fresh=1 vmult=1.5 hist=0 win=10:00-14:30 1pd long FADE"
    assert rs.xkey({"variant": "sl_tp", "sl": 0.004, "tp": 0.012}) == "sl_tp 0.4/1.2%"
    assert rs.xkey({"variant": "trail", "trail": 0.0075}) == "trail 0.75%"
    p = rs.params_for(e, {"variant": "sl_tp", "sl": 0.006, "tp": 0.012})
    assert (p["estart"], p["cutoff"]) == (time(10, 0), time(14, 30))
    assert (p["sl"], p["tp"], p["max_per_day"], p["slip"]) == (0.006, 0.012, 1, 0.0002)


def test_streaming_stats_match_a_batch_computation():
    rng = np.random.default_rng(6)
    trades = [
        {"net": float(x), "costs": 30.0, "gross": float(x) + 30} for x in rng.normal(20, 300, 200)
    ]
    acc = rs.Acc()
    acc.add(trades[:120])
    acc.add(trades[120:])
    s = acc.stats()
    net = np.array([t["net"] for t in trades])
    assert s["trades"] == 200
    assert s["win_rate_pct"] == round(100 * (net > 0).mean(), 1)
    assert s["profit_factor"] == round(net[net > 0].sum() / -net[net <= 0].sum(), 2)
    # population sd, so the t-stat reads sqrt(n/(n-1)) above the sample-sd one
    assert s["tstat"] == pytest.approx(round(net.mean() / net.std() * math.sqrt(200), 2))
    assert s["total_costs"] == 6000
    assert rs.Acc().stats() == {"trades": 0}


@pytest.fixture
def regime(load_module):
    return load_module("regime_analysis_t", BT / "scripts" / "regime_analysis.py")


def test_regime_labels_need_price_and_slope_to_agree(regime):
    idx = pd.bdate_range("2023-01-02", periods=200)
    up = pd.Series(np.linspace(100, 160, 200), index=idx)
    reg = regime.classify(up)
    assert reg.index[0] == idx[49]  # the 50-day SMA warmup is dropped
    assert (reg.iloc[25:] == "BULL").all()  # past the slope's own 21-day warmup
    down = regime.classify(pd.Series(np.linspace(160, 100, 200), index=idx))
    assert (down.iloc[25:] == "BEAR").all()
    flat = regime.classify(pd.Series(100 + np.sin(np.arange(200) / 3), index=idx))
    assert (flat == "FLAT").all()


def test_longest_runs(regime):
    idx = pd.bdate_range("2023-01-02", periods=7)
    reg = pd.Series(["BULL", "BULL", "FLAT", "BULL", "BULL", "BULL", "BEAR"], index=idx)
    best = regime.longest_runs(reg)
    assert best["BULL"][1:] == (idx[3].date(), idx[5].date(), 3)
    assert best["FLAT"][3] == 1 and best["BEAR"][3] == 1
