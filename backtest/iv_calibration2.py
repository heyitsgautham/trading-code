#!/usr/bin/env python3
"""IV calibration v2 - via NSE F&O bhavcopy archives (main site is down).

Same measurement as iv_calibration.py but sourced from daily bhavcopy zips
(nsearchives.nseindia.com, UDiFF format, one file per date, all contracts):

  base_ratio = actual prev-day close premium / model prev-day close premium
  trig_ratio = actual trigger-day close premium / model trigger-day close premium
  iv_lift    = trig_ratio / base_ratio

Uses the REAL listed strike and REAL listed expiry (NSE moved to Tuesday
expiries in 2025 - taken from the file, not assumed). Model premium computed
at the same strike/expiry/timestamps, fair value (no spread).
"""
import io
import random
import time
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
from curl_cffi import requests as creq

from backtest import RESULTS_DIR, load_1m, resample
from opt_engine import OptionTrade, realized_iv
from opt_stage_b import CHECKPOINTS, MOVE_MIN, RVOL_MIN, liquid_universe

IS_END = "2025-01-01"
N_DATES = 90
random.seed(42)
BHAV_DIR = Path(__file__).resolve().parent / "data" / "bhav"
TRIG_CACHE = RESULTS_DIR / "oos_ce_triggers.csv"


def find_all_triggers():
    if TRIG_CACHE.exists():
        return pd.read_csv(TRIG_CACHE, parse_dates=["entry_ts", "day_close_ts"])
    rows = []
    for sym in liquid_universe():
        try:
            df = resample(load_1m(sym), 15)
        except Exception:
            continue
        df["date"] = df["datetime"].dt.date
        df["t"] = df["datetime"].dt.strftime("%H:%M")
        days = list(df.groupby("date", sort=True))
        daily_close = pd.Series({d: g["close"].iloc[-1] for d, g in days})
        iv = realized_iv(daily_close)
        avgvol = pd.Series({d: g["volume"].sum() for d, g in days}).rolling(20).mean().shift(1)
        prev_close = daily_close.shift(1)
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
                    rows.append({"symbol": sym, "date": str(d),
                                 "prev_date": str(days[di - 1][0]),
                                 "entry_spot": float(g["open"].iloc[i + 1]),
                                 "entry_ts": g["datetime"].iloc[i + 1],
                                 "day_close_spot": float(g["close"].iloc[-1]),
                                 "day_close_ts": g["datetime"].iloc[-1],
                                 "prev_close_spot": float(pc), "iv": float(v_iv)})
                    break
    t = pd.DataFrame(rows)
    t.to_csv(TRIG_CACHE, index=False)
    return t


_sess = None


def bhav(date_str):
    """Load (cached) UDiFF F&O bhavcopy for YYYY-MM-DD -> stock-option frame."""
    global _sess
    ymd = date_str.replace("-", "")
    f = BHAV_DIR / f"{ymd}.csv.gz"
    if f.exists():
        return pd.read_csv(f) if f.stat().st_size > 200 else None
    BHAV_DIR.mkdir(parents=True, exist_ok=True)
    if _sess is None:
        _sess = creq.Session(impersonate="chrome")
    url = (f"https://nsearchives.nseindia.com/content/fo/"
           f"BhavCopy_NSE_FO_0_0_0_{ymd}_F_0000.csv.zip")
    try:
        r = _sess.get(url, timeout=30)
        time.sleep(0.3)
        if r.status_code != 200:
            f.write_bytes(b"")                     # negative-cache holidays
            return None
        z = zipfile.ZipFile(io.BytesIO(r.content))
        df = pd.read_csv(z.open(z.namelist()[0]), low_memory=False)
        df = df[(df["FinInstrmTp"] == "STO")][
            ["TckrSymb", "XpryDt", "StrkPric", "OptnTp", "ClsPric", "TtlTradgVol"]]
        df.to_csv(f, index=False, compression="gzip")
        return df
    except Exception as e:
        print(f"    bhav {date_str}: {e.__class__.__name__} {e}", flush=True)
        return None


