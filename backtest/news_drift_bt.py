#!/usr/bin/env python3
"""News drift/decay study: do NSE filings move prices at retail-observable latency?

Joins classified filings (news_classify.py output) to the 1m spot archive.
For each event: entry at first 1m bar open >= (announcement + lag); after-hours
announcements enter at next session open (all lags collapse -> lag labelled 0).
Horizons: +30m, EOD (15:15), next-day open, next-day close, +3-day close.

Signed return = long if direction=="up", short-perspective if "down" (measured,
not necessarily tradeable — house rule: shorts have never worked; down-news is
veto material). Costs: flat 9.5bps RT (mid of house 8-11bps intraday; ~= futures
route with 3bp slip for overnight horizons).

House rules applied: net-of-costs, IS 2022-24 / OOS 2025-26, liquid-50 flag,
CA-event windows dropped, 2024-11-01 Muhurat glitch dropped.

Usage: python3.11 news_drift_bt.py [--classified results/news_classified_rules.jsonl.gz]
Outputs: results/news_drift_trades.csv.gz, results/news_drift_report.json + stdout tables.
"""

import argparse
import gzip
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
RESULTS = BASE / "results"
DATA_1M = BASE / "data" / "1m"

NET_COST_BPS = 9.5
LAGS_MIN = [1, 5, 15, 30, 60]           # in-session entry lags
HORIZONS = ["h30", "eod", "t1_open", "t1_close", "t3_close"]
BURST_DEDUPE_MIN = 30                    # same symbol+class within this window = one event
IS_YEARS = {2022, 2023, 2024}
GLITCH_DATE = pd.Timestamp("2024-11-01")
SESSION_LAST_ENTRY = pd.Timedelta(hours=15, minutes=5)   # no intraday entries after 15:05
EOD_EXIT = pd.Timedelta(hours=15, minutes=15)


def load_events(path):
    rows = []
    with gzip.open(path, "rt") as f:
        for line in f:
            r = json.loads(line)
            if r["event_class"] in ("boilerplate",):
                continue
            ts = pd.Timestamp(datetime.strptime(r["an_dt"], "%d-%b-%Y %H:%M:%S"))
            rows.append((r["symbol"], ts, r["event_class"], r["direction"], r["materiality"]))
    ev = pd.DataFrame(rows, columns=["symbol", "ts", "event_class", "direction", "materiality"])
    ev = ev.sort_values(["symbol", "event_class", "ts"])
    # burst dedupe: keep first filing of a same-class burst
    gap = ev.groupby(["symbol", "event_class"])["ts"].diff()
    ev = ev[(gap.isna()) | (gap > pd.Timedelta(minutes=BURST_DEDUPE_MIN))]
    return ev.sort_values("ts").reset_index(drop=True)


def load_ca():
    ca = pd.read_csv(BASE / "data" / "ca_factors.csv", parse_dates=["date"])
    ca = ca[(ca["factor"] != 1.0) & (ca["status"] != "market_event")]
    out = defaultdict(list)
    for _, r in ca.iterrows():
        out[r["symbol"]].append(r["date"])
    return out


