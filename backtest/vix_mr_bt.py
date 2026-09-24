"""India VIX spike-and-revert, long NIFTY/BANKNIFTY futures proxy on VIX percentile-rank entry.

Plan: ksi-plans/vix-mean-reversion.md
Brief: shared ksi-plans backtest round (BRIEF.md)

VIX daily bars are derived from `idx_1m/INDIAVIX.parquet` (NOT the shipped
`data/idx/INDIAVIX_daily.csv.gz`, which DATA-INVENTORY flags as date-shifted).
Because nse_index 1m bars break sessions on a >60min gap, each session id in
the 1m loader is exactly one trading day, so grouping by `sess` gives clean
daily OHLC with no separate resample step.

Entry: VIX closes with a trailing percentile rank >= (long) or <= 100-thresh
(short, the complacency mirror) -> filled at next day's open, on NIFTY or
BANKNIFTY (spot proxy for the futures leg, per repo convention).
Target: VIX closes below its own trailing SMA20 -> exit at next day's open.
Stop: fixed ATR(14) multiple of the instrument. Trailing arm ratchets the
stop once unrealised profit clears 1x ATR.
Concurrency capped at one open position: the scan resumes the day after a
trade exits.

The decisive check per the plan and BRIEF rule 7: net every trade against
buy-and-hold over that trade's own window (dirn-agnostic long exposure),
not a random-entry null (RESEARCH-LOG SS41c says that does not settle beta).
"""
import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from i25_core import i25_costs as C   # noqa: E402
from i25_core import i25_data as D    # noqa: E402

RESULTS = os.path.join(os.path.dirname(__file__), "results")
SPLITS = {"is": ("2022-01-01", "2025-01-01"), "oos": ("2025-01-01", "2027-01-01")}


# ---------------------------------------------------------------- data

def daily_bars(sym):
    b = D.load("nse_index", sym)
    df = pd.DataFrame(dict(sess=b.sess, dt=b.dt, o=b.o, h=b.h, l=b.l, c=b.c))
    g = (df.groupby("sess", sort=True)
           .agg(date=("dt", "first"), o=("o", "first"), h=("h", "max"),
                l=("l", "min"), c=("c", "last"))
           .reset_index(drop=True))
    g["date"] = pd.to_datetime(g["date"]).dt.normalize()
    return g


def atr14(h, l, c):
    prev_c = np.r_[c[0], c[:-1]]
    tr = np.maximum(h - l, np.maximum(np.abs(h - prev_c), np.abs(l - prev_c)))
    return pd.Series(tr).rolling(14, min_periods=14).mean().to_numpy()


def pct_rank_trailing(x, lookback):
    s = pd.Series(x)
    return s.rolling(lookback, min_periods=lookback).apply(
        lambda w: (w <= w[-1]).sum() / len(w) * 100.0, raw=True).to_numpy()


def build(sym):
    vix = daily_bars("INDIAVIX")[["date", "c"]].rename(columns={"c": "vix_c"})
    inst = daily_bars(sym)
    df = inst.merge(vix, on="date", how="inner").sort_values("date").reset_index(drop=True)
    df["atr"] = atr14(df.h.to_numpy(), df.l.to_numpy(), df.c.to_numpy())
    df["vix_sma20"] = df.vix_c.rolling(20, min_periods=20).mean()
    df["vix_below_sma"] = (df.vix_c < df.vix_sma20).to_numpy()
    return df


# ---------------------------------------------------------------- simulate

