"""ITM divergence sweep — fast multi-config engine.

Preprocesses Dhan NIFTY WEEK 1m once into per-day numpy structs
(%-moves/divergences are config-independent), then evaluates entry/exit
configs via boolean masks + per-trade bar walks. Mirrors itm_divergence_bt.py
semantics exactly (validated via --validate against variant B: 13,699 trades,
-58.8 net/lot).

Protocol: sweep on IS 2021-24 only; top-N by IS total then OOS-validated
(selection never touches OOS). All net of options_premium_rt + slip.

Run from backtest/:  python3.11 itm_divergence_sweep.py [--validate]
"""

import argparse
import glob
import itertools
from pathlib import Path

import numpy as np
import pandas as pd

from engine.costs import options_premium_rt

DATA = Path("data/dhan_options_1m/NIFTY/WEEK")
LOT = 75
SLIP = 0.05
SQOFF = 915          # 15:15 in minutes
WINDOWS = ((560, 690), (780, 870))   # 09:20-11:30, 13:00-14:30


# ---------------------------------------------------------------- preprocess

def load_side(side):
    frames = [pd.read_parquet(f, columns=["ts", "open", "high", "low", "close", "strike", "spot"])
              for f in sorted(glob.glob(str(DATA / f"*_{side}.parquet")))]
    df = pd.concat(frames).drop_duplicates(["ts", "strike"]).sort_values("ts")
    dt = pd.to_datetime(df.ts + 19800, unit="s")
    df["day"] = dt.dt.date
    df["minute"] = (dt.dt.hour * 60 + dt.dt.minute).astype(np.int16)
    return df[(df.minute >= 555) & (df.minute <= 930)]


def prep_days():
    """day -> {leg: arrays, bars: {(leg,strike): (ts,o,h,l,c,m)}}"""
    legs = {}
    for leg, side in (("CE", "CALL"), ("PE", "PUT")):
        legs[leg] = dict(tuple(load_side(side).groupby("day")))
    days = {}
    for day in sorted(set(legs["CE"]) & set(legs["PE"])):
        st = {"bars": {}}
        idx_base = legs["CE"][day].spot.iloc[0]      # bt harness convention
        for leg in ("CE", "PE"):
            d = legs[leg][day].sort_values(["ts", "strike"])
            base = d.strike.map(d.groupby("strike").open.first())
            opct = (d.close / base - 1) * 100
            idxpct = (d.spot / idx_base - 1) * 100
            div = opct - idxpct if leg == "CE" else opct + idxpct
            itm = d.strike < d.spot if leg == "CE" else d.strike > d.spot
            st[leg] = dict(
                ts=d.ts.to_numpy(), minute=d.minute.to_numpy(),
                strike=d.strike.to_numpy(), close=d.close.to_numpy(),
                opct=opct.to_numpy(), div=div.to_numpy(),
                idxpct=idxpct.to_numpy(), itm=itm.to_numpy(),
            )
            for k, ix in d.groupby("strike").indices.items():
                dd = d.iloc[ix]
                st["bars"][(leg, k)] = (dd.ts.to_numpy(), dd.open.to_numpy(),
                                        dd.high.to_numpy(), dd.low.to_numpy(),
                                        dd.close.to_numpy(), dd.minute.to_numpy())
        days[day] = st
    return days


# ---------------------------------------------------------------- exit walks

