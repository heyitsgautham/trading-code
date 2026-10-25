"""SMC structure-break simulator (smc_sim.py, smc_prep.py) end to end.

The unit tests pin bracket_walk() and the stats helpers. The pipeline test
runs prep(), build_events() and simulate() on a synthetic 15m archive for
every phase-1 arm of smc_bt.py and checks the trade model's invariants.

Run from the repo root: `uv run pytest backtest/tests/test_smc_sim.py`
"""

import numpy as np
import pandas as pd
import pytest
import smc_bt
import smc_prep
import smc_sim

from engine import data as edata


def bars(o, h, l, c):
    return {"o": np.array(o, float), "h": np.array(h, float), "l": np.array(l, float), "n": len(o)}


# ---- bracket_walk ------------------------------------------------------------


def test_long_stop_inside_a_bar_fills_at_the_stop():
    d = bars([100, 100, 100], [101, 101, 101], [99.5, 98, 99], [100, 100, 100])
    assert smc_sim.bracket_walk(d, 0, 2, 1, 99.0, 103.0) == (1, 99.0, "sl")


def test_gap_through_the_stop_fills_at_the_open():
    d = bars([100, 97], [101, 98], [99.5, 96], [100, 97])
    assert smc_sim.bracket_walk(d, 0, 1, 1, 99.0, 103.0) == (1, 97.0, "sl")


def test_stop_wins_an_ambiguous_bar():
    d = bars([100], [104], [98], [100])
    assert smc_sim.bracket_walk(d, 0, 0, 1, 99.0, 103.0) == (0, 99.0, "sl")


def test_target_and_gap_through_target():
    d = bars([100, 100, 104], [101, 103.5, 105], [99.5, 99.5, 103.5], [100, 103, 104])
    assert smc_sim.bracket_walk(d, 0, 2, 1, 99.0, 103.0) == (1, 103.0, "tp")
    assert smc_sim.bracket_walk(d, 2, 2, 1, 99.0, 103.0) == (2, 104.0, "tp")


def test_short_mirror_and_no_target():
    d = bars([100, 100, 100], [100.5, 100.5, 101.5], [97, 99, 99], [100, 100, 100])
    assert smc_sim.bracket_walk(d, 0, 2, -1, 101.0, 98.0) == (0, 98.0, "tp")
    assert smc_sim.bracket_walk(d, 0, 2, -1, 101.0, None) == (2, 101.0, "sl")


def test_no_hit_returns_none_and_end_is_clipped():
    d = bars([100, 100], [101, 101], [99.5, 99.5], [100, 100])
    assert smc_sim.bracket_walk(d, 0, 50, 1, 99.0, 103.0) is None


# ---- stats and split -----------------------------------------------------------


def test_stats_from_net_bps():
    trades = [
        {"net_bps": 30.0, "entry_time": "2024-01-02"},
        {"net_bps": -10.0, "entry_time": "2024-02-02"},
        {"net_bps": 20.0, "entry_time": "2025-01-02"},
        {"net_bps": -20.0, "entry_time": "2025-03-02"},
    ]
    s = smc_sim.stats(trades)
    nb = np.array([30.0, -10, 20, -20])
    assert s["n"] == 4
    assert s["wr"] == 50.0
    assert s["rr"] == round(25 / 15, 2)
    assert s["pf"] == round(50 / 30, 2)
    assert s["net_bps"] == 5.0
    assert s["tstat"] == round(nb.mean() / (nb.std(ddof=1) / 2), 2)
    assert s["per_year"] == {
        "2024": {"n": 2, "net": 10.0, "wr": 50.0},
        "2025": {"n": 2, "net": 0.0, "wr": 50.0},
    }
    assert smc_sim.stats([]) == {"n": 0}


def test_split_at_the_oos_start():
    trades = [{"entry_time": t} for t in ("2024-12-31 15:00", "2025-01-01 09:30", "2026-02-02")]
    is_t, oos_t = smc_sim.split(trades)
    assert [t["entry_time"][:4] for t in is_t] == ["2024"]
    assert len(oos_t) == 2