def simulate(df, pr, side, entry_pct, atr_mult, trail, start, end, cost_bps):
    """One IS or OOS scan. Entry signal day must fall inside [start,end); a
    trade opened inside the window is allowed to run to its natural exit."""
    n = len(df)
    o, h, l, c = df.o.to_numpy(), df.h.to_numpy(), df.l.to_numpy(), df.c.to_numpy()
    atr = df.atr.to_numpy()
    tsig = df.vix_below_sma.to_numpy()
    dates = df.date.to_numpy()
    m0, m1 = np.datetime64(start), np.datetime64(end)
    dirn = 1 if side == "long" else -1
    trades = []
    i = 0
    while i < n - 1:
        if not (m0 <= dates[i] < m1):
            i += 1
            continue
        sig = (pr[i] >= entry_pct) if side == "long" else (pr[i] <= 100 - entry_pct)
        if not sig or np.isnan(pr[i]) or np.isnan(atr[i]):
            i += 1
            continue
        ent_i = i + 1
        if ent_i >= n or np.isnan(atr[ent_i]):
            i += 1
            continue
        ent_px = o[ent_i]
        stop = ent_px - dirn * atr_mult * atr[ent_i]
        peak = ent_px
        exit_i = exit_px = reason = None
        j = ent_i
        while j < n:
            hit = (l[j] <= stop) if dirn == 1 else (h[j] >= stop)
            if hit:
                exit_i, exit_px, reason = j, stop, "SL"
                break
            if j > ent_i and tsig[j - 1]:
                exit_i, exit_px, reason = j, o[j], "TP"
                break
            if trail:
                if dirn == 1:
                    peak = max(peak, h[j])
                    if peak - ent_px >= atr[ent_i]:
                        stop = max(stop, peak - atr_mult * atr[ent_i])
                else:
                    peak = min(peak, l[j])
                    if ent_px - peak >= atr[ent_i]:
                        stop = min(stop, peak + atr_mult * atr[ent_i])
            j += 1
        else:
            exit_i, exit_px, reason = n - 1, c[n - 1], "EOD"
        gross = dirn * (exit_px - ent_px) / ent_px * 1e4
        net = gross - cost_bps
        bh = (c[exit_i] - o[ent_i]) / o[ent_i] * 1e4     # matched-window passive long
        trades.append(dict(
            entry_date=str(dates[ent_i])[:10], exit_date=str(dates[exit_i])[:10],
            year=int(str(dates[ent_i])[:4]), dirn=dirn, reason=reason,
            hold_days=int(exit_i - ent_i), gross_bps=float(gross), net_bps=float(net),
            bh_bps=float(bh), excess_bps=float(net - bh)))
        i = exit_i + 1
    return trades


# ---------------------------------------------------------------- stats / gates

def tstat(x):
    x = np.asarray(x, float)
    if len(x) < 2 or x.std(ddof=1) == 0:
        return 0.0
    return float(x.mean() / (x.std(ddof=1) / np.sqrt(len(x))))


def summarize(trades):
    if not trades:
        return dict(n=0)
    net = np.array([t["net_bps"] for t in trades])
    excess = np.array([t["excess_bps"] for t in trades])
    years = sorted(set(t["year"] for t in trades))
    by_year = {y: float(np.mean([t["net_bps"] for t in trades if t["year"] == y]))
               for y in years}
    excess_by_year = {y: float(np.mean([t["excess_bps"] for t in trades if t["year"] == y]))
                       for y in years}
    order = np.argsort(-net)
    drop10 = net[order[10:]] if len(net) > 10 else net[order[len(net):]]
    exit_mix = {r: sum(1 for t in trades if t["reason"] == r) / len(trades)
                for r in ("SL", "TP", "EOD")}
    return dict(
        n=len(trades), net_bps=float(net.mean()), t=tstat(net),
        by_year=by_year, excess_bps=float(excess.mean()), excess_t=tstat(excess),
        excess_by_year=excess_by_year, all_years_positive=all(v > 0 for v in by_year.values()),
        all_years_beat_bh=all(v > 0 for v in excess_by_year.values()),
        drop10_positive=bool(len(drop10) == 0 or drop10.mean() > 0),
        avg_hold=float(np.mean([t["hold_days"] for t in trades])),
        exit_mix=exit_mix,
    )


def gate(summ, stress_summ):
    if summ["n"] < 5:
        return False, "n<5"
    checks = {
        "net_positive": summ["net_bps"] > 0,
        "t>=2": summ["t"] >= 2,
        "every_year_positive": summ["all_years_positive"],
        "drop10_positive": summ["drop10_positive"],
        "stress_1.5x_positive": stress_summ["net_bps"] > 0,
        "beats_bh_every_year": summ["all_years_beat_bh"],
    }
    ok = all(checks.values())
    return ok, checks


# ---------------------------------------------------------------- grid

LOOKBACKS = [10, 20, 40]
ENTRY_PCTS = [90.0, 95.0, 97.5]
ATR_MULTS = [1.5, 2.5, 3.5]
SYMS = ["NIFTY", "BANKNIFTY"]
SIDES = ["long", "short"]
STOPS = ["fixed", "trail"]


