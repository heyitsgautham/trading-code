#!/usr/bin/env python3
"""Technical indicators + BUY/SELL classification on 15m OHLCV candles.

Pure functions over a pandas DataFrame so they can be unit-tested without any
network/broker access. The DataFrame must have columns:
    datetime (tz-aware, IST), open, high, low, close, volume
sorted ascending by time, and should contain at least a few sessions of 15m
candles so the EMAs (up to length 26) and the daily VWAP have enough history.

The four buy / four sell conditions (mirror images of each other):
    BUY                         SELL
    close > VWAP                close < VWAP
    close > MAC channel         close < MAC channel
    MACD line > signal line     MACD line < signal line
    volume rising               volume falling

A BUY alert fires only when all four buy conditions hold on the latest closed
candle; SELL likewise. Anything else is neutral. We also return the individual
booleans so the UI can show partial setups.

Parameters are configurable (env-driven from the server) so the values can be
tuned to match the indicator settings on the user's Alice Blue chart.
"""

from dataclasses import dataclass
from typing import Literal, NotRequired, TypedDict

import numpy as np
import pandas as pd


class FlipEvent(TypedDict):
    """One Supertrend reversal on a closed candle, as the /supertrend feed serves it."""

    time: str  # candle CLOSE time, ISO
    epoch: float
    side: Literal["BUY", "SELL"]
    price: float
    level: float  # Supertrend stop level at the flip
    vwap: float | None
    aboveVwap: bool
    volRatio: float | None
    volConfirm: bool
    adx: float | None
    adxOk: bool
    persisted: bool
    pending: bool  # BUY too new to judge persistence; not logged until settled
    confirmBars: int
    gapPct: float | None
    confirmed: bool


class Analysis(TypedDict):
    """analyze() verdict for the latest closed candle."""

    signal: Literal["BUY", "SELL", "NEUTRAL", "NODATA"]
    candles: int
    buy: NotRequired[dict[str, bool]]
    sell: NotRequired[dict[str, bool]]
    buyCount: NotRequired[int]
    sellCount: NotRequired[int]
    freshCross: NotRequired[bool]
    close: NotRequired[float]
    vwap: NotRequired[float]
    macUpper: NotRequired[float]
    macLower: NotRequired[float]
    macd: NotRequired[float]
    hist: NotRequired[float]
    volume: NotRequired[int]
    volRef: NotRequired[int | None]
    candleTime: NotRequired[str]


@dataclass
class IndicatorConfig:
    macd_fast: int = 12
    macd_slow: int = 26
    macd_signal: int = 9
    mac_length: int = 20  # Moving Average Channel EMA length
    mac_mode: str = "band"  # "band" = EMA(high)/EMA(low); "mid" = EMA(close)
    vol_length: int = 20  # rolling window for the volume baseline
    vol_mode: str = "avg"  # "avg" = vs rolling mean; "prev" = vs previous candle


def ema(series: pd.Series, length: int) -> pd.Series:
    return series.ewm(span=length, adjust=False).mean()


def session_vwap(df: pd.DataFrame) -> pd.Series:
    """Volume-weighted average price, reset at the start of each trading day.

    Uses the typical price (H+L+C)/3 weighted by volume, accumulated within
    each calendar day of the (IST) datetime column.
    """
    tp = (df["high"] + df["low"] + df["close"]) / 3.0
    vol = df["volume"].astype(float)
    day = df["datetime"].dt.date
    cum_pv = (tp * vol).groupby(day).cumsum()
    cum_v = vol.groupby(day).cumsum().replace(0, np.nan)
    return cum_pv / cum_v


def macd(df: pd.DataFrame, cfg: IndicatorConfig):
    """Return (macd_line, signal_line, histogram)."""
    fast = ema(df["close"], cfg.macd_fast)
    slow = ema(df["close"], cfg.macd_slow)
    macd_line = fast - slow
    signal_line = ema(macd_line, cfg.macd_signal)
    return macd_line, signal_line, macd_line - signal_line


def mac_channel(df: pd.DataFrame, cfg: IndicatorConfig):
    """Moving Average Channel -> (upper, lower).

    band mode: upper = EMA(high, n), lower = EMA(low, n)  (breakout style)
    mid  mode: upper = lower = EMA(close, n)              (trend/midline style)
    """
    if cfg.mac_mode == "mid":
        mid = ema(df["close"], cfg.mac_length)
        return mid, mid
    return ema(df["high"], cfg.mac_length), ema(df["low"], cfg.mac_length)


