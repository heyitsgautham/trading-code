#!/usr/bin/env python3
"""Options strategy - Stage B/C: simulate ATM option buys on Stage-A triggers.

Trigger (from Stage A, IS-selected): first checkpoint of the day (10:15 or
11:15) where |move from prev close| >= 2.5% AND relative volume >= 1.5.
Buy ATM CE on an up-move / ATM PE on a down-move at the NEXT 15m bar's open.
1 lot per trade (premium ~Rs.30-60k). Strictly intraday: everything exits by
the 15:15 bar.

Exit grid (tuned on IS < 2025-01-01, judged on OOS):
  eod         hold to 15:15
  sl30_tp60   premium -30% stop / +60% target (checked on 15m closes)
  sl40_tp100  premium -40% / +100%
  trail35     exit if sellable premium falls 35% from its peak
  sl30_eod    -30% stop only, else hold to 15:15

Then a Rs.5L capital replay: max 4 concurrent lots, premium must fit in cash.
All premiums are Black-Scholes-modeled (see opt_engine.py) - not market data.
"""
import json

import numpy as np
import pandas as pd

from backtest import DATA_DIR, RESULTS_DIR, load_1m, resample
from opt_engine import OptionTrade, realized_iv

IS_END = "2025-01-01"
MOVE_MIN, RVOL_MIN = 2.5, 1.5
CHECKPOINTS = ("10:15", "11:15")
SQ = "15:15"
VARIANTS = ("eod", "sl30_tp60", "sl40_tp100", "trail35", "sl30_eod")
CAPITAL = 500_000
MAX_SLOTS = 4


def liquid_universe(n=60):
    return json.loads((RESULTS_DIR / "liquid_universe.json").read_text())[:n]


def gen_trades(sym, half_spread=0.005):
    df = resample(load_1m(sym), 15)
    df["date"] = df["datetime"].dt.date
    df["t"] = df["datetime"].dt.strftime("%H:%M")
    days = list(df.groupby("date", sort=True))
    daily_close = pd.Series({d: g["close"].iloc[-1] for d, g in days})
    iv = realized_iv(daily_close)
    avgvol = pd.Series({d: g["volume"].sum() for d, g in days}).rolling(20).mean().shift(1)
    prev_close = daily_close.shift(1)

    out = []
    for d, g in days:
        pc, av, v_iv = prev_close.get(d), avgvol.get(d), iv.get(d)
        if not pc or not av or pd.isna(pc) or pd.isna(av) or pd.isna(v_iv):
            continue
        g = g.reset_index(drop=True)
        sqi = g.index[g["t"] >= SQ]
        if len(sqi) == 0:
            continue
        sqi = sqi[0]
        cumv = g["volume"].cumsum()
        frac = (np.arange(len(g)) + 1) / 25.0
        trig = None
        for cp in CHECKPOINTS:
            idx = g.index[g["t"] == cp]
            if len(idx) == 0:
                continue
            i = idx[0]
            mv = (float(g["close"].iloc[i]) - pc) / pc * 100
            rv = cumv.iloc[i] / (av * frac[i]) if av > 0 else 0
            if abs(mv) >= MOVE_MIN and rv >= RVOL_MIN:
                trig = (i, 1 if mv > 0 else -1)
                break
        if trig is None or trig[0] + 2 >= sqi:
            continue
        i, dirn = trig
        e = i + 1
        tr = OptionTrade(float(g["open"].iloc[e]), g["datetime"].iloc[e],
                         v_iv, call=(dirn > 0), half_spread=half_spread)
        # sellable premium path on bar closes from entry bar to squareoff bar
        path = []
        for j in range(e, sqi + 1):
            S = float(g["open"].iloc[j]) if j == sqi else float(g["close"].iloc[j])
            fair = tr.premium_at(S, g["datetime"].iloc[j])
            path.append((j, S, fair * (1 - tr.hs)))
        ep = tr.entry_prem
        for variant in VARIANTS:
            exit_j, reason = sqi, "eod"
            peak = ep
            for j, S, sell in path[:-1]:
                pct = (sell - ep) / ep
                peak = max(peak, sell)
                if variant == "sl30_tp60" and (pct <= -0.30 or pct >= 0.60):
                    exit_j, reason = j, ("stop" if pct <= -0.30 else "target")
                    break
                if variant == "sl40_tp100" and (pct <= -0.40 or pct >= 1.00):
                    exit_j, reason = j, ("stop" if pct <= -0.40 else "target")
                    break
                if variant == "trail35" and sell <= peak * 0.65:
                    exit_j, reason = j, "trail"
                    break
                if variant == "sl30_eod" and pct <= -0.30:
                    exit_j, reason = j, "stop"
                    break
            S_x = float(g["open"].iloc[sqi]) if exit_j == sqi else float(g["close"].iloc[exit_j])
            net, xp, pct = tr.close(S_x, g["datetime"].iloc[exit_j])
            out.append({"symbol": sym, "variant": variant,
                        "dir": "CE" if dirn > 0 else "PE",
                        "entry_time": str(g["datetime"].iloc[e]),
                        "exit_time": str(g["datetime"].iloc[exit_j]),
                        "outlay": round(ep * tr.lot), "net": round(net),
                        "pct_prem": round(pct, 1), "exit_reason": reason})
    return out


