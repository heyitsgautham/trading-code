"""Optimise the FULL three-condition ICT system on the I2 base.

C1 HTF = Daily  : respecting gaps in-direction + heading toward a major swing (DOL)
C2 MTF = 60m    : pullback taps an untested FVG / rejection wick / CISD
C3 LTF = 15m    : candle body closes through an opposing FVG (inversion FVG)

§12c showed the stack wins on liquid-50 (+57.4) but loses breadth on all-210, using ONE
C1 parameterisation. This sweeps C1 to find out whether that was a parameter artefact.

Discipline: `--stage sweep` computes IS ONLY (OOS is never touched). Pick a winner from
that, then `--stage confirm --arm <name>` for a single OOS read.

  ./ict_three_opt.py --stage sweep --universe liquid50
  ./ict_three_opt.py --stage sweep --universe all210
  ./ict_three_opt.py --stage confirm --arm <name> --universe liquid50
"""
import argparse
import itertools
import json
import os
import sys
from multiprocessing import Pool

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from engine.data import load_1m, resample, universe, RESULTS_DIR   # noqa: E402
from smc_bt import prep, build_events, simulate, stats, split      # noqa: E402
import ict_core as ic                                              # noqa: E402

I2 = {"adx": 20, "align": False, "dir": 1, "entry": "mkt", "hor": "o1", "rr": 1.5,
      "size": 25, "stop": "swing", "tag": "CHoCH", "val": 16, "vr": 1.5,
      "win": (600, 870), "zone": None}
GAP_ATR, IFVG_AGE = 0.10, 30
W_TRIG, W_MTF, MTF_MIN = 8, 24, 60          # C2/C3 held at their §12c settings

K_SWINGS = (2, 3, 5)
LOOKBACKS = (20, 40, 60)
DOL_ATRS = (0.0, 0.5, 1.0)


def c1_specs():
    """Deduplicated C1 parameterisations. fvg half ignores k_swing/min_dol_atr;
    dol half ignores fvg_lookback."""
    out = [("fvg", None, lb, None) for lb in LOOKBACKS]
    out += [("dol", k, None, dv) for k, dv in itertools.product(K_SWINGS, DOL_ATRS)]
    out += [("both", k, lb, dv)
            for k, lb, dv in itertools.product(K_SWINGS, LOOKBACKS, DOL_ATRS)]
    return out


def c1_name(spec):
    kind, k, lb, dv = spec
    return f"C1{kind}" + (f"_k{k}" if k else "") + (f"_lb{lb}" if lb else "") + \
           (f"_d{dv}" if dv is not None else "")