def test_adx_is_bounded_and_rises_in_a_trend():
    n = 200
    c = np.r_[np.full(100, 100.0), 100 + np.arange(100) * 0.5]
    h, l = c + 0.3, c - 0.3
    adx = smc_prep.adx_fn(h, l, c)
    assert ((adx >= 0) & (adx <= 100)).all()
    assert adx[n - 1] > 50 > adx[99]


# ---- the pipeline ---------------------------------------------------------------


@pytest.fixture
def smc_archive(tmp_path, monkeypatch, synth):
    days = [d.date() for d in pd.bdate_range("2024-01-01", "2024-05-31")]
    idx = synth.nse_minutes(days)
    df = synth.random_walk_ohlc(idx, start=800.0, sigma=1.2e-3, seed=31)
    synth.write_csv_gz(df, tmp_path / "1m" / "SMCX.csv.gz")
    (tmp_path / "ca.csv").write_text("symbol,date,factor,status\n")
    monkeypatch.setattr(edata, "DATA_DIR", tmp_path / "1m")
    monkeypatch.setattr(edata, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(edata, "CA_PATH", tmp_path / "ca.csv")
    monkeypatch.setattr(edata, "_ca_table", None)
    return tmp_path


@pytest.fixture
def prepared(smc_archive):
    d = smc_prep.prep("SMCX", 15)
    evs, biases, opp = smc_prep.build_events(d, [5, 50])
    return d, evs, biases, opp


def test_prep_builds_day_maps_and_indicators(prepared):
    d, evs, _, _ = prepared
    assert d["n"] > 2000
    assert d["day_first"][0] == 0 and d["day_last"][-1] == d["n"] - 1
    assert (d["day_first"][1:] == d["day_last"][:-1] + 1).all()
    assert set(d["dbias"]) == {3, 5}
    assert len(evs[5]) > 50


def test_events_carry_zone_volume_and_order_block(prepared):
    d, evs, _, _ = prepared
    for e in evs[5]:
        assert e["pivot_i"] < e["i"]
        assert e["ob_bottom"] <= e["ob_top"]
        assert e["vr"] >= 0
        assert isinstance(e["fvg"], bool) and isinstance(e["sweep"], bool)
        if e["tgt_liq"] is not None:
            assert e["dir"] * (e["tgt_liq"] - d["c"][e["i"]]) > 0


def test_every_phase_one_arm_obeys_the_trade_model(prepared):
    d, evs, biases, opp = prepared
    ts = pd.to_datetime(pd.Series(d["ts"]))
    grid = smc_bt.make_grid(1, 15)
    assert len({smc_bt.arm_key(g) for g in grid}) == len(grid)
    total = 0
    for arm in grid:
        trades = smc_sim.simulate(d, evs, biases, opp, arm, slip=0.0003)
        total += len(trades)
        prev_exit, days = None, set()
        for t in trades:
            entry, exit_ = pd.Timestamp(t["entry_time"]), pd.Timestamp(t["exit_time"])
            assert entry > ts[t["i"]]  # fills after the signal bar closes
            assert exit_ >= entry
            assert prev_exit is None or entry > prev_exit  # one position at a time
            prev_exit = exit_
            assert entry.date() not in days  # one entry per symbol per day
            days.add(entry.date())
            assert t["reason"] in {"sl", "tp", "time"}
            assert t["costs"] > 0
            assert t["net"] == pytest.approx(t["gross"] - t["costs"])
            assert 0 < t["risk_pct"] <= 0.10
            if arm["hor"] == "eod":
                assert exit_.date() == entry.date()
            if t["reason"] == "tp":
                assert t["gross"] > 0
            mod = ts[t["i"]].hour * 60 + ts[t["i"]].minute
            assert 600 <= mod <= 870  # the 10:00-14:30 signal window
    assert total > 100
