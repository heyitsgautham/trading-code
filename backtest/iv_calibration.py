#!/usr/bin/env python3
"""Calibrate the option model against REAL NSE premiums on our trigger days.

For a random sample of OOS CE triggers (stock +2.5% w/ 1.5x rvol by
10:15/11:15), fetch NSE's historical contract-wise data (foCPV API - free,
public, EOD OHLC per option contract, expired contracts included) for the
trigger day and the previous day, at the ATM strike we'd trade.

Measured per trigger:
  base_ratio = actual prev-day close premium / model prev-day close premium
  trig_ratio = actual trigger-day close premium / model trigger-day close premium
  iv_lift    = trig_ratio / base_ratio   (event-day premium richening the
               model misses -> lower bound of the 10:15 entry markup)

If median iv_lift > ~1.02 the OOS edge (+1.4%/trade at markup 1.0, breakeven
~1.02 per the sensitivity grid) is gone. NSE access via curl_cffi Chrome
impersonation (same hardening as option-chain-dashboard).
"""
import json
import random
import time

import numpy as np
import pandas as pd
from curl_cffi import requests as creq

from backtest import RESULTS_DIR, load_1m, resample
from opt_engine import OptionTrade, realized_iv
from opt_stage_b import MOVE_MIN, RVOL_MIN, CHECKPOINTS, liquid_universe

IS_END = "2025-01-01"
SAMPLE = 250
random.seed(42)

BASE = "https://www.nseindia.com"
HDRS = {"Accept": "application/json", "Referer": BASE + "/report-detail/fo_eq_security"}


def nse_session():
    s = creq.Session(impersonate="chrome")
    s.get(BASE, timeout=20)
    s.get(BASE + "/report-detail/fo_eq_security", timeout=20)
    return s


def fetch_contract_days(s, symbol, d_from, d_to, retries=3):
    url = (f"{BASE}/api/historical/foCPV?from={d_from:%d-%m-%Y}&to={d_to:%d-%m-%Y}"
           f"&instrumentType=OPTSTK&symbol={symbol}&year={d_to.year}&optionType=CE")
    for a in range(retries):
        try:
            r = s.get(url, headers=HDRS, timeout=25)
            if r.status_code == 200:
                return r.json().get("data", [])
            if r.status_code in (401, 403):
                s = nse_session()
        except Exception:
            pass
        time.sleep(1 + a)
    return []


def find_triggers(sym):
    """Recompute OOS CE triggers with the exact strategy rule + spot context."""
    df = resample(load_1m(sym), 15)
    df["date"] = df["datetime"].dt.date
    df["t"] = df["datetime"].dt.strftime("%H:%M")
    days = list(df.groupby("date", sort=True))
    daily_close = pd.Series({d: g["close"].iloc[-1] for d, g in days})
    iv = realized_iv(daily_close)
    avgvol = pd.Series({d: g["volume"].sum() for d, g in days}).rolling(20).mean().shift(1)
    prev_close = daily_close.shift(1)
    out = []
    for di, (d, g) in enumerate(days):
        if str(d) < IS_END or di == 0:
            continue
        pc, av, v_iv = prev_close.get(d), avgvol.get(d), iv.get(d)
        if not pc or not av or pd.isna(pc) or pd.isna(av) or pd.isna(v_iv):
            continue
        g = g.reset_index(drop=True)
        cumv = g["volume"].cumsum()
        frac = (np.arange(len(g)) + 1) / 25.0
        for cp in CHECKPOINTS:
            idx = g.index[g["t"] == cp]
            if len(idx) == 0:
                continue
            i = idx[0]
            mv = (float(g["close"].iloc[i]) - pc) / pc * 100
            rv = cumv.iloc[i] / (av * frac[i]) if av > 0 else 0
            if mv >= MOVE_MIN and rv >= RVOL_MIN and i + 2 < len(g):
                out.append({"symbol": sym, "date": d,
                            "prev_date": days[di - 1][0],
                            "entry_spot": float(g["open"].iloc[i + 1]),
                            "entry_ts": g["datetime"].iloc[i + 1],
                            "prev_close_spot": float(pc),
                            "day_close_spot": float(g["close"].iloc[-1]),
                            "day_close_ts": g["datetime"].iloc[-1],
                            "iv": float(v_iv)})
                break
    return out


