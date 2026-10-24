"""Opening gap-fade intraday strategy, futures execution, liquid-50 universe.

LONG gap-down fade: prev daily close -> today 09:15 1m open gap <= -G%.
SHORT gap-up fade (mirror): gap >= +G%. Entry at the 09:16 1m bar's OPEN
(skips the 09:15 auction print). Exits evaluated on 1m bars, checked from
the bar AFTER entry (09:17) onward (house rule 6 / repo convention, see
orb_bt.py): a stop (-S%) is always active; the "target" is either the
gap-fill price (prev close) or a fixed +T% from entry; a time-based
fallback (11:00 or 15:15) fires if neither stop nor target is touched
first. Same-bar stop+target -> STOP wins. 1 trade/symbol/day (each day
yields at most one qualifying gap in one direction).

Assumptions (stated per CLAUDE.md house rule 1 -- no other convention found
in the engine/docs for these specifics):
  - "prev close" = previous trading day's LAST 1m bar close (~15:29), used
    both for the gap calc and as the gap-fill target.
  - "prev day was UP day" filter = close-over-close: prev day's close >
    the day before that's close (day-over-day direction, not open->close
    of the prior day itself).
  - Time exits (c: 11:00, d: EOD 15:15) fill at the CLOSE of the 1m bar
    starting at that timestamp (not the open).
  - gap-fill target is only offered as an arm if the gap hasn't already
    closed by the 09:16 entry print (target must sit on the correct side
    of entry) -- otherwise that (day, gapfill-target) combo is skipped,
    not force-closed as an instant fill.
  - Arms need >=30 IS trades to be eligible for ranking (avoid small-n
    noise in the WR>=60% headline).

Costs: engine.costs futures roundtrip route (STT sell-side only, brokerage
min(20, 3bp)/leg). Slippage 3bp/side, adverse (buy higher / sell lower).
Notional Rs 1L/trade. Vectorized per day-slice with numpy (touch-detection
via argmax over boolean masks) -- no python-per-bar loop.

Usage: PYTHONPATH=backtest python3.11 gap_fade_bt.py [--universe liquid50]
"""
import argparse
import json
from datetime import time as dtime

import numpy as np
import pandas as pd

from engine import metrics
from engine.costs import route
from engine.data import RESULTS_DIR, load_1m, universe

NOTIONAL = 100_000
SLIP = 0.0003                      # 3bp/side, adverse
FUT_RT = route("futures")["fn"]

G_GRID = [0.75, 1.0, 1.5, 2.0]      # gap threshold %, min-abs-gap to trigger
S_GRID = [1.0, 1.5, 2.5]            # stop %, intraday touch
T_GRID = [0.4, 0.6, 1.0]            # fixed target %, on top of "gapfill"
CUTOFFS = ["t1100", "eod1515"]

OOS_START = "2025-01-01"
WINDOW = {"is": ["2022-01-01", "2025-01-01"], "oos": ["2025-01-01", "2026-12-31"]}
MIN_IS_N = 30


def day_slices(df):
    times = df["datetime"]
    for d, day in df.groupby(times.dt.date, sort=True):
        yield d, {
            "t": day["datetime"].dt.time.to_numpy(),
            "dt": day["datetime"].to_numpy(),
            "o": day["open"].to_numpy(dtype=float),
            "h": day["high"].to_numpy(dtype=float),
            "l": day["low"].to_numpy(dtype=float),
            "c": day["close"].to_numpy(dtype=float),
        }


def _first_true(mask):
    return int(np.argmax(mask)) if mask.any() else -1


