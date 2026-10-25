"""The crypto follow-up studies built on the i25 engine (i25_null, i27_wf,
i27_xs) on a synthetic three-coin archive from conftest.py.

Their mains fan out with joblib Parallel(n_jobs=6); the tests swap in an
in-process Parallel so the workers see the patched loaders.

Run from the repo root: `uv run pytest backtest/i25_core`
"""

import os
import sys

import numpy as np
import pandas as pd
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import i25_null as N  # noqa: E402
import i27_wf as W  # noqa: E402
import i27_xs as X  # noqa: E402

pytestmark = pytest.mark.usefixtures("i25_crypto")


def in_process(n_jobs=None, **kw):
    return lambda jobs: [f(*a, **k) for f, a, k in jobs]


def test_random_entry_null_reports_edge_over_null(monkeypatch, capsys):
    monkeypatch.setattr(N, "Parallel", in_process)
    monkeypatch.setattr(N, "NDRAW", 20)
    N.WINDOWS["synthetic"] = ("2024-01-01", "2024-03-01")
    try:
        real, null_mean = N.main("synthetic")
    finally:
        del N.WINDOWS["synthetic"]
    out = capsys.readouterr().out
    assert "EDGE OVER NULL" in out and "3 coins" in out
    assert np.isfinite(real) and np.isfinite(null_mean)


def test_null_one_keeps_every_draw():
    r = N._one("BTCUSDT", "2024-01-01", "2024-03-01", seed=1)
    assert r is not None and r["sym"] == "BTCUSDT"
    assert len(r["draws"]) == N.NDRAW and r["n"] >= 5
    assert N._one("BTCUSDT", "2024-02-28", "2024-03-01", seed=1) is None  # too few bars


def test_xs_self_check_passes():
    X._demo()


def test_xs_run_neutralises_the_market(monkeypatch, capsys):
    monkeypatch.setattr(X, "Parallel", in_process)
    out = X.run(("2024-01-01", "2024-03-01"), "synthetic", mds=(1.0,))
    df = out[1.0]
    assert set(df.sym) <= {"BTCUSDT", "ETHUSDT", "SOLUSDT"}
    assert df.xs_net.std() <= df.dir_net.std() * 1.2
    assert "synthetic" in capsys.readouterr().out


def test_wf_one_tags_candidates():
    df = W._one("ETHUSDT")
    assert set(df.cand) <= set(W.CANDIDATES) and (df.ex >= df.ent).all()


def test_walk_forward_only_uses_closed_history():
    ent = pd.date_range("2023-01-01", periods=400, freq="1D")
    rows = []
    for i, t in enumerate(ent):
        # "fade" wins in the first half of the year, "cont" afterwards
        good = "fade" if i < 200 else "cont"
        for cand in W.CANDIDATES:
            rows.append(dict(cand=cand, sym="X", ent=t, ex=t + pd.Timedelta(1, unit="h"),
                             net=5.0 if cand == good else -5.0, dirn=1))
    df = pd.DataFrame(rows)
    wf, picks = W.walk_forward(df, lookback=30, rebal=30, warmup_days=60)
    assert picks[0][1] == "fade" and picks[-1][1] == "cont"
    for start, pick, _score, n in picks:
        assert set(wf[(wf.ent >= start) & (wf.ent < start + pd.Timedelta(30, unit="D"))].cand) <= {pick}
    assert W.stats(np.array([1.0]), "x").endswith("(too few)")
    assert "PF=" in W.stats(np.array([1.0, -1.0, 2.0]), "x")
