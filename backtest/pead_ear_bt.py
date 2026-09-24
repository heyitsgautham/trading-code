#!/usr/bin/env python3
"""PEAD: earnings-announcement-return (EAR) ranked drift, cross-sectional
long/short, stock futures (ksi-plans/pead.md, coordinator follow-up test).

The fundamentals-based surprise proxy in pead.md (actual EPS/PAT YoY growth
minus trailing-4Q average) is UNBUILDABLE from this repo's announcements
archive (see pead_surprise_bt.py: 0.0047% of results-tagged events carry a
labeled PAT/EPS figure in attchmntText, and those are self-selected
press-release headlines). This script tests the other consensus-free surprise
measure used throughout the PEAD literature (Fama-French, Chan/Jegadeesh/
Lakonishok): the earnings ANNOUNCEMENT return itself, abnormal vs the
equal-weight universe, as the surprise ranking variable. No analyst data
needed — only filing timestamps (already harvested) and price data (eq_panel).

Record check before building: I20-b fired on every matched results
announcement with NO ranking (rejected at IS: best arm +40.9bps t1.49, other
arms -32 to -175bps on drop-top-10). I20-c is a SHORT fade on dividend/
buyback/bonus announcement POPS (a different event family entirely, not
results, not cross-sectionally ranked, not the continuation direction).
I21-c is a calendar-free gap+volume event generator with no tie to filing
timestamps at all (also dead, RESEARCH-LOG §35d.2). None of the three test
EAR-ranked CONTINUATION on results-announcement events. This is genuinely
untested in this repo.

Construction:
  R = the announcement's reaction session: if filed during market hours
      (09:15-15:30) on a trading day, R = that same session (the close
      already reflects the filing); otherwise R = the next session.
      This makes the EAR window always exactly one session (R-1 close to
      R close), for filed-in-hours and after-hours alike.
  EAR = stock's (day_close/prev_close - 1) on R, MINUS the equal-weight
      return of the full 210-name universe over the identical session R
      (built from data/eq_panel.parquet, which already carries CA-adjusted
      prev_close/day_close per (sym,date) — no separate index build needed).
  Rank: cross-sectional percentile cut on the EAR distribution of all
      qualifying IS events (decile_cut tunable). Per-calendar-day deciles
      are too thin to be meaningful (results events average ~4/trading day
      IS-wide, heavily clustered in a few earnings-season weeks) — this is
      a deviation from the plan's literal "rank the day's announcements"
      and is declared explicitly in the report.
  Entry: open of session R+1 (post-filing side of the drift, house
      convention, matches I20-b/I21-b/I21-c).
  Exit: clock exit at open of session R+1+h, UNLESS a disaster stop
      (stop_pct tunable, off/8%/12%) is touched first on a daily-bar walk
      from entry through the day before the clock exit (gap-through fills
      at that day's open, intraday touch fills at the stop price).
  Universe gate: symbol's first data/fut_oi.csv date (RESEARCH-LOG §8).
  Costs: stock futures ROUTES["futures"] (~26bps all-in incl. 3bp/side
      slip), STT on the sell leg per engine/costs.py, matching I20-b/I20-c.

Three tunables (IS only): decile_cut in {10%,20%,30%}, hold h in
{1,3,5,10} trading days, disaster stop in {none, 8%, 12%}.

Beta-neutral check (RESEARCH-LOG §41c) computed for every trade BEFORE any
OOS read: net_bps minus the side-signed equal-weight universe move over the
trade's own entry->exit window (built from the same eq_panel-derived
universe index, long side sign +1, short side sign -1, so a short trade is
compared to a market-short's return, symmetric to how a long is compared to
a market-long's return).

    python3 pead_ear_bt.py --split is     # IS sweep (default)
    python3 pead_ear_bt.py --split oos    # ONE read, only if IS clears gates
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "alert-system"))

from engine.costs import ROUTES
from engine.data import RESULTS_DIR, universe
from i20b_results_drift_bt import load_announcements  # reused verbatim

FUTURES_RT = ROUTES["futures"]["fn"]
NOTIONAL = 100_000
SLIP = 0.0003
OOS_START = pd.Timestamp("2025-01-01")
SESSION_START = pd.Timedelta(hours=9, minutes=15)
SESSION_CLOSE = pd.Timedelta(hours=15, minutes=30)

DECILE_CUTS = [0.10, 0.20, 0.30]
HOLDS = [1, 3, 5, 10]
STOPS = [None, 0.08, 0.12]


# ============================================================ universe ====

def build_universe_index(panel):
    """Equal-weight daily return + cumulative index across the full 210
    universe, from eq_panel's already-CA-adjusted prev_close/day_close."""
    ret = panel["day_close"] / panel["prev_close"] - 1.0
    tmp = pd.DataFrame({"date": panel["date"], "ret": ret}).dropna()
    uret = tmp.groupby("date")["ret"].mean().sort_index()
    uidx = (1.0 + uret).cumprod()
    return uret, uidx