def run_grid(split):
    start, end = SPLITS[split]
    data = {}
    prcache = {}
    for sym in SYMS:
        df = build(sym)
        data[sym] = df
        for lb in LOOKBACKS:
            prcache[(sym, lb)] = pct_rank_trailing(df.vix_c.to_numpy(), lb)

    rows = []
    for sym in SYMS:
        df = data[sym]
        med_px = float(df.c.median())
        cost = C.rt_bps("nse_index", sym, med_px)
        for side in SIDES:
            for stop in STOPS:
                trail = stop == "trail"
                for lb in LOOKBACKS:
                    pr = prcache[(sym, lb)]
                    for ep in ENTRY_PCTS:
                        for am in ATR_MULTS:
                            trades = simulate(df, pr, side, ep, am, trail, start, end, cost)
                            trades_stress = simulate(df, pr, side, ep, am, trail, start, end, cost * 1.5)
                            summ = summarize(trades)
                            stress = summarize(trades_stress)
                            if summ["n"] == 0:
                                continue
                            ok, checks = gate(summ, stress) if summ["n"] >= 5 else (False, {})
                            rows.append(dict(sym=sym, side=side, stop=stop, lookback=lb,
                                              entry_pct=ep, atr_mult=am, cost_bps=cost,
                                              gate_pass=ok, gate_checks=checks, **summ))
    return rows


def buyhold(sym, start, end):
    df = build(sym)
    m = (df.date >= start) & (df.date < end)
    sub = df[m]
    if len(sub) < 2:
        return None
    total_bps = (sub.c.iloc[-1] - sub.o.iloc[0]) / sub.o.iloc[0] * 1e4
    n_days = len(sub)
    return dict(total_bps=float(total_bps), n_days=n_days,
                bps_per_day=float(total_bps / n_days),
                start=str(sub.date.iloc[0])[:10], end=str(sub.date.iloc[-1])[:10])


# ---------------------------------------------------------------- main

def main(split):
    start, end = SPLITS[split]
    os.makedirs(RESULTS, exist_ok=True)

    bh = {sym: buyhold(sym, start, end) for sym in SYMS}

    rows = run_grid(split)
    rows.sort(key=lambda r: (-r["gate_pass"], -r.get("t", -99)))

    out = dict(split=split, window=[start, end], buy_and_hold=bh, cells=rows)
    tag = f"vix_mr_{split}"
    with open(os.path.join(RESULTS, f"{tag}.json"), "w") as f:
        json.dump(out, f, indent=2, default=str)

    lines = [f"# VIX mean reversion -- {split.upper()} {start}..{end}", ""]
    lines.append("## Buy-and-hold benchmark (passive long, same window)")
    lines.append("| sym | total bps | n days | bps/day |")
    lines.append("|---|---|---|---|")
    for sym, b in bh.items():
        if b:
            lines.append(f"| {sym} | {b['total_bps']:.1f} | {b['n_days']} | {b['bps_per_day']:.3f} |")
    lines.append("")
    lines.append("## Top 20 cells by IS t-stat")
    lines.append("| sym | side | stop | lookback | entry_pct | atr_mult | n | net_bps | t | excess_bps | excess_t | gate |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in rows[:20]:
        lines.append(f"| {r['sym']} | {r['side']} | {r['stop']} | {r['lookback']} | "
                      f"{r['entry_pct']} | {r['atr_mult']} | {r['n']} | {r['net_bps']:.2f} | "
                      f"{r['t']:.2f} | {r['excess_bps']:.2f} | {r['excess_t']:.2f} | {r['gate_pass']} |")
    lines.append("")
    n_pass = sum(1 for r in rows if r["gate_pass"])
    lines.append(f"Cells passing all gates: {n_pass} / {len(rows)}")
    with open(os.path.join(RESULTS, f"{tag}.md"), "w") as f:
        f.write("\n".join(lines) + "\n")

    print(f"wrote results/{tag}.json and .md ({len(rows)} cells, {n_pass} pass gate)")
    return out


def _demo():
    df = build("NIFTY")
    assert len(df) > 1000, len(df)
    assert df.atr.notna().sum() > 500
    pr = pct_rank_trailing(df.vix_c.to_numpy(), 20)
    assert np.nanmax(pr[20:]) <= 100.0 and np.nanmin(pr[20:]) >= 0.0
    trades = simulate(df, pr, "long", 95.0, 2.0, False, "2022-01-01", "2025-01-01", 14.35)
    assert isinstance(trades, list)
    if trades:
        t0 = trades[0]
        assert set(["net_bps", "bh_bps", "excess_bps", "reason"]).issubset(t0.keys())
    print(f"_demo ok: {len(trades)} IS long/fixed NIFTY trades at lb20/ep95/atr2.0")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["is", "oos"], default="is")
    ap.add_argument("--demo", action="store_true")
    args = ap.parse_args()
    if args.demo:
        _demo()
    else:
        main(args.split)
