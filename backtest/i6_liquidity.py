"""Monthly liquidity table -- point-in-time input for i6_costs.rolling_ranks().

`results/liquidity_by_year.json` ranks the universe by the PRIOR CALENDAR
YEAR's median daily traded value. That makes the 2022 universe rank on 2021,
and 2021 is H2-only (`data/1m_ext2021/` starts 2021-07-08), so 2022 gets
ranked on half a year of data while every later year gets a full one. A
monthly table lets a caller use a trailing window that only needs whatever
months actually exist, which sidesteps most of that hole (by 2022-07 a
trailing 12mo window already has 6 real 2022 months plus Jul-Dec 2021).

`load_1m()` (engine/data.py) does NOT merge in `1m_ext2021/` -- it reads
`data/1m/` only, which starts 2022-01-03 (per-symbol IPO dates can be later).
The 2021 H2 extension is a separate per-symbol csv.gz (192/210 symbols,
Dhan-sourced -- see docs/DATA-INVENTORY.md #2), with no loader function of
its own, so this script reads it directly and applies the same
ca_adjust/muhurat_filter treatment `load_1m` would (via `ca_events()`,
the same divisor logic `load_1m` uses internally). In practice there is no
date overlap to resolve: `1m_ext2021` stops 2021-12-31, `data/1m` starts
2022-01-03.

    python i6_liquidity.py
"""
import json
import os
import statistics
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from engine.data import DATA_DIR, MUHURAT_GLITCH_DATE, ca_events, load_1m  # noqa: E402

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
EXT2021_DIR = ROOT / "data" / "1m_ext2021"
OUT = RESULTS / "liquidity_by_month.json"


def _ca_adjust(df, sym):
    """Same divisor logic as engine.data.load_1m's ca_adjust=True path."""
    events = ca_events(sym)
    if not events:
        return df
    df = df.copy()
    divisor = pd.Series(1.0, index=df.index)
    for d, f in events:                # rows strictly before the ex-date
        divisor[df["datetime"] < d] *= f
    for c in ("open", "high", "low", "close"):
        df[c] = df[c] / divisor
    df["volume"] = df["volume"] * divisor
    return df


def _load_ext2021(sym):
    """data/1m_ext2021/{sym}.csv.gz, ca-adjusted + muhurat-filtered, or None."""
    f = EXT2021_DIR / f"{sym}.csv.gz"
    if not f.exists():
        return None
    df = pd.read_csv(f, parse_dates=["datetime"]).sort_values("datetime").reset_index(drop=True)
    df = df[df["datetime"].dt.date != MUHURAT_GLITCH_DATE].reset_index(drop=True)
    return _ca_adjust(df, sym)


def _monthly(df):
    """1m frame (one symbol) -> {"YYYY-MM": {adv_cr, med_px, ndays}}.

    adv_cr = median over that month's sessions of sum(close*volume), Rs crore.
    med_px = median over that month's sessions of the day's closing price.
    Months with zero sessions are simply absent (never emitted as zeros).
    """
    if df is None or df.empty:
        return {}
    d = df[["datetime"]].copy()
    d["turnover"] = df["close"].to_numpy() * df["volume"].to_numpy()
    d["close"] = df["close"].to_numpy()
    d["date"] = d["datetime"].dt.date
    daily = d.groupby("date").agg(turnover=("turnover", "sum"), close=("close", "last"))
    month_key = [f"{dt.year:04d}-{dt.month:02d}" for dt in daily.index]
    out = {}
    for month in sorted(set(month_key)):
        g = daily[[mk == month for mk in month_key]]
        out[month] = {
            "adv_cr": round(statistics.median(g["turnover"]) / 1e7, 4),
            "med_px": round(statistics.median(g["close"]), 2),
            "ndays": int(len(g)),
        }
    return out


def build():
    syms = sorted(f.name[:-7] for f in DATA_DIR.glob("*.csv.gz"))
    table = {}
    for sym in syms:
        months = {}
        ext = _load_ext2021(sym)
        if ext is not None:
            months.update(_monthly(ext))
        main = load_1m(sym, ca_adjust=True, muhurat_filter=True, cache=True)
        months.update(_monthly(main))          # 1m/ wins on overlap (none in practice)
        table[sym] = months
    return table


def _self_check():
    # --- hand-built synthetic 2-month series: exact adv_cr/ndays check ---
    jan_days = pd.bdate_range("2024-01-01", "2024-01-31")   # 23 business days
    feb_days = pd.bdate_range("2024-02-01", "2024-02-29")   # 21 business days
    rows = []
    for i, d in enumerate(jan_days):
        rows.append(dict(datetime=d + pd.Timedelta(hours=9, minutes=15),
                          open=100.0, high=100.0, low=100.0, close=float(100 + i),
                          volume=1000.0))
    for i, d in enumerate(feb_days):
        rows.append(dict(datetime=d + pd.Timedelta(hours=9, minutes=15),
                          open=200.0, high=200.0, low=200.0, close=200.0,
                          volume=float(500 + i)))
    synth = pd.DataFrame(rows)
    out = _monthly(synth)

    exp_jan_turnovers = [(100 + i) * 1000 for i in range(len(jan_days))]
    exp_jan_adv = round(statistics.median(exp_jan_turnovers) / 1e7, 4)
    assert out["2024-01"]["ndays"] == len(jan_days) == 23
    assert out["2024-01"]["adv_cr"] == exp_jan_adv
    assert out["2024-01"]["med_px"] == statistics.median(range(100, 100 + len(jan_days)))

    exp_feb_turnovers = [200 * (500 + i) for i in range(len(feb_days))]
    exp_feb_adv = round(statistics.median(exp_feb_turnovers) / 1e7, 4)
    assert out["2024-02"]["ndays"] == len(feb_days) == 21
    assert out["2024-02"]["adv_cr"] == exp_feb_adv
    assert out["2024-02"]["med_px"] == 200.0

    # a month with literally no rows must be absent, not zeroed
    assert "2024-03" not in out
    assert set(out) == {"2024-01", "2024-02"}
    print("i6_liquidity synthetic self-check OK")

    # --- real table: build it, write it, sanity-check shape ---
    table = build()
    with open(OUT, "w") as f:
        json.dump(table, f)
    n_syms = len(table)
    n_with_2021 = sum(1 for v in table.values() if any(m.startswith("2021-") for m in v))
    assert n_syms == 210, n_syms
    assert 190 <= n_with_2021 <= 195, n_with_2021    # docs: 192/210 have the 2021 extension
    assert all(v["ndays"] <= 25 for months in table.values() for v in months.values())
    print(f"i6_liquidity real-table self-check OK: {n_syms} symbols, "
          f"{n_with_2021} with 2021-H2 months -> {OUT}")


if __name__ == "__main__":
    _self_check()