def walk_trail(bars, i0, entry, entry_ts, ex):
    ts, o, h, l, c, m = bars
    sqoff = ex.get("sqoff", SQOFF)
    sl, mile = entry - ex["sl"], 0
    for i in range(i0, len(ts)):
        if l[i] <= sl:
            return ts[i], min(sl, o[i]), "sl"
        if m[i] >= sqoff:
            return ts[i], c[i], "eod"
        up = int((h[i] - entry) + 1e-9)          # tick=1 replica of TrailingStop
        mm = (up // ex["step"]) * ex["step"]
        if mm > mile:
            mile, sl = mm, entry + (mm - ex["lock"])   # op order = TrailingStop (ULP parity)
    return ts[-1], c[-1], ("eod" if m[-1] >= sqoff else "gap")


def walk_fixed(bars, i0, entry, entry_ts, ex):
    ts, o, h, l, c, m = bars
    sqoff = ex.get("sqoff", SQOFF)
    slpx = entry * (1 - ex["sl_pct"] / 100)
    tp = entry * (1 + ex["tp_pct"] / 100) if ex.get("tp_pct") else None
    tmax = ex.get("time_min")
    for i in range(i0, len(ts)):
        if l[i] <= slpx:
            return ts[i], min(slpx, o[i]), "sl"
        if tp and h[i] >= tp:
            return ts[i], tp, "tp"
        if m[i] >= sqoff:
            return ts[i], c[i], "eod"
        if tmax and ts[i] - entry_ts >= tmax * 60:
            return ts[i], c[i], "time"
    return ts[-1], c[-1], ("eod" if m[-1] >= sqoff else "gap")


# ---------------------------------------------------------------- config run

def run_config(days, cfg, years):
    div_t, move_t, ex = cfg["div"], cfg["move"], cfg["exit"]
    lo, hi = cfg.get("band", (200.0, 300.0))
    windows = cfg.get("windows", WINDOWS)
    align = cfg.get("trend_align", False)
    slip = cfg.get("slip", SLIP)
    ex = dict(ex, sqoff=cfg.get("sqoff", SQOFF))
    walk = walk_trail if ex["mode"] == "trail" else walk_fixed
    trades = []

    dayset = cfg.get("dayset")
    for day, st in days.items():
        if day.year not in years or (dayset is not None and day not in dayset):
            continue
        cands = []
        for legno, leg in ((0, "CE"), (1, "PE")):
            a = st[leg]
            mask = (a["itm"] & (a["close"] >= lo) & (a["close"] <= hi)
                    & (a["opct"] >= move_t) & (a["div"] >= div_t))
            wm = np.zeros(len(a["minute"]), bool)
            for w0, w1 in windows:
                wm |= (a["minute"] >= w0) & (a["minute"] <= w1)
            mask &= wm
            if align:
                mask &= (a["idxpct"] > 0) if leg == "CE" else (a["idxpct"] < 0)
            for i in np.flatnonzero(mask):
                cands.append((a["ts"][i], legno, -a["div"][i], a["strike"][i], a["close"][i]))
        if not cands:
            continue
        cands.sort()                      # ts, CE-first, best div first
        last_exit, cur_ts = -1, -1
        for ts, legno, ndiv, strike, close in cands:
            if ts <= last_exit or ts == cur_ts:
                cur_ts = ts               # same-ts lower-priority candidate
                continue
            cur_ts = ts
            leg = "CE" if legno == 0 else "PE"
            bars = st["bars"][(leg, strike)]
            i0 = int(np.searchsorted(bars[0], ts, side="right"))
            if i0 >= len(bars[0]):        # entry on contract's last bar
                exit_ts, exit_px, reason = ts, close, "gap"
            else:
                exit_ts, exit_px, reason = walk(bars, i0, close, ts, ex)
            buy, sell = (close + slip) * LOT, (exit_px - slip) * LOT
            trades.append(dict(day=day, leg=leg, strike=strike, entry=close,
                               exit=exit_px, reason=reason,
                               hold_min=int((exit_ts - ts) / 60),
                               net=sell - buy - options_premium_rt(buy, sell)))
            last_exit = exit_ts
    return pd.DataFrame(trades)


def stats(t):
    if t.empty:
        return dict(trades=0)
    y = pd.to_datetime(t.day).dt.year
    per_year = t.groupby(y).net.sum()
    w, l = t[t.net > 0].net.sum(), -t[t.net <= 0].net.sum()
    return dict(
        trades=len(t), win_pct=round((t.net > 0).mean() * 100, 1),
        net_per_lot=round(t.net.mean(), 1), pf=round(w / l, 3) if l else np.inf,
        total=int(t.net.sum()),
        t_stat=round(t.net.mean() / t.net.std() * len(t) ** 0.5, 2) if len(t) > 1 else 0,
        hold_min=round(t.hold_min.mean(), 1),
        sl_pct=round((t.reason == "sl").mean() * 100, 1),
        pos_years=int((per_year > 0).sum()), n_years=len(per_year),
    )


# ---------------------------------------------------------------- sweep defs

EXITS = {
    "trail20/20/5":  dict(mode="trail", sl=20, step=20, lock=5),
    "trail40/40/10": dict(mode="trail", sl=40, step=40, lock=10),
    "trail60/20/5":  dict(mode="trail", sl=60, step=20, lock=5),
    "fx-sl10tp20":   dict(mode="fixed", sl_pct=10, tp_pct=20),
    "fx-sl15tp30":   dict(mode="fixed", sl_pct=15, tp_pct=30),
    "fx-sl20tp40":   dict(mode="fixed", sl_pct=20, tp_pct=40),
    "eod-sl15":      dict(mode="fixed", sl_pct=15),
    "eod-sl25":      dict(mode="fixed", sl_pct=25),
    "time30-sl15":   dict(mode="fixed", sl_pct=15, time_min=30),
    "time60-sl20":   dict(mode="fixed", sl_pct=20, time_min=60),
}
EXITS2 = {
    "eod-sl25":     dict(mode="fixed", sl_pct=25),
    "eod-sl40":     dict(mode="fixed", sl_pct=40),
    "eod-nosl":     dict(mode="fixed", sl_pct=100),
    "fx-sl25tp50":  dict(mode="fixed", sl_pct=25, tp_pct=50),
    "fx-sl25tp75":  dict(mode="fixed", sl_pct=25, tp_pct=75),
    "time120-sl25": dict(mode="fixed", sl_pct=25, time_min=120),
    "time180-sl25": dict(mode="fixed", sl_pct=25, time_min=180),
}
ENTRIES2 = [(2.0, 5.0), (6.0, 0.0), (8.0, 0.0), (10.0, 0.0), (8.0, 5.0)]
WIN2 = {"both": WINDOWS, "am": (WINDOWS[0],), "pm": (WINDOWS[1],)}
IS_YEARS = {2021, 2022, 2023, 2024}
OOS_YEARS = {2025, 2026}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--validate", action="store_true")
    ap.add_argument("--round2", action="store_true")
    ap.add_argument("--trend-align", action="store_true")
    ap.add_argument("--tag", default="base")
    a = ap.parse_args()

    print("preprocessing...", flush=True)
    days = prep_days()
    print(f"{len(days)} days", flush=True)

    if a.validate:
        cfg = dict(div=1.5, move=10.0, exit=EXITS["trail20/20/5"])
        t = run_config(days, cfg, IS_YEARS | OOS_YEARS)
        s = stats(t)
        print("validate vs variant B (expect 13699 trades, net/lot -58.8, PF 0.926):")
        print(s)
        return

    if a.round2:
        grid = [dict(div=d, move=m, exit=ex, trend_align=al, windows=WIN2[w],
                     _label=dict(div=d, move=m, exit=en, align=al, win=w))
                for (d, m), (en, ex), al, w in itertools.product(
                    ENTRIES2, EXITS2.items(), [False, True], WIN2)]
        exits_by_name = EXITS2
    else:
        grid = [dict(div=d, move=m, exit=ex, trend_align=a.trend_align,
                     _label=dict(div=d, move=m, exit=en))
                for d, m, (en, ex) in itertools.product(
                    [2.0, 3.0, 4.0], [5.0, 10.0, 15.0], EXITS.items())]
        exits_by_name = EXITS

    rows = []
    for cfg in grid:
        label = cfg.pop("_label")
        s = stats(run_config(days, cfg, IS_YEARS))
        rows.append({**label, **s})
        print(f"{label}: {s.get('total', 0)}₹ n={s.get('trades', 0)} "
              f"pf={s.get('pf', '-')}", flush=True)

    df = pd.DataFrame(rows).sort_values("total", ascending=False)
    out = Path("results") / f"itm_div_sweep_IS_{a.tag}.csv"
    df.to_csv(out, index=False)
    print(f"\nsaved {out}\ntop 10 IS:\n{df.head(10).to_string(index=False)}")

    # OOS on top-8 IS configs (selection done on IS only)
    oos_rows = []
    for _, r in df.head(8).iterrows():
        cfg = dict(div=r["div"], move=r["move"], exit=exits_by_name[r["exit"]],
                   trend_align=bool(r.get("align", a.trend_align)),
                   windows=WIN2[r["win"]] if "win" in r else WINDOWS)
        s = stats(run_config(days, cfg, OOS_YEARS))
        oos_rows.append({k: r[k] for k in ("div", "move", "exit", "align", "win")
                         if k in r} | s)
    odf = pd.DataFrame(oos_rows)
    oout = Path("results") / f"itm_div_sweep_OOS_{a.tag}.csv"
    odf.to_csv(oout, index=False)
    print(f"\nOOS top-8:\n{odf.to_string(index=False)}\nsaved {oout}")


if __name__ == "__main__":
    main()
