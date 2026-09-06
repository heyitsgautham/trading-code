"""Shared daily panel for I16 Family A (cash-intraday cross-sectional
reversal) and Family B (overnight cross-sectional selection). See
docs/PREREG-I16.md -- this module builds data only, it runs no strategy and
computes no P&L.

One row per (sym, date), CA-adjusted throughout (mandatory -- an unadjusted
split once produced a fake -90% trade on NESTLEIND, see docs/DATA-INVENTORY).

COLUMN SEMANTICS -- all point-in-time unless noted:

  sym, date              date is the session's calendar date (midnight-
                          normalised internally, cast to a plain
                          datetime.date on the saved parquet).
  prev_close              last 1m bar close of the PREVIOUS session, same
                          CA-adjusted series.
  open_0915                open of the session's FIRST bar (not necessarily
                          literally 09:15 -- see "irregular sessions" below).
  px_1115/1215/1515        open of the first 1m bar at OR AFTER that clock
                          time, same day. NaN if no such bar exists that day.
                          This is the price knowable AT that clock time --
                          never a bar's close, never a later bar.
  ts_1115/1215/1515        the actual timestamp of that bar, so a reader can
                          verify no look-ahead independently.
  vol_1115/1215/1515       cumulative volume from the session's first bar up
                          to (NOT including) that bar. 0.0 if the found bar
                          IS the session's first bar; NaN iff the price is
                          NaN (bar doesn't exist).
  next_open                open of the first bar of the NEXT session. NaN on
                          the last day on file for that symbol.
  day_high/low/close/vol   full-session aggregates.
  n_bars                   1m bar count that day -- sanity / half-day flag.
  atr14, atr_pct, hi20     computed from data strictly BEFORE day D (i.e.
                          "through D-1"), off the panel's OWN daily
                          high/low/close (not a second, differently-sourced
                          series).
  beta60                   OLS beta of log(close/close_prev) vs NIFTY's,
                          over the 60 trading days ending D-1, winsorised to
                          [0.3, 2.5], held CONSTANT within a calendar month
                          (re-estimated from data through the last session
                          of the PRIOR month only -- cheap and unambiguously
                          PIT: a day inside month M never touches month M).
  deliv_per                 *** NOT LAGGED HERE ***. This is SERIES=='EQ'
                          DELIV_PER for day D's OWN date, from
                          data/sec_bhavdata/{D}.csv.gz. NSE only publishes
                          this after D's close, so a strategy deciding
                          intraday or at 15:15 on day D cannot see it --
                          any consumer selecting on day D must call
                          `.shift(1)` (or similar) itself. Stored un-lagged
                          so the panel stays a neutral, reusable source of
                          truth rather than baking one strategy's lag
                          convention into the data layer.
  deliv_pct60               the symbol's own trailing-60-session percentile
                          rank of deliv_per, INCLUSIVE of day D (consumers
                          lag this too, same reasoning as deliv_per).
  pit_rank                   `i6_costs.pit_ranks()` liquidity rank for
                          (sym, date's year). NaN if the symbol has no rank
                          that year (thin/absent prior-year history).
  banned                     symbol was in data/fo_secban/{D}.csv that day.

NIFTY companion (data/nifty_panel.parquet): same timestamp columns, built
from data/idx_1m/NIFTY.parquet via the identical session-aggregation code
path as the equity panel (sym='NIFTY').

Usage:
    python3.11 i16_panel.py            # build (skip if cache is fresh)
    python3.11 i16_panel.py --force    # rebuild regardless of cache
    python3.11 i16_panel.py --demo     # self-check only (no data touched
                                        # if a fresh panel is already on disk)
"""
import argparse
import sys
from datetime import time as dtime
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from engine.data import DATA_DIR, fo_secban_day, load_1m, sec_bhavdata_day, universe  # noqa: E402
from i6_costs import pit_ranks  # noqa: E402
from smc_core import atr as wilder_atr  # noqa: E402  -- reuse, don't reimplement Wilder ATR

EQ_OUT = DATA_DIR.parent / "eq_panel.parquet"
NIFTY_OUT = DATA_DIR.parent / "nifty_panel.parquet"
CA_PATH = DATA_DIR.parent / "ca_factors.csv"