def masks_for(d, sym):
    """All per-15m-bar condition masks for one symbol."""
    o, h, l, c, a = d["o"], d["h"], d["l"], d["c"], d["a14"]
    n = d["n"]
    ifvg15 = ic.ifvg_triggers(o, h, l, c, a, GAP_ATR, False, IFVG_AGE)[0]

    raw = load_1m(sym, ca_adjust=True, muhurat_filter=True, cache=True).copy()
    ts15 = d["ts"].astype("datetime64[ns]")
    close15 = ts15 + np.timedelta64(15, "m")

    # --- C2: MTF POI tap, flagged at the first 15m bar after the MTF bar closes
    tap = np.zeros(n, bool)
    f = resample(raw, MTF_MIN)
    if len(f) > 50:
        oo, hh, ll, cc = (f[k].to_numpy() for k in ("open", "high", "low", "close"))
        t = ic.mtf_taps(oo, hh, ll, cc, ic.atr(hh, ll, cc),
                        ("fvg", "wick", "cisd"), GAP_ATR, 0.5, 2, 60)[0]
        known = f["datetime"].to_numpy()[t] + np.timedelta64(MTF_MIN, "m")
        j = np.searchsorted(close15, known, side="left")
        tap[j[j < n]] = True

    # --- C1: daily, every parameterisation, always lagged one day
    raw["date"] = raw["datetime"].dt.normalize()
    dd = raw.groupby("date").agg(open=("open", "first"), high=("high", "max"),
                                 low=("low", "min"), close=("close", "last"))
    do, dh, dl, dc = (dd[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    c1 = {}
    if len(dc) >= 60:
        da = ic.atr(dh, dl, dc)
        day = np.minimum(d["day_id"], len(dc) - 1)
        cache = {}
        for spec in c1_specs():
            kind, k, lb, dv = spec
            key = (k or 3, lb or 40, dv if dv is not None else 0.5)
            if key not in cache:
                cache[key] = ic.htf_components(do, dh, dl, dc, da, key[0], GAP_ATR,
                                               key[1], key[2])
            fu, du = cache[key][0], cache[key][1]
            v = fu if kind == "fvg" else du if kind == "dol" else (fu & du)
            c1[c1_name(spec)] = np.concatenate([[False], v[:-1]])[day]
    else:
        for spec in c1_specs():
            c1[c1_name(spec)] = np.zeros(n, bool)
    return ifvg15, tap, c1


def _any(mask, lo, hi):
    lo = max(0, lo)
    return bool(mask[lo:hi + 1].any()) if hi >= lo else False


def run_symbol(job):
    sym, slip, arms_wanted = job
    try:
        d = prep(sym, "15")
        if d is None:
            return {}
        evs, biases, opp_next = build_events(d, [I2["size"]])
        ifvg15, tap, c1 = masks_for(d, sym)
        sz = I2["size"]
        ev = evs[sz]

        def sim(pred):
            sub = dict(evs)
            sub[sz] = [e for e in ev if pred(e)]
            return simulate(d, sub, biases, opp_next, I2, slip)

        c3 = lambda e: _any(ifvg15, e["i"] - W_TRIG + 1, e["i"])
        c2 = lambda e: _any(tap, e["i"] - W_MTF + 1, e["i"])
        out = {}
        if arms_wanted is None or "baseline" in arms_wanted:
            out["baseline"] = simulate(d, evs, biases, opp_next, I2, slip)
        if arms_wanted is None or "C2+C3" in arms_wanted:
            out["C2+C3"] = sim(lambda e: c2(e) and c3(e))
        if arms_wanted is None or "C3only" in arms_wanted:
            out["C3only"] = sim(c3)
        for nm, m in c1.items():
            full = f"{nm}+C2+C3"
            if arms_wanted is not None and full not in arms_wanted:
                continue
            out[full] = sim(lambda e, m=m: bool(m[e["i"]]) and c2(e) and c3(e))
        return out
    except Exception as e:
        return {"__err__": f"{sym}: {type(e).__name__}: {e}"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", default="sweep", choices=["sweep", "confirm"])
    ap.add_argument("--universe", default="liquid50")
    ap.add_argument("--arm", default="", help="confirm stage: comma-separated arm names")
    ap.add_argument("--slip-bp", type=float, default=3.0)
    ap.add_argument("--workers", type=int, default=11)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out", default="")
    ap.add_argument("--dump", action="store_true")
    a = ap.parse_args()

    syms = universe(a.universe)
    if a.limit:
        syms = syms[:a.limit]
    wanted = None
    if a.stage == "confirm":
        wanted = set(a.arm.split(",")) | {"baseline", "C3only", "C2+C3"}
    print(f"[3opt] stage={a.stage} {len(syms)} syms slip={a.slip_bp}bp "
          f"C2=mtf{MTF_MIN}/w{W_MTF} C3=w{W_TRIG}", flush=True)

    bag, errs = {}, []
    with Pool(a.workers) as pool:
        for res in pool.imap_unordered(
                run_symbol, [(s, a.slip_bp / 1e4, wanted) for s in syms], chunksize=1):
            if "__err__" in res:
                errs.append(res["__err__"])
                continue
            for k, v in res.items():
                bag.setdefault(k, []).extend(v)

    base_is = len(split(bag["baseline"])[0])
    rows = []
    for k, tr in bag.items():
        i_t, o_t = split(tr)
        r = dict(arm=k, IS=stats(i_t), keep=round(100 * len(i_t) / max(1, base_is), 1))
        if a.stage == "confirm":
            r["OOS"] = stats(o_t)
        rows.append(r)
    rows.sort(key=lambda r: -(r["IS"].get("net_bps") or -1e9))

    hdr = f"{'arm':<26} {'keep%':>6} | {'IS n':>5} {'net':>7} {'pf':>6} {'t':>6}"
    if a.stage == "confirm":
        hdr += f" | {'OOS n':>5} {'net':>7} {'pf':>6} {'t':>6} {'WR':>5}"
    print("\n" + hdr)
    for r in rows:
        i = r["IS"]
        line = (f"{r['arm']:<26} {r['keep']:>6} | {i.get('n',0):>5} "
                f"{i.get('net_bps','-'):>7} {i.get('pf','-'):>6} {i.get('tstat','-'):>6}")
        if a.stage == "confirm":
            o = r["OOS"]
            line += (f" | {o.get('n',0):>5} {o.get('net_bps','-'):>7} "
                     f"{o.get('pf','-'):>6} {o.get('tstat','-'):>6} {o.get('wr','-'):>5}")
        print(line)
    if errs:
        print(f"[3opt] {len(errs)} errors, first 3: {errs[:3]}")

    if a.dump:
        import gzip
        with gzip.open(f"{RESULTS_DIR}/ict_3opt_trades_{a.universe}.json.gz","wt") as fh:
            json.dump(bag, fh, default=str)
    out = a.out or f"{RESULTS_DIR}/ict_3opt_{a.stage}_{a.universe}.json"
    with open(out, "w") as f:
        json.dump(dict(meta=dict(stage=a.stage, universe=a.universe, slip=a.slip_bp,
                                 w_trig=W_TRIG, w_mtf=W_MTF, mtf_min=MTF_MIN,
                                 n_syms=len(syms)), rows=rows), f, indent=1, default=str)
    print(f"[3opt] -> {out}")


if __name__ == "__main__":
    main()
