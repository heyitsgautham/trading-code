"""Every committed strategy YAML names a signal that loads, accepts its params
and returns a well-formed signal on synthetic bars.

test_engine_schema.py checks the config shape. This file checks the other half
of the contract in engine/signals.py: the `signal:` path resolves, each key in
`signal_params` is one the signal function actually reads (a typo would fall
back to a default without a word), and the output is one int per bar in
{-1, 0, +1}.

Run from the repo root: `uv run pytest backtest/tests/test_strategy_configs.py`
"""

import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from engine import runner
from engine.signals import load_signal

STRATEGIES = Path(__file__).resolve().parents[1] / "strategies"
CONFIGS = [
    p for p in sorted(STRATEGIES.rglob("*.yaml")) if "base" not in yaml.safe_load(p.read_text())
]


@pytest.fixture
def bars(synth):
    days = [d.date() for d in pd.bdate_range("2024-05-01", periods=30)]
    idx = synth.nse_minutes(days, session=("09:15", "15:15"), freq="15min")
    return synth.random_walk_ohlc(idx, start=900.0, sigma=4e-3, seed=8), days


@pytest.fixture
def calendar(tmp_path, bars):
    _, days = bars
    rows = [
        {"date": d, "sym": s, "cycle": c}
        for d in days[-8:]
        for s in ("NIFTY", "BANKNIFTY")
        for c in ("WEEK", "MONTH")
    ]
    path = tmp_path / "expiries.csv"
    pd.DataFrame(rows).to_csv(path, index=False)
    return str(path)


def signal_source(cfg, path):
    rel = cfg["signal"].split("::")[0]
    src = (path.parent / rel).resolve()
    text = src.read_text()
    # the null signals import their calendar helper from the momentum module
    for m in re.findall(r"from (i2\w+) import", text):
        text += (src.parent / f"{m}.py").read_text()
    return text


@pytest.mark.parametrize("path", CONFIGS, ids=lambda p: p.name)
def test_signal_loads_reads_its_params_and_returns_one_value_per_bar(path, bars, calendar):
    cfg = runner.load_config(path)
    fn = load_signal(cfg["signal"], path.parent)
    assert callable(fn)
    source = signal_source(cfg, path)
    for key in cfg["signal_params"]:
        assert f'"{key}"' in source, f"{path.name}: signal never reads param {key!r}"

    df, _ = bars
    params = dict(cfg["signal_params"])
    if "expiry_csv" in params:
        params["expiry_csv"] = calendar
    out = fn(df.copy(), params)
    esig = np.asarray(out["esig"])
    assert esig.shape == (len(df),)
    assert esig.dtype.kind == "i"
    assert set(np.unique(esig)) <= {-1, 0, 1}
    if out.get("sig") is not None:
        assert np.asarray(out["sig"]).shape == (len(df),)
