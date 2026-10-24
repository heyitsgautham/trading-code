"""Data layer: 1m loader (CA adjust / Muhurat filter / parquet cache),
resample, universe resolution, OOS lockout.

load_1m(defaults) / resample are EXACT ports of backtest.py (parity-critical —
do not "improve"). session_filter=True adds the 09:15-15:25 keep filter the
st_* scripts used.

Index spot fallback (opt-in by data presence, 2026-08-24): if a symbol has no
data/1m/<SYM>.csv.gz but data/idx_1m/<SYM>.parquet exists (DATA-INVENTORY §7,
NIFTY/BANKNIFTY/FINNIFTY/INDIAVIX), load_1m serves it on the SAME normalized
frame as stocks: epoch-seconds UTC -> naive IST via +19800 (identical to the
dhan options loader), sorted. Indices have no CA events; muhurat/cache flags
behave exactly as for stocks.

Phase-2 loader hardening (all opt-in flags; runner defaults them ON for new
configs, parity configs pin them off):
  cache=True          parquet mirror of the gz (22x faster read, benchmarked
                      2026-07-11: 1.10s -> 0.05s per symbol). gz stays the
                      source of truth; cache invalidated on gz mtime.
  muhurat_filter=True drop 2024-11-01 (Muhurat glitch: 34 symbols with one
                      bogus candle each — DATA-INVENTORY §1)
  ca_adjust=True      corporate-action adjustment from ca_factors.csv:
                      prices before each event date divided by the cumulative
                      product of that symbol's later factors; volume
                      multiplied by the same (share count scales inversely,
                      keeps rupee turnover + volume-ratio signals continuous).
                      market_event rows (factor 1.0) are never applied.
"""

import json
import os
import sys
from collections import OrderedDict
from datetime import date as ddate
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent.parent  # backtest/
DATA_DIR = HERE / "data" / "1m"
CACHE_DIR = HERE / "data" / "cache_1m"  # [not in git] re-derivable
CA_PATH = HERE / "data" / "ca_factors.csv"
RESULTS_DIR = HERE / "results"
RUNS_DIR = RESULTS_DIR / "runs"
LIQUID_UNIVERSE = RESULTS_DIR / "liquid_universe.json"

SEC_BHAVDATA_DIR = HERE / "data" / "sec_bhavdata"  # [not in git] re-derivable
FO_SECBAN_DIR = HERE / "data" / "fo_secban"  # [not in git] re-derivable
IND_CLOSE_DIR = HERE / "data" / "ind_close"  # [not in git] re-derivable

IDX_DIR = HERE / "data" / "idx_1m"  # [not in git] index spot 1m
IST_OFFSET = 19800  # epoch s UTC -> naive IST (same convention as options)

MUHURAT_GLITCH_DATE = ddate(2024, 11, 1)

# alert-system indicators importable for signal fns (backtest-live parity)
sys.path.insert(0, str(HERE.parent / "alert-system"))

_ca_table = None


def ca_events(sym):
    """[(Timestamp date, factor)] for a symbol, ascending; adjustable only."""
    global _ca_table
    if _ca_table is None:
        t = pd.read_csv(CA_PATH, parse_dates=["date"])
        _ca_table = t[(t["status"] != "market_event") & (t["factor"] != 1.0)]
    rows = _ca_table[_ca_table["symbol"] == sym].sort_values("date")
    return list(zip(rows["date"], rows["factor"]))


def _load_idx(sym):
    """idx_1m parquet -> the exact frame shape load_1m returns for stocks:
    naive IST `datetime` + open/high/low/close/volume, sorted. The source is
    already parquet, so the cache layer does not apply."""
    df = pd.read_parquet(IDX_DIR / f"{sym}.parquet")
    df["datetime"] = pd.to_datetime(df["timestamp"] + IST_OFFSET, unit="s")
    df = df[["datetime", "open", "high", "low", "close", "volume"]]
    return df.sort_values("datetime").reset_index(drop=True)


def _load_raw(sym, cache):
    gz = DATA_DIR / f"{sym}.csv.gz"
    if gz.exists():
        if cache:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            pq = CACHE_DIR / f"{sym}.parquet"
            if pq.exists() and pq.stat().st_mtime >= gz.stat().st_mtime:
                return pd.read_parquet(pq)
            df = (
                pd.read_csv(gz, parse_dates=["datetime"])
                .sort_values("datetime")
                .reset_index(drop=True)
            )
            tmp = pq.with_suffix(f".tmp{os.getpid()}")  # atomic publish — concurrent
            df.to_parquet(tmp)  # runs must never read a
            os.replace(tmp, pq)  # half-written cache file
            return df
        return (
            pd.read_csv(gz, parse_dates=["datetime"]).sort_values("datetime").reset_index(drop=True)
        )
    if (IDX_DIR / f"{sym}.parquet").exists():  # index spot fallback
        return _load_idx(sym)
    raise FileNotFoundError(f"no 1m data for {sym} (neither data/1m nor idx_1m)")