def process_day(sym, a, prev_close, prevday_up):
    """One (symbol, day) -> list of trade-row dicts, one per (stop, target,
    cutoff) combo that has a qualifying gap (|gap| >= smallest G grid val).
    Entry/exit mechanics don't depend on which G threshold will later select
    this day -- G only gates inclusion, applied later as a filter."""
    rows = []
    t = a["t"]
    i0915 = np.where(t == dtime(9, 15))[0]
    i0916 = np.where(t == dtime(9, 16))[0]
    if len(i0915) == 0 or len(i0916) == 0:
        return rows
    i0915, i0916 = int(i0915[0]), int(i0916[0])

    gap_pct = 100.0 * (a["o"][i0915] / prev_close - 1.0)
    if abs(gap_pct) < G_GRID[0]:
        return rows
    direction = 1 if gap_pct < 0 else -1          # +1 long (gap-down fade), -1 short

    entry_raw = a["o"][i0916]
    entry_px = entry_raw * (1 + direction * SLIP)
    qty = int(NOTIONAL // entry_px)
    if qty <= 0:
        return rows

    n = len(t)
    i1100_arr = np.where(t >= dtime(11, 0))[0]
    i1100 = int(i1100_arr[0]) if len(i1100_arr) else None
    i1515_arr = np.where(t >= dtime(15, 15))[0]
    i1515 = int(i1515_arr[0]) if len(i1515_arr) else n - 1

    start = i0916 + 1                              # management starts NEXT bar (09:17)
    if start > i1515:
        return rows

    h = a["h"][start:i1515 + 1]
    l = a["l"][start:i1515 + 1]
    c = a["c"][start:i1515 + 1]
    dtarr = a["dt"][start:i1515 + 1]
    rel1100 = (i1100 - start) if (i1100 is not None and i1100 >= start) else None
    rel1515 = len(h) - 1

    S = np.array(S_GRID)
    Tf = np.array(T_GRID)
    stop_px = entry_px * (1 - direction * S / 100.0)
    fixed_tgt = entry_px * (1 + direction * Tf / 100.0)
    gapfill_valid = (direction > 0 and prev_close > entry_px) or \
                    (direction < 0 and prev_close < entry_px)

    if direction > 0:
        stop_hit = l[None, :] <= stop_px[:, None]
        fixed_hit = h[None, :] >= fixed_tgt[:, None]
        gap_hit = (h >= prev_close) if gapfill_valid else None
    else:
        stop_hit = h[None, :] >= stop_px[:, None]
        fixed_hit = l[None, :] <= fixed_tgt[:, None]
        gap_hit = (l <= prev_close) if gapfill_valid else None

    stop_first = [_first_true(stop_hit[i]) for i in range(len(S_GRID))]
    fixed_first = [_first_true(fixed_hit[i]) for i in range(len(T_GRID))]
    gap_first = _first_true(gap_hit) if gap_hit is not None else -1

    target_defs = [("gapfill", gap_first, prev_close if gapfill_valid else None)]
    for ti, tp in enumerate(T_GRID):
        target_defs.append((f"t{tp}", fixed_first[ti], float(fixed_tgt[ti])))

    entry_time = str(a["dt"][i0916])
    counter_trend = (direction > 0 and prevday_up is True) or \
                    (direction < 0 and prevday_up is False)

    for s_i, s_pct in enumerate(S_GRID):
        si = stop_first[s_i]
        spx = float(stop_px[s_i])
        for ttype, ti_first, tpx in target_defs:
            if tpx is None:
                continue
            for cutoff in CUTOFFS:
                rel_cut = rel1100 if cutoff == "t1100" else rel1515
                if rel_cut is None:
                    continue
                si_eff = si if (si != -1 and si <= rel_cut) else -1
                ti_eff = ti_first if (ti_first != -1 and ti_first <= rel_cut) else -1
                if si_eff == -1 and ti_eff == -1:
                    exit_idx, exit_raw, reason = rel_cut, float(c[rel_cut]), "time"
                elif ti_eff == -1 or (si_eff != -1 and si_eff <= ti_eff):
                    exit_idx, exit_raw, reason = si_eff, spx, "stop"      # tie -> stop
                else:
                    exit_idx, exit_raw, reason = ti_eff, tpx, "target"

                exit_px = exit_raw * (1 - direction * SLIP)
                if direction > 0:
                    buy_val, sell_val = entry_px * qty, exit_px * qty
                else:
                    buy_val, sell_val = exit_px * qty, entry_px * qty
                gross = direction * (exit_px - entry_px) * qty
                cost = FUT_RT(buy_val, sell_val)
                net = gross - cost
                rows.append({
                    "symbol": sym, "dir": "LONG" if direction > 0 else "SHORT",
                    "gap_pct": gap_pct, "counter_trend": counter_trend,
                    "stop_pct": s_pct, "target_type": ttype, "cutoff": cutoff,
                    "entry_time": entry_time, "exit_time": str(dtarr[exit_idx]),
                    "entry_px": entry_px, "exit_px": exit_px, "qty": qty,
                    "gross": gross, "costs": cost, "net": net,
                    "net_bps": 1e4 * net / (entry_px * qty),
                    "exit_reason": reason,
                })
    return rows


def build_symbol_rows(sym):
    raw = load_1m(sym, ca_adjust=True, muhurat_filter=True, cache=True)
    rows = []
    prev_close = None
    prev2_close = None
    for _, a in day_slices(raw):
        day_close = float(a["c"][-1])
        if prev_close is not None:
            prevday_up = (prev_close > prev2_close) if prev2_close is not None else None
            rows.extend(process_day(sym, a, prev_close, prevday_up))
        prev2_close, prev_close = prev_close, day_close
    return rows


def quick_block(sub):
    n = len(sub)
    if n == 0:
        return {"n": 0, "win_rate": None, "avg_net_bps": None, "pf": None, "tstat": None}
    net = sub["net"]
    wins = net[net > 0].sum()
    losses = -net[net <= 0].sum()
    pf = float(wins / losses) if losses > 0 else None
    tstat = float(net.mean() / net.std() * np.sqrt(n)) if n > 1 and net.std() else 0.0
    return {
        "n": n, "win_rate": round(100.0 * float((net > 0).mean()), 1),
        "avg_net_bps": round(float(sub["net_bps"].mean()), 2),
        "pf": round(pf, 3) if pf is not None else None, "tstat": round(tstat, 2),
    }


def spec_str(a):
    return (f"{a['dir']} G>={a['G']}% {'CT' if a['filter'] else 'noF'} "
            f"tgt={a['target_type']} S={a['stop_pct']}% {a['cutoff']}")


def arm_subset(df, a):
    m = df["dir"].eq(a["dir"]) & (df["gap_pct"].abs() >= a["G"]) & \
        df["target_type"].eq(a["target_type"]) & df["stop_pct"].eq(a["stop_pct"]) & \
        df["cutoff"].eq(a["cutoff"])
    if a["filter"]:
        m &= df["counter_trend"]
    return df[m]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--universe", default="liquid50")
    a = ap.parse_args()

    syms = a.universe.split(",") if "," in a.universe else universe(a.universe)
    print(f"Gap-fade backtest: {a.universe} ({len(syms)} symbols), futures costs, "
          f"3bp slip, notional {NOTIONAL}\n")

    all_rows = []
    for k, sym in enumerate(syms, 1):
        try:
            all_rows.extend(build_symbol_rows(sym))
        except FileNotFoundError:
            continue
        if k % 10 == 0 or k == len(syms):
            print(f"  ({k}/{len(syms)}) {sym}")

    rows_df = pd.DataFrame(all_rows)
    print(f"\n{len(rows_df)} candidate trade-rows across {len(G_GRID)}x2xfilterx"
          f"targetxstopxcutoff combos\n")

    # ---- lightweight scan across the full grid (ranking only) -------------
    scan = []
    for G in G_GRID:
        sub_g = rows_df[rows_df["gap_pct"].abs() >= G]
        for filt in (False, True):
            sub_f = sub_g[sub_g["counter_trend"]] if filt else sub_g
            for (d, ttype, spct, cut), grp in sub_f.groupby(
                    ["dir", "target_type", "stop_pct", "cutoff"], sort=False):
                is_grp = grp[grp["entry_time"] < OOS_START]
                oos_grp = grp[grp["entry_time"] >= OOS_START]
                scan.append({
                    "dir": d, "G": G, "filter": filt, "target_type": ttype,
                    "stop_pct": spct, "cutoff": cut,
                    "is": quick_block(is_grp), "oos": quick_block(oos_grp),
                })

    candidates = [x for x in scan if x["is"]["n"] >= MIN_IS_N]
    candidates.sort(key=lambda x: (
        0 if (x["is"]["win_rate"] or 0) >= 60 else 1,
        -(x["is"]["avg_net_bps"] if x["is"]["avg_net_bps"] is not None else -1e9)))
    top10 = candidates[:10]

    best3_net = sorted(
        candidates,
        key=lambda x: -(x["is"]["avg_net_bps"] if x["is"]["avg_net_bps"] is not None else -1e9)
    )[:3]

    wr60 = [x for x in candidates if (x["is"]["win_rate"] or 0) >= 60]
    top3_wr60 = sorted(
        wr60, key=lambda x: -(x["is"]["avg_net_bps"] or -1e9))[:3]

    # ---- full metrics.summarize for the selected arms only ----------------
    selected = {}
    for a_ in top10 + best3_net + top3_wr60:
        selected[spec_str(a_)] = a_
    cfg = {"notional": NOTIONAL, "window": WINDOW}
    full_reports = {}
    for slug, a_ in selected.items():
        sub = arm_subset(rows_df, a_)
        full_reports[slug] = metrics.summarize(sub, cfg)

    out = RESULTS_DIR / "gap_fade_report.json"
    out.write_text(json.dumps({
        "strategy": "opening gap-fade intraday (NSE F&O), futures execution",
        "universe": a.universe, "n_symbols": len(syms), "notional": NOTIONAL,
        "slippage_bp": 3.0, "costs": "futures", "window": WINDOW,
        "grid": {"G_pct": G_GRID, "S_pct": S_GRID, "T_pct": T_GRID,
                 "cutoffs": CUTOFFS, "filters": ["none", "counter_trend_prevday"]},
        "min_is_n": MIN_IS_N,
        "assumptions": [
            "prev_close = previous trading day's last 1m bar close (~15:29)",
            "prevday_up filter = close-over-close (day D-1 close vs D-2 close)",
            "time exits (11:00 / 15:15) fill at the CLOSE of that 1m bar",
            "gap-fill target only offered if gap not already closed by 09:16 entry",
            "same-bar stop+target -> stop wins; mgmt starts bar AFTER entry (09:17)",
        ],
        "top10_by_is": [{"spec": spec_str(a_), **a_} for a_ in top10],
        "best3_by_is_net_bps": [{"spec": spec_str(a_), **a_} for a_ in best3_net],
        "top3_wr60_arms": [spec_str(a_) for a_ in top3_wr60],
        "arms_detail": full_reports,
    }, indent=1, default=str))
    print(f"saved: {out}\n")

    # ---- console tables -----------------------------------------------------
    def row_line(a_):
        i, o = a_["is"], a_["oos"]
        return (f"{spec_str(a_):55s} n={i['n']:>5} WR={i['win_rate']!s:>6} "
                f"net={i['avg_net_bps']!s:>7} PF={i['pf']!s:>6} t={i['tstat']!s:>6} "
                f"|| OOS n={o['n']:>4} WR={o['win_rate']!s:>6} net={o['avg_net_bps']!s:>7} "
                f"PF={o['pf']!s:>6} t={o['tstat']!s:>6}")

    print("=== TOP 10 by IS (WR>=60% priority, then IS net bps) ===")
    for a_ in top10:
        print(row_line(a_))

    print("\n=== BEST 3 by IS net bps (regardless of WR) ===")
    for a_ in best3_net:
        print(row_line(a_))

    print("\n=== PER-YEAR net bps, top 3 WR>=60% arms ===")
    if not top3_wr60:
        print("  (no arm reaches WR>=60%% with n>=%d IS trades)" % MIN_IS_N)
    for a_ in top3_wr60:
        slug = spec_str(a_)
        py = full_reports[slug].get("per_year", {})
        print(f"  {slug}")
        for y in sorted(py):
            b = py[y]
            print(f"    {y}: n={b.get('trades')} net_bps={b.get('avg_net_bps')} "
                  f"WR={b.get('win_rate_pct')} PF={b.get('profit_factor')}")

    verdict = any((a_["is"]["win_rate"] or 0) >= 60 and (a_["oos"]["avg_net_bps"] or -1) > 0
                  for a_ in candidates)
    print(f"\nVERDICT: arm with IS WR>=60% AND OOS net>0 exists = {verdict}")


if __name__ == "__main__":
    main()