def supertrend(df: pd.DataFrame, length: int = 10, mult: float = 3.0, src: str = "hl2"):
    """Supertrend (TradingView reference algorithm) -> (st, direction) Series.

    direction uses the Pine convention: -1 = uptrend (price above the stop),
    +1 = downtrend. ATR uses Wilder smoothing (RMA) like Pine's ta.atr; pandas'
    ewm seeds from the first bar instead of an SMA, so early values differ
    slightly from Pine and converge after a few ATR lengths — callers should
    ignore the warmup region (supertrend_flips already does).
    """
    h = df["high"].astype(float)
    l = df["low"].astype(float)
    c = df["close"].astype(float)
    if src == "close":
        s = c
    elif src == "hlc3":
        s = (h + l + c) / 3.0
    else:  # "hl2" — default, matches the chart indicator (10, 3, hl2)
        s = (h + l) / 2.0

    prev_c = c.shift(1)
    tr = pd.concat([h - l, (h - prev_c).abs(), (l - prev_c).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1.0 / length, adjust=False).mean()

    ub = (s + mult * atr).to_numpy(copy=True)
    lb = (s - mult * atr).to_numpy(copy=True)
    cv = c.to_numpy()
    n = len(df)
    direction = np.ones(n, dtype=int)
    st = np.full(n, np.nan)
    for i in range(n):
        if i > 0:
            # bands ratchet: only tighten with the trend unless price closed through
            if not (lb[i] > lb[i - 1] or cv[i - 1] < lb[i - 1]):
                lb[i] = lb[i - 1]
            if not (ub[i] < ub[i - 1] or cv[i - 1] > ub[i - 1]):
                ub[i] = ub[i - 1]
        if i == 0:
            direction[i] = 1
        elif st[i - 1] == ub[i - 1]:
            direction[i] = -1 if cv[i] > ub[i] else 1
        else:
            direction[i] = 1 if cv[i] < lb[i] else -1
        st[i] = lb[i] if direction[i] == -1 else ub[i]
    return pd.Series(st, index=df.index), pd.Series(direction, index=df.index)


def adx(df: pd.DataFrame, di_len: int = 14, adx_len: int = 14) -> pd.Series:
    """Wilder DMI/ADX, matching Pine's ta.dmi(di_len, adx_len). Returns the ADX Series.

    ta.rma (Wilder smoothing) == ewm(alpha=1/n, adjust=False). pandas seeds the
    ewm from the first bar rather than an SMA like Pine, so early values differ
    and converge after ~2*len bars — callers ignore the warmup region.
    """
    h = df["high"].astype(float)
    l = df["low"].astype(float)
    c = df["close"].astype(float)
    up = h.diff()
    down = -l.diff()
    plus_dm = pd.Series(np.where((up > down) & (up > 0), up, 0.0), index=df.index)
    minus_dm = pd.Series(np.where((down > up) & (down > 0), down, 0.0), index=df.index)
    prev_c = c.shift(1)
    tr = pd.concat([h - l, (h - prev_c).abs(), (l - prev_c).abs()], axis=1).max(axis=1)

    def rma_di(s):
        return s.ewm(alpha=1.0 / di_len, adjust=False).mean()

    trur = rma_di(tr).replace(0, np.nan)
    plus = 100.0 * rma_di(plus_dm) / trur
    minus = 100.0 * rma_di(minus_dm) / trur
    denom = (plus + minus).replace(0, np.nan)
    dx = (100.0 * (plus - minus).abs() / denom).fillna(0.0)
    return dx.ewm(alpha=1.0 / adx_len, adjust=False).mean()


def supertrend_flips(
    df: pd.DataFrame,
    length: int = 10,
    mult: float = 3.0,
    tf_minutes: int | None = None,
    src: str = "hl2",
    vol_length: int = 20,
    adx_len: int = 14,
    di_len: int = 14,
    adx_thr: float = 20.0,
    confirm_bars: int = 2,
) -> list[FlipEvent]:
    """Confirmed Supertrend reversal events, oldest -> newest, with signal cleaning.

    Long-only board. Each event is a raw ST flip; the BUY (entry) additionally
    carries the *cleaned* gate validated out-of-sample (see
    supertrend-backtest-verdict): ADX(di_len, adx_len) at the flip bar >=
    adx_thr (skip the ranging "dead zone") AND the up-flip must PERSIST
    confirm_bars bars with no down-flip (kills immediate re-flips). SELL is the
    exit of the long and fires on the BARE flip (a fast exit protects the long —
    it is never a short entry).

        time, epoch      candle CLOSE timestamp of the flip (start + tf), i.e. when
                         the flip is confirmed and actionable
        side             "BUY" (flip to uptrend) | "SELL" (flip to downtrend)
        price, level     close and Supertrend stop at the flip
        vwap, aboveVwap  session-VWAP context (INFORMATIONAL only — the
        volRatio,        VWAP+volume filter was disproven out-of-sample, so it no
        volConfirm       longer gates the entry; kept for display)
        adx, adxOk       ADX at the flip bar and whether it clears adx_thr
        persisted        BUY: the up-flip held confirm_bars bars; SELL: True
        pending          BUY: too few bars have closed to judge persistence yet
        confirmBars      the persistence requirement used
        gapPct           (price - level)/level * 100 (distance from the stop)
        confirmed        BUY  -> adxOk AND persisted  (the cleaned entry gate)
                         SELL -> always True (bare-flip exit)

    Mirrors indicators/tsm_s3_supertrend_labels.pine. EVERY raw flip is emitted
    (so a raw monitor can show them all); a BUY too new to judge — fewer than
    confirm_bars bars closed after it, like the Pine label that only appears
    confirm_bars bars later — is marked `pending` with `confirmed=False` until it
    resolves. Callers should log a BUY only once it is no longer pending, so the
    persisted history keeps only final confirmed values.

    Excludes the still-forming last bar (when tf_minutes is given) so an intrabar
    flip that could un-flip before the close is never reported, and skips the ATR
    warmup region (3 * length bars).
    """
    warmup = 3 * length
    if df is None or len(df) < warmup + 2:
        return []
    df = df.sort_values("datetime").reset_index(drop=True)
    if tf_minutes:
        last_start = df["datetime"].iloc[-1]
        if last_start + pd.Timedelta(tf_minutes, unit="min") > pd.Timestamp.now(tz=last_start.tz):
            df = df.iloc[:-1]
            if len(df) < warmup + 2:
                return []
    _st, direction = supertrend(df, length, mult, src)
    d = direction.to_numpy()

    # per-bar context: VWAP/volume kept for display, ADX drives the clean gate
    vwap = session_vwap(df).to_numpy()
    close = df["close"].to_numpy(dtype=float)
    vol = df["volume"].to_numpy(dtype=float)
    vol_ref = df["volume"].rolling(vol_length).mean().shift(1).to_numpy()
    adx_series = adx(df, di_len, adx_len).to_numpy()

    last = len(df) - 1
    out: list[FlipEvent] = []
    for i in range(max(warmup, 1), len(df)):
        if d[i] == d[i - 1]:
            continue
        side: Literal["BUY", "SELL"] = "BUY" if d[i] == -1 else "SELL"

        if side == "BUY":
            # cleaned entry gate: ADX at the flip bar AND the up-flip must PERSIST
            # confirm_bars bars. `pending` = not enough bars have closed to judge
            # persistence yet (still forming); such a BUY shows live but stays
            # unconfirmed until it resolves.
            enough = i + confirm_bars <= last
            persisted = enough and all(d[i + k] == -1 for k in range(1, confirm_bars + 1))
            pending = not enough
        else:
            persisted = True  # SELL = bare-flip exit of the long
            pending = False

        # Stamp the signal by the candle's CLOSE (start + tf), the moment the flip
        # is confirmed and actionable. _resample labels candles by their left edge
        # (start), so without this a flip on the 14:45->15:00 bar — only knowable at
        # 15:00 — would read "14:45" and look 15 minutes delayed.
        ts = df["datetime"].iloc[i]
        if tf_minutes:
            ts = ts + pd.Timedelta(tf_minutes, unit="min")
        price = float(close[i])
        level = float(_st.iloc[i])
        vw = float(vwap[i]) if not np.isnan(vwap[i]) else None
        vref = float(vol_ref[i]) if not np.isnan(vol_ref[i]) else None
        above_vwap = vw is not None and price > vw
        vol_ratio = (vol[i] / vref) if (vref and vref > 0) else None
        vol_confirm = vol_ratio is not None and vol_ratio >= 1.0
        adx_val = float(adx_series[i]) if not np.isnan(adx_series[i]) else None
        adx_ok = adx_val is not None and adx_val >= adx_thr
        confirmed = (adx_ok and persisted) if side == "BUY" else True

        out.append(
            {
                "time": ts.isoformat(),
                "epoch": ts.timestamp(),
                "side": side,
                "price": round(price, 2),
                "level": round(level, 2),
                "vwap": round(vw, 2) if vw is not None else None,
                "aboveVwap": bool(above_vwap),
                "volRatio": round(vol_ratio, 2) if vol_ratio is not None else None,
                "volConfirm": bool(vol_confirm),
                "adx": round(adx_val, 1) if adx_val is not None else None,
                "adxOk": bool(adx_ok),
                "persisted": bool(persisted),
                "pending": bool(pending),
                "confirmBars": confirm_bars,
                "gapPct": round((price - level) / level * 100, 2) if level else None,
                "confirmed": bool(confirmed),
            }
        )
    return out


def analyze(df: pd.DataFrame, cfg: IndicatorConfig | None = None) -> Analysis:
    """Compute indicators on the latest closed candle and classify BUY/SELL.

    Returns a dict with the signal, the per-condition booleans, and the raw
    indicator values (rounded) for display. Returns {"signal": "NODATA"} if
    there aren't enough candles.
    """
    cfg = cfg or IndicatorConfig()
    need = max(cfg.macd_slow + cfg.macd_signal, cfg.mac_length, cfg.vol_length) + 2
    if df is None or len(df) < need:
        return {"signal": "NODATA", "candles": 0 if df is None else len(df)}

    df = df.sort_values("datetime").reset_index(drop=True)

    vwap = session_vwap(df)
    macd_line, signal_line, hist = macd(df, cfg)
    upper, lower = mac_channel(df, cfg)

    if cfg.vol_mode == "prev":
        vol_ref = df["volume"].shift(1)
    else:
        # rolling mean of the *prior* candles (exclude the current one)
        vol_ref = df["volume"].rolling(cfg.vol_length).mean().shift(1)

    i = len(df) - 1  # latest closed candle
    close = float(df["close"].iloc[i])
    vol = float(df["volume"].iloc[i])
    prev_macd = float(macd_line.iloc[i - 1]) - float(signal_line.iloc[i - 1])
    curr_macd = float(macd_line.iloc[i]) - float(signal_line.iloc[i])

    up = float(upper.iloc[i])
    lo = float(lower.iloc[i])
    vw = float(vwap.iloc[i])
    vref = float(vol_ref.iloc[i]) if pd.notna(vol_ref.iloc[i]) else float("nan")

    buy = {
        "vwap": close > vw,
        "channel": close > up,
        "macd": curr_macd > 0,
        "volume": vol > vref if not np.isnan(vref) else False,
    }
    sell = {
        "vwap": close < vw,
        "channel": close < lo,
        "macd": curr_macd < 0,
        "volume": vol < vref if not np.isnan(vref) else False,
    }

    signal: Literal["BUY", "SELL", "NEUTRAL"]
    if all(buy.values()):
        signal = "BUY"
    elif all(sell.values()):
        signal = "SELL"
    else:
        signal = "NEUTRAL"

    # a "fresh" crossover happened if the macd-signal sign flipped on this candle
    fresh_cross = (prev_macd <= 0 < curr_macd) or (prev_macd >= 0 > curr_macd)

    def r(x, n=2):
        return round(x, n) if x is not None and not (isinstance(x, float) and np.isnan(x)) else None

    return {
        "signal": signal,
        "buy": buy,
        "sell": sell,
        "buyCount": sum(buy.values()),
        "sellCount": sum(sell.values()),
        "freshCross": bool(fresh_cross),
        "close": r(close),
        "vwap": r(vw),
        "macUpper": r(up),
        "macLower": r(lo),
        "macd": r(curr_macd, 3),
        "hist": r(float(hist.iloc[i]), 3),
        "volume": int(vol),
        "volRef": int(vref) if not np.isnan(vref) else None,
        "candleTime": df["datetime"].iloc[i].isoformat(),
        "candles": len(df),
    }
