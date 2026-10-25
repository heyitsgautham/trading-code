"""The I1 consolidation (mr_rsi2_final_bt.py) reproduces the wave-2 sweep it was cut from.

mr_rsi2_final_bt's docstring says its four finalist arms reuse wave-2's
simulate_arm() and entry_fill() logic verbatim. This test holds it to that on
a synthetic daily series with frequent signals, arm by arm, trade by trade.

Run from the repo root: `uv run pytest backtest/tests/test_mr_rsi2_lineage.py`
"""

import mr_rsi2_final_bt as final
import mr_rsi2_v2_bt as v2
import numpy as np
import pandas as pd
import pytest

# arm -> (wave-2 entry style, wave-2 exit spec)
LINEAGE = {
    "F1_base": ("open", ("pct", 1.0, "pct", 4.0, 5)),
    "F2_base_wide": ("open", ("pct", 1.5, "pct", 4.0, 5)),
    "F3_refined": ("limit_close_m0.5", ("atr", 0.75, "atr", 2.0, 8)),
    "F4_refined_alt": ("limit_close_m0.5", ("atr", 0.75, "pct", 5.0, 8)),
}


@pytest.fixture
def sd():
    rng = np.random.default_rng(42)
    n = 1000
    close = 500 * np.exp(np.cumsum(rng.normal(0, 0.018, n)))
    open_ = np.r_[close[0], close[:-1]] * (1 + rng.normal(0, 0.006, n))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.008, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.008, n)))
    dates = np.array([d.date() for d in pd.bdate_range("2022-01-03", periods=n)])
    s = pd.Series(close)
    return {
        "dates": dates,
        "open": open_,
        "high": high,
        "low": low,
        "close": close,
        "rsi2": final.rsi(s, 2),
        "rsi3": final.rsi(s, 3),
        "atr": final.atr14(high, low, close),
        "stock_above": rng.random(n) < 0.8,
        "vix_above": rng.random(n) < 0.6,
        "min_entry_date": None,
    }


def test_indicators_are_the_same_functions():
    s = pd.Series(np.linspace(100, 120, 50) + np.sin(np.arange(50)))
    np.testing.assert_allclose(final.rsi(s, 2), v2.rsi(s, 2), equal_nan=True)
    h, l, c = s.to_numpy() + 1, s.to_numpy() - 1, s.to_numpy()
    np.testing.assert_allclose(final.atr14(h, l, c), v2.atr14(h, l, c))
    assert final.SLIP == v2.SLIP and final.NOTIONAL == v2.NOTIONAL


@pytest.mark.parametrize("arm", sorted(LINEAGE))
def test_final_arm_matches_its_wave_two_cell(sd, arm):
    spec = final.ARMS[arm]
    got = final.simulate("X", sd, spec, gate=False)
    assert len(got) >= 5, "the synthetic series should trade"

    style, exit_spec = LINEAGE[arm]
    bucket = {"cell": []}
    v2.simulate_arm(
        "X",
        sd["dates"],
        sd["open"],
        sd["high"],
        sd["low"],
        sd["close"],
        sd["atr"],
        spec["sig"](sd),
        style,
        [(*exit_spec, "cell")],
        ["cell"],
        bucket,
    )
    want = bucket["cell"]
    assert len(got) == len(want)
    for g, w in zip(got, want):
        assert (g["entry_time"], g["exit_time"]) == (w["entry_time"], w["exit_time"])
        assert g["entry_px"] == pytest.approx(w["entry_px"])
        assert g["exit_px"] == pytest.approx(w["exit_px"])
        assert g["net"] == pytest.approx(w["net"])