TARGETS = {"1115": 11 * 60 + 15, "1215": 12 * 60 + 15, "1515": 15 * 60 + 15}

EQ_COLUMNS = [
    "sym", "date", "prev_close", "open_0915",
    "px_1115", "px_1215", "px_1515",
    "ts_1115", "ts_1215", "ts_1515",
    "next_open", "vol_1115", "vol_1215", "vol_1515",
    "day_high", "day_low", "day_close", "day_vol", "n_bars",
    "atr14", "atr_pct", "hi20", "beta60",
    "deliv_per", "deliv_pct60", "pit_rank", "banned",
]
NIFTY_COLUMNS = [
    "sym", "date", "prev_close", "open_0915",
    "px_1115", "px_1215", "px_1515",
    "ts_1115", "ts_1215", "ts_1515",
    "next_open", "day_close",
]


# --------------------------------------------------------------- sessions --
def _session_frame(df):
    """One row per calendar date from 1m bars of ONE symbol (or index).

    df: columns datetime/open/high/low/close/volume, already sorted
    ascending (load_1m's contract). Returns date/open_0915/day_*/n_bars/
    px_*/ts_*/vol_*/prev_close/next_open. `date` is a midnight-normalised
    Timestamp (cast to plain date only at final panel assembly, so
    intermediate joins against other Timestamp-indexed series stay easy).

    ponytail: a date's "session" is whatever contiguous block of bars the
    source data has for that calendar date -- including the rare genuine
    (non-glitch) Muhurat evening sessions (e.g. 2023-11-12, ~18:15-19:35).
    Only the one documented glitch date (2024-11-01) is filtered upstream by
    load_1m(muhurat_filter=True). An evening-only date still produces
    correct, non-look-ahead px_*/ts_* values by the same logic (the first
    bar at/after 11:15 that day IS the evening bar, since nothing earlier
    exists) -- it's just semantically unusual, not a bug. n_bars stays low
    on those dates so it doesn't trip the px_1515-NaN/n_bars>300 flag.
    """
    dt = df["datetime"]
    day = dt.dt.normalize()
    day_id = (day != day.shift()).cumsum().to_numpy() - 1
    n_days = int(day_id[-1]) + 1

    o = df["open"].to_numpy(float)
    h = df["high"].to_numpy(float)
    l = df["low"].to_numpy(float)
    c = df["close"].to_numpy(float)
    v = df["volume"].to_numpy(float)
    mod = (dt.dt.hour * 60 + dt.dt.minute).to_numpy()
    ts_all = dt.to_numpy()

    day_first = np.full(n_days, -1, dtype=int)
    day_last = np.full(n_days, -1, dtype=int)
    for i, d in enumerate(day_id):
        if day_first[d] < 0:
            day_first[d] = i
        day_last[d] = i

    dates_unique = pd.unique(day)   # ascending: `day` is monotonic non-decreasing

    rows = []
    for d in range(n_days):
        i0, i1 = day_first[d], day_last[d]
        rec = {
            "date": dates_unique[d],
            "open_0915": o[i0],
            "day_high": float(h[i0:i1 + 1].max()),
            "day_low": float(l[i0:i1 + 1].min()),
            "day_close": c[i1],
            "day_vol": float(v[i0:i1 + 1].sum()),
            "n_bars": i1 - i0 + 1,
        }
        seg_mod = mod[i0:i1 + 1]
        seg_vol = v[i0:i1 + 1]
        for tag, tmin in TARGETS.items():
            k = int(np.searchsorted(seg_mod, tmin, side="left"))
            if k < len(seg_mod):
                rec[f"px_{tag}"] = o[i0 + k]
                rec[f"ts_{tag}"] = ts_all[i0 + k]
                rec[f"vol_{tag}"] = float(seg_vol[:k].sum())
            else:
                rec[f"px_{tag}"] = np.nan
                rec[f"ts_{tag}"] = pd.NaT
                rec[f"vol_{tag}"] = np.nan
        rows.append(rec)

    out = pd.DataFrame(rows)
    out["prev_close"] = out["day_close"].shift(1)
    out["next_open"] = out["open_0915"].shift(-1)
    return out