def stats(tdf):
    if tdf is None or len(tdf) == 0:
        return {"trades": 0}
    net = tdf["net"]
    w = net[net > 0]
    t = net.mean() / net.std() * np.sqrt(len(net)) if len(net) > 1 and net.std() else 0
    return {"trades": len(tdf), "win%": round(100 * (net > 0).mean(), 1),
            "pf": round(w.sum() / abs(net[net <= 0].sum()), 2) if (net <= 0).any() else None,
            "avg_net": round(net.mean()), "avg_pct_prem": round(tdf["pct_prem"].mean(), 1),
            "tstat": round(t, 2), "total": round(net.sum()),
            "avg_outlay": round(tdf["outlay"].mean())}


def table(title, rows):
    print(f"\n--- {title} ---")
    cols = ["trades", "win%", "pf", "avg_net", "avg_pct_prem", "tstat", "total", "avg_outlay"]
    print(f"{'config':22} " + " ".join(f"{c:>12}" for c in cols))
    for k, s in rows:
        print(f"{k:22} " + " ".join(f"{str(s.get(c, '-')):>12}" for c in cols))


def replay_5L(tdf):
    tdf = tdf.sort_values("entry_time").reset_index(drop=True)
    cash, open_pos, taken = CAPITAL, [], []
    for t in tdf.itertuples():
        done = [(x, o, n) for x, o, n in open_pos if x <= t.entry_time]
        open_pos = [(x, o, n) for x, o, n in open_pos if x > t.entry_time]
        for x, o, n in done:               # credit outlay + P&L back on exit
            cash += o + n
        if len(open_pos) < MAX_SLOTS and t.outlay <= cash:
            cash -= t.outlay
            open_pos.append((t.exit_time, t.outlay, t.net))
            taken.append(t)
    return pd.DataFrame(taken)


def main():
    syms = liquid_universe()
    all_tr = []
    for k, sym in enumerate(syms, 1):
        try:
            all_tr.extend(gen_trades(sym))
        except Exception as e:
            print(f"  {sym}: SKIP ({e})", flush=True)
        if k % 15 == 0 or k == len(syms):
            print(f"  ({k}/{len(syms)}) {sym}  rows {len(all_tr):,}", flush=True)
    tdf = pd.DataFrame(all_tr)
    tdf.to_csv(RESULTS_DIR / "opt_trades.csv.gz", index=False, compression="gzip")

    is_t = tdf[tdf["entry_time"] < IS_END]
    oos_t = tdf[tdf["entry_time"] >= IS_END]
    table("IS (2022-24) by variant",
          [(v, stats(is_t[is_t["variant"] == v])) for v in VARIANTS])
    table("IS by direction (eod)",
          [(d, stats(is_t[(is_t["variant"] == "eod") & (is_t["dir"] == d)]))
           for d in ("CE", "PE")])
    table("OOS (2025-26) by variant — the honest numbers",
          [(v, stats(oos_t[oos_t["variant"] == v])) for v in VARIANTS])
    table("OOS by direction (eod)",
          [(d, stats(oos_t[(oos_t["variant"] == "eod") & (oos_t["dir"] == d)]))
           for d in ("CE", "PE")])

    # CE-only cut (long bias survives OOS; PE shorts die like everywhere else)
    table("CE-only by variant (IS)",
          [(v, stats(is_t[(is_t["variant"] == v) & (is_t["dir"] == "CE")]))
           for v in VARIANTS])
    table("CE-only by variant (OOS)",
          [(v, stats(oos_t[(oos_t["variant"] == v) & (oos_t["dir"] == "CE")]))
           for v in VARIANTS])

    # Rs.5L replays: best IS variant both-sides, and CE-only
    best = max(VARIANTS, key=lambda v: stats(is_t[is_t["variant"] == v]).get("tstat", -99))
    for label, bt in ((f"{best} CE+PE", tdf[tdf["variant"] == best]),
                      (f"{best} CE-only", tdf[(tdf["variant"] == best)
                                              & (tdf["dir"] == "CE")])):
        port = replay_5L(bt)
        daily = port.groupby(port["exit_time"].str[:10])["net"].sum()
        eq = daily.cumsum()
        dd = (eq - eq.cummax()).min()
        span = (pd.Timestamp(daily.index[-1]) - pd.Timestamp(daily.index[0])).days
        print(f"\n== Rs.5L replay | {label} | {MAX_SLOTS} slots ==")
        print(f"  taken {len(port):,}/{len(bt):,} | net {daily.sum():+,.0f} "
              f"({100 * daily.sum() / CAPITAL:+.1f}% | "
              f"{daily.sum() / CAPITAL * 365 / span * 100:+.1f}%/yr) | "
              f"maxDD {dd:+,.0f} ({100 * dd / CAPITAL:+.1f}%)")
        for y, g in port.groupby(port["exit_time"].str[:4]):
            print(f"    {y}: {g['net'].sum():+10,.0f}  (n={len(g)})")


if __name__ == "__main__":
    main()
