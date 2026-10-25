"""I17 sizing overlay on I6 trades (i17_overlay_core.py).

Run from the repo root: `uv run pytest backtest/tests/test_i17_overlay_core.py`
"""

import math

import i17_overlay_core as ov
import numpy as np
import pandas as pd
import pytest


@pytest.fixture
def panel():
    """Three symbols over 25 sessions; C is banned on the last day."""
    days = pd.bdate_range("2024-01-01", periods=25)
    rows = []
    for k, d in enumerate(days):
        for j, sym in enumerate(("A", "B", "C")):
            rows.append(
                {
                    "sym": sym,
                    "date": d,
                    "pit_rank": 10 * j,
                    "banned": sym == "C" and k == 24,
                    "deliv_per": [30.0, 50.0, 70.0][(j + k) % 3],
                    "vol_1115": 1000.0 * (j + 1) * (2 if k == 24 else 1),
                    "vol_1215": 1500.0 * (j + 1),
                }
            )
    return pd.DataFrame(rows)


def test_delivery_percentile_is_lagged_one_session(panel):
    eq = ov.build_conditioners(panel.copy())
    a = eq[eq["sym"] == "A"].reset_index(drop=True)
    assert np.isnan(a["D"].iloc[0])
    np.testing.assert_array_equal(a["D"].iloc[1:].to_numpy(), a["D_raw"].iloc[:-1].to_numpy())
    assert (a["D_src_date"].iloc[1:].to_numpy() < a["date"].iloc[1:].to_numpy()).all()


def test_banned_and_unranked_names_get_no_percentile(panel):
    eq = ov.build_conditioners(panel.copy())
    last = eq[eq["date"] == eq["date"].max()].set_index("sym")
    assert np.isnan(last.loc["C", "D_raw"])
    assert set(last["D_raw"].dropna()) == {0.5, 1.0}  # two eligible names left


def test_volume_ratio_uses_a_trailing_median_that_excludes_today(panel):
    eq = ov.build_conditioners(panel.copy())
    a = eq[eq["sym"] == "A"].reset_index(drop=True)
    assert a["ratio_1115"].iloc[:20].isna().all()
    assert a["ratio_1115"].iloc[24] == pytest.approx(2.0)  # today's doubled volume vs 20 flat days


def trades(eq):
    t = pd.DataFrame(
        {
            "sym": ["A", "B", "A"],
            "entry_time": pd.to_datetime(
                ["2024-01-29 11:15", "2024-01-29 12:00", "2024-02-02 14:00"]
            ),
            "dir": [1, 1, 1],
        }
    )
    t["entry_date"] = t["entry_time"].dt.normalize()
    return t


def test_attach_picks_the_volume_cutoff_by_entry_time(panel):
    eq = ov.build_conditioners(panel.copy())
    m = ov.attach_conditioners(trades(eq), eq)
    assert m["V"].iloc[0] == m["V_1115"].iloc[0]
    assert m["V"].iloc[1] == m["V_1215"].iloc[1]
    assert np.isnan(m["V"].iloc[2]) and m["V_fallback"].iloc[2]  # 14:00 has no V
    assert not m["D_fallback"].any()


def test_weights_floor_cap_and_fallbacks():
    np.testing.assert_array_equal(ov.clip(np.array([0.0, 1.0, 5.0])), [0.1, 1.0, 2.0])
    D = pd.Series([0.0, 0.5, 1.0, np.nan])
    np.testing.assert_allclose(ov.raw_weight_B(D, 1.0), [2.0, 1.0, 0.0, 1.0])
    V = pd.Series([1.0, 0.5, np.nan, 0.5])
    np.testing.assert_allclose(ov.raw_weight_C(D, V, 1.0), [2.0, 1.0, 1.0, 1.0])


