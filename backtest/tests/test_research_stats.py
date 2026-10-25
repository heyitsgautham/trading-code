"""The statistics helpers the research scripts copy between studies.

Several studies carry their own t-stat, normal CDF, Newey-West and
Benjamini-Hochberg code. Each copy is checked here against one reference, so
a verdict never depends on which study's copy computed it.

Run from the repo root: `uv run pytest backtest/tests/test_research_stats.py`
"""

import math

import i7_robust_stats as rs
import i13_engine
import i14_engine
import i15_sim
import i16_famA_bt
import i21_sim
import idx_overnight_bt
import numpy as np
import opt_engine
import pandas as pd
import pytest
import vix_mr_bt


@pytest.fixture
def x():
    rng = np.random.default_rng(4)
    e = rng.normal(0, 1, 400)
    return 0.15 + np.convolve(e, [1.0, 0.6, 0.3], mode="same")  # autocorrelated


def ref_t(x):
    return x.mean() / (x.std(ddof=1) / math.sqrt(len(x)))


def ref_nw(x, lag):
    n = len(x)
    e = x - x.mean()
    lrv = e @ e / n
    for j in range(1, lag + 1):
        lrv += 2 * (1 - j / (lag + 1)) * (e[j:] @ e[:-j]) / n
    return x.mean() / math.sqrt(lrv / n)


def ref_bh(p, q):
    """Textbook Benjamini-Hochberg: reject every p at or below the largest
    p_(k) with p_(k) <= k/m * q."""
    m = len(p)
    order = np.sort(p)
    ok = [order[k] for k in range(m) if order[k] <= (k + 1) / m * q]
    cut = max(ok) if ok else None
    return [cut is not None and pv <= cut for pv in p]


def test_sample_t_copies_agree(x):
    want = ref_t(x)
    assert i14_engine.tstat(x) == pytest.approx(want)
    assert i13_engine._tstat(x) == pytest.approx(want)
    assert vix_mr_bt.tstat(x) == pytest.approx(want)
    n, m, t = i16_famA_bt.tstat(x)
    assert (n, m, t) == (len(x), pytest.approx(x.mean()), pytest.approx(want))
    assert rs.naive_stats(x)["tstat"] == pytest.approx(want, abs=1e-3)


def test_idx_overnight_t_uses_the_population_sd(x):
    """idx_overnight_bt divides by the ddof=0 sd, which reads sqrt(n/(n-1)) high."""
    n = len(x)
    assert idx_overnight_bt._tstat(x) == pytest.approx(ref_t(x) * math.sqrt(n / (n - 1)))


def test_degenerate_samples():
    assert i14_engine.tstat([1.0]) is None
    assert i14_engine.tstat([2.0, 2.0]) is None
    assert i13_engine._tstat([3.0]) is None
    assert vix_mr_bt.tstat([1.0, 1.0]) == 0.0
    assert idx_overnight_bt._tstat([5.0]) == 0.0
    assert math.isnan(i16_famA_bt.tstat([1.0])[2])


@pytest.mark.parametrize("z", [-3.0, -1.96, 0.0, 0.5, 1.645, 4.0])
def test_normal_cdf_copies_agree(z):
    want = 0.5 * math.erfc(-z / math.sqrt(2))
    assert i14_engine.norm_cdf(z) == pytest.approx(want)
    assert i15_sim.norm_cdf(z) == pytest.approx(want)
    assert opt_engine._ncdf(z) == pytest.approx(want)


def test_two_sided_p():
    assert i14_engine.two_sided_p(1.959964) == pytest.approx(0.05, abs=1e-6)
    assert i15_sim.two_sided_p(-1.959964) == pytest.approx(0.05, abs=1e-6)
    assert i14_engine.two_sided_p(None) is None