def main():
    syms = liquid_universe()
    trigs = []
    for sym in syms:
        try:
            trigs.extend(find_triggers(sym))
        except Exception:
            pass
    print(f"OOS CE triggers found: {len(trigs)}; sampling {SAMPLE}", flush=True)
    sample = random.sample(trigs, min(SAMPLE, len(trigs)))

    s = nse_session()
    rows, misses = [], 0
    for k, t in enumerate(sample, 1):
        tr = OptionTrade(t["entry_spot"], t["entry_ts"], t["iv"], call=True)
        data = fetch_contract_days(s, t["symbol"],
                                   pd.Timestamp(t["prev_date"]),
                                   pd.Timestamp(t["date"]))
        time.sleep(0.4)
        if not data:
            misses += 1
            continue
        cdf = pd.DataFrame(data)
        cdf["strike"] = pd.to_numeric(cdf["FH_STRIKE_PRICE"], errors="coerce")
        cdf["closep"] = pd.to_numeric(cdf["FH_CLOSING_PRICE"], errors="coerce")
        cdf["vol"] = pd.to_numeric(cdf["FH_TOT_TRADED_QTY"], errors="coerce")
        cdf["day"] = pd.to_datetime(cdf["FH_TIMESTAMP"], format="%d-%b-%Y").dt.date
        cdf["expiry"] = pd.to_datetime(cdf["FH_EXPIRY_DT"], format="%d-%b-%Y")
        # active monthly expiry = the one our model picked (nearest listed)
        cdf["expdiff"] = (cdf["expiry"] - pd.Timestamp(tr.expiry.date())).abs()
        cdf = cdf[cdf["expdiff"] == cdf["expdiff"].min()]
        # nearest listed strike to our model's ATM strike, must have traded
        cdf = cdf[cdf["vol"] > 0]
        if cdf.empty:
            misses += 1
            continue
        cdf["kdiff"] = (cdf["strike"] - tr.K).abs()
        K_real = cdf.loc[cdf["kdiff"].idxmin(), "strike"]
        both = cdf[cdf["strike"] == K_real]
        prev_row = both[both["day"] == t["prev_date"]]
        trig_row = both[both["day"] == t["date"]]
        if prev_row.empty or trig_row.empty:
            misses += 1
            continue
        act_prev, act_trig = float(prev_row["closep"].iloc[0]), float(trig_row["closep"].iloc[0])
        if act_prev <= 0.5 or act_trig <= 0.5:
            misses += 1
            continue
        # model premiums at the SAME strike & timestamps (fair value, no spread)
        tr.K = float(K_real)
        mdl_prev = tr.premium_at(t["prev_close_spot"],
                                 pd.Timestamp(f"{t['prev_date']} 15:30"))
        mdl_trig = tr.premium_at(t["day_close_spot"], t["day_close_ts"])
        if mdl_prev <= 0.5 or mdl_trig <= 0.5:
            misses += 1
            continue
        rows.append({"symbol": t["symbol"], "date": str(t["date"]), "K": K_real,
                     "base_ratio": act_prev / mdl_prev,
                     "trig_ratio": act_trig / mdl_trig,
                     "iv_lift": (act_trig / mdl_trig) / (act_prev / mdl_prev)})
        if k % 25 == 0:
            print(f"  ({k}/{len(sample)}) ok={len(rows)} miss={misses}", flush=True)

    r = pd.DataFrame(rows)
    r.to_csv(RESULTS_DIR / "iv_calibration.csv", index=False)
    print(f"\nmatched contracts: {len(r)} (missed {misses})")
    for col in ("base_ratio", "trig_ratio", "iv_lift"):
        s_ = r[col]
        print(f"{col:11} median {s_.median():.3f} | mean {s_.mean():.3f} | "
              f"p25 {s_.quantile(.25):.3f} p75 {s_.quantile(.75):.3f}")
    lift = r["iv_lift"].median()
    print(f"\n>>> measured event-day premium lift (close-to-close, lower bound "
          f"of entry markup): {lift:.3f}")
    print(">>> sensitivity: OOS avg/trade = +1,157 at 1.00 lift; approx. "
          "-6,240 Rs per +0.10 lift; breakeven ~1.02")


if __name__ == "__main__":
    main()