def find_reaction_idx(sess_open, sess_close, ts64):
    """idx of the reaction session: same session if filed in market hours,
    else the next one."""
    idx_active = int(np.searchsorted(sess_open, ts64, side="right")) - 1
    if idx_active >= 0 and ts64 < sess_close[idx_active]:
        return idx_active
    return idx_active + 1


# ============================================================ events ======

def build_events(panel, ann, first_fut, uret):
    uni = set(universe("all210"))
    panel_syms = set(panel["sym"].unique())
    events = []
    skip = Counter()
    sym_arrays = {}

    for sym, tss in ann.items():
        if sym not in uni or sym not in panel_syms or sym not in first_fut.index:
            skip["sym_not_eligible"] += len(tss)
            continue
        g = panel[panel["sym"] == sym].sort_values("date").reset_index(drop=True)
        n = len(g)
        if n < 100:
            skip["short_history"] += len(tss)
            continue
        dates = g["date"]
        arrs = dict(
            date=dates.to_numpy(),
            day_close=g["day_close"].to_numpy(float),
            prev_close=g["prev_close"].to_numpy(float),
            open_0915=g["open_0915"].to_numpy(float),
            day_high=g["day_high"].to_numpy(float),
            day_low=g["day_low"].to_numpy(float),
        )
        sym_arrays[sym] = arrs
        sess_open = (dates + SESSION_START).to_numpy()
        sess_close = (dates + SESSION_CLOSE).to_numpy()
        ff64 = np.datetime64(first_fut[sym])

        prev_r = -1
        for ts in tss:
            ts64 = np.datetime64(ts)
            r = find_reaction_idx(sess_open, sess_close, ts64)
            if r < 1 or r >= n:
                skip["no_room"] += 1
                continue
            if r == prev_r:
                continue
            prev_r = r
            r_date = arrs["date"][r]
            if r_date < ff64:
                skip["pre_listing"] += 1
                continue
            pc = arrs["prev_close"][r]
            if not (pc > 0) or not np.isfinite(pc):
                skip["no_prior_close"] += 1
                continue
            u = uret.get(pd.Timestamp(r_date))
            if u is None or not np.isfinite(u):
                skip["no_universe_ret"] += 1
                continue
            entry_idx = r + 1
            if entry_idx >= n:
                skip["no_entry_room"] += 1
                continue
            stock_ret = arrs["day_close"][r] / pc - 1.0
            ear = float(stock_ret - u)
            entry_date = pd.Timestamp(arrs["date"][entry_idx])
            events.append(dict(
                symbol=sym, r_idx=int(r), entry_idx=int(entry_idx),
                r_date=str(pd.Timestamp(r_date).date()),
                entry_date=entry_date, year=int(entry_date.year),
                ear=ear,
            ))
    ev = pd.DataFrame(events)
    return ev, sym_arrays, skip


# ============================================================ trades ======

def walk_stop(arrs, entry_idx, exit_idx, entry_px, stop_pct, side):
    """Daily-bar disaster-stop walk from entry_idx to exit_idx-1. Returns
    (exit_i, exit_px, stopped:bool)."""
    if stop_pct is None:
        return exit_idx, arrs["open_0915"][exit_idx], False
    if side == "L":
        stop_px = entry_px * (1 - stop_pct)
        for d in range(entry_idx, exit_idx):
            lo = arrs["day_low"][d]
            if d > entry_idx:
                op = arrs["open_0915"][d]
                if op <= stop_px:
                    return d, op, True
            if lo <= stop_px:
                return d, stop_px, True
    else:
        stop_px = entry_px * (1 + stop_pct)
        for d in range(entry_idx, exit_idx):
            hi = arrs["day_high"][d]
            if d > entry_idx:
                op = arrs["open_0915"][d]
                if op >= stop_px:
                    return d, op, True
            if hi >= stop_px:
                return d, stop_px, True
    return exit_idx, arrs["open_0915"][exit_idx], False


