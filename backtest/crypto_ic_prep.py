"""Crypto IC (impulse-correction) backtest inputs: symbols, arms, the 1m loader,
Heikin-Ashi, 30m IC events, as-of HTF mapping and per-symbol prep.

Moved out of crypto_ic_bt.py unchanged; crypto_ic_bt re-exports every name."""

import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "alert-system"))
from engine.data import resample  # noqa: E402
from indicators import supertrend  # noqa: E402

DATA_DIR = HERE / "data" / "crypto_1m"
SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "DOGEUSDT"]
NOTIONAL = 100_000
OOS_START = "2025-01-01"

BASE = dict(breakout_mode="body", ha_strict=False, st_tf=5, arm_bars=8,
            be_at_1r=False, direction="both", mc_size_filter=True,
            ema_gate=False, sl_buf_bp=5.0, rr=1.5, max_hold_min=1440)

# ~12-arm one-at-a-time ablation off BASE (RESEARCH-LOG discipline: never a
# full grid). Order matters only for the printed table.
ARMS = {
    "baseline": dict(BASE),
    "breakout_close": dict(BASE, breakout_mode="close"),
    "breakout_full": dict(BASE, breakout_mode="full"),
    "ha_strict": dict(BASE, ha_strict=True),
    "st_tf30": dict(BASE, st_tf=30),
    "arm_bars4": dict(BASE, arm_bars=4),
    "arm_bars16": dict(BASE, arm_bars=16),
    "be_at_1r": dict(BASE, be_at_1r=True),
    "mc_filter_off": dict(BASE, mc_size_filter=False),
    "long_only": dict(BASE, direction="long"),
    "short_only": dict(BASE, direction="short"),
    "ema200_gate": dict(BASE, ema_gate=True),
}


# ---------------------------------------------------------------- data
def load_crypto_1m(sym):
    """Local loader for backtest/data/crypto_1m/{SYM}.csv.gz — UTC-naive,
    24/7, no CA/session filtering (crypto has none). Do NOT use
    engine.data.load_1m, which is hardcoded to the NSE store."""
    p = DATA_DIR / f"{sym}.csv.gz"
    df = pd.read_csv(p, parse_dates=["datetime"]).sort_values("datetime").reset_index(drop=True)
    return df


# ---------------------------------------------------------------- indicators
def heikin_ashi(o, h, l, c):
    """Causal HA: haOpen seeded (o0+c0)/2, then running average of prior HA
    bar. No .shift(-n), no centered windows."""
    n = len(o)
    ha_o = np.empty(n)
    ha_c = np.empty(n)
    ha_c[0] = (o[0] + h[0] + l[0] + c[0]) / 4.0
    ha_o[0] = (o[0] + c[0]) / 2.0
    for i in range(1, n):
        ha_c[i] = (o[i] + h[i] + l[i] + c[i]) / 4.0
        ha_o[i] = (ha_o[i - 1] + ha_c[i - 1]) / 2.0
    ha_h = np.maximum.reduce([h, ha_o, ha_c])
    ha_l = np.minimum.reduce([l, ha_o, ha_c])
    return ha_o, ha_h, ha_l, ha_c


def build_ic_events(df30, mc_size_filter):
    """30m Inside-Candle events: bar t is IC iff high[t]<=high[t-1] and
    low[t]>=low[t-1] (full range inside full range, wicks included). MC =
    bar t-1. mc_size_filter: MC range >= mean 30m range of the 20 bars
    strictly BEFORE the MC bar (causal — rolling(20).mean().shift(1))."""
    h = df30["high"].to_numpy(float)
    l = df30["low"].to_numpy(float)
    ts = df30["datetime"]
    n = len(df30)
    rng = h - l
    rng_ma20 = pd.Series(rng).rolling(20).mean().shift(1).to_numpy()
    events = []
    for t in range(1, n):
        if h[t] <= h[t - 1] and l[t] >= l[t - 1]:
            if mc_size_filter:
                ref = rng_ma20[t - 1]
                if not (ref == ref and rng[t - 1] >= ref):   # ref==ref: not NaN
                    continue
            events.append(dict(
                ic_idx=t, mc_idx=t - 1,
                mc_high=h[t - 1], mc_low=l[t - 1],
                ic_close_time=ts.iloc[t] + pd.Timedelta(30, unit="min"),
            ))
    return events


def map_htf_asof(ts_htf, avail_offset_min, values, ts5):
    """Map higher-timeframe arrays onto the 5m index WITHOUT lookahead: a
    value formed on the HTF bar labelled `ts_htf[i]` only becomes usable from
    `ts_htf[i] + avail_offset_min` onward (asof/backward join)."""
    avail = ts_htf + pd.Timedelta(avail_offset_min, unit="min")
    base = pd.DataFrame({"avail": avail})
    for k, v in values.items():
        base[k] = v
    base = base.sort_values("avail")
    right = pd.DataFrame({"datetime": ts5})
    merged = pd.merge_asof(right, base, left_on="datetime", right_on="avail", direction="backward")
    return {k: merged[k].to_numpy() for k in values}


# ---------------------------------------------------------------- per-symbol prep
def prep(sym):
    df1 = load_crypto_1m(sym)
    df5 = resample(df1, 5)
    df30 = resample(df1, 30)

    o5 = df5["open"].to_numpy(float); h5 = df5["high"].to_numpy(float)
    l5 = df5["low"].to_numpy(float); c5 = df5["close"].to_numpy(float)

    ha_o, ha_h, ha_l, ha_c = heikin_ashi(o5, h5, l5, c5)

    st5_s, dir5_s = supertrend(df5, length=10, mult=3.0, src="hl2")
    st5, dir5 = st5_s.to_numpy(), dir5_s.to_numpy().astype(float)

    st30_s, dir30_s = supertrend(df30, length=10, mult=3.0, src="hl2")
    m30 = map_htf_asof(df30["datetime"], 30,
                        {"st": st30_s.to_numpy(), "dir": dir30_s.to_numpy().astype(float)},
                        df5["datetime"])

    ema30 = df30["close"].ewm(span=200, adjust=False).mean().to_numpy()
    me = map_htf_asof(df30["datetime"], 30, {"ema": ema30}, df5["datetime"])

    return dict(
        sym=sym,
        ts1=df1["datetime"].to_numpy(),
        o1=df1["open"].to_numpy(float), h1=df1["high"].to_numpy(float),
        l1=df1["low"].to_numpy(float), c1=df1["close"].to_numpy(float),
        n1=len(df1),
        ts5=df5["datetime"].tolist(),
        o5=o5, h5=h5, l5=l5, c5=c5, n5=len(df5),
        ha_o=ha_o, ha_h=ha_h, ha_l=ha_l, ha_c=ha_c,
        st5=st5, dir5=dir5, st30m=m30["st"], dir30m=m30["dir"], ema30m=me["ema"],
        events_on=build_ic_events(df30, True),
        events_off=build_ic_events(df30, False),
    )
