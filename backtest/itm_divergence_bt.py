"""Backtest harness for itm_divergence.py — real Dhan NIFTY WEEK 1m premiums.

Data: data/dhan_options_1m/NIFTY/WEEK/*_{CALL,PUT}.parquet (rolling series,
labels re-anchor INTRA-day → per-contract series rebuilt by grouping the
union of all label files by the per-row `strike` column; intraday-only
trades, so no expiry-roll handling needed). Spot = embedded `spot` column.

Fills: signal on closed 1m candle, fill at that close ± slip. SL checked
against bar low (exit at min(sl, open)), trail advanced from bar high after
the SL check — conservative intrabar ordering. Costs: options_premium_rt.

Run from backtest/:  python3.11 itm_divergence_bt.py [--tick 1.0 ...]
"""

import argparse
import glob
from datetime import time
from pathlib import Path

import numpy as np
import pandas as pd

from engine.costs import options_premium_rt
from itm_divergence import Params, TrailingStop, pct

DATA = Path("data/dhan_options_1m/NIFTY/WEEK")


def load_side(side):
    frames = [pd.read_parquet(f, columns=["ts", "open", "high", "low", "close", "strike", "spot"])
              for f in sorted(glob.glob(str(DATA / f"*_{side}.parquet")))]
    df = pd.concat(frames).drop_duplicates(["ts", "strike"]).sort_values("ts")
    dt = pd.to_datetime(df.ts + 19800, unit="s")
    df["day"] = dt.dt.date
    df["tod"] = dt.dt.time
    # session guard: index feed has post-close ticks
    df = df[(df.tod >= time(9, 15)) & (df.tod <= time(15, 30))]
    return df


def run(p: Params, ltp_lo, ltp_hi, slip, lot, baseline, years):
    ce, pe = load_side("CALL"), load_side("PUT")
    trades = []
    prev_close = {"CE": {}, "PE": {}}   # strike -> prev-day last close
    prev_spot = None

    days = sorted(set(ce.day.unique()) & set(pe.day.unique()))
    if years:
        days = [d for d in days if d.year in years]
    ce_by_day = dict(tuple(ce.groupby("day")))
    pe_by_day = dict(tuple(pe.groupby("day")))

    for day in days:
        dce, dpe = ce_by_day[day], pe_by_day[day]
        # per-contract day-open baseline = first bar's open for that strike
        base = {}
        for leg, d in (("CE", dce), ("PE", dpe)):
            firsts = d.groupby("strike").open.first()
            if baseline == "prevclose":
                base[leg] = {k: prev_close[leg].get(k, v) for k, v in firsts.items()}
            else:
                base[leg] = firsts.to_dict()
        idx_base = prev_spot if (baseline == "prevclose" and prev_spot) else dce.iloc[0].spot

        ce_by_ts = dict(tuple(dce.groupby("ts")))
        pe_by_ts = dict(tuple(dpe.groupby("ts")))
        pos = None  # dict: leg, strike, trail, entry, ts_in

        for ts in sorted(set(ce_by_ts) | set(pe_by_ts)):
            rows = ce_by_ts.get(ts, pe_by_ts.get(ts))
            spot = rows.iloc[0].spot
            tod = pd.to_datetime(ts + 19800, unit="s").time()

            if pos:
                d = ce_by_ts if pos["leg"] == "CE" else pe_by_ts
                bar = d.get(ts)
                bar = bar[bar.strike == pos["strike"]] if bar is not None else None
                if bar is None or bar.empty:
                    continue  # contract drifted out of ATM±10 band this minute
                bar = bar.iloc[0]
                tr = pos["trail"]
                exit_px = None
                if bar.low <= tr.sl:
                    exit_px = min(tr.sl, bar.open)
                    reason = "sl"
                elif tod >= p.square_off:
                    exit_px, reason = bar.close, "eod"
                else:
                    tr.on_price(bar.high)  # advance trail only (high > sl here)
                if exit_px is not None:
                    buy = (pos["entry"] + slip) * lot
                    sell = (exit_px - slip) * lot
                    trades.append({
                        "day": day, "leg": pos["leg"], "strike": pos["strike"],
                        "entry": pos["entry"], "exit": exit_px, "reason": reason,
                        "hold_min": int((ts - pos["ts_in"]) / 60),
                        "net": sell - buy - options_premium_rt(buy, sell),
                        "div": pos["div"],
                    })
                    pos = None
                continue

            if not pos and any(a <= tod <= b for a, b in p.windows):
                idx_pct = pct(spot, idx_base)
                cands = []
                for leg, d, itm in (("CE", ce_by_ts, lambda k: k < spot),
                                    ("PE", pe_by_ts, lambda k: k > spot)):
                    bars = d.get(ts)
                    if bars is None:
                        continue
                    for r in bars.itertuples():
                        if not (ltp_lo <= r.close <= ltp_hi and itm(r.strike)):
                            continue
                        b = base[leg].get(r.strike)
                        if not b:
                            continue
                        o = pct(r.close, b)
                        div = (o - idx_pct) if leg == "CE" else (o + idx_pct)
                        if div >= p.div_pct and o >= p.move_pct:
                            cands.append((div, leg, r.strike, r.close))
                if cands:
                    # CE precedence (itm_divergence.py contract); best div within leg
                    ces = [c for c in cands if c[1] == "CE"]
                    div, leg, strike, px = max(ces) if ces else max(cands)
                    pos = {"leg": leg, "strike": strike, "entry": px, "div": div,
                           "trail": TrailingStop(px, p), "ts_in": ts}

        if pos:  # still open after loop — flatten at contract's last seen close
            d = dce if pos["leg"] == "CE" else dpe
            last = d[d.strike == pos["strike"]].iloc[-1]
            buy, sell = (pos["entry"] + slip) * lot, (last.close - slip) * lot
            trades.append({"day": day, "leg": pos["leg"], "strike": pos["strike"],
                           "entry": pos["entry"], "exit": last.close,
                           "reason": "eod" if last.tod >= p.square_off else "gap",
                           "hold_min": int((last.ts - pos["ts_in"]) / 60),
                           "net": sell - buy - options_premium_rt(buy, sell),
                           "div": pos["div"]})

        for leg, d in (("CE", dce), ("PE", dpe)):
            prev_close[leg] = d.groupby("strike").close.last().to_dict()
        prev_spot = dce.iloc[-1].spot

    return pd.DataFrame(trades)


