"""i25_run scoring, gating and the sweep CLI, plus the i25_probe CLI, on the
synthetic EURUSD archive from conftest.py. Both CLIs run with --jobs 1 so
joblib stays in-process and sees the patched loaders.

Run from the repo root: `uv run pytest backtest/i25_core`
"""

import json
import os
import sys

import numpy as np
import pandas as pd
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import i25_probe as P  # noqa: E402
import i25_run as R  # noqa: E402

pytestmark = pytest.mark.usefixtures("i25_markets")


def test_cell_key_names_every_grid_cell_uniquely():
    for grid in (R.GRID, R.GRID_B, R.GRID_C, R.GRID_D, R.GRID_E, R.GRID_F, R.GRID_G, R.GRID_I26):
        keys = [R.cell_key(c) for c in grid]
        assert len(keys) == len(set(keys))
    assert R.cell_key(R.CONTROLS["A1_sweep_market"]).startswith("sw")
    assert R.cell_key(dict(R.BASE, k=3, min_gap_atr=0.25, entry="limit_gap", target="rr2")) == (
        "k3|g0.25|limit_gap|rr2"
    )


def trades(net, syms=None, years=None, dirn=None):
    n = len(net)
    years = years or [2023] * n
    return pd.DataFrame(
        dict(
            sym=syms or ["A", "B", "C", "D"] * (n // 4) + ["A"] * (n % 4),
            dt=[pd.Timestamp(f"{y}-03-01") + pd.Timedelta(i, unit="h") for i, y in enumerate(years)],
            dirn=dirn or [1, -1] * (n // 2) + [1] * (n % 2),
            gross=np.asarray(net) + 1.0,
            net=np.asarray(net, float),
            net_stress=np.asarray(net) - 0.5,
            reason=[0, 1, 2] * (n // 3) + [0] * (n % 3),
            hold=[10] * n,
            risk_bps=[20.0] * n,
            cost=[1.0] * n,
        )
    )


def test_score_reports_the_house_numbers():
    df = trades([5.0, -1.0, 3.0, 2.0] * 30)
    s = R.score(df, "fx")
    assert s["n"] == 120 and s["net_bps"] == pytest.approx(2.25)
    assert s["pf"] == pytest.approx(10 * 30 / 30)
    assert s["win"] == 0.75 and s["n_sym"] == 4
    assert s["exit_mix"] == {"tp": 0.333, "sl": 0.333, "time": 0.333}
    assert s["drop_topN"]["n_dropped"] == 1  # 4 symbols -> drop 1, not 10
    assert R.score(None, "fx") is None and R.score(df.iloc[:0], "fx") is None


def test_gate_needs_every_condition():
    good = R.score(trades([5.0, -1.0, 3.0, 2.0] * 30), "fx")
    ok, g = R.gate(good, "fx")
    assert ok and all(g.values())
    thin = R.score(trades([5.0, -1.0, 3.0, 2.0] * 5), "fx")
    ok, g = R.gate(thin, "fx")
    assert not ok and g["n>=100"] is False
    bad_year = R.score(trades([4.0] * 100 + [-8.0] * 60, years=[2022] * 100 + [2023] * 60), "fx")
    ok, g = R.gate(bad_year, "fx")
    assert not ok and g["all_IS_years+"] is False
    assert R.gate(None, "fx") == (False, {"n": "no trades"})


def test_one_symbol_returns_costed_trades_per_cell():
    cfgs = {R.cell_key(c): c for c in R.GRID[:3]}
    out = R._one("fx", "EURUSD", cfgs, "2024-01-01", "2025-01-01", tf=15)
    assert out and set(out) <= set(cfgs)
    df = next(iter(out.values()))
    assert (df.net == df.gross - df.cost).all()
    assert (df.net_stress < df.net).all()  # 1.5x stress always costs more
    assert R._one("fx", "NOPAIR", cfgs, "2024-01-01", "2025-01-01")["__err__"].startswith("NOPAIR")


def test_sweep_cli_writes_scored_cells(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(R, "RESULTS", str(tmp_path))
    monkeypatch.setattr(
        sys, "argv",
        ["i25_run", "--market", "fx", "--syms", "EURUSD,NOPAIR", "--grid", "a", "--tf", "15",
         "--jobs", "1", "--out", "t"],
    )
    R.main()
    out = json.loads((tmp_path / "i25_t.json").read_text())
    assert out["meta"]["n_syms"] == 2 and out["meta"]["load_errors"][0].startswith("NOPAIR")
    assert out["cells"] and all("gate_passed" in c for c in out["cells"].values())
    assert "load failures" in capsys.readouterr().out


def test_probe_cli_prints_edges_and_saves(tmp_path, monkeypatch, capsys):
    save = tmp_path / "probe.parquet"
    monkeypatch.setattr(
        sys, "argv",
        ["i25_probe", "--market", "fx", "--syms", "EURUSD", "--jobs", "1", "--tf", "15",
         "--save", str(save)],
    )
    P.main()
    out = capsys.readouterr().out
    assert "UNCONDITIONAL forward edge" in out and "by hour-of-day" in out
    df = pd.read_parquet(save)
    assert set(P.COLS) <= set(df.columns) and (df.sym == "EURUSD").all()


def test_probe_decile_table_orders_buckets():
    df = pd.DataFrame({"f": np.arange(100.0), "y": np.arange(100.0)})
    t = P.decile_table(df, "f", "y", nb=4)
    assert list(t["n"]) == [25, 25, 25, 25] and t["y"].is_monotonic_increasing
