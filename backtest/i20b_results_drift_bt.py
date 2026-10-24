#!/usr/bin/env python3
"""I20-b: Results-announcement drift / PEAD-lite (LONG, stock futures).

Hypothesis: after a quarterly/annual RESULTS announcement and its initial
reaction day R (first symbol session strictly after the announcement ts),
the move CONTINUES: long R+1 open, exit at open h sessions later. Time exits
only (house winners' profile). Overnight holds, futures vehicle.

Results detection: desc OR attchmntText matches
  (?i)(financial result|audited financial|limited review|quarterly result|q[1-4] results?)
Announcement ts parsed from an_dt (%d-%b-%Y %H:%M:%S IST).
Signal = R's CLOSE (fully closed bar); filter: R close-to-close ret >= theta.

IS-ONLY SWEEP (entry < 2025-01-01, hard assert). OOS untouched.
Grid (pre-declared):
  theta in {0.00, 0.02, 0.04} : reaction-day close-to-close return >= theta
  hold h in {2, 4, 8}         : exit at open of session R+1+h
Universe: PIT-160 (prior-calendar-year median daily traded qty from dper parquet).
Costs: futures_rt (post-STT-hike) + 3bp/side slippage. Notional Rs 1L.
Template: i20a_delivery_bt.py (same loader/daily/PIT/accounting conventions).
"""
import gzip
import json
import re
import sys
from collections import Counter
from datetime import datetime
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "alert-system"))

from engine.costs import ROUTES
from engine.data import RESULTS_DIR, load_1m, universe

FUTURES_RT = ROUTES["futures"]["fn"]
NOTIONAL = 100_000
SLIP = 0.0003                      # 3bp/side, adverse both legs
ANN_DIR = HERE / "data" / "announcements"
DPER_CACHE = HERE / "data" / "cache_1m" / "i20a_dper_panel.parquet"
SEC_DIR = HERE / "data" / "sec_bhavdata"
OOS_START = pd.Timestamp("2025-01-01")
PIT_N = 160
SESSION_START = pd.Timedelta(hours=9, minutes=15)

RESULTS_RX = re.compile(
    r"(?i)(financial result|audited financial|limited review|quarterly result|q[1-4] results?)")

THETAS = [0.00, 0.02, 0.04]
HOLDS = [2, 4, 8]
ARMS = [(t, h) for t in THETAS for h in HOLDS]


def parse_an_dt(s):
    s = str(s).strip()
    for fmt in ("%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M"):
        try:
            return pd.Timestamp(datetime.strptime(s, fmt))
        except Exception:
            continue
    return None


def load_announcements():
    """symbol -> sorted list of distinct announcement Timestamps matching RX."""
    per_sym = {}
    bad_ts = 0
    raw_matches = 0
    files = sorted(ANN_DIR.glob("*.jsonl.gz"))
    for fp in files:
        with gzip.open(fp, "rt") as fh:
            for ln in fh:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    rec = json.loads(ln)
                except Exception:
                    continue
                desc = str(rec.get("desc") or "")
                txt = str(rec.get("attchmntText") or "")
                if not (RESULTS_RX.search(desc) or RESULTS_RX.search(txt)):
                    continue
                raw_matches += 1
                ts = parse_an_dt(rec.get("an_dt"))
                if ts is None:
                    bad_ts += 1
                    continue
                sym = str(rec.get("symbol") or "").strip().upper()
                if not sym:
                    continue
                per_sym.setdefault(sym, set()).add(ts)
    out = {s: sorted(tss) for s, tss in per_sym.items()}
    return out, raw_matches, bad_ts


def build_dper_panel():
    if DPER_CACHE.exists():
        return pd.read_parquet(DPER_CACHE)
    rows = []
    for fp in sorted(SEC_DIR.glob("*.csv.gz")):
        try:
            df = pd.read_csv(fp, usecols=["SYMBOL", "DATE1", "TTL_TRD_QNTY",
                                          "DELIV_QTY", "DELIV_PER", "CLOSE_PRICE"],
                             dtype={"SYMBOL": str})
        except Exception:
            continue
        df["date"] = pd.to_datetime(df["DATE1"].str.strip(), format="%d-%b-%Y")
        df["SYMBOL"] = df["SYMBOL"].str.strip()
        df["DELIV_PER"] = pd.to_numeric(df["DELIV_PER"], errors="coerce")
        df["TTL_TRD_QNTY"] = pd.to_numeric(df["TTL_TRD_QNTY"], errors="coerce")
        rows.append(df[["SYMBOL", "date", "TTL_TRD_QNTY", "DELIV_PER"]])
    panel = pd.concat(rows, ignore_index=True)
    panel.to_parquet(DPER_CACHE)
    return panel


