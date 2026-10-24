#!/usr/bin/env python3
"""Sanity tests for indicators.analyze — no network, synthetic candles."""

import numpy as np
import pandas as pd

from indicators import IndicatorConfig, adx, analyze, session_vwap, supertrend, supertrend_flips


def _frame(closes, highs=None, lows=None, vols=None, start="2026-07-03 09:15"):
    n = len(closes)
    idx = pd.date_range(start, periods=n, freq="15min", tz="Asia/Kolkata")
    closes = np.asarray(closes, float)
    return pd.DataFrame(
        {
            "datetime": idx,
            "open": closes,
            "high": closes if highs is None else np.asarray(highs, float),
            "low": closes if lows is None else np.asarray(lows, float),
            "close": closes,
            "volume": np.full(n, 1000.0) if vols is None else np.asarray(vols, float),
        }
    )


def test_nodata():
    assert analyze(_frame([1, 2, 3]))["signal"] == "NODATA"


def test_buy_all_conditions():
    # steadily rising price + a big-volume breakout candle at the end
    n = 60
    closes = list(100 + np.arange(n) * 1.5)
    highs = [c + 0.1 for c in closes]  # close near the highs -> above EMA(high)
    lows = [c - 3 for c in closes]
    vols = [1000] * (n - 1) + [50000]  # last candle volume explodes
    highs[-1] = closes[-1]  # ensure close >= EMA(high)
    res = analyze(_frame(closes, highs, lows, vols))
    assert res["signal"] == "BUY", res
    assert res["buyCount"] == 4


def test_sell_all_conditions():
    n = 60
    closes = list(200 - np.arange(n) * 1.5)
    highs = [c + 3 for c in closes]
    lows = [c - 0.1 for c in closes]
    vols = [50000] * (n - 1) + [100]  # last candle volume collapses
    res = analyze(_frame(closes, highs, lows, vols))
    assert res["signal"] == "SELL", res
    assert res["sellCount"] == 4


def test_neutral_mixed():
    n = 60
    closes = list(100 + np.sin(np.arange(n)) * 2)  # choppy, no trend
    res = analyze(_frame(closes))
    assert res["signal"] in ("NEUTRAL", "NODATA")


def test_session_vwap_resets_daily():
    # two days; VWAP on day-2 first candle must equal that candle's typical price
    idx = pd.date_range("2026-07-02 09:15", periods=25, freq="15min", tz="Asia/Kolkata")
    idx = idx.append(pd.date_range("2026-07-03 09:15", periods=2, freq="15min", tz="Asia/Kolkata"))
    df = pd.DataFrame(
        {
            "datetime": idx,
            "open": 100.0,
            "high": 110.0,
            "low": 90.0,
            "close": 100.0,
            "volume": 1000.0,
        }
    )
    vw = session_vwap(df)
    tp = (110 + 90 + 100) / 3
    assert abs(vw.iloc[25] - tp) < 1e-6  # first candle of day 2 -> just its own TP


def test_supertrend_flip_on_reversal():
    # 60 bars up then 60 bars down -> the top must produce a SELL flip
    closes = np.concatenate([100 + np.arange(60) * 2.0, 218 - np.arange(60) * 2.0])
    ev = supertrend_flips(_frame(list(closes)))
    assert ev, "expected at least one flip event"
    assert ev[-1]["side"] == "SELL"
    assert "2026-07-0" in ev[-1]["time"]  # carries the candle timestamp
    assert ev[-1]["price"] > 0 and ev[-1]["level"] > 0


def test_supertrend_direction_convention():
    # steadily rising prices -> direction ends at -1 (uptrend, Pine convention)
    closes = list(100 + np.arange(80) * 1.0)
    _st, d = supertrend(_frame(closes))
    assert d.iloc[-1] == -1


def test_supertrend_skips_forming_bar():
    # a crash on the still-forming last candle must NOT be reported yet
    n = 80
    closes = np.concatenate([100 + np.arange(n - 1) * 1.0, [20.0]])
    end = pd.Timestamp.now(tz="Asia/Kolkata").floor("15min")
    idx = pd.date_range(end=end, periods=n, freq="15min", tz="Asia/Kolkata")
    df = pd.DataFrame(
        {
            "datetime": idx,
            "open": closes,
            "high": closes,
            "low": closes,
            "close": closes,
            "volume": 1000.0,
        }
    )
    with_forming = supertrend_flips(df, tf_minutes=None)
    without = supertrend_flips(df, tf_minutes=15)
    assert any(e["side"] == "SELL" for e in with_forming)
    assert not any(e["side"] == "SELL" for e in without)


def test_adx_high_in_trend_low_in_chop():
    # ADX must separate a clean directional trend from oscillating chop
    trend = list(100 + np.arange(80) * 1.0)
    chop = [100.0 + (i % 2) for i in range(80)]
    assert adx(_frame(trend)).iloc[-1] > 30
    assert adx(_frame(chop)).iloc[-1] < 15


def test_clean_buy_confirmed_in_strong_uptrend():
    # downtrend past the ATR warmup, then a strong sustained uptrend: the BUY
    # flip must clear ADX>=20 AND persist -> confirmed, with cleaning fields set.
    closes = list(200 - np.arange(45) * 1.0) + list(155 + np.arange(45) * 1.5)
    buys = [e for e in supertrend_flips(_frame(closes)) if e["side"] == "BUY"]
    assert buys, "expected a BUY flip in the uptrend"
    b = buys[-1]
    assert b["confirmed"] is True and b["adxOk"] and b["persisted"], b
    assert b["adx"] is not None and b["confirmBars"] == 2


def test_sell_fires_on_bare_flip():
    # the exit (SELL) is never gated by ADX/persistence — always confirmed
    closes = list(100 + np.arange(60) * 2.0) + list(218 - np.arange(60) * 2.0)
    sells = [e for e in supertrend_flips(_frame(closes)) if e["side"] == "SELL"]
    assert sells and all(e["confirmed"] is True for e in sells)


def test_raw_buy_still_emitted_and_pending():
    # a BUY flip on the very last bar can't be judged yet -> emitted, pending,
    # not confirmed. The raw board relies on every flip being present.
    closes = list(200 - np.arange(45) * 1.0) + list(155 + np.arange(4) * 2.0)
    ev = supertrend_flips(_frame(closes))
    buys = [e for e in ev if e["side"] == "BUY"]
    assert buys, "raw feed must still emit the BUY flip"
    last_buy = buys[-1]
    assert last_buy["pending"] is True and last_buy["confirmed"] is False
    # every event carries the pending flag (SELLs are never pending)
    assert all("pending" in e for e in ev)
    assert all(e["pending"] is False for e in ev if e["side"] == "SELL")


if __name__ == "__main__":
    import traceback

    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    ok = 0
    for fn in fns:
        try:
            fn()
            print(f"PASS {fn.__name__}")
            ok += 1
        except Exception:
            print(f"FAIL {fn.__name__}")
            traceback.print_exc()
    print(f"\n{ok}/{len(fns)} passed")
