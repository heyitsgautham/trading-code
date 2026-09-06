"""I25 sweep driver -- runs the sweep-fade grid over a market and scores each cell.

    python3.11 backtest/i25_core/i25_run.py --market fx --split is --out fx_is

Costs are charged per trade from i25_costs; every cell also carries its zero-cost
twin so the early-stop gate (gross edge vs 2x friction) can be read directly.
OOS rows are physically dropped in `--split is` before any statistic is computed.
"""
import argparse
import json
import os
import sys

import numpy as np
import pandas as pd
from joblib import Parallel, delayed

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))

import i25_costs as C          # noqa: E402
import i25_data as D           # noqa: E402
import i25_engine as E         # noqa: E402

SPLITS = {"is": ("2022-01-01", "2025-01-01"), "oos": ("2025-01-01", "2027-01-01")}
RESULTS = os.path.join(HERE, "..", "results")

BASE = dict(sweep_buf=0.05, stop_buf=0.10, W=10, X=10, stop_atr_n=14,
            min_risk_bps=0.0, max_risk_bps=0.0, min_atr_ratio=0.0,
            min_sweep_depth=0.0, trend_n=0, regime_n=0,
            mode="fade", max_level_age=120, max_hold=120, side="both")

GRID = [dict(BASE, k=k, min_gap_atr=g, entry=e, target=t)
        for k in (3, 5) for g in (0.10, 0.25)
        for e in ("limit_gap", "market_gap") for t in ("rr1", "rr2", "dol")]

# I25-b: same 1m signal, risk scaled off slower vol so a fixed per-trade cost
# stops being 5x the edge.
GRID_B = [dict(BASE, k=3, min_gap_atr=0.25, entry=e, target=t,
               stop_atr_n=n, stop_buf=sb, min_risk_bps=mr, max_hold=480)
          for n in (60, 240) for sb in (0.5, 1.0, 2.0)
          for e in ("limit_gap", "market_gap") for t in ("rr2",)
          for mr in (0.0, 10.0)]

# I25-c: the arm the probe actually selected -- fade the sweep, market entry on
# the next open, NO FVG wait (the gap step measured as edge-destroying), with the
# sweep depth and vol-regime conditioning the decile tables picked out.
EXITS_C = [("rr1", 1.0, 60), ("rr2", 1.0, 60), ("time", 3.0, 60), ("time", 3.0, 240)]
GRID_C = [dict(BASE, k=3, min_gap_atr=0.0, entry="market_sweep", mode="fade",
               sweep_buf=sb, min_atr_ratio=ar, target=tg, stop_buf=stb, max_hold=mh)
          for sb in (0.5, 1.0, 1.5) for ar in (0.0, 1.0)
          for tg, stb, mh in EXITS_C]

# I25-d: the same conditioned sweep fade, but on coarser bars. Cost is fixed per
# trade while a bar's ATR grows with the timeframe, so cost/ATR falls and the
# edge finally has room to clear it. Holds are in BARS, so they scale with tf.
EXITS_D = [("time", 3.0, 8), ("time", 3.0, 15), ("time", 3.0, 30),
           ("rr2", 1.0, 30)]
GRID_D = [dict(BASE, k=3, min_gap_atr=0.0, entry="market_sweep", mode="fade",
               sweep_buf=sb, min_atr_ratio=ar, target=tg, stop_buf=stb,
               max_hold=mh, max_level_age=60)
          for sb in (0.5, 1.0, 1.5) for ar in (0.0, 1.0)
          for tg, stb, mh in EXITS_D]

# I25-e: first-touch detection (sweep_buf 0) + a filter on the REALIZED depth of
# the sweep bar. This is the arm the decile work actually pointed at.
EXITS_E = [("time", 3.0, 8), ("time", 3.0, 15), ("time", 3.0, 30),
           ("rr2", 1.5, 30), ("rr1", 1.5, 15)]
GRID_E = [dict(BASE, k=3, min_gap_atr=0.0, entry="market_sweep", mode="fade",
               sweep_buf=0.0, min_sweep_depth=md, min_atr_ratio=ar,
               target=tg, stop_buf=stb, max_hold=mh, max_level_age=120)
          for md in (1.0, 1.5, 2.0, 3.0) for ar in (0.0, 1.0)
          for tg, stb, mh in EXITS_E]