def build_trades(ev, sym_arrays, h, stop_pct, side_col):
    """side_col: boolean mask column name on ev selecting this side's events."""
    side = "L" if side_col == "long" else "S"
    rows = []
    for rec in ev[ev[side_col]].itertuples():
        arrs = sym_arrays[rec.symbol]
        n = len(arrs["date"])
        entry_idx = rec.entry_idx
        exit_idx_clock = entry_idx + h
        if exit_idx_clock >= n:
            continue
        entry_px = arrs["open_0915"][entry_idx]
        if not (entry_px > 0) or not np.isfinite(entry_px):
            continue
        exit_i, exit_px, stopped = walk_stop(
            arrs, entry_idx, exit_idx_clock, entry_px, stop_pct, side)
        if not (exit_px > 0) or not np.isfinite(exit_px):
            continue
        qty = int(NOTIONAL // entry_px)
        if qty <= 0:
            continue
        entry_date = pd.Timestamp(arrs["date"][entry_idx])
        exit_date = pd.Timestamp(arrs["date"][exit_i])
        if side == "L":
            bv = qty * entry_px * (1 + SLIP)
            sv = qty * exit_px * (1 - SLIP)
            cost = FUTURES_RT(bv, sv)
            pnl = sv - bv - cost
            net_bps = 1e4 * pnl / bv
            gross_bps = 1e4 * (qty * exit_px - qty * entry_px) / (qty * entry_px)
            cost_bps = 1e4 * cost / bv
        else:
            sv = qty * entry_px * (1 - SLIP)   # entry SELL (short open)
            bv = qty * exit_px * (1 + SLIP)    # exit BUY (cover)
            cost = FUTURES_RT(bv, sv)          # STT on sv (2nd arg = entry sell)
            pnl = sv - bv - cost
            net_bps = 1e4 * pnl / sv
            gross_bps = 1e4 * (qty * entry_px - qty * exit_px) / (qty * entry_px)
            cost_bps = 1e4 * cost / sv
        rows.append(dict(
            symbol=rec.symbol, side=side, year=rec.year, ear=rec.ear,
            entry_date=str(entry_date.date()), exit_date=str(exit_date.date()),
            stopped=bool(stopped), net_bps=float(net_bps),
            gross_bps=float(gross_bps), cost_bps=float(cost_bps),
            stress_1_5x_bps=float(gross_bps - 1.5 * cost_bps),
        ))
    return pd.DataFrame(rows)


def add_xs_alpha(tr, uidx):
    """Per-trade beta-neutral alpha: net_bps minus side-signed equal-weight
    universe move over the trade's own entry->exit window (RESEARCH-LOG
    §41c). Long sign +1, short sign -1 (a short is compared to a market-
    short's return)."""
    if tr.empty:
        tr["xs_bps"] = pd.Series(dtype=float)
        return tr
    u_entry = tr["entry_date"].map(lambda d: uidx.get(pd.Timestamp(d)))
    u_exit = tr["exit_date"].map(lambda d: uidx.get(pd.Timestamp(d)))
    uni_ret = (u_exit / u_entry - 1.0)
    sign = np.where(tr["side"] == "L", 1.0, -1.0)
    tr = tr.copy()
    tr["xs_bps"] = tr["net_bps"] - sign * uni_ret * 1e4
    return tr


# ============================================================ metrics =====

def metrics_block(df, col="net_bps"):
    if df.empty:
        return {"n": 0}
    bps = df[col].to_numpy()
    se = bps.std(ddof=1) / np.sqrt(len(bps)) if len(bps) > 1 else np.nan
    wins = bps[bps > 0]
    losses = bps[bps <= 0]
    pf = wins.sum() / abs(losses.sum()) if losses.sum() != 0 else float("inf")
    by_year = {int(y): round(float(v[col].mean()), 2) for y, v in df.groupby("year")}
    # brief's definition: drop the 10 largest-P&L TRADES (not symbols), re-measure
    top10_idx = df["net_bps"].nlargest(min(10, len(df))).index
    excl = df.drop(index=top10_idx)
    return {
        "n": int(len(bps)),
        "mean_bps": round(float(bps.mean()), 2),
        "t": round(float(bps.mean() / se), 2) if se and se > 0 else None,
        "wr": round(float((bps > 0).mean()), 3),
        "pf": round(float(pf), 2) if np.isfinite(pf) else None,
        "by_year": by_year,
        "all_years_positive": all(v > 0 for v in by_year.values()) if by_year else False,
        "drop_top10_trades_mean_bps": round(float(excl[col].mean()), 2) if not excl.empty else None,
        "stress_1_5x_mean_bps": round(float(df["stress_1_5x_bps"].mean()), 2) if "stress_1_5x_bps" in df else None,
        "xs_mean_bps": round(float(df["xs_bps"].mean()), 2) if "xs_bps" in df else None,
        "xs_t": (round(float(df["xs_bps"].mean() / (df["xs_bps"].std(ddof=1) / np.sqrt(len(df)))), 2)
                 if "xs_bps" in df and len(df) > 1 and df["xs_bps"].std(ddof=1) > 0 else None),
    }


def random_null(ev_pool, sym_arrays, h, n_draws, seed=7):
    """Matched random-entry null for one (side-agnostic) arm: same symbol
    multiset and hold h as the real event pool, entry index redrawn
    uniformly from that symbol's eligible IS range. Used per-year on the
    single best surviving arm only (house convention, e.g. I21-c)."""
    rng = np.random.default_rng(seed)
    rows = []
    for rec in ev_pool.itertuples():
        arrs = sym_arrays[rec.symbol]
        n = len(arrs["date"])
        lo, hi = 1, n - h - 1
        if hi <= lo:
            continue
        for _ in range(n_draws):
            entry_idx = int(rng.integers(lo, hi))
            exit_idx = entry_idx + h
            entry_px = arrs["open_0915"][entry_idx]
            exit_px = arrs["open_0915"][exit_idx]
            if not (entry_px > 0 and exit_px > 0):
                continue
            qty = int(NOTIONAL // entry_px)
            if qty <= 0:
                continue
            side = rec.side
            if side == "L":
                bv, sv = qty * entry_px * (1 + SLIP), qty * exit_px * (1 - SLIP)
                pnl = sv - bv - FUTURES_RT(bv, sv)
                net_bps = 1e4 * pnl / bv
            else:
                sv, bv = qty * entry_px * (1 - SLIP), qty * exit_px * (1 + SLIP)
                pnl = sv - bv - FUTURES_RT(bv, sv)
                net_bps = 1e4 * pnl / sv
            yr = int(pd.Timestamp(arrs["date"][entry_idx]).year)
            rows.append(dict(year=yr, net_bps=net_bps))
    return pd.DataFrame(rows)


def sweep(ev, sym_arrays, uidx, split_label):
    results = {}
    rows_md = []
    for cut in DECILE_CUTS:
        hi_thr = ev["ear"].quantile(1 - cut)
        lo_thr = ev["ear"].quantile(cut)
        ev = ev.copy()
        ev["long"] = ev["ear"] >= hi_thr
        ev["short"] = ev["ear"] <= lo_thr
        for h in HOLDS:
            for stop_pct in STOPS:
                tr_l = build_trades(ev, sym_arrays, h, stop_pct, "long")
                tr_s = build_trades(ev, sym_arrays, h, stop_pct, "short")
                tr_l = add_xs_alpha(tr_l, uidx)
                tr_s = add_xs_alpha(tr_s, uidx)
                tr_both = pd.concat([tr_l, tr_s], ignore_index=True)
                arm = f"cut{int(cut*100)}_h{h}_stop{stop_pct if stop_pct else 'off'}"
                ml = metrics_block(tr_l)
                ms = metrics_block(tr_s)
                mb = metrics_block(tr_both)
                results[arm] = {"long": ml, "short": ms, "both": mb,
                                 "decile_cut": cut, "hold": h, "stop_pct": stop_pct,
                                 "long_ear_thr": round(float(hi_thr), 5),
                                 "short_ear_thr": round(float(lo_thr), 5)}
                rows_md.append(
                    f"| {arm} | {mb.get('n',0)} | {mb.get('mean_bps')} | {mb.get('t')} | "
                    f"{mb.get('drop_top10_trades_mean_bps')} | {mb.get('stress_1_5x_mean_bps')} | "
                    f"{mb.get('xs_mean_bps')} | {mb.get('xs_t')} | "
                    f"{ml.get('mean_bps')}/{ml.get('t')} | {ms.get('mean_bps')}/{ms.get('t')} |")
    return results, rows_md


def main(split):
    print(f"[pead_ear] split={split}", flush=True)
    print("loading eq_panel + fut_oi + announcements ...", flush=True)
    panel = pd.read_parquet(HERE / "data" / "eq_panel.parquet")
    panel["date"] = pd.to_datetime(panel["date"])
    uret, uidx = build_universe_index(panel)

    foi = pd.read_csv(HERE / "data" / "fut_oi.csv", parse_dates=["date"])
    first_fut = foi.groupby("symbol")["date"].min()

    ann, raw_matches, bad_ts = load_announcements()
    ev_all, sym_arrays, skip = build_events(panel, ann, first_fut, uret)
    print(f"events built: {len(ev_all)} skip={dict(skip)}", flush=True)

    if split == "is":
        ev = ev_all[ev_all["entry_date"] < OOS_START].reset_index(drop=True)
    else:
        ev = ev_all[ev_all["entry_date"] >= OOS_START].reset_index(drop=True)
        assert (ev["entry_date"] >= OOS_START).all()

    print(f"{split.upper()} events: {len(ev)} "
          f"({ev['year'].value_counts().sort_index().to_dict() if len(ev) else {}})",
          flush=True)

    results, rows_md = sweep(ev, sym_arrays, uidx, split)

    diagnostics = {
        "regex_matched_lines": raw_matches, "bad_timestamps": bad_ts,
        "results_symbols": len(ann),
        "event_skip_reasons": {k: int(v) for k, v in skip.items()},
        "events_total": int(len(ev_all)),
        f"events_{split}": int(len(ev)),
        "events_by_year": {int(k): int(v) for k, v in ev["year"].value_counts().items()},
        "i20b_context_events_all_matched": 3256,
    }

    out = {"split": split, "diagnostics": diagnostics, "arms": results}
    (RESULTS_DIR / f"pead_ear_{split}.json").write_text(json.dumps(out, indent=1))

    md = ["# PEAD EAR-ranked drift — cross-sectional long/short, stock futures "
          f"({split.upper()})", "",
          f"diagnostics: {json.dumps(diagnostics)}", "",
          "| arm | n(both) | mean_bps | t | drop_top10 | stress1.5x | xs_mean | xs_t "
          "| long mean/t | short mean/t |",
          "|---|---|---|---|---|---|---|---|---|---|"] + rows_md
    (RESULTS_DIR / f"pead_ear_{split}.md").write_text("\n".join(md))
    print("\n".join(md))
    return out


def _demo():
    """Self-check: reaction-index logic and cost convention behave as
    expected on synthetic sessions."""
    dates = pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04"])
    sess_open = (dates + SESSION_START).to_numpy()
    sess_close = (dates + SESSION_CLOSE).to_numpy()
    # filed during market hours on 01-02 -> reaction session is 01-02 itself
    ts_in_hours = np.datetime64(pd.Timestamp("2024-01-02 11:00:00"))
    assert find_reaction_idx(sess_open, sess_close, ts_in_hours) == 1
    # filed after close on 01-02 -> reaction session is 01-03
    ts_after_close = np.datetime64(pd.Timestamp("2024-01-02 19:00:00"))
    assert find_reaction_idx(sess_open, sess_close, ts_after_close) == 2
    # filed before market open on 01-03 -> reaction session is 01-03 itself
    ts_pre_open = np.datetime64(pd.Timestamp("2024-01-03 07:00:00"))
    assert find_reaction_idx(sess_open, sess_close, ts_pre_open) == 2
    # cost sanity: buying then selling higher nets positive after small costs
    bv, sv = 100_000 * 1.0003, 100_000 * 1.02 * 0.9997
    assert sv - bv - FUTURES_RT(bv, sv) > 0
    print("_demo ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["is", "oos"], default="is")
    args = ap.parse_args()
    _demo()
    main(args.split)
