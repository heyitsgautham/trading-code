"""I25 self-checks. `uv run pytest backtest/i25_core`

The one that matters is test_no_lookahead: truncate the series and every trade
that had already CLOSED must come back bit-identical. If any signal peeked at a
future bar, the truncated run would disagree.

The real fx_1m and 1m archives are not in git, so the fixture below writes a
synthetic EURUSD (24h weekdays, UTC) and RELIANCE (NSE session, IST) random
walk into a temp dir and points both loaders at it.
"""
import gzip
import os
import sys

import numpy as np
import pandas as pd
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))

import i25_costs as C      # noqa: E402
import i25_data as D       # noqa: E402
import i25_engine as E     # noqa: E402
import i25_run as R        # noqa: E402
from engine import data as edata  # noqa: E402

CFG = dict(R.BASE, k=3, min_gap_atr=0.0, entry="market_sweep", sweep_buf=1.0,
           min_atr_ratio=1.0, target="time", stop_buf=3.0, max_hold=60)
CFG_FVG = dict(R.BASE, k=3, min_gap_atr=0.25, entry="limit_gap", target="rr2",
               stop_buf=1.0, max_hold=60)


def _walk(dt, start, sigma, seed):
    rng = np.random.default_rng(seed)
    c = start * np.exp(np.cumsum(rng.normal(0.0, sigma, len(dt))))
    o = np.r_[start, c[:-1]]
    wick = np.abs(rng.normal(0.0, sigma / 2, len(dt))) * c
    return pd.DataFrame({"datetime": dt, "open": o, "high": np.maximum(o, c) + wick,
                         "low": np.minimum(o, c) - wick, "close": c,
                         "volume": rng.integers(100, 5000, len(dt)).astype(float)})