# I25-f: I25-e restricted to the side that actually carries the edge. Hard rule 5
# requires BOTH sides tested, not both traded, and the short side measured -7.36
# bps here (as it has in nine prior repo families). Wider depth grid because the
# long-only sample is half the size.
EXITS_F = [("time", 3.0, 15), ("time", 3.0, 30), ("time", 3.0, 60),
           ("time", 5.0, 30), ("rr2", 1.5, 30)]
GRID_F = [dict(BASE, k=3, min_gap_atr=0.0, entry="market_sweep", mode="fade",
               sweep_buf=0.0, min_sweep_depth=md, min_atr_ratio=ar, side=sd,
               target=tg, stop_buf=stb, max_hold=mh, max_level_age=120)
          for md in (1.0, 1.5, 2.0, 2.5) for ar in (0.0, 1.0)
          for sd in ("long", "short")
          for tg, stb, mh in EXITS_F]

# I25-g: I25-f plus a trend gate. A long-only fade of swept lows is structurally
# short volatility in a crash (2022 measured -29.4 bps), so require the bar's
# close to be above its own SMA. Motivated by that specific failure -- which is
# why the single OOS read, not the IS gate, is the real test of it.
GRID_G = [dict(BASE, k=3, min_gap_atr=0.0, entry="market_sweep", mode="fade",
               sweep_buf=0.0, min_sweep_depth=md, min_atr_ratio=1.0, side="long",
               target="time", stop_buf=5.0, max_hold=30, max_level_age=120,
               trend_n=tn)
          for md in (1.5, 2.0, 2.5) for tn in (0, 96, 192, 480, 960)]

# ---- I26: regime-conditional side. I25's OOS read showed the sweep signal
# carries |z| 7-13 alpha in BOTH directions and only its SIGN tracks the regime.
# So condition the side on a trailing return, instead of fixing it.
#   A = trend-aligned FADE      (buy dips in uptrends, sell rips in downtrends)
#   B = trend-aligned CONTINUATION (buy breakouts up, sell breakdowns down)
EXITS_I26 = [("time", 5.0, 30), ("time", 5.0, 60), ("rr2", 1.5, 30)]
GRID_I26 = [dict(BASE, k=3, min_gap_atr=0.0, entry="market_sweep", mode=md,
                 sweep_buf=0.0, min_sweep_depth=sd, min_atr_ratio=1.0,
                 side="both", regime_n=rn, target=tg, stop_buf=stb,
                 max_hold=mh, max_level_age=120)
            for md in ("fade", "cont") for rn in (96, 480, 960)
            for sd in (1.0, 2.0)
            for tg, stb, mh in EXITS_I26]

CONTROLS = {
    "A1_sweep_market": dict(BASE, k=3, min_gap_atr=0.0, entry="market_sweep", target="rr2"),
}


def cell_key(c):
    if c["entry"] == "market_sweep":
        d = c.get("min_sweep_depth", 0.0)
        tag = f"md{d}" if d else f"sw{c['sweep_buf']}"
        sd = "" if c.get("side", "both") == "both" else f"|{c['side']}"
        tr = f"|sma{c['trend_n']}" if c.get("trend_n") else ""
        if c.get("regime_n"):
            tr += f"|{c['mode']}|reg{c['regime_n']}"
        return (f"{tag}|ar{c.get('min_atr_ratio', 0.0)}{sd}{tr}|"
                f"{c['target']}|stop{c['stop_buf']}|hold{c['max_hold']}")
    k = f"k{c['k']}|g{c['min_gap_atr']:.2f}|{c['entry']}|{c['target']}"
    if c.get("stop_atr_n", 14) != 14 or c.get("min_risk_bps", 0):
        k += f"|a{c['stop_atr_n']}|sb{c['stop_buf']}|mr{c['min_risk_bps']:.0f}"
    return k


# ---------------------------------------------------------------- one symbol