def _nifty_companion():
    df = pd.read_parquet(DATA_DIR.parent / "idx_1m" / "NIFTY.parquet")
    ts = pd.to_datetime(df["timestamp"], unit="s") + pd.Timedelta(hours=5, minutes=30)
    frame = pd.DataFrame({
        "datetime": ts, "open": df["open"], "high": df["high"],
        "low": df["low"], "close": df["close"], "volume": df["volume"].fillna(0.0),
    }).sort_values("datetime").reset_index(drop=True)
    sess = _session_frame(frame)
    sess.insert(0, "sym", "NIFTY")
    return sess[NIFTY_COLUMNS]


# --------------------------------------------------------------- features --
def _monthly_beta(dates, close, nifty_close, window=60, lo=0.3, hi=2.5):
    """Beta of the symbol's daily log returns vs NIFTY's, held constant
    within a calendar month, estimated from the 60 trading days ending the
    last session of the PRIOR month (never touches the target month).

    `dates`/`close`: the symbol's own day_close series (Timestamp-indexed
    order). `nifty_close`: NIFTY's day_close, Series indexed by date
    Timestamp. Returns a Series aligned to `dates`, NaN until 60 matched
    prior observations exist.

    ponytail: the 60-day window is the intersection of the symbol's trading
    dates with NIFTY's (an inner join on date) -- the one plausible
    convention here since e_i's own formula pairs stock and NIFTY returns on
    the same date. A symbol trading on a day NIFTY has no bar for (should
    not happen in this archive) would silently lose that one observation
    from the window rather than erroring.
    """
    s = pd.Series(np.asarray(close, dtype=float), index=pd.DatetimeIndex(dates))
    ret = np.log(s / s.shift(1))
    nret = np.log(nifty_close / nifty_close.shift(1))
    joined = pd.DataFrame({"sym": ret, "nifty": nret.reindex(ret.index)}).dropna()

    out = pd.Series(np.nan, index=s.index)
    months = pd.PeriodIndex(s.index, freq="M")
    for mo in months.unique():
        month_start = mo.start_time
        prior = joined[joined.index < month_start]
        if len(prior) < window:
            continue
        win = prior.iloc[-window:]
        x, y = win["nifty"].to_numpy(), win["sym"].to_numpy()
        vx = np.var(x, ddof=1)
        if vx == 0:
            continue
        b = float(np.clip(np.cov(x, y, ddof=1)[0, 1] / vx, lo, hi))
        out[np.asarray(months == mo)] = b
    return out


def _attach_deliv_and_ban(panel):
    """Merge deliv_per (own-date, unlagged) and the fo_secban flag.

    ponytail: SYMBOL is matched literally against `sym` per date. Renamed
    tickers (ETERNAL ex-ZOMATO, UNITDSPR ex-MCDOWELL-N, MOTHERSON,
    SHRIRAMFIN, LTF, LTM -- DATA-INVENTORY §3) are NOT reconciled across the
    rename, so deliv_per/deliv_pct60 will show as NaN for those symbols'
    pre-rename window. This is exactly PREREG-I16 §9's named risk ("a silent
    join failure would show as missing data") -- the coverage report below
    is the intended detector, not a fix.
    """
    dates = sorted(panel["date"].unique())
    deliv_frames = []
    ban_sets = {}
    for d in dates:
        pd_date = pd.Timestamp(d).date()
        day = sec_bhavdata_day(pd_date)
        if day is not None:
            day = day.copy()
            day["SYMBOL"] = day["SYMBOL"].str.strip()
            day["SERIES"] = day["SERIES"].str.strip()
            eq = (day[day["SERIES"] == "EQ"][["SYMBOL", "DELIV_PER"]]
                  .drop_duplicates("SYMBOL"))
            eq["DELIV_PER"] = pd.to_numeric(eq["DELIV_PER"], errors="coerce")
            eq["date"] = d
            deliv_frames.append(eq.rename(columns={"SYMBOL": "sym", "DELIV_PER": "deliv_per"}))
        ban_sets[d] = fo_secban_day(pd_date)

    deliv = (pd.concat(deliv_frames, ignore_index=True) if deliv_frames
             else pd.DataFrame(columns=["sym", "date", "deliv_per"]))
    panel = panel.merge(deliv, on=["sym", "date"], how="left")
    panel["banned"] = [sym in ban_sets.get(d, ()) for sym, d in zip(panel["sym"], panel["date"])]
    return panel


