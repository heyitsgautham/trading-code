"""The committed I22 configs are exactly what their locked generators emit.

PREREG-I22 locks each grid in a generator script under backtest/scripts/.
A hand edit to a generated YAML, or a generator that drifts from its
committed output, would break the record of what was locked. Each test runs
the generator into a temp dir and compares byte for byte.

i23a_gen_yamls.py is left out on purpose. It writes its files at import time,
and only 5 of the 24 configs it emits were ever committed.

Run from the repo root: `uv run pytest backtest/tests/test_prereg_yaml_generators.py`
"""

from pathlib import Path

import pytest

BT = Path(__file__).resolve().parents[1]
GENERATORS = ["i22a_gen_yamls", "i22b_gen_yamls", "i22c_gen_yamls"]


@pytest.mark.parametrize("name", GENERATORS)
def test_generator_reproduces_the_committed_configs(
    name, tmp_path, monkeypatch, load_module, capsys
):
    mod = load_module(f"gen_{name}", BT / "scripts" / f"{name}.py")
    monkeypatch.setattr(mod, "STRAT", str(tmp_path))
    mod.main()
    written = sorted(tmp_path.glob("*.yaml"))
    assert len(written) >= 4
    for path in written:
        committed = BT / "strategies" / path.name
        assert committed.exists(), f"{name} emits {path.name}, which is not committed"
        assert path.read_text() == committed.read_text(), f"{path.name} drifted from {name}"