@pytest.mark.parametrize("lag", [0, 1, 5, 20])
def test_newey_west_copies_agree(x, lag):
    want = ref_nw(x, lag)
    assert rs.newey_west_t(x, lag)["tstat"] == pytest.approx(want, abs=1e-3)
    assert i21_sim.newey_west_t(x, lag) == pytest.approx(want, abs=0.01)


def test_newey_west_lag_zero_is_the_population_t(x):
    n = len(x)
    pop_t = x.mean() / (x.std(ddof=0) / math.sqrt(n))
    assert rs.newey_west_t(x, 0)["tstat"] == pytest.approx(pop_t, abs=1e-3)


def test_newey_west_widens_the_se_under_positive_autocorrelation(x):
    assert rs.newey_west_t(x, 5)["se"] > rs.newey_west_t(x, 0)["se"]
    assert i21_sim.newey_west_t([1.0, 2.0], 3) is None


def test_cluster_se_is_cr1_on_group_sums():
    dem = np.array([1.0, 2.0, 3.0, 10.0, 12.0, 0.0])
    g = np.array(["a", "a", "b", "b", "c", "c"])
    e = dem - dem.mean()
    sums = pd.Series(e).groupby(g).sum().to_numpy()
    se = math.sqrt(3 / 2 * (sums**2).sum() / len(dem) ** 2)
    out = rs.cluster_se_t(dem, g)
    assert out["n_clusters"] == 3
    assert out["se"] == pytest.approx(se, abs=1e-4)
    assert out["tstat"] == pytest.approx(dem.mean() / se, abs=1e-3)
    assert math.isnan(rs.cluster_se_t(dem, np.zeros(6))["tstat"])


def test_thin_nonoverlapping_keeps_events_h_hours_apart_per_symbol():
    ts = pd.to_datetime(
        ["2024-01-01 00:00", "2024-01-01 01:00", "2024-01-01 02:00", "2024-01-01 05:00"]
    ).to_numpy()
    sym = np.array(["A", "B", "A", "A"])
    dem = np.array([1.0, 2.0, 3.0, 4.0])
    s, t, d = rs.thin_nonoverlapping(sym, ts, dem, 4)
    assert s.tolist() == ["A", "B", "A"]
    assert d.tolist() == [1.0, 2.0, 4.0]  # A at 02:00 is 2h after the kept 00:00


@pytest.mark.parametrize("seed", range(5))
def test_bh_copies_match_the_textbook_procedure(seed):
    rng = np.random.default_rng(seed)
    t = np.r_[rng.normal(0, 1, 30), rng.normal(3.5, 1, 6)]
    p = [i14_engine.two_sided_p(v) for v in t]
    want = ref_bh(p, 0.05)

    cells14 = [{"tstat": float(v)} for v in t] + [{"tstat": None}]
    i14_engine.apply_bh_fdr(cells14, q=0.05)
    assert [c["passes_bh_fdr_q05"] for c in cells14[:-1]] == want
    assert cells14[-1]["passes_bh_fdr_q05"] is False

    cells15 = [{"metrics_house": {"nominal_t": float(v)}} for v in t]
    i15_sim.apply_bh(cells15)
    assert [c["passes_bh_q05"] for c in cells15] == ref_bh(p, i15_sim.BH_Q)


def test_bh_with_nothing_testable():
    assert i14_engine.apply_bh_fdr([{"tstat": None}]) == {"n_tested": 0, "bh_p_threshold": None}
    assert i15_sim.apply_bh([{"metrics_house": {}}]) == {"n_tested": 0, "bh_p_threshold": None}


def test_overlap_adjusted_t_shrinks_by_effective_sample_size():
    eff = i13_engine.IS_HOURS / 24
    assert i13_engine.overlap_adjusted_t(3.0, 10_000, 24) == pytest.approx(
        3.0 * math.sqrt(min(eff, 10_000) / 10_000)
    )
    assert i13_engine.overlap_adjusted_t(3.0, 10, 24) == pytest.approx(3.0)
    assert i13_engine.overlap_adjusted_t(None, 10, 24) is None
