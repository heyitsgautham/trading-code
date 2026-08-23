#!/usr/bin/env python3
"""Option P&L model for intraday stock-option buying (no historical chains).

Historical stock-option prices are unobtainable, so premiums are MODELED:
  - Black-Scholes, ATM strike (nearest realistic strike step)
  - IV proxy = 20-day realized vol (annualized) x 1.15, floor 18% cap 90%
  - monthly expiry (last Thursday); if <5 calendar days left, use next month
  - IV held constant intraday (trend days usually lift the winning side's IV,
    so constant-IV is neutral-to-conservative for a buyer)
  - spread: pay half-spread on entry AND exit (default 0.5% of premium/side,
    liquid names only; sensitivity at 1%)
  - charges on premium: Rs.15 brokerage/order, STT 0.1% sell, NSE txn 0.03503%,
    SEBI, stamp 0.003% buy, 18% GST on brokerage+txn
  - lot size approximated as round(17.5L / spot) shares (NSE targets
    ~Rs.15-20L notional per lot)

Every number downstream inherits these assumptions - paper trading must
validate before any capital.
"""
import math
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

RISK_FREE = 0.065
IV_MARKUP = 1.15
IV_FLOOR, IV_CAP = 0.18, 0.90
HALF_SPREAD = 0.005
BROKERAGE = 15.0
GST = 0.18

_STEPS = (1, 2.5, 5, 10, 20, 25, 50, 100, 250, 500)


def _ncdf(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs_price(S, K, T, iv, call=True):
    if T <= 0:
        intrinsic = max(S - K, 0.0) if call else max(K - S, 0.0)
        return intrinsic
    sq = iv * math.sqrt(T)
    d1 = (math.log(S / K) + (RISK_FREE + 0.5 * iv * iv) * T) / sq
    d2 = d1 - sq
    if call:
        return S * _ncdf(d1) - K * math.exp(-RISK_FREE * T) * _ncdf(d2)
    return K * math.exp(-RISK_FREE * T) * _ncdf(-d2) - S * _ncdf(-d1)


def atm_strike(S):
    tgt = S * 0.01
    step = min(_STEPS, key=lambda s: abs(s - tgt))
    return max(step, round(S / step) * step)


def lot_size(S):
    return max(1, int(round(1_750_000 / S / 25) * 25))


def last_thursday(year, month):
    d = datetime(year, month, 28) + timedelta(days=4)
    d = d.replace(day=1) - timedelta(days=1)          # last day of month
    while d.weekday() != 3:                            # Thursday
        d -= timedelta(days=1)
    return d.replace(hour=15, minute=30)


def expiry_for(ts):
    e = last_thursday(ts.year, ts.month)
    if (e - ts.to_pydatetime().replace(tzinfo=None)).days < 5:
        nxt = ts + pd.offsets.MonthBegin(1)
        e = last_thursday(nxt.year, nxt.month)
    return e


def realized_iv(daily_close):
    lr = np.log(daily_close / daily_close.shift(1))
    rv = lr.rolling(20).std() * math.sqrt(252) * IV_MARKUP
    return rv.clip(IV_FLOOR, IV_CAP).shift(1)          # known before the day


def opt_charges(premium_value, is_buy):
    txn = premium_value * 0.0003503
    sebi = premium_value * 0.000001
    stt = 0.0 if is_buy else premium_value * 0.0015  # STT 0.15% on sell premium, eff. 2026-04-01
    stamp = premium_value * 0.00003 if is_buy else 0.0
    return BROKERAGE + txn + sebi + stt + stamp + GST * (BROKERAGE + txn)


class OptionTrade:
    """Model an option bought at (t_entry, S_entry), tracked on spot path.

    strike_offset: 0 = ATM; -2 = two strike steps ITM for a call (deep ITM,
    delta ~0.9, minimal vega -> model-robust), +n = OTM.
    """

    def __init__(self, S_entry, t_entry, iv, call, half_spread=HALF_SPREAD,
                 strike_offset=0):
        self.call = call
        self.iv = float(iv)
        self.hs = half_spread
        base = atm_strike(S_entry)
        tgt = S_entry * 0.01
        step = min(_STEPS, key=lambda s: abs(s - tgt))
        off = strike_offset if call else -strike_offset
        self.K = max(step, base + off * step)
        self.lot = lot_size(S_entry)
        self.expiry = expiry_for(t_entry)
        self.T0 = self._T(t_entry)
        fair = bs_price(S_entry, self.K, self.T0, self.iv, call)
        self.entry_prem = fair * (1 + self.hs)
        self.entry_cost = opt_charges(self.entry_prem * self.lot, True)

    def _T(self, ts):
        secs = (self.expiry - ts.to_pydatetime().replace(tzinfo=None)).total_seconds()
        return max(secs, 0) / (365.0 * 86400)

    def premium_at(self, S, ts):
        return bs_price(S, self.K, self._T(ts), self.iv, self.call)

    def close(self, S_exit, t_exit):
        """-> (net_pnl_per_lot_position, exit_premium, pct_on_premium)."""
        fair = self.premium_at(S_exit, t_exit)
        xp = fair * (1 - self.hs)
        gross = (xp - self.entry_prem) * self.lot
        costs = self.entry_cost + opt_charges(xp * self.lot, False)
        net = gross - costs
        denom = self.entry_prem * self.lot
        return net, xp, (net / denom * 100 if denom else 0.0)
