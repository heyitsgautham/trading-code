"""Data-layer tests: CA adjustment, Muhurat filter, parquet cache, index fallback.

Run from the repo root: `uv run pytest backtest/tests/test_data_layer.py`

Every test reads the synthetic archive from the `synthetic_archive` fixture in
the root conftest.py, so none of them needs the real 1m data.
"""

import pandas as pd
import pytest

from engine import data as edata
from engine.data import MUHURAT_GLITCH_DATE, ca_events, load_1m, oos_lockout, resample


def overnight_gaps(df):
    """close(day) -> open(next day) pct moves."""
    daily = df.groupby(df["datetime"].dt.date).agg(o=("open", "first"), c=("close", "last"))
    return (daily["o"].shift(-1) / daily["c"] - 1).dropna() * 100


def test_ca_events_skip_market_events_and_unit_factors(synthetic_archive):
    events = ca_events("SPLITCO")
    assert events == [(pd.Timestamp("2024-11-04"), 2.0)]
    # FLATCO only has a factor-1.0 market_event row, which must never apply
    assert ca_events("FLATCO") == []


def test_ca_adjust_removes_the_split_gap(synthetic_archive):
    raw = load_1m("SPLITCO", ca_adjust=False, muhurat_filter=False, cache=False)
    adj = load_1m("SPLITCO", ca_adjust=True, muhurat_filter=False, cache=False)
    assert overnight_gaps(raw).min() < -45
    assert overnight_gaps(adj).min() > -25

    ex = pd.Timestamp("2024-11-04")
    pre, post = adj[adj["datetime"] < ex], adj[adj["datetime"] >= ex]
    jump = post["open"].iloc[0] / pre["close"].iloc[-1] - 1
    assert abs(jump) < 0.10
    # rows on and after the ex-date are untouched
    pd.testing.assert_frame_equal(
        post.reset_index(drop=True), raw[raw["datetime"] >= ex].reset_index(drop=True)
    )


def test_ca_adjust_preserves_rupee_turnover(synthetic_archive):
    raw = load_1m("SPLITCO", ca_adjust=False, cache=False)
    adj = load_1m("SPLITCO", ca_adjust=True, cache=False)
    tr_raw = (raw["close"] * raw["volume"]).sum()
    tr_adj = (adj["close"] * adj["volume"]).sum()
    assert abs(tr_adj - tr_raw) / tr_raw < 1e-9


def test_muhurat_filter_drops_only_the_glitch_date(synthetic_archive):
    raw = load_1m("FLATCO", muhurat_filter=False, cache=False)
    filt = load_1m("FLATCO", muhurat_filter=True, cache=False)
    n_muh = (raw["datetime"].dt.date == MUHURAT_GLITCH_DATE).sum()
    assert n_muh == 1
    assert (filt["datetime"].dt.date == MUHURAT_GLITCH_DATE).sum() == 0
    assert len(raw) - len(filt) == n_muh


def test_parquet_cache_reads_identical_frame(synthetic_archive):
    a = load_1m("FLATCO", cache=False)
    b = load_1m("FLATCO", cache=True)  # builds the parquet mirror
    c = load_1m("FLATCO", cache=True)  # reads it
    assert (synthetic_archive / "cache_1m" / "FLATCO.parquet").exists()
    assert a.equals(b) and a.equals(c)


def test_index_fallback_matches_stock_frame_shape(synthetic_archive):
    idx = load_1m("NIFTY", cache=False)
    assert list(idx.columns) == ["datetime", "open", "high", "low", "close", "volume"]
    assert idx["datetime"].dt.tz is None
    assert idx["datetime"].is_monotonic_increasing
    # epoch UTC + 19800s lands on the 09:15 IST open
    assert idx["datetime"].iloc[0] == pd.Timestamp("2024-10-28 09:15")


def test_unknown_symbol_raises_file_not_found(synthetic_archive):
    with pytest.raises(FileNotFoundError):
        load_1m("NOSUCHSYM", cache=False)


def test_resample_labels_left_and_aggregates_ohlcv(synthetic_archive):
    df = load_1m("FLATCO", muhurat_filter=True, cache=False)
    r = resample(df, 15, session_filter=True)
    first = df[df["datetime"] < pd.Timestamp("2024-10-28 09:30")]
    row = r.iloc[0]
    assert row["datetime"] == pd.Timestamp("2024-10-28 09:15")
    assert row["open"] == first["open"].iloc[0]
    assert row["close"] == first["close"].iloc[-1]
    assert row["high"] == first["high"].max()
    assert row["low"] == first["low"].min()
    assert row["volume"] == first["volume"].sum()
    t = r["datetime"].dt.time
    assert t.min() >= pd.Timestamp("09:15").time()
    assert t.max() <= pd.Timestamp("15:25").time()


def test_universe_resolves_lists_and_archive(synthetic_archive):
    assert edata.universe(["A", "B"]) == ["A", "B"]
    assert edata.universe("all210") == ["FLATCO", "SPLITCO"]
    with pytest.raises(ValueError):
        edata.universe("everything")


def test_oos_lockout():
    window = {"oos": ["2025-01-01", "2026-12-31"]}
    with pytest.raises(ValueError):
        oos_lockout({"purpose": "tune", "date_to": "2025-06-01", "window": window})
    assert oos_lockout({"purpose": "tune", "date_from": "2023-01-01", "window": window}) == (
        "2023-01-01",
        "2025-01-01",
    )
    assert oos_lockout({"purpose": "research", "date_to": "2026-01-01", "window": window}) == (
        None,
        "2026-01-01",
    )


def test_fo_secban_day_parses_symbols(tmp_path, monkeypatch):
    monkeypatch.setattr(edata, "FO_SECBAN_DIR", tmp_path)
    (tmp_path / "20240105.csv").write_text(
        "Securities in Ban For Trade Date 05-JAN-2024:\n1,IDEA\n2,SAIL\n"
    )
    assert edata.fo_secban_day("2024-01-05") == {"IDEA", "SAIL"}
    assert edata.fo_secban_day("2024-01-06") == set()