def _attach_pit_rank(panel):
    ranks = pit_ranks()
    recs = [{"year": yr, "sym": s, "pit_rank": r} for yr, m in ranks.items() for s, r in m.items()]
    rdf = pd.DataFrame(recs)
    panel = panel.copy()
    panel["_year"] = panel["date"].dt.year.astype(str)
    panel = panel.merge(rdf, left_on=["_year", "sym"], right_on=["year", "sym"], how="left")
    return panel.drop(columns=["_year", "year"])


# ------------------------------------------------------------------ build --
def _newest_1m_mtime():
    return max(f.stat().st_mtime for f in DATA_DIR.glob("*.csv.gz"))


def build(force=False):
    """Build (or load the cached) equity + NIFTY panels.

    ponytail: cache freshness only checks data/1m/*.csv.gz mtimes (the
    literal spec). A refresh of sec_bhavdata/fo_secban/ca_factors/idx_1m
    alone will NOT invalidate the cache -- rerun with --force after
    refreshing those sources.
    """
    if EQ_OUT.exists() and NIFTY_OUT.exists() and not force:
        newest = _newest_1m_mtime()
        if EQ_OUT.stat().st_mtime >= newest:
            print(f"cache fresh ({EQ_OUT.name}), skipping rebuild (--force to override)")
            return pd.read_parquet(EQ_OUT), pd.read_parquet(NIFTY_OUT)

    print("building NIFTY companion ...")
    nifty_sess = _nifty_companion()
    nifty_close = nifty_sess.set_index("date")["day_close"]

    syms = universe("all210")
    print(f"building equity panel for {len(syms)} symbols ...")
    frames = []
    for n, sym in enumerate(syms, 1):
        raw = load_1m(sym, ca_adjust=True, muhurat_filter=True)
        if raw.empty:
            print(f"  ! {sym}: empty 1m file, skipped")
            continue
        sess = _session_frame(raw)
        sess.insert(0, "sym", sym)

        h = sess["day_high"].to_numpy(float)
        l = sess["day_low"].to_numpy(float)
        c = sess["day_close"].to_numpy(float)
        atr_raw = wilder_atr(h, l, c, 14)                    # atr_raw[i] uses TR through day i
        sess["atr14"] = pd.Series(atr_raw).shift(1).to_numpy()  # -> "through D-1" at row D
        sess["atr_pct"] = sess["atr14"] / sess["prev_close"]
        sess["hi20"] = sess["day_high"].rolling(20, min_periods=20).max().shift(1)
        sess["beta60"] = _monthly_beta(sess["date"], sess["day_close"], nifty_close).to_numpy()

        frames.append(sess)
        if n % 50 == 0:
            print(f"  ... {n}/{len(syms)}")

    panel = pd.concat(frames, ignore_index=True)
    print(f"attaching deliv_per / fo_secban ban flag across {panel['date'].nunique()} dates ...")
    panel = _attach_deliv_and_ban(panel)
    panel = _attach_pit_rank(panel)

    panel = panel.sort_values(["sym", "date"]).reset_index(drop=True)
    panel["deliv_pct60"] = panel.groupby("sym")["deliv_per"].transform(
        lambda s: s.rolling(60, min_periods=60).rank(pct=True))

    panel["date"] = panel["date"].dt.date
    panel = panel[EQ_COLUMNS]
    panel.to_parquet(EQ_OUT, index=False)

    nifty_out = nifty_sess.copy()
    nifty_out["date"] = nifty_out["date"].dt.date
    nifty_out = nifty_out[NIFTY_COLUMNS]
    nifty_out.to_parquet(NIFTY_OUT, index=False)

    print(f"wrote {EQ_OUT} ({len(panel)} rows) and {NIFTY_OUT} ({len(nifty_out)} rows)")
    _coverage_report(panel)
    return panel, nifty_out