def load_1m(sym, ca_adjust=False, muhurat_filter=False, cache=True):
    df = _load_raw(sym, cache)
    if muhurat_filter:
        df = df[df["datetime"].dt.date != MUHURAT_GLITCH_DATE].reset_index(drop=True)
    if ca_adjust:
        events = ca_events(sym)
        if events:
            df = df.copy()
            divisor = pd.Series(1.0, index=df.index)
            for d, f in events:  # rows strictly before the ex-date
                divisor[df["datetime"] < d] *= f
            for c in ("open", "high", "low", "close"):
                df[c] = df[c] / divisor
            df["volume"] = df["volume"] * divisor
    return df


def resample(df, minutes, session_filter=False):
    """Same aggregation the live scanner uses (label/closed = left)."""
    g = df.set_index("datetime").resample(f"{minutes}min", label="left", closed="left")
    out = (
        pd.DataFrame(
            {
                "open": g["open"].first(),
                "high": g["high"].max(),
                "low": g["low"].min(),
                "close": g["close"].last(),
                "volume": g["volume"].sum(),
            }
        )
        .dropna(subset=["close"])
        .reset_index()
    )
    if session_filter:
        t = out["datetime"].dt.time
        keep = (t >= pd.Timestamp("09:15").time()) & (t <= pd.Timestamp("15:25").time())
        out = out[keep].reset_index(drop=True)
    return out


def universe(spec):
    """all210 | liquid50 | liquidN | explicit list -> symbol list."""
    if isinstance(spec, list):
        return spec
    if spec == "all210":
        return sorted(f.name[:-7] for f in DATA_DIR.glob("*.csv.gz"))
    if spec.startswith("liquid"):
        n = int(spec[6:] or 50)
        return json.load(open(LIQUID_UNIVERSE))[:n]
    raise ValueError(f"unknown universe: {spec}")


def oos_lockout(cfg):
    """House rule 2: purpose=tune physically cannot read OOS data.

    Returns (date_from, date_to) the loader is allowed to serve.
    Raises if a tune run explicitly asks for data at/after the OOS start.
    """
    date_from = cfg.get("date_from") or None
    date_to = cfg.get("date_to") or None
    if cfg.get("purpose", "research") != "tune":
        return date_from, date_to
    oos_start = str(cfg["window"]["oos"][0])
    if date_to and str(date_to) > oos_start:
        raise ValueError(
            f"purpose=tune but date_to={date_to} reaches into OOS "
            f"(starts {oos_start}) — tuning on the holdout is forbidden"
        )
    return date_from, (date_to or oos_start)


# ---------------- day-partitioned cash-market data (DATA-INVENTORY §11-13) --
# Same access pattern as engine/options.py::bhav_day -- one file per date,
# small LRU-ish cache. None on holiday/missing (see each dataset's known
# holes in docs/DATA-INVENTORY.md).
_day_caches: dict[str, OrderedDict] = {}


def _day_frame(dir_, ext, date, read_kw=None):
    key = (str(dir_), str(date))
    cache = _day_caches.setdefault(str(dir_), OrderedDict())
    if key in cache:
        cache.move_to_end(key)
        return cache[key]
    f = dir_ / (str(date).replace("-", "") + ext)
    df = pd.read_csv(f, **(read_kw or {})) if f.exists() else None
    cache[key] = df
    if len(cache) > 40:
        cache.popitem(last=False)
    return df


def sec_bhavdata_day(date):
    """Cash-market bhavcopy + delivery% for all symbols on `date`, or None."""
    return _day_frame(SEC_BHAVDATA_DIR, ".csv.gz", date)


def fo_secban_day(date):
    """Set of symbols in F&O ban on `date` (empty set if NIL/missing)."""
    f = FO_SECBAN_DIR / (str(date).replace("-", "") + ".csv")
    if not f.exists():
        return set()
    lines = f.read_text().strip().splitlines()[1:]  # drop "...Trade Date...:" line
    return {ln.split(",")[-1].strip() for ln in lines if ln.strip()}


def ind_close_day(date):
    """All-indices daily close frame for `date`, or None."""
    return _day_frame(IND_CLOSE_DIR, ".csv.gz", date)