def main():
    trigs = find_all_triggers()
    print(f"OOS CE triggers: {len(trigs)}", flush=True)
    dates = sorted(trigs["date"].unique())
    sampled = set(random.sample(dates, min(N_DATES, len(dates))))
    st = trigs[trigs["date"].isin(sampled)]
    print(f"sampled {len(sampled)} dates covering {len(st)} triggers", flush=True)

    rows, miss = [], 0
    for k, t in enumerate(st.itertuples(), 1):
        bd = bhav(t.date)
        bp = bhav(t.prev_date)
        if bd is None or bp is None:
            miss += 1
            continue
        ce = bd[(bd["TckrSymb"] == t.symbol) & (bd["OptnTp"] == "CE")].copy()
        if ce.empty:
            miss += 1
            continue
        ce["XpryDt"] = pd.to_datetime(ce["XpryDt"])
        entry_ts = pd.Timestamp(t.entry_ts).tz_localize(None)
        live = ce[ce["XpryDt"] >= entry_ts + pd.Timedelta(5, unit="D")]
        if live.empty:
            miss += 1
            continue
        expiry = live["XpryDt"].min()                      # nearest usable expiry
        chain = live[(live["XpryDt"] == expiry) & (live["TtlTradgVol"] > 0)].copy()
        if chain.empty:
            miss += 1
            continue
        chain["kdiff"] = (chain["StrkPric"] - t.entry_spot).abs()
        row_t = chain.loc[chain["kdiff"].idxmin()]
        K = float(row_t["StrkPric"])
        row_p = bp[(bp["TckrSymb"] == t.symbol) & (bp["OptnTp"] == "PE".replace("PE", "CE"))
                   & (bp["StrkPric"] == K)]
        row_p = row_p[pd.to_datetime(row_p["XpryDt"]) == expiry]
        act_trig = float(row_t["ClsPric"])
        if row_p.empty or act_trig <= 0.5 or float(row_p["ClsPric"].iloc[0]) <= 0.5:
            miss += 1
            continue
        act_prev = float(row_p["ClsPric"].iloc[0])

        tr = OptionTrade(t.entry_spot, entry_ts, t.iv, call=True)
        tr.K = K
        tr.expiry = expiry.to_pydatetime().replace(hour=15, minute=30)
        mdl_prev = tr.premium_at(t.prev_close_spot,
                                 pd.Timestamp(f"{t.prev_date} 15:30"))
        mdl_trig = tr.premium_at(t.day_close_spot,
                                 pd.Timestamp(t.day_close_ts).tz_localize(None))
        if mdl_prev <= 0.5 or mdl_trig <= 0.5:
            miss += 1
            continue
        rows.append({"symbol": t.symbol, "date": t.date, "K": K,
                     "act_prev": act_prev, "mdl_prev": round(mdl_prev, 2),
                     "act_trig": act_trig, "mdl_trig": round(mdl_trig, 2),
                     "base_ratio": act_prev / mdl_prev,
                     "trig_ratio": act_trig / mdl_trig,
                     "iv_lift": (act_trig / mdl_trig) / (act_prev / mdl_prev)})
        if k % 40 == 0:
            print(f"  ({k}/{len(st)}) ok={len(rows)} miss={miss}", flush=True)

    r = pd.DataFrame(rows)
    r.to_csv(RESULTS_DIR / "iv_calibration.csv", index=False)
    print(f"\nmatched: {len(r)} | missed: {miss}")
    if len(r) < 30:
        print("TOO FEW MATCHES - do not conclude")
        return
    for col in ("base_ratio", "trig_ratio", "iv_lift"):
        s_ = r[col]
        print(f"{col:11} median {s_.median():.3f} | mean {s_.mean():.3f} | "
              f"p25 {s_.quantile(.25):.3f} | p75 {s_.quantile(.75):.3f}")
    print(f"\n>>> event-day premium lift (close-to-close, lower bound of entry "
          f"markup): median {r['iv_lift'].median():.3f}")


if __name__ == "__main__":
    main()