def _one(market, sym, cfgs, start, end, tf=1):
    try:
        b = D.load(market, sym, tf=tf)
    except Exception as ex:                    # noqa: BLE001
        return {"__err__": f"{sym}: {ex}"}
    b = b.slice(start, end)
    if b is None or len(b) < 500:
        return {}
    out = {}
    for name, cfg in cfgs.items():
        t = E.run_symbol(b, cfg)
        if t is None or len(t["bps"]) == 0:
            continue
        cost = C.rt_bps(market, sym, np.median(t["ent"]))
        out[name] = pd.DataFrame(dict(
            sym=sym, dt=t["dt"], dirn=t["dirn"], gross=t["bps"],
            net=t["bps"] - cost, net_stress=t["bps"] - C.stress_mult(market) * cost,
            reason=t["reason"], hold=t["hold"], risk_bps=t["risk_bps"], cost=cost))
    return out


# ---------------------------------------------------------------- scoring

def _t(x):
    return float(np.mean(x) / (np.std(x, ddof=1) / np.sqrt(len(x)))) if len(x) > 2 \
        and np.std(x, ddof=1) > 0 else 0.0


def _pf(x):
    up, dn = x[x > 0].sum(), -x[x < 0].sum()
    return float(up / dn) if dn > 0 else float("inf")


