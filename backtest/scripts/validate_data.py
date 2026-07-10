#!/usr/bin/env python3.11
"""Validate trading repo datasets: 1m archive, idx, bhav, fut_oi. Report JSON + human summary."""
from pathlib import Path
DATA = Path(__file__).resolve().parents[1] / "data"
TOKEN_FILE = Path.home() / ".dhan_token.txt"   # Dhan access token, chmod 600, NEVER commit
SCRIP = DATA / "dhan_scrip_master.csv"

def _ensure_scrip():
    if not SCRIP.exists():
        import requests
        SCRIP.write_bytes(requests.get(
            "https://images.dhan.co/api-data/api-scrip-master.csv", timeout=120).content)
import gzip, json, os, sys
from collections import defaultdict
import pandas as pd

ROOT = str(DATA)
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "validation_report.json")

report = {}

# ---------- 1m archive ----------
d1m = os.path.join(ROOT, "1m")
files = sorted(f for f in os.listdir(d1m) if f.endswith(".csv.gz"))
per_symbol = {}
all_days = set()
sym_days = {}

for i, f in enumerate(files):
    sym = f[:-7]
    df = pd.read_csv(os.path.join(d1m, f), parse_dates=["datetime"])
    df = df.sort_values("datetime")
    days = df["datetime"].dt.date
    day_set = set(days.unique())
    all_days |= day_set
    sym_days[sym] = day_set

    dupes = int(df["datetime"].duplicated().sum())
    bad_ohlc = int(((df.high < df.low) | (df.high < df.open) | (df.high < df.close) |
                    (df.low > df.open) | (df.low > df.close)).sum())
    nonpos = int((df[["open", "high", "low", "close"]] <= 0).any(axis=1).sum())
    zero_vol_days = int((df.groupby(days.values)["volume"].sum() == 0).sum())

    # candles per day
    cpd = df.groupby(days.values).size()
    short_days = int((cpd < 300).sum())   # normal NSE day = 375 1m candles
    long_days = int((cpd > 380).sum())

    # overnight split suspects: |close->next open| > 15%
    daily = df.groupby(days.values).agg(o=("open", "first"), c=("close", "last"))
    on_ret = daily.o.values[1:] / daily.c.values[:-1] - 1
    split_suspects = [(str(daily.index[k + 1]), round(float(on_ret[k]) * 100, 1))
                      for k in range(len(on_ret)) if abs(on_ret[k]) > 0.15]

    per_symbol[sym] = dict(rows=len(df), first=str(days.iloc[0]), last=str(days.iloc[-1]),
                           n_days=len(day_set), dupes=dupes, bad_ohlc=bad_ohlc, nonpos=nonpos,
                           zero_vol_days=zero_vol_days, short_days=short_days, long_days=long_days,
                           split_suspects=split_suspects)
    if (i + 1) % 25 == 0:
        print(f"1m: {i+1}/{len(files)}", flush=True)

# missing days per symbol (vs union calendar, only after symbol's first day)
for sym, ds in sym_days.items():
    first = min(ds)
    missing = sorted(str(d) for d in all_days if d >= first and d not in ds)
    per_symbol[sym]["missing_days"] = len(missing)
    per_symbol[sym]["missing_days_list"] = missing[:10]

report["1m"] = dict(
    n_symbols=len(files),
    calendar_days=len(all_days),
    cal_first=str(min(all_days)), cal_last=str(max(all_days)),
    total_rows=int(sum(s["rows"] for s in per_symbol.values())),
    symbols_with_dupes={s: v["dupes"] for s, v in per_symbol.items() if v["dupes"]},
    symbols_with_bad_ohlc={s: v["bad_ohlc"] for s, v in per_symbol.items() if v["bad_ohlc"]},
    symbols_with_nonpos={s: v["nonpos"] for s, v in per_symbol.items() if v["nonpos"]},
    split_suspects={s: v["split_suspects"] for s, v in per_symbol.items() if v["split_suspects"]},
    worst_missing=sorted(((v["missing_days"], s) for s, v in per_symbol.items()), reverse=True)[:15],
    short_day_counts=sorted(((v["short_days"], s) for s, v in per_symbol.items()), reverse=True)[:10],
    per_symbol=per_symbol,
)

# ---------- idx daily ----------
idx = {}
for f in os.listdir(os.path.join(ROOT, "idx")):
    df = pd.read_csv(os.path.join(ROOT, "idx", f), parse_dates=["date"])
    name = f.split("_")[0]
    idx[name] = dict(rows=len(df), first=str(df.date.min().date()), last=str(df.date.max().date()),
                     dupes=int(df.date.duplicated().sum()),
                     nonpos=int((df[["open", "close"]] <= 0).any(axis=1).sum()))
report["idx"] = idx

# ---------- fut_oi ----------
foi = pd.read_csv(os.path.join(ROOT, "fut_oi.csv"), parse_dates=["date"])
foi_days = foi.date.dt.date.nunique()
report["fut_oi"] = dict(rows=len(foi), days=foi_days,
                        first=str(foi.date.min().date()), last=str(foi.date.max().date()),
                        symbols=int(foi.symbol.nunique()),
                        dupes=int(foi.duplicated(["date", "symbol"]).sum()),
                        cal_days_in_span=len([d for d in all_days
                                              if foi.date.min().date() <= d <= foi.date.max().date()]))

# ---------- bhav ----------
bd = os.path.join(ROOT, "bhav")
bfiles = sorted(os.listdir(bd))
bdates = [f[:8] for f in bfiles]
bdset = {pd.Timestamp(d).date() for d in bdates}
span_cal = [d for d in all_days if min(bdset) <= d <= max(bdset)]
missing_bhav = sorted(str(d) for d in span_cal if d not in bdset)
rowcounts = {}
for f in bfiles[:3] + bfiles[-3:]:
    with gzip.open(os.path.join(bd, f), "rt") as fh:
        rowcounts[f] = sum(1 for _ in fh) - 1
report["bhav"] = dict(files=len(bfiles), first=bdates[0], last=bdates[-1],
                      trading_days_in_span=len(span_cal),
                      missing_days=len(missing_bhav), missing_sample=missing_bhav[:15],
                      sample_rowcounts=rowcounts)

with open(OUT, "w") as fh:
    json.dump(report, fh, indent=1, default=str)

# human summary
r1 = report["1m"]
print("\n===== SUMMARY =====")
print(f"1m: {r1['n_symbols']} symbols, {r1['total_rows']:,} rows, {r1['calendar_days']} trading days "
      f"{r1['cal_first']} -> {r1['cal_last']}")
print(f"  dupes: {len(r1['symbols_with_dupes'])} syms | bad_ohlc: {len(r1['symbols_with_bad_ohlc'])} syms "
      f"| nonpos: {len(r1['symbols_with_nonpos'])} syms | split-suspect syms: {len(r1['split_suspects'])}")
print(f"  worst missing-days: {r1['worst_missing'][:5]}")
print(f"idx: {report['idx']}")
print(f"fut_oi: {report['fut_oi']}")
print(f"bhav: files={report['bhav']['files']} span_trading_days={report['bhav']['trading_days_in_span']} "
      f"missing={report['bhav']['missing_days']}")
print(f"full report: {OUT}")