def test_veto_drops_the_top_q_and_keeps_unknowns():
    D = pd.Series([0.1, 0.7, 0.9, np.nan])
    assert ov.veto_mask_A(D, 0.2).tolist() == [False, False, True, False]
    assert not ov.veto_mask_A(D, 0.0).any()


@pytest.fixture
def wk():
    days = pd.to_datetime(["2024-01-02"] * 3 + ["2024-01-03"] * 2)
    return pd.DataFrame(
        {
            "entry_date": days,
            "sym": ["A", "B", "C", "A", "B"],
            "D": [0.2, 0.95, 0.5, 0.9, 0.1],
            "V": [0.5, 0.5, 0.5, 0.5, 0.5],
            "net_bps": [10.0, -5.0, 3.0, 8.0, -2.0],
        }
    )


@pytest.mark.parametrize(("arm", "param"), [("A", 0.2), ("B", 0.5), ("C", 0.5), ("N", 0.5)])
def test_every_arm_keeps_each_days_original_notional(wk, arm, param):
    counts = wk.groupby("entry_date").size()
    b_raw = {0.5: ov.raw_weight_B(wk["D"], 0.5)}
    sub, w = ov.build_cell(wk, counts, arm, param, b_raw)
    per_day = sub.assign(w=w).groupby("entry_date")["w"].sum()
    np.testing.assert_allclose(per_day.to_numpy(), counts.loc[per_day.index].to_numpy())


def test_veto_arm_moves_slack_to_survivors(wk):
    counts = wk.groupby("entry_date").size()
    sub, w = ov.build_cell(wk, counts, "A", 0.2, {})
    assert sub["sym"].tolist() == ["A", "C", "B"]  # B on day 1 and A on day 2 vetoed
    np.testing.assert_allclose(w, [1.5, 1.5, 2.0])


def test_null_arm_is_a_seeded_permutation_of_arm_b(wk):
    b_raw = {0.5: ov.raw_weight_B(wk["D"], 0.5)}
    counts = wk.groupby("entry_date").size()
    _, w1 = ov.build_cell(wk, counts, "N", 0.5, b_raw)
    _, w2 = ov.build_cell(wk, counts, "N", 0.5, b_raw)
    np.testing.assert_array_equal(w1, w2)
    with pytest.raises(ValueError):
        ov.build_cell(wk, counts, "Z", 0.5, b_raw)


def test_weighted_t_reduces_to_the_ordinary_t_at_unit_weights():
    x = np.array([10.0, -4.0, 6.0, 2.0, -1.0])
    out = ov.weighted_mean_t(x, np.ones(5))
    t = x.mean() / (x.std(ddof=1) / math.sqrt(5))
    assert out["net_bps"] == pytest.approx(round(x.mean(), 3))
    assert out["tstat"] == pytest.approx(round(t, 3))
    assert ov.weighted_mean_t(x[:1], np.ones(1))["tstat"] is None


def test_weighted_mean_and_pf():
    x = np.array([10.0, -5.0])
    w = np.array([3.0, 1.0])
    assert ov.weighted_mean_t(x, w)["net_bps"] == pytest.approx(25 / 4)
    assert ov.weighted_pf(x, w) == pytest.approx(6.0)
    assert ov.weighted_pf(np.array([1.0]), np.array([1.0])) is None


def test_cell_stats_and_drop_top_ten(wk):
    sub = wk.assign(_w=1.0)
    st = ov.cell_stats(sub)
    assert st["n"] == 5 and set(st["per_year"]) == set(ov.YEARS)
    assert st["per_year"]["2024"]["n"] == 5
    assert st["per_year"]["2022"] == {"n": 0, "net_bps": None, "tstat": None}
    many = pd.concat([sub.assign(sym=f"S{i}", net_bps=float(i)) for i in range(12)])
    dropped = ov.drop_top10_stats(many)
    assert dropped["dropped_syms"] == [f"S{i}" for i in range(11, 1, -1)]
    assert dropped["net_bps"] == pytest.approx(0.5)