def summarize(t, lot):
    if t.empty:
        return pd.DataFrame([{"trades": 0}])
    t = t.copy()
    t["year"] = pd.to_datetime(t.day).dt.year
    rows = []
    groups = [(str(y), t[t.year == y]) for y in sorted(t.year.unique())]
    groups += [("IS 21-24", t[t.year <= 2024]), ("OOS 25-26", t[t.year >= 2025]), ("ALL", t)]
    for name, g in groups:
        if g.empty:
            continue
        w, l = g[g.net > 0].net.sum(), -g[g.net <= 0].net.sum()
        rows.append({
            "period": name, "trades": len(g), "win%": round((g.net > 0).mean() * 100, 1),
            "net₹/lot/trade": round(g.net.mean(), 1),
            "net%prem/trade": round((g.net / (g.entry * lot)).mean() * 100, 2),
            "PF": round(w / l, 3) if l else np.inf,
            "total₹": int(g.net.sum()),
            "t-stat": round(g.net.mean() / g.net.std() * len(g) ** 0.5, 2) if len(g) > 1 else 0,
            "avg_hold_min": round(g.hold_min.mean(), 1),
            "sl_exits%": round((g.reason == "sl").mean() * 100, 1),
        })
    return pd.DataFrame(rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--div-pct", type=float, default=1.5)
    ap.add_argument("--move-pct", type=float, default=10.0)
    ap.add_argument("--ltp-lo", type=float, default=200.0)
    ap.add_argument("--ltp-hi", type=float, default=300.0)
    ap.add_argument("--tick", type=float, default=0.05, help="₹ per tick (0.05 literal; 1.0 = points reading)")
    ap.add_argument("--sl-ticks", type=int, default=20)
    ap.add_argument("--step-ticks", type=int, default=20)
    ap.add_argument("--lock-offset", type=int, default=5)
    ap.add_argument("--windows", default="09:20-11:30,13:00-14:30")
    ap.add_argument("--square-off", default="15:15")
    ap.add_argument("--slip", type=float, default=0.05, help="₹ premium slippage per side")
    ap.add_argument("--lot", type=int, default=75)
    ap.add_argument("--baseline", choices=["dayopen", "prevclose"], default="dayopen")
    ap.add_argument("--years", default="", help="e.g. 2024,2025 (default all)")
    ap.add_argument("--tag", default="")
    a = ap.parse_args()

    wins = tuple(tuple(time(*map(int, t.split(":"))) for t in w.split("-"))
                 for w in a.windows.split(","))
    p = Params(windows=wins, div_pct=a.div_pct, move_pct=a.move_pct, tick=a.tick,
               initial_sl_ticks=a.sl_ticks, step_ticks=a.step_ticks,
               lock_offset_ticks=a.lock_offset,
               square_off=time(*map(int, a.square_off.split(":"))))
    years = {int(y) for y in a.years.split(",") if y} or None

    t = run(p, a.ltp_lo, a.ltp_hi, a.slip, a.lot, a.baseline, years)
    s = summarize(t, a.lot)
    print(s.to_string(index=False))

    tag = a.tag or f"tick{a.tick}_{a.baseline}"
    out = Path("results")
    t.to_csv(out / f"itm_divergence_trades_{tag}.csv", index=False)
    s.to_csv(out / f"itm_divergence_summary_{tag}.csv", index=False)
    print(f"\nsaved results/itm_divergence_trades_{tag}.csv (+summary)")