# -------------------------------------------------------------- reporting --
def _coverage_report(panel):
    print("\n=== coverage report ===")
    print(f"rows: {len(panel)}")
    print(f"date range: {panel['date'].min()} .. {panel['date'].max()}")
    print(f"symbols: {panel['sym'].nunique()}")
    print("\nNaN counts per column:")
    for col in panel.columns:
        n = int(panel[col].isna().sum())
        if n:
            print(f"  {col:12s} {n:7d}  ({100 * n / len(panel):5.2f}%)")
    n_ok_cols = sum(1 for col in panel.columns if panel[col].isna().sum() == 0)
    print(f"  ({n_ok_cols}/{len(panel.columns)} columns have zero NaN)")

    bad = panel[panel["px_1515"].isna() & (panel["n_bars"] > 300)]
    if len(bad):
        print(f"\n!!! {len(bad)} rows: px_1515 NaN but n_bars>300 (should be 0) !!!")
        print(bad[["sym", "date", "n_bars"]].head(20).to_string(index=False))
    else:
        print("\npx_1515 NaN with n_bars>300: 0 rows (expected)")

    top_deliv_nan = (panel.groupby("sym")["deliv_per"].apply(lambda s: s.isna().sum())
                      .sort_values(ascending=False).head(8))
    top_deliv_nan = top_deliv_nan[top_deliv_nan > 0]
    if len(top_deliv_nan):
        print("\ntop symbols by deliv_per NaN count (rename-join risk, PREREG-I16 §9):")
        for sym, n in top_deliv_nan.items():
            print(f"  {sym:14s} {n:5d}")


# -------------------------------------------------------------- self-check --
def _selfcheck(panel):
    ok = []

    sym = "RELIANCE" if (panel["sym"] == "RELIANCE").any() else panel["sym"].iloc[0]
    sp = panel[panel["sym"] == sym].sort_values("date").reset_index(drop=True)
    i = len(sp) // 2

    # (a) prev_close on day D == day_close on the prior session
    assert sp.loc[i, "prev_close"] == sp.loc[i - 1, "day_close"], "prev_close mismatch"
    ok.append("(a) prev_close == prior day_close")

    # (b) ts_1515 in [15:15, 15:25) for a normal (n_bars>300) sample
    normal = sp[sp["n_bars"] > 300].dropna(subset=["ts_1515"])
    t0, t1 = dtime(15, 15), dtime(15, 25)
    times = pd.to_datetime(normal["ts_1515"])
    bad = normal[~times.apply(lambda ts: t0 <= ts.time() < t1)]
    assert len(bad) == 0, f"{len(bad)} normal-session rows with ts_1515 outside [15:15,15:25)"
    ok.append(f"(b) ts_1515 in [15:15,15:25) for {len(normal)} normal-session rows")

    # (c) next_open on day D == open_0915 on the next session
    assert sp.loc[i, "next_open"] == sp.loc[i + 1, "open_0915"], "next_open mismatch"
    ok.append("(c) next_open == next day open_0915")

    # (d) a known CA event shows a continuous (non-jumping) prev_close -> open_0915
    ca = pd.read_csv(CA_PATH, parse_dates=["date"])
    verified = ca[ca["status"].str.startswith("verified")]
    row = verified.iloc[0]
    sym2, ev_date, factor = row["symbol"], row["date"].date(), row["factor"]
    sp2 = panel[panel["sym"] == sym2].sort_values("date")
    cand = sp2[sp2["date"] >= ev_date]
    assert len(cand) > 0, f"no panel rows for {sym2} on/after {ev_date}"
    r0 = cand.iloc[0]
    ratio = r0["open_0915"] / r0["prev_close"]
    assert 0.7 < ratio < 1.4, (
        f"CA jump not adjusted: {sym2} {r0['date']} ratio={ratio:.3f} (raw factor was {factor})")
    ok.append(f"(d) {sym2} {ev_date} (factor {factor}) prev_close->open_0915 ratio={ratio:.3f}, continuous")

    print("\n=== self-check ===")
    for line in ok:
        print(f"  PASS {line}")
    print("all self-checks passed")


def demo():
    if EQ_OUT.exists() and NIFTY_OUT.exists():
        panel = pd.read_parquet(EQ_OUT)
    else:
        panel, _ = build()
    _selfcheck(panel)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--force", action="store_true")
    p.add_argument("--demo", action="store_true")
    a = p.parse_args()
    if a.demo:
        demo()
    else:
        panel, nifty_out = build(force=a.force)
        _selfcheck(panel)