def pit_universe(panel):
    """year -> top-N symbols by PRIOR calendar year median daily traded qty."""
    med = (panel.assign(year=panel["date"].dt.year)
                .groupby(["year", "SYMBOL"])["TTL_TRD_QNTY"].median()
                .reset_index())
    out = {}
    for y in range(2022, 2027):
        prev = med[med["year"] == y - 1]
        if prev.empty:
            continue
        out[y] = set(prev.nlargest(PIT_N, "TTL_TRD_QNTY")["SYMBOL"])
    return out


_PIT = {}


def _init_worker(pit):
    global _PIT
    _PIT = pit


def run_symbol(job):
    sym, ann_tss = job
    try:
        raw = load_1m(sym, ca_adjust=True, muhurat_filter=True, cache=True)
    except Exception:
        return [], {"missing_symbol": 1}
    if len(raw) < 5000:
        return [], {"short_history": 1}
    raw = raw.copy()
    raw["date"] = raw["datetime"].dt.normalize()
    g = raw.groupby("date", sort=True)
    daily = pd.DataFrame({
        "open": g["open"].first(), "high": g["high"].max(),
        "low": g["low"].min(), "close": g["close"].last(),
        "volume": g["volume"].sum(),
    }).reset_index()

    dates = daily["date"].to_numpy()
    opens = daily["open"].to_numpy(dtype=float)
    closes = daily["close"].to_numpy(dtype=float)
    sess_starts = (daily["date"] + SESSION_START).to_numpy()
    n_days = len(daily)

    diag = {"events": 0, "after_hours": 0, "no_room": 0, "not_pit": 0,
            "missing_symbol": 0, "short_history": 0, "oos_event": 0}
    ev_by_year = Counter()
    mkt = datetime.strptime("09:15", "%H:%M").time()
    mkt_close = datetime.strptime("15:30", "%H:%M").time()

    trades = []
    prev_iR = -1          # same-(symbol,R) dedup across duplicate filings
    for ts in ann_tss:
        iR = int(np.searchsorted(sess_starts, np.datetime64(ts), side="right"))
        if iR >= n_days or iR < 1 or iR + 1 >= n_days:
            diag["no_room"] += 1
            continue
        # HARD IS LOCKOUT (event level): entry session R+1 must lie in IS.
        # The dump legitimately contains 2025-26 announcements -> those events
        # are dropped here, never scored. The raise below stays as a tripwire
        # that must be unreachable.
        if pd.Timestamp(dates[iR + 1]) >= OOS_START:
            diag["oos_event"] += 1
            continue
        if iR == prev_iR:
            continue                      # duplicate filing -> same reaction day
        prev_iR = iR
        diag["events"] += 1
        ev_by_year[int(pd.Timestamp(dates[iR]).year)] += 1
        t = ts.time()
        if t < mkt or t >= mkt_close:
            diag["after_hours"] += 1
        ret_R = closes[iR] / closes[iR - 1] - 1.0 if closes[iR - 1] > 0 else np.nan
        for theta, h in ARMS:
            if not np.isfinite(ret_R) or ret_R < theta:
                continue
            j, x = iR + 1, iR + 1 + h     # entry next open, exit open h later
            if x >= n_days:
                continue
            e_dt = pd.Timestamp(dates[j])
            if e_dt >= OOS_START:   # unreachable tripwire — see event-level gate
                raise AssertionError(f"IS lockout violated: {sym} entry {e_dt}")
            yr = e_dt.year
            if sym not in _PIT.get(yr, set()):
                diag["not_pit"] += 1
                continue
            e_px = opens[j] * (1 + SLIP)
            x_px = opens[x] * (1 - SLIP)
            if not (e_px > 0) or not np.isfinite(e_px):
                continue
            qty = int(NOTIONAL // opens[j])
            if qty <= 0:
                continue
            bv, sv = qty * e_px, qty * x_px
            pnl = sv - bv - FUTURES_RT(bv, sv)
            trades.append({
                "arm": f"th{theta:.2f}_h{h}", "symbol": sym,
                "r_date": str(pd.Timestamp(dates[iR]).date()),
                "ret_R": round(float(ret_R), 6),
                "ann_ts": str(ts),
                "after_hours": bool(t < mkt or t >= mkt_close),
                "entry_date": str(e_dt.date()),
                "exit_date": str(pd.Timestamp(dates[x]).date()),
                "year": yr,
                "net_bps": 1e4 * pnl / (qty * opens[j]),
            })
    diag["ev_by_year"] = dict(ev_by_year)
    return trades, diag


def metrics_block(df, label):
    if df.empty:
        return {"label": label, "n": 0}
    bps = df["net_bps"].to_numpy()
    se = bps.std(ddof=1) / np.sqrt(len(bps)) if len(bps) > 1 else np.nan
    wins = bps[bps > 0]
    losses = bps[bps <= 0]
    pf = wins.sum() / abs(losses.sum()) if losses.sum() != 0 else float("inf")
    return {
        "label": label, "n": int(len(bps)),
        "mean_bps": round(float(bps.mean()), 2),
        "t": round(float(bps.mean() / se), 2) if se and se > 0 else None,
        "wr": round(float((bps > 0).mean()), 3),
        "pf": round(float(pf), 2),
        "by_year": {int(y): round(float(v["net_bps"].mean()), 2)
                    for y, v in df.groupby("year")},
        "drop_top10_bps": round(float(
            df[~df["symbol"].isin(
                df.groupby("symbol")["net_bps"].sum().nlargest(10).index)]
            ["net_bps"].mean()), 2),
    }


if __name__ == "__main__":
    print("scanning announcements ...", flush=True)
    ann, raw_matches, bad_ts = load_announcements()
    n_ev_files = len(list(ANN_DIR.glob("*.jsonl.gz")))
    print(f"announcement files={n_ev_files} regex_lines={raw_matches} "
          f"symbols_with_results={len(ann)} bad_ts={bad_ts}", flush=True)

    panel = build_dper_panel()
    pit = pit_universe(panel)
    print(f"dper panel rows={len(panel)} symbols={panel['SYMBOL'].nunique()} "
          f"pit_years={sorted(pit)}", flush=True)

    jobs = []
    for sym in universe("all210"):
        if sym in ann:
            jobs.append((sym, ann[sym]))
    covered = {s for s, _ in jobs}
    orphan_syms = sorted(set(ann) - covered)
    print(f"jobs={len(jobs)} ann_symbols_without_1m={len(orphan_syms)} "
          f"(e.g. {orphan_syms[:8]})", flush=True)

    all_trades = []
    tot = Counter()
    ev_year_tot = Counter()
    with Pool(min(8, __import__("os").cpu_count()), initializer=_init_worker,
              initargs=(pit,)) as pool:
        done = 0
        for tr, dg in pool.imap_unordered(run_symbol, jobs, chunksize=1):
            all_trades.extend(tr)
            for k in ("events", "after_hours", "no_room", "not_pit",
                      "missing_symbol", "short_history", "oos_event"):
                tot[k] += dg.get(k, 0)
            ev_year_tot.update(dg.get("ev_by_year", {}))
            done += 1
            if done % 50 == 0:
                print(f"  {done}/{len(jobs)} symbols, trades so far "
                      f"{len(all_trades)}", flush=True)

    tr = pd.DataFrame(all_trades)
    if not tr.empty:                       # final hard lockout check
        bad = tr[pd.to_datetime(tr["entry_date"]) >= OOS_START]
        if len(bad):
            raise AssertionError(f"IS lockout violated: {len(bad)} trades "
                                 f"enter at/after {OOS_START.date()}")
    tr.to_json(RESULTS_DIR / "i20b_results_drift_is_trades.json.gz",
               orient="records", compression="gzip")

    diagnostics = {
        "announcement_files": n_ev_files,
        "regex_matched_lines": raw_matches,
        "symbols_with_results": len(ann),
        "symbols_without_1m": len(orphan_syms),
        "bad_timestamps": bad_ts,
        "unique_events_sym_x_reaction_day": int(tot["events"]),
        "events_by_reaction_year": {str(k): v for k, v in sorted(ev_year_tot.items())},
        "after_hours_share": round(tot["after_hours"] / tot["events"], 3)
                             if tot["events"] else None,
        "skipped_no_future_session_or_no_prior_close": int(tot["no_room"]),
        "events_skipped_oos_entry": int(tot["oos_event"]),
        "entries_skipped_not_pit": int(tot["not_pit"]),
        "symbols_missing_1m": int(tot["missing_symbol"]),
        "symbols_short_history": int(tot["short_history"]),
    }

    lines = ["# I20-b results-drift (PEAD-lite) IS sweep (2022-24, PIT-160, futures net)",
             "",
             f"diagnostics: unique events={tot['events']} "
             f"({', '.join(f'{y}:{c}' for y, c in sorted(ev_year_tot.items()))}), "
             f"after_hours={diagnostics['after_hours_share']}, "
             f"regex_lines={raw_matches}, bad_ts={bad_ts}",
             "",
             "| arm | n | mean_bps | t | WR | PF | 2022 | 2023 | 2024 | drop_top10 |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    blocks = {}
    for arm in [f"th{t:.2f}_h{h}" for t, h in ARMS]:
        gdf = tr[tr["arm"] == arm] if not tr.empty else tr
        m = metrics_block(gdf, arm)
        blocks[arm] = m
        by = m.get("by_year", {})
        lines.append(
            f"| {arm} | {m['n']} | {m['mean_bps']} | {m['t']} | {m['wr']} | "
            f"{m['pf']} | {by.get(2022, '-')} | {by.get(2023, '-')} | "
            f"{by.get(2024, '-')} | {m['drop_top10_bps']} |")
    out_md = "\n".join(lines)
    (RESULTS_DIR / "i20b_results_drift_is.md").write_text(out_md)
    with open(RESULTS_DIR / "i20b_results_drift_is.json", "w") as fh:
        json.dump({"arms": blocks, "diagnostics": diagnostics}, fh, indent=1)
    print(out_md)
    print("\ndiagnostics:", json.dumps(diagnostics, indent=1))