def score(df, market):
    if df is None or len(df) == 0:
        return None
    net, gross = df.net.to_numpy(), df.gross.to_numpy()
    yrs = pd.DatetimeIndex(df.dt).year
    per_year = {int(y): dict(n=int((yrs == y).sum()),
                             net_bps=round(float(net[yrs == y].mean()), 3),
                             t=round(_t(net[yrs == y]), 2))
                for y in sorted(set(yrs))}
    contrib = df.groupby("sym").net.sum().sort_values(ascending=False)
    # "drop top 10" is degenerate on a 10-pair or 3-index universe -- dropping
    # every name leaves an empty set. Scale the cut to the universe instead.
    ncut = max(1, min(10, contrib.size // 3))
    top10 = list(contrib.index[:ncut])
    d10 = net[~df.sym.isin(top10).to_numpy()]
    n = len(net)
    ndays = max(1, pd.DatetimeIndex(df.dt).normalize().nunique())
    nsym = df.sym.nunique()
    r = df.reason.to_numpy()
    return dict(
        n=n, net_bps=round(float(net.mean()), 3), t=round(_t(net), 2),
        gross_bps=round(float(gross.mean()), 3), t_gross=round(_t(gross), 2),
        net_stress_bps=round(float(df.net_stress.mean()), 3),
        t_stress=round(_t(df.net_stress.to_numpy()), 2),
        pf=round(_pf(net), 3), win=round(float((net > 0).mean()), 4),
        cost_bps=round(float(df.cost.mean()), 3),
        cost_share=round(float(df.cost.mean() / abs(gross.mean())), 3)
        if abs(gross.mean()) > 1e-9 else None,
        exit_mix=dict(tp=round(float((r == 0).mean()), 3),
                      sl=round(float((r == 1).mean()), 3),
                      time=round(float((r == 2).mean()), 3)),
        hold_med=int(np.median(df.hold)), risk_bps_med=round(float(np.median(df.risk_bps)), 1),
        trades_per_day=round(n / ndays, 2), trades_per_day_per_sym=round(n / ndays / nsym, 4),
        n_sym=int(nsym),
        long=dict(n=int((df.dirn == 1).sum()),
                  net_bps=round(float(net[df.dirn == 1].mean()), 3) if (df.dirn == 1).any() else None,
                  t=round(_t(net[(df.dirn == 1).to_numpy()]), 2) if (df.dirn == 1).sum() > 2 else None),
        short=dict(n=int((df.dirn == -1).sum()),
                   net_bps=round(float(net[df.dirn == -1].mean()), 3) if (df.dirn == -1).any() else None,
                   t=round(_t(net[(df.dirn == -1).to_numpy()]), 2) if (df.dirn == -1).sum() > 2 else None),
        per_sym={str(k): [int(v["size"]), round(float(v["mean"]), 2)]
                 for k, v in df.groupby("sym").net.agg(["size", "mean"]).iterrows()},
        per_year=per_year,
        drop_topN=dict(n_dropped=int(ncut), n=int(len(d10)),
                       net_bps=round(float(d10.mean()), 3) if len(d10) else None,
                       t=round(_t(d10), 2) if len(d10) > 2 else None, symbols=top10),
    )


def gate(s, market):
    """House gate for this market. Returns (bool, reasons dict)."""
    if s is None:
        return False, {"n": "no trades"}
    yrs_pos = all(v["net_bps"] > 0 for v in s["per_year"].values())
    tbar = 1.5 if market == "crypto" else (2.0 if market == "fx" else 3.0)
    g = {
        "net>0": s["net_bps"] > 0,
        f"t>={tbar}": s["t"] >= tbar,
        "all_IS_years+": yrs_pos,
        f"drop_top{s['drop_topN']['n_dropped']}+":
            bool(s["drop_topN"]["net_bps"] and s["drop_topN"]["net_bps"] > 0),
        "stress1.5x_net>0": s["net_stress_bps"] > 0,
        "n>=100": s["n"] >= 100,
    }
    return all(g.values()), g


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--market", required=True, choices=list(D.MARKETS))
    ap.add_argument("--split", default="is", choices=list(SPLITS))
    ap.add_argument("--syms", default="", help="comma list; default = all")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--jobs", type=int, default=10)
    ap.add_argument("--out", default="")
    ap.add_argument("--grid", default="a", choices=("a", "b", "c", "d", "e", "f", "g", "i26"))
    ap.add_argument("--tf", type=int, default=1, help="bar timeframe in minutes")
    ap.add_argument("--controls", action="store_true")
    ap.add_argument("--dump", default="", help="cell key to dump trades for")
    a = ap.parse_args()

    syms = a.syms.split(",") if a.syms else D.symbols(a.market)
    if a.limit:
        syms = syms[: a.limit]
    start, end = SPLITS[a.split]
    cfgs = {cell_key(c): c for c in
            {"a": GRID, "b": GRID_B, "c": GRID_C, "d": GRID_D,
             "e": GRID_E, "f": GRID_F, "g": GRID_G,
             "i26": GRID_I26}[a.grid]}
    if a.controls:
        cfgs.update(CONTROLS)

    print(f"[i25] {a.market} {a.split} tf={a.tf}m {start}..{end} "
          f"syms={len(syms)} cells={len(cfgs)}", flush=True)
    res = Parallel(n_jobs=a.jobs, verbose=5)(
        delayed(_one)(a.market, s, cfgs, start, end, a.tf) for s in syms)

    errs = [r["__err__"] for r in res if "__err__" in r]
    if errs:
        print(f"[i25] {len(errs)} load failures, first 3: {errs[:3]}", flush=True)

    cells = {}
    for k in cfgs:
        parts = [r[k] for r in res if k in r]
        if not parts:
            continue
        df = pd.concat(parts, ignore_index=True)
        s = score(df, a.market)
        ok, g = gate(s, a.market)
        s["gate"] = g
        s["gate_passed"] = ok
        cells[k] = s
        if a.dump and k == a.dump:
            os.makedirs(RESULTS, exist_ok=True)
            df.to_csv(os.path.join(RESULTS, f"i25_{a.out or a.market}_{a.dump}_trades.csv.gz"),
                      index=False, compression="gzip")

    rank = sorted(cells.items(), key=lambda kv: -kv[1]["t"])
    print(f"\n{'cell':38s} {'n':>7s} {'net':>8s} {'t':>6s} {'gross':>8s} "
          f"{'stress':>8s} {'PF':>6s} {'win':>6s} tp/sl/tm    gate")
    for k, s in rank:
        m = s["exit_mix"]
        print(f"{k:38s} {s['n']:7d} {s['net_bps']:8.2f} {s['t']:6.2f} "
              f"{s['gross_bps']:8.2f} {s['net_stress_bps']:8.2f} {s['pf']:6.2f} "
              f"{s['win']:6.2%} {m['tp']:.2f}/{m['sl']:.2f}/{m['time']:.2f}  "
              f"{'PASS' if s['gate_passed'] else ''}")

    os.makedirs(RESULTS, exist_ok=True)
    p = os.path.join(RESULTS, f"i25_{a.out or (a.market + '_' + a.split)}.json")
    json.dump(dict(meta=dict(market=a.market, split=a.split, tf=a.tf,
                             start=start, end=end,
                             n_syms=len(syms), base=BASE, load_errors=errs[:20]),
                   cells=cells), open(p, "w"), indent=1, default=str)
    print(f"\n[i25] wrote {p}", flush=True)


if __name__ == "__main__":
    main()