def simulate_symbol(sym, events, ca_dates):
    fp = DATA_1M / f"{sym}.csv.gz"
    if not fp.exists():
        return []
    df = pd.read_csv(fp, parse_dates=["datetime"])
    df = df[df["datetime"].dt.normalize() != GLITCH_DATE]
    df = df.sort_values("datetime").reset_index(drop=True)
    dts = df["datetime"].to_numpy()
    opens = df["open"].to_numpy()
    closes = df["close"].to_numpy()
    dates = df["datetime"].dt.normalize().to_numpy()
    udates = np.unique(dates)                      # this symbol's trading days
    day_start_idx = np.searchsorted(dates, udates, side="left")
    day_end_idx = np.searchsorted(dates, udates, side="right") - 1

    ca_arr = np.array(sorted(ca_dates), dtype="datetime64[ns]") if ca_dates else None
    trades = []

    for _, e in events.iterrows():
        ts = e["ts"]
        d0 = np.datetime64(ts.normalize())
        # is this an in-session announcement on a trading day?
        di = np.searchsorted(udates, d0)
        in_session = (
            di < len(udates) and udates[di] == d0
            and ts.time() >= pd.Timestamp("09:15").time()
            and ts - ts.normalize() <= SESSION_LAST_ENTRY
        )
        lags = LAGS_MIN if in_session else [0]
        for lag in lags:
            t_entry = np.datetime64(ts + pd.Timedelta(minutes=lag)) if in_session else None
            if in_session:
                i0 = np.searchsorted(dts, t_entry, side="left")
                if i0 >= len(dts) or dates[i0] != d0:      # lag pushed past session end
                    continue
                ses = np.searchsorted(udates, dates[i0])
            else:
                ses = np.searchsorted(udates, d0, side="right")  # next trading day
                if ses >= len(udates):
                    continue
                i0 = day_start_idx[ses]
            entry_px = opens[i0]
            entry_dt = dts[i0]
            ses_d = udates[ses]
            ses_last = day_end_idx[ses]
            # eod exit bar: last bar <= 15:15
            eod_i = np.searchsorted(dts, ses_d + np.timedelta64(int(EOD_EXIT.total_seconds()), "s"), side="right") - 1
            eod_i = min(max(eod_i, i0), ses_last)
            # +30m exit bar
            h30_i = np.searchsorted(dts, dts[i0] + np.timedelta64(30, "m"), side="right") - 1
            h30_i = min(max(h30_i, i0), ses_last)

            exits = {}
            if h30_i > i0:
                exits["h30"] = (closes[h30_i], dts[h30_i])
            if eod_i > i0:
                exits["eod"] = (closes[eod_i], dts[eod_i])
            if ses + 1 < len(udates):
                j = day_start_idx[ses + 1]
                exits["t1_open"] = (opens[j], dts[j])
                e1 = np.searchsorted(dts, udates[ses + 1] + np.timedelta64(int(EOD_EXIT.total_seconds()), "s"), side="right") - 1
                exits["t1_close"] = (closes[min(max(e1, j), day_end_idx[ses + 1])], dts[e1])
            if ses + 3 < len(udates):
                e3 = np.searchsorted(dts, udates[ses + 3] + np.timedelta64(int(EOD_EXIT.total_seconds()), "s"), side="right") - 1
                e3 = min(max(e3, day_start_idx[ses + 3]), day_end_idx[ses + 3])
                exits["t3_close"] = (closes[e3], dts[e3])

            for hz, (px, xdt) in exits.items():
                # CA event inside the trade window -> drop
                if ca_arr is not None:
                    lo, hi = np.datetime64(entry_dt), np.datetime64(xdt)
                    k = np.searchsorted(ca_arr, lo, side="right")
                    if k < len(ca_arr) and ca_arr[k] <= hi + np.timedelta64(1, "D"):
                        continue
                gross = (px / entry_px - 1.0) * 1e4    # bps
                trades.append({
                    "symbol": sym, "ts": ts, "event_class": e["event_class"],
                    "direction": e["direction"], "materiality": e["materiality"],
                    "in_session": in_session, "lag": lag, "horizon": hz,
                    "entry_dt": pd.Timestamp(entry_dt), "gross_bps": gross,
                })
    return trades


