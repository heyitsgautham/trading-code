#!/usr/bin/env python
"""(1) Rebuild fut_oi.csv 2022-2026 from bhav_full (STF aggregate per date+symbol);
verify against existing on overlap before swapping (backup kept).
(2) Derive corporate-action adjustment factors from >15% overnight gaps in 1m data;
clean-ratio match -> auto, else review. Output: backtest/data/ca_factors.csv"""
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"
TOKEN_FILE = Path.home() / ".dhan_token.txt"   # Dhan access token, chmod 600, NEVER commit
SCRIP = DATA / "dhan_scrip_master.csv"

def _ensure_scrip():
    if not SCRIP.exists():
        import requests
        SCRIP.write_bytes(requests.get(
            "https://images.dhan.co/api-data/api-scrip-master.csv", timeout=120).content)
import glob
import os

import pandas as pd

DATA = str(DATA)

# ---------- 1. fut_oi rebuild ----------
rows = []
for f in sorted(glob.glob(f"{DATA}/bhav_full/*.csv.gz")):
    ds = os.path.basename(f)[:8]
    iso = f"{ds[:4]}-{ds[4:6]}-{ds[6:]}"
    b = pd.read_csv(f, usecols=["FinInstrmTp", "TckrSymb", "OpnIntrst", "ChngInOpnIntrst"])
    g = b[b.FinInstrmTp == "STF"].groupby("TckrSymb").agg(
        fut_oi=("OpnIntrst", "sum"), chg_oi=("ChngInOpnIntrst", "sum")).reset_index()
    g.insert(0, "date", iso)
    rows.append(g.rename(columns={"TckrSymb": "symbol"}))
new = pd.concat(rows, ignore_index=True)

old = pd.read_csv(f"{DATA}/fut_oi.csv")
mrg = old.merge(new, on=["date", "symbol"], suffixes=("_old", "_new"))
match = (mrg.fut_oi_old == mrg.fut_oi_new).mean()
print(f"fut_oi: old {len(old)} rows, new {len(new)} rows, overlap {len(mrg)}, "
      f"exact-match {match*100:.2f}%")
if match > 0.999:
    os.rename(f"{DATA}/fut_oi.csv", f"{DATA}/fut_oi.csv.bak")
    new.to_csv(f"{DATA}/fut_oi.csv", index=False)
    print(f"fut_oi.csv REPLACED (backup: fut_oi.csv.bak), now spans "
          f"{new.date.min()} -> {new.date.max()}")
else:
    new.to_csv(f"{DATA}/fut_oi_rebuilt.csv", index=False)
    print("MISMATCH >0.1% — wrote fut_oi_rebuilt.csv, original untouched. Investigate.")

# ---------- 2. CA factors ----------
CLEAN = [10, 5, 4, 3, 2.5, 2, 5/3, 1.5, 1.25, 1.2, 10/7, 7/5, 5/4]
CLEAN += [1/x for x in CLEAN]
out = []
for f in sorted(glob.glob(f"{DATA}/1m/*.csv.gz")):
    sym = os.path.basename(f)[:-7]
    df = pd.read_csv(f, usecols=["datetime", "open", "close"], parse_dates=["datetime"])
    day = df.datetime.dt.date
    daily = df.groupby(day.values).agg(o=("open", "first"), c=("close", "last"))
    ratio = daily.c.values[:-1] / daily.o.values[1:]          # prev_close / next_open
    for i, r in enumerate(ratio):
        if abs(r - 1) > 0.15:
            best = min(CLEAN, key=lambda x: abs(r / x - 1))
            ok = abs(r / best - 1) < 0.03
            out.append(dict(symbol=sym, date=str(daily.index[i + 1]),
                            raw_ratio=round(float(r), 4),
                            factor=round(best, 4) if ok else None,
                            status="auto" if ok else "REVIEW"))
ca = pd.DataFrame(out).sort_values(["symbol", "date"])
ca.to_csv(f"{DATA}/ca_factors.csv", index=False)
print(f"\nca_factors.csv: {len(ca)} events, auto={len(ca[ca.status=='auto'])}, "
      f"review={len(ca[ca.status=='REVIEW'])}")
print(ca[ca.status == "REVIEW"].to_string(index=False))