def _write(df, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with gzip.open(path, "wt") as fh:
        df.to_csv(fh, index=False)


@pytest.fixture(scope="module", autouse=True)
def synthetic_markets(tmp_path_factory):
    root = tmp_path_factory.mktemp("i25")
    days = pd.bdate_range("2024-01-01", periods=90)
    fx_dt = pd.DatetimeIndex(np.concatenate(
        [pd.date_range(d, periods=1440, freq="1min").values for d in days]))
    _write(_walk(fx_dt, 1.08, 1.5e-4, seed=11), str(root / "fx_1m" / "EURUSD.csv.gz"))

    nse_days = pd.bdate_range("2023-01-02", "2023-03-31")
    nse_dt = pd.DatetimeIndex(np.concatenate(
        [pd.date_range(f"{d.date()} 09:15", f"{d.date()} 15:29", freq="1min").values
         for d in nse_days]))
    _write(_walk(nse_dt, 2500.0, 8e-4, seed=12), str(root / "1m" / "RELIANCE.csv.gz"))
    ca = root / "ca_factors.csv"
    ca.write_text("symbol,date,factor,status\n")

    with pytest.MonkeyPatch.context() as mp:
        mp.setitem(D.MARKETS["fx"], "dir", str(root / "fx_1m"))
        mp.setattr(D, "CACHE", str(root / "cache"))
        mp.setattr(edata, "DATA_DIR", root / "1m")
        mp.setattr(edata, "CACHE_DIR", root / "cache_1m")
        mp.setattr(edata, "CA_PATH", ca)
        mp.setattr(edata, "_ca_table", None)
        yield root


def _bars(n=60000):
    return _clip(D.load("fx", "EURUSD"), n)


def _clip(b, n):
    sub = {k: getattr(b, k)[:n] for k in
           ("dt", "o", "h", "l", "c", "v", "sess", "sess_end", "atr")}
    sub["sess_end"] = sub["sess_end"].copy()
    sub["sess_end"][-1] = True
    return D.Bars(sym=b.sym, market=b.market, **sub)


def test_no_lookahead():
    full = _bars(80000)
    for cfg in (CFG, CFG_FVG):
        a = E.run_symbol(full, cfg)
        cut = 60000
        b = E.run_symbol(_clip(full, cut), cfg)
        assert a is not None and b is not None
        # trades whose ENTIRE life is inside the truncated window must match
        safe = a["ex_i"] < cut - cfg["max_hold"] - 5
        ka, kb = a["ent_i"][safe], b["ent_i"][b["ex_i"] < cut - cfg["max_hold"] - 5]
        n = min(len(ka), len(kb))
        assert n > 50, f"too few settled trades to test ({n})"
        assert np.array_equal(ka[:n], kb[:n]), "entry bars differ under truncation"
        assert np.allclose(a["bps"][safe][:n], b["bps"][b["ex_i"] < cut - cfg["max_hold"] - 5][:n]), \
            "returns differ under truncation -- something read a future bar"
    print("  no_lookahead        ok")


def test_swing_lag_respected():
    """No sweep may fire before its own level was confirmable (swing bar + k)."""
    b = _bars(60000)
    for k in (3, 5):
        i, dirn, ext, lvl, lvl_bar = E.sweeps(b, k, 0.5, 120, "both")
        assert (i >= lvl_bar + k).all(), f"sweep fired before confirmation, k={k}"
    print("  swing_lag           ok")


def test_stop_wins_ties():
    """A bar that spans both TP and SL must be recorded as a stop."""
    b = _bars(20000)
    # only bars with a strict range can straddle both levels at once
    cand = np.flatnonzero((b.l[500:5000] < b.c[500:5000]) &
                          (b.c[500:5000] < b.h[500:5000])) + 500
    ent = cand[:200]
    n = len(ent)
    assert n > 50, n
    px = b.c[ent]
    # both levels strictly inside the entry bar's own range -> both touch
    sl = (b.l[ent] + px) / 2
    tp = (px + b.h[ent]) / 2
    _xi, _xp, reason = E.resolve(b, ent, px, sl, tp, np.ones(n, np.int8), 60)
    assert (reason == 1).all(), f"stop did not win ties: {np.bincount(reason)}"
    print("  stop_wins_ties      ok")


def test_no_overlap():
    """dedupe must leave one position at a time."""
    b = _bars(120000)
    t = E.run_symbol(b, CFG)
    assert t is not None and len(t["bps"]) > 100
    assert (t["ent_i"][1:] > t["ex_i"][:-1]).all(), "overlapping positions survived"
    print("  no_overlap          ok")


def test_session_flatten():
    """No NSE position may survive past its session's last tradable bar."""
    b = D.load("nse_stock", "RELIANCE").slice("2023-01-01", "2023-07-01")
    t = E.run_symbol(b, dict(CFG, max_hold=240))
    assert t is not None and len(t["bps"]) > 50
    assert (b.sess[t["ent_i"]] == b.sess[t["ex_i"]]).all(), "trade held across sessions"
    tod = b.dt[t["ex_i"]].astype("datetime64[m]").astype(np.int64) % 1440
    assert tod.max() <= 15 * 60 + 20, f"exit after square-off: {tod.max()}"
    print("  session_flatten     ok")


def test_direction_sign():
    """fade and cont must take opposite sides on the same sweeps."""
    b = _bars(60000)
    f = E.run_symbol(b, dict(CFG, mode="fade"))
    c = E.run_symbol(b, dict(CFG, mode="cont"))
    assert f is not None and c is not None
    assert f["dirn"].mean() * c["dirn"].mean() <= 0.5, "modes did not diverge"
    print("  direction_sign      ok")


def test_resample():
    """tf-bars must aggregate their own 1m constituents and never straddle a session."""
    b = D.load("nse_stock", "RELIANCE").slice("2023-01-01", "2023-04-01")
    for tf in (5, 15, 60):
        r = D.resample(b, tf)
        assert (r.h >= r.l).all()
        assert r.sess_end.sum() == b.sess_end.sum(), (tf, "session count changed")
        # each tf-bar's OHLC must match the 1m bars it was built from
        starts = np.searchsorted(b.dt, r.dt)
        for i in (0, len(r) // 2, len(r) - 2):
            s = starts[i]
            e = starts[i + 1] if i + 1 < len(r) else len(b)
            assert np.isclose(r.h[i], b.h[s:e].max()), (tf, i, "high")
            assert np.isclose(r.l[i], b.l[s:e].min()), (tf, i, "low")
            assert np.isclose(r.o[i], b.o[s]), (tf, i, "open")
            assert np.isclose(r.c[i], b.c[e - 1]), (tf, i, "close")
            assert len(set(b.sess[s:e])) == 1, (tf, i, "bar straddles a session")
        # volatility must grow with the bar, or the whole tf argument is moot
        assert np.median(r.atr / r.c) > np.median(b.atr / b.c)
    print("  resample            ok")


def test_costs_are_charged():
    b = _bars(60000)
    t = E.run_symbol(b, CFG)
    cost = C.rt_bps("fx", "EURUSD", float(np.median(t["ent"])))
    assert 0.5 < cost < 3.0, cost
    assert C.rt_bps("crypto", "BTCUSDT", 6e4) == 16.0
    assert C.rt_bps("nse_stock", "X", 2500) > 26.0
    print("  costs               ok")


if __name__ == "__main__":
    print("i25 self-checks:")
    for fn in (test_swing_lag_respected, test_stop_wins_ties, test_no_overlap,
               test_direction_sign, test_resample, test_costs_are_charged,
               test_session_flatten,
               test_no_lookahead):
        fn()
    print("all ok")
