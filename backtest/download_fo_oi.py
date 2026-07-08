"""Download daily stock-futures OPEN INTEREST per symbol from NSE F&O bhavcopy,
2022-2026. Handles both formats: UDiFF (>= ~2024-07-08) and the legacy
foDDMMMYYYYbhav.csv.zip (before). Aggregates near+all stock-future OI per symbol
per day -> backtest/data/fut_oi.csv  (date,symbol,fut_oi,chg_oi). Resumable.
"""
import io
import time
import zipfile
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import requests

HERE = Path(__file__).resolve().parent
OUT = HERE / "data" / "fut_oi.csv"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Accept": "*/*"}
UDIFF = "https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_%Y%m%d_F_0000.csv.zip"
LEGACY = "https://nsearchives.nseindia.com/content/historical/DERIVATIVES/%Y/%b/fo%d%b%Ybhav.csv.zip"


def log(m):
    print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)


def parse(content):
    z = zipfile.ZipFile(io.BytesIO(content))
    df = pd.read_csv(z.open(z.namelist()[0]))
    cols = set(df.columns)
    if "FinInstrmTp" in cols:                              # UDiFF
        f = df[df["FinInstrmTp"] == "STF"]
        g = f.groupby("TckrSymb").agg(fut_oi=("OpnIntrst", "sum"),
                                      chg_oi=("ChngInOpnIntrst", "sum")).reset_index()
        return g.rename(columns={"TckrSymb": "symbol"})
    if "INSTRUMENT" in cols:                               # legacy
        df.columns = [c.strip() for c in df.columns]
        f = df[df["INSTRUMENT"] == "FUTSTK"]
        g = f.groupby("SYMBOL").agg(fut_oi=("OPEN_INT", "sum"),
                                    chg_oi=("CHG_IN_OI", "sum")).reset_index()
        return g.rename(columns={"SYMBOL": "symbol"})
    return None


def main():
    done = set()
    if OUT.exists():
        prev = pd.read_csv(OUT)
        done = set(prev["date"].unique())
        log(f"resuming: {len(done)} days already saved")
    else:
        OUT.write_text("date,symbol,fut_oi,chg_oi\n")

    d, end = date(2022, 1, 1), date(2026, 7, 4)
    sess = requests.Session(); sess.headers.update(UA)
    try:
        sess.get("https://www.nseindia.com", timeout=15)   # cookie
    except Exception:
        pass
    ok = fail = 0
    while d <= end:
        ds = d.isoformat()
        if d.weekday() >= 5 or ds in done:
            d += timedelta(days=1); continue
        got = None
        for tmpl in (UDIFF, LEGACY):
            try:
                r = sess.get(d.strftime(tmpl), timeout=25)
                if r.status_code == 200 and len(r.content) > 500:
                    got = parse(r.content)
                    if got is not None and len(got):
                        break
            except Exception:
                pass
            time.sleep(0.2)
        if got is not None and len(got):
            got.insert(0, "date", ds)
            got.to_csv(OUT, mode="a", header=False, index=False)
            ok += 1
        else:
            fail += 1
        if (ok + fail) % 50 == 0:
            log(f"{ds}: {ok} days saved, {fail} skipped (holiday/miss)")
        time.sleep(0.25)
        d += timedelta(days=1)
    log(f"DONE: {ok} days saved, {fail} skipped -> {OUT}")


if __name__ == "__main__":
    main()
