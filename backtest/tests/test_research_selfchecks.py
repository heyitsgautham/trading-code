"""Run the built-in self-checks of the research modules under pytest.

Many research scripts carry a `_demo()`, `selftest()` or `self_check()` that asserts their core
math on synthetic inputs (no data, no network). Until now they only ran when
someone remembered `--demo`; here CI runs every one that is data-free.

Modules whose self-check reads the real archive (orb_bracket_bt,
combinations_bt, vix_mr_bt, i25_data, i27_xs, i12_carry_bt, i13_reversal_bt)
are left out.
"""

import importlib.util
import sys
from pathlib import Path

import pytest

BT = Path(__file__).resolve().parents[1]

SELF_CHECKS = [
    ("ict_core.py", "_demo"),
    ("crypto_ic_bt.py", "selftest"),
    ("i24_fx_bt.py", "selftest"),
    ("i24b_micro_bt.py", "selftest"),
    ("i6_alloc.py", "_demo"),
    ("i14_shortprem_bt.py", "self_check"),
    ("i6_costs.py", "_demo"),
    ("i6_beta_control.py", "_self_check"),
    ("fvg_bt.py", "_demo"),
    ("ifvg_bt.py", "_demo"),
    ("pead_ear_bt.py", "_demo"),
    ("pead_surprise_bt.py", "_demo"),
    ("vwap_mr_bt.py", "_demo"),
    ("i25_core/i25_costs.py", "_demo"),
    ("scripts/fetch_binance_klines.py", "selftest"),
    ("scripts/fetch_binance_perp_1h.py", "selftest"),
    ("scripts/fetch_binance_quarterly.py", "selftest"),
]


@pytest.mark.parametrize(("rel", "fn"), SELF_CHECKS, ids=[r for r, _ in SELF_CHECKS])
def test_research_self_check(rel, fn, monkeypatch, capsys):
    path = BT / rel
    monkeypatch.syspath_prepend(str(path.parent))
    monkeypatch.syspath_prepend(str(BT))
    name = "selfcheck_" + rel.replace("/", "_").removesuffix(".py")
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, mod)
    spec.loader.exec_module(mod)
    result = getattr(mod, fn)()
    if isinstance(result, list):  # self_check() returns [(name, passed), ...]
        failed = [name for name, ok in result if not ok]
        assert not failed, failed
    else:  # selftest() returns an exit code, _demo() returns None
        assert result in (None, 0, True)
