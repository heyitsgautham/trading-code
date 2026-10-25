"""The typed config schema in backtest/engine/schema.py."""

from pathlib import Path

import pytest
import yaml

from engine import runner, walkforward
from engine.schema import validate_config, validate_wf_config

STRATEGIES = Path(__file__).resolve().parents[1] / "strategies"
CONFIGS = sorted(STRATEGIES.rglob("*.yaml"))


def is_wf(path):
    return "base" in yaml.safe_load(path.read_text())


@pytest.mark.parametrize("path", [p for p in CONFIGS if not is_wf(p)], ids=lambda p: p.name)
def test_every_committed_engine_config_validates(path):
    cfg = runner.load_config(path)
    assert validate_config(cfg).name == cfg["name"]


@pytest.mark.parametrize("path", [p for p in CONFIGS if is_wf(p)], ids=lambda p: p.name)
def test_every_committed_walk_forward_config_validates(path):
    validate_wf_config(yaml.safe_load(path.read_text()))


def base_cfg(**over):
    cfg = runner._merge(runner.DEFAULTS, {"name": "t", "signal": "signals/x.py::entries"})
    cfg.update(over)
    return cfg


@pytest.mark.parametrize(
    "over,field",
    [
        ({"exit": {"type": "eodd"}}, "exit.type"),
        ({"side": "longg"}, "side"),
        ({"costs": {"route": "gross"}}, "costs.route"),
        ({"timeframe": 0}, "timeframe"),
        ({"slippage_bp": -1}, "slippage_bp"),
        ({"purpose": "tuning"}, "purpose"),
        ({"signal": "signals/x.py"}, "signal"),
        ({"entry": {"squareoff": "25:00"}}, "entry.squareoff"),
        ({"window": {"is": ["2022-01-01", "2025-01-01"]}}, "window.oos"),
        ({"instrument": {"type": "future"}}, "instrument.type"),
    ],
)
def test_bad_fields_are_named(over, field):
    with pytest.raises(ValueError, match=field.replace(".", r"\.")):
        validate_config(base_cfg(**over))


def test_unknown_keys_are_tolerated():
    validate_config(base_cfg(notes="free text", legacy_flag=True))


def test_load_config_rejects_a_typo_before_running(tmp_path):
    p = tmp_path / "typo.yaml"
    p.write_text("name: typo\nsignal: signals/x.py::entries\nexit: {type: next_opn}\n")
    with pytest.raises(ValueError, match="exit.type"):
        runner.load_config(p)


def test_validation_leaves_the_config_hash_alone():
    cfg = base_cfg()
    before = runner.config_hash(cfg)
    validate_config(cfg)
    assert runner.config_hash(cfg) == before


@pytest.mark.parametrize(
    "over,field",
    [
        ({"grid": {}}, "grid"),
        ({"grid": {"signal_params.k": []}}, "grid"),
        ({"train_months": 0}, "train_months"),
        ({"metric": "sharpe"}, "metric"),
    ],
)
def test_bad_walk_forward_fields_are_named(over, field):
    wf = {
        "name": "w",
        "base": "b.yaml",
        "grid": {"signal_params.k": [1, 2]},
        "train_months": 12,
        "test_months": 3,
    }
    wf.update(over)
    with pytest.raises(ValueError, match=field):
        validate_wf_config(wf)


def test_run_wf_validates_before_executing(tmp_path, monkeypatch):
    p = tmp_path / "wf.yaml"
    p.write_text("name: w\nbase: b.yaml\ngrid: {}\ntrain_months: 12\ntest_months: 3\n")
    monkeypatch.setattr(walkforward, "load_config", lambda *a: pytest.fail("must not load"))
    with pytest.raises(ValueError, match="grid"):
        walkforward.run_wf(p, log=lambda *a: None)