def agg(df):
    """Summary rows for a (already filtered) signed-trades frame."""
    if df.empty:
        return None
    g = df["signed_gross"]
    n = len(df)
    mean = g.mean()
    t = mean / (g.std(ddof=1) / np.sqrt(n)) if n > 2 and g.std(ddof=1) > 0 else 0.0
    return {
        "n": int(n), "gross_bps": round(float(mean), 2),
        "net_bps": round(float(mean - NET_COST_BPS), 2),
        "t": round(float(t), 2), "win%": round(float((g > 0).mean() * 100), 1),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--classified", default=str(RESULTS / "news_classified_rules.jsonl.gz"))
    ap.add_argument("--tag", default="", help="suffix for output filenames (e.g. _llm)")
    args = ap.parse_args()

    events = load_events(args.classified)
    print(f"events after dedupe: {len(events)} "
          f"({events['symbol'].nunique()} symbols, {events['ts'].min().date()} .. {events['ts'].max().date()})")
    ca = load_ca()
    # liquid_universe.json = all 210 ranked by futures turnover; liquid-50 = top 50
    liquid = set(json.loads((RESULTS / "liquid_universe.json").read_text())[:50])

    all_trades = []
    for i, (sym, ev_s) in enumerate(events.groupby("symbol")):
        all_trades += simulate_symbol(sym, ev_s, ca.get(sym, []))
        if (i + 1) % 50 == 0:
            print(f"  {i + 1} symbols simulated, {len(all_trades)} trade-rows")
    tr = pd.DataFrame(all_trades)
    tr["year"] = tr["ts"].dt.year
    tr["oos"] = ~tr["year"].isin(IS_YEARS)
    tr["liquid"] = tr["symbol"].isin(liquid)
    sign = tr["direction"].map({"up": 1.0, "down": -1.0})
    tr["signed_gross"] = tr["gross_bps"] * sign
    tr.to_csv(RESULTS / f"news_drift_trades{args.tag}.csv.gz", index=False, compression="gzip")
    print(f"trade-rows: {len(tr)} -> results/news_drift_trades{args.tag}.csv.gz")

    directional = tr[tr["direction"].isin(["up", "down"])]
    report = {"generated": datetime.now().isoformat()[:19], "cost_bps": NET_COST_BPS, "tables": {}}

    def table(name, frame, keys):
        rows = {}
        for key, grp in frame.groupby(keys):
            r = agg(grp)
            if r and r["n"] >= 30:
                rows[key if isinstance(key, str) else "|".join(map(str, key))] = r
        report["tables"][name] = rows
        return rows

    # 1. headline: class x horizon, directional, all lags pooled at lag<=5 or next-open
    fast = directional[(directional["lag"] <= 5)]
    print("\n=== signed drift by event_class x horizon (entry <=5min / next open) — ALL YEARS, net of 9.5bps ===")
    rows = table("class_horizon_fast", fast, ["event_class", "horizon"])
    for k in sorted(rows):
        r = rows[k]
        print(f"  {k:38s} n={r['n']:6d} gross={r['gross_bps']:7.1f} net={r['net_bps']:7.1f} t={r['t']:6.1f} win={r['win%']}%")

    # 2. decay curve: in-session events, t1_open horizon, by lag
    ins = directional[directional["in_session"]]
    print("\n=== decay curve: in-session events, exit next-day open, by entry lag (ALL YEARS) ===")
    rows = table("decay_by_lag", ins[ins["horizon"] == "t1_open"], ["lag"])
    for k in sorted(rows, key=lambda x: int(x)):
        r = rows[k]
        print(f"  lag {int(k):3d}m  n={r['n']:6d} gross={r['gross_bps']:7.1f} net={r['net_bps']:7.1f} t={r['t']:6.1f}")

    # 3. the acid tests: OOS + liquid, high materiality, per class (best horizon each)
    print("\n=== OOS 2025-26 (all names) — class x horizon, fast entry ===")
    table("class_horizon_fast_oos", fast[fast["oos"]], ["event_class", "horizon"])
    for k, r in sorted(report["tables"]["class_horizon_fast_oos"].items()):
        print(f"  {k:38s} n={r['n']:6d} gross={r['gross_bps']:7.1f} net={r['net_bps']:7.1f} t={r['t']:6.1f}")

    print("\n=== OOS + liquid-50 only ===")
    table("class_horizon_fast_oos_liquid", fast[fast["oos"] & fast["liquid"]], ["event_class", "horizon"])
    for k, r in sorted(report["tables"]["class_horizon_fast_oos_liquid"].items()):
        print(f"  {k:38s} n={r['n']:6d} gross={r['gross_bps']:7.1f} net={r['net_bps']:7.1f} t={r['t']:6.1f}")

    # 4. per-year robustness for anything promising (net>0, t>2 OOS)
    promising = [k for k, r in report["tables"]["class_horizon_fast_oos"].items()
                 if r["net_bps"] > 0 and r["t"] > 2]
    report["promising_oos"] = promising
    print("\n=== per-year net for OOS-promising cells ===")
    for cell in promising:
        ec, hz = cell.split("|")
        sub = fast[(fast["event_class"] == ec) & (fast["horizon"] == hz)]
        per_year = {int(y): agg(grp) for y, grp in sub.groupby("year") if agg(grp)}
        report["tables"].setdefault("per_year", {})[cell] = per_year
        line = " ".join(f"{y}:{r['net_bps']:+.1f}({r['n']})" for y, r in sorted(per_year.items()))
        print(f"  {cell:38s} {line}")

    # 5. after-hours vs in-session split, t1_open
    print("\n=== in-session vs after-hours (t1_open, all classes pooled, directional) ===")
    table("session_split", directional[directional["horizon"] == "t1_open"], ["in_session"])
    for k, r in report["tables"]["session_split"].items():
        print(f"  in_session={k:5s} n={r['n']:6d} gross={r['gross_bps']:7.1f} net={r['net_bps']:7.1f} t={r['t']:6.1f}")

    (RESULTS / f"news_drift_report{args.tag}.json").write_text(json.dumps(report, indent=1))
    print(f"\nreport -> results/news_drift_report{args.tag}.json")


if __name__ == "__main__":
    main()
