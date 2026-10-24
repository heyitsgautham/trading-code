"""4-condition confluence signal — EXACT port of backtest.py components() +
build_signals() (parity-critical; the live scanner's signal family).

params: mac_length=20, mac_mode="band", vol_length=20, vol_mode="avg",
        vol_mult=1.0, hist_rising=False, fresh_only=False, fade=False,
        direction="both"
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2].parent / "alert-system"))
from indicators import IndicatorConfig, mac_channel, macd, session_vwap  # noqa: E402


def entries(df, params):
    cfg = IndicatorConfig(
        mac_length=int(params.get("mac_length", 20)),
        mac_mode=params.get("mac_mode", "band"),
        vol_length=int(params.get("vol_length", 20)),
        vol_mode=params.get("vol_mode", "avg"),
    )
    # ---- components() ----
    vwap = session_vwap(df)
    macd_line, sig_line, _ = macd(df, cfg)
    m = macd_line - sig_line
    up, lo = mac_channel(df, cfg)
    if cfg.vol_mode == "prev":
        vref = df["volume"].shift(1)
    else:
        vref = df["volume"].rolling(cfg.vol_length).mean().shift(1)

    # ---- build_signals() ----
    c, v = df["close"], df["volume"]
    has = vref.notna()
    vol_mult = params.get("vol_mult", 1.0)
    buy = (c > vwap) & (c > up) & (m > 0) & has & (v > vol_mult * vref)
    sell = (c < vwap) & (c < lo) & (m < 0) & has & (v < vref / vol_mult)
    if params.get("hist_rising"):
        dm = m.diff()
        buy &= dm > 0
        sell &= dm < 0
    sig = np.where(buy, 1, np.where(sell, -1, 0))
    esig = sig.copy()
    if params.get("fresh_only"):
        esig = np.where(sig != np.concatenate(([0], sig[:-1])), sig, 0)
    if params.get("fade"):                 # trade AGAINST the confluence
        sig, esig = -sig, -esig
    direction = params.get("direction", "both")
    if direction == "long":
        esig = np.where(esig > 0, esig, 0)
    elif direction == "short":
        esig = np.where(esig < 0, esig, 0)
    return {"esig": esig, "sig": sig}
