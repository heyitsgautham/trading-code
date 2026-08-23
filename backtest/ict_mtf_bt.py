"""ICT 3-TF confluence backtest — discovery harness.

Entry needs all three aligned:
  HTF  bias   : respecting FVGs in-direction + unswept swing (draw on liquidity) ahead
  MTF  level  : pullback taps an untested FVG / rejection wick / CISD opens-line
  LTF  trigger: candle body closes through an opposing FVG (inversion FVG), where that
                gap formed inside the pullback leg that just tapped the MTF level

Ablation flags (use_htf / use_mtf / use_trig) exist because RESEARCH-LOG §10 already
refuted passive retracement entries (retest -10.4bps OOS vs market +14.0bps). The whole
question is whether the IFVG *confirmation* rescues the pullback entry. Without the
controls the answer is unfalsifiable.

Exits are path-accurate: stop/target walked on 1m bars, not the LTF frame.
All P&L net of the repo's futures cost route + slippage.

  ./ict_mtf_bt.py --grid ablate --universe all210 --split is
"""
import argparse
import itertools
import json
import os
import sys
import time
from collections import defaultdict
from multiprocessing import Pool

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from engine.costs import route          # noqa: E402
from engine.data import load_1m, resample, universe, RESULTS_DIR   # noqa: E402
import ict_core as ic                   # noqa: E402

RT = route("futures")["fn"]
NOTIONAL = 100_000.0
SQUAREOFF = 15 * 60 + 20        # 15:20 IST

DEFAULTS = dict(
    ltf=5, mtf=15, htf=60,
    # HTF bias
    k_swing=3, min_gap_atr=0.10, fvg_lookback=40, n_respect=1, min_dol_atr=1.0,
    # MTF POI
    poi_types=("fvg", "wick", "cisd"), wick_frac=0.5, cisd_min_run=2, poi_max_age=60,
    # LTF trigger
    trig_gap_atr=0.10, full_body=False, ifvg_max_age=30,
    trigger_window=12, leg_lookback=20, leg_slack=3,
    # ablation
    use_htf=True, use_mtf=True, use_trig=True,
    # entry window (RESEARCH-LOG: 09:15-10:00 is the worst hour in every family)
    entry_from=600, entry_to=870,
    # exits
    stop_buf_atr=0.25, min_stop_atr=0.0, target="dol_cap", rr=2.0, rr_cap=3.0, min_rr=1.0,
    exit_mode="eod", be_at_r=0.0, max_bars=0,
    side="both", slip_bp=3.0,
)
TF_KEYS = ("ltf", "mtf", "htf")


# ------------------------------------------------------------------ signals
def prep(raw, ltf_m, mtf_m, htf_m):
    """Resample once per timeframe triple; reused across every param combo."""
    f = {}
    for name, m in (("l", ltf_m), ("m", mtf_m), ("h", htf_m)):
        d = resample(raw, m)
        f[name] = dict(
            dt=d["datetime"].to_numpy(),
            o=d["open"].to_numpy(), h=d["high"].to_numpy(),
            l=d["low"].to_numpy(), c=d["close"].to_numpy())
        f[name]["a"] = ic.atr(f[name]["h"], f[name]["l"], f[name]["c"])
        f[name]["n"] = len(d)
    f["l2m"] = ic.closed_tf_index(f["l"]["dt"], ltf_m, f["m"]["dt"], mtf_m)
    f["l2h"] = ic.closed_tf_index(f["l"]["dt"], ltf_m, f["h"]["dt"], htf_m)
    f["m2l"] = ic.closed_tf_index(f["m"]["dt"], mtf_m, f["l"]["dt"], ltf_m)
    lt = pd.DatetimeIndex(f["l"]["dt"])
    f["tmin"] = (lt.hour * 60 + lt.minute).to_numpy()
    f["day"] = lt.normalize().to_numpy()
    return f


def build_signals(f, p):
    L, M, H = f["l"], f["m"], f["h"]
    if L["n"] < 200 or M["n"] < 100 or H["n"] < 60:
        return []
    n = L["n"]

    if p["use_htf"]:
        bias, dol_up, dol_dn = ic.htf_bias(
            H["o"], H["h"], H["l"], H["c"], H["a"], p["k_swing"], p["min_gap_atr"],
            p["fvg_lookback"], p["n_respect"], p["min_dol_atr"])
    else:
        # no directional gate, but still need a DOL price for the "dol" target modes
        _, dol_up, dol_dn = ic.htf_bias(
            H["o"], H["h"], H["l"], H["c"], H["a"], p["k_swing"], p["min_gap_atr"],
            p["fvg_lookback"], p["n_respect"], 0.0)
        bias = None

    tap_l, tap_s, zbl, ztl, zbs, zts = ic.mtf_taps(
        M["o"], M["h"], M["l"], M["c"], M["a"], p["poi_types"], p["min_gap_atr"],
        p["wick_frac"], p["cisd_min_run"], p["poi_max_age"])

    if p["use_trig"]:
        trg_l, trg_s, sil, ibl, itl, sis, ibs, its = ic.ifvg_triggers(
            L["o"], L["h"], L["l"], L["c"], L["a"], p["trig_gap_atr"],
            p["full_body"], p["ifvg_max_age"])

    # most recent MTF tap, expressed in LTF index space + its zone edges
    m2l, l2m = f["m2l"], f["l2m"]
    tapL = np.full(n, -1, np.int64); tapS = np.full(n, -1, np.int64)
    zL_b = np.full(n, np.nan); zL_t = np.full(n, np.nan)
    zS_b = np.full(n, np.nan); zS_t = np.full(n, np.nan)
    cl = cs = -1
    zlb = zlt = zsb = zst = np.nan
    seen = -1
    for i in range(n):
        while seen < l2m[i]:
            seen += 1
            if tap_l[seen]:
                cl, zlb, zlt = m2l[seen], zbl[seen], ztl[seen]
            if tap_s[seen]:
                cs, zsb, zst = m2l[seen], zbs[seen], zts[seen]
        tapL[i], zL_b[i], zL_t[i] = cl, zlb, zlt
        tapS[i], zS_b[i], zS_t[i] = cs, zsb, zst

    tmin, day = f["tmin"], f["day"]
    # resample uses label="left": L["dt"][i] is the bar's START. The bar is only
    # decided at start+ltf, which is the earliest an order can exist.
    close_ts = L["dt"] + np.timedelta64(p["ltf"], "m")
    want_l = p["side"] in ("both", "long")
    want_s = p["side"] in ("both", "short")
    out = []

    for i in range(n):
        if not (p["entry_from"] <= tmin[i] <= p["entry_to"]):
            continue
        hi = f["l2h"][i]
        if p["use_htf"] and hi < 0:
            continue
        b = bias[hi] if p["use_htf"] else 0

        for d, ok in ((1, want_l), (-1, want_s)):
            if not ok:
                continue
            if p["use_htf"] and b != d:
                continue
            tap = (tapL if d > 0 else tapS)[i]
            zb = (zL_b if d > 0 else zS_b)[i]
            zt = (zL_t if d > 0 else zS_t)[i]

            if p["use_trig"]:
                trg = (trg_l if d > 0 else trg_s)[i]
                if not trg:
                    continue
                src = (sil if d > 0 else sis)[i]
                ifz_b = (ibl if d > 0 else ibs)[i]
                ifz_t = (itl if d > 0 else its)[i]
                if p["use_mtf"]:
                    if tap < 0 or not (0 < (i - tap) <= p["trigger_window"]):
                        continue
                    # gap must have formed inside the leg that tapped the POI
                    if not ((tap - p["leg_lookback"]) <= src <= (tap + p["leg_slack"])):
                        continue
                    edge = min(ifz_b, zb) if d > 0 else max(ifz_t, zt)
                else:
                    edge = ifz_b if d > 0 else ifz_t
            elif p["use_mtf"]:
                # control: plain retest entry at the close that confirms the MTF tap
                if tap != i:
                    continue
                edge = zb if d > 0 else zt
            else:
                # null control: no ICT condition at all, pure ATR stop. Isolates how
                # much of the edge is just overnight drift (RESEARCH-LOG §2/§5e).
                edge = L["c"][i] - d * max(p["min_stop_atr"], 1.0) * L["a"][i]

            stop = edge - d * p["stop_buf_atr"] * L["a"][i]
            if p["min_stop_atr"] > 0:
                stop = min(stop, L["c"][i] - d * p["min_stop_atr"] * L["a"][i]) if d > 0 \
                    else max(stop, L["c"][i] - d * p["min_stop_atr"] * L["a"][i])
            dol = (dol_up if d > 0 else dol_dn)[hi] if hi >= 0 else np.nan
            s = _mk(d, close_ts[i], day[i], L["c"][i], stop, dol, p)
            if s:
                out.append(s)
    out.sort(key=lambda s: s["ts"])
    return out


def _mk(dirn, ts, day, px, stop, dol, p):
    risk = (px - stop) * dirn
    if not np.isfinite(risk) or risk <= 0 or risk > 0.10 * px:
        return None
    if p["target"] == "none":
        tgt = np.inf * dirn if dirn > 0 else -np.inf
    elif p["target"] == "rr":
        tgt = px + dirn * p["rr"] * risk
    else:
        if not np.isfinite(dol):
            return None
        r = (dol - px) * dirn / risk
        if r < p["min_rr"]:
            return None
        if p["target"] == "dol_cap":
            r = min(r, p["rr_cap"])
        tgt = px + dirn * r * risk
    return dict(dirn=int(dirn), ts=ts, day=day, entry=float(px), stop=float(stop),
                target=float(tgt), risk=float(risk))


# ------------------------------------------------------------------ fills
def simulate(bars, setups, p):
    """Walk each setup forward on 1m bars. One position at a time."""
    if not setups:
        return []
    ts1, h1, l1, c1, o1, tmin1, day1 = bars
    slip = p["slip_bp"] / 1e4
    overnight = p["exit_mode"] == "next_open"
    trades = []
    busy = np.datetime64("1900-01-01")

    for s in setups:
        if s["ts"] <= busy:
            continue
        # s["ts"] is the signal bar's CLOSE time; fill at the first 1m bar's open
        k = int(np.searchsorted(ts1, s["ts"], side="left"))
        if k >= len(ts1) or day1[k] != s["day"]:
            continue
        d = s["dirn"]
        entry = float(o1[k]) * (1 + d * slip)
        stop, tgt = s["stop"], s["target"]
        risk = (entry - stop) * d
        if risk <= 0 or risk > 0.10 * entry:       # gapped past the stop -> no trade
            continue
        qty = max(1, int(NOTIONAL / entry))
        be = entry + d * p["be_at_r"] * risk if p["be_at_r"] > 0 else None
        max_k = k + p["max_bars"] * p["ltf"] if p["max_bars"] else len(ts1)
        exit_px = exit_ts = None
        why = "eod"

        j = k
        while j < len(ts1):
            if day1[j] != s["day"]:
                if overnight:                       # I2-style: out at next day's open
                    exit_px, exit_ts, why = o1[j], ts1[j], "next_open"
                else:
                    exit_px, exit_ts, why = c1[j - 1], ts1[j - 1], "eod"
                break
            if (not overnight and tmin1[j] >= SQUAREOFF) or j > max_k:
                exit_px, exit_ts, why = c1[j], ts1[j], "eod"
                break
            if (l1[j] <= stop) if d > 0 else (h1[j] >= stop):
                exit_px, exit_ts, why = stop, ts1[j], "stop"   # stop wins ties
                break
            if (h1[j] >= tgt) if d > 0 else (l1[j] <= tgt):
                exit_px, exit_ts, why = tgt, ts1[j], "target"
                break
            if be is not None and ((c1[j] >= be) if d > 0 else (c1[j] <= be)):
                stop, be = entry, None
            j += 1
        if exit_px is None:
            j = min(j, len(ts1) - 1)
            exit_px, exit_ts = c1[j], ts1[j]

        exit_px = float(exit_px) * (1 - d * slip)
        bv, sv = (entry * qty, exit_px * qty) if d > 0 else (exit_px * qty, entry * qty)
        gross = (exit_px - entry) * qty * d
        cost = RT(bv, sv)
        net = gross - cost
        trades.append(dict(ts=s["ts"], dirn=d, entry=entry, exit=exit_px, qty=qty,
                           gross=gross, net=net, net_bps=net / (entry * qty) * 1e4,
                           risk_bps=risk / entry * 1e4, why=why,
                           r_mult=(exit_px - entry) * d / risk))
        busy = exit_ts
    return trades


def run_symbol(job):
    sym, tf, combos, win = job
    try:
        raw = load_1m(sym, ca_adjust=True, muhurat_filter=True, cache=True)
        if win[0]:
            raw = raw[raw["datetime"] >= win[0]]
        if win[1]:
            raw = raw[raw["datetime"] < win[1]]
        raw = raw.reset_index(drop=True)
        if len(raw) < 5000:
            return {}
        rdt = pd.DatetimeIndex(raw["datetime"])
        bars = (raw["datetime"].to_numpy(), raw["high"].to_numpy(),
                raw["low"].to_numpy(), raw["close"].to_numpy(),
                raw["open"].to_numpy(),
                (rdt.hour * 60 + rdt.minute).to_numpy(), rdt.normalize().to_numpy())
        f = prep(raw, *tf)
        out = {}
        for ci, p in combos:
            tr = simulate(bars, build_signals(f, p), p)
            for t in tr:
                t["sym"] = sym
            out[ci] = tr
        return out
    except Exception as e:
        return {"__err__": f"{sym}: {type(e).__name__}: {e}"}


# ------------------------------------------------------------------ reporting
def summarize(trades, label=""):
    if not trades:
        return dict(label=label, trades=0)
    df = pd.DataFrame(trades)
    df["year"] = pd.to_datetime(df["ts"]).dt.year
    w = df.loc[df.net > 0, "net"].sum()
    lo = -df.loc[df.net <= 0, "net"].sum()
    nb = df["net_bps"]
    out = dict(
        label=label, trades=len(df), net_bps=round(nb.mean(), 2),
        pf=round(w / lo, 3) if lo > 0 else float("inf"),
        win_pct=round((df.net > 0).mean() * 100, 1),
        tstat=round(nb.mean() / (nb.std(ddof=1) / np.sqrt(len(nb))), 2) if len(nb) > 1 else 0.0,
        avg_r=round(df.r_mult.mean(), 3), risk_bps=round(df.risk_bps.median(), 1),
        gross_bps=round((df.gross / (df.entry * df.qty) * 1e4).mean(), 2),
        total_net=round(df.net.sum()),
        longs=int((df.dirn > 0).sum()), shorts=int((df.dirn < 0).sum()),
        exits={k: int(v) for k, v in df.why.value_counts().items()},
        per_year={int(y): dict(n=int(len(g)), net_bps=round(g.net_bps.mean(), 2))
                  for y, g in df.groupby("year")},
    )
    for d, nm in ((1, "long"), (-1, "short")):
        g = df[df.dirn == d]
        if len(g):
            gl = -g.loc[g.net <= 0, "net"].sum()
            out[nm] = dict(n=len(g), net_bps=round(g.net_bps.mean(), 2),
                           pf=round(g.loc[g.net > 0, "net"].sum() / gl, 3) if gl > 0 else None,
                           tstat=round(g.net_bps.mean() / (g.net_bps.std(ddof=1) /
                                       np.sqrt(len(g))), 2) if len(g) > 1 else 0.0)
    return out


GRIDS = {
    "base": {},
    # controls first: is the 3-condition stack better than its own pieces?
    "ablate": dict(_arms=[
        dict(use_htf=1, use_mtf=1, use_trig=1),      # full spec
        dict(use_htf=0, use_mtf=1, use_trig=1),      # drop HTF bias
        dict(use_htf=1, use_mtf=0, use_trig=1),      # drop MTF POI (IFVG + bias only)
        dict(use_htf=1, use_mtf=1, use_trig=0),      # drop trigger = plain retest entry
        dict(use_htf=0, use_mtf=0, use_trig=1),      # IFVG alone
        dict(use_htf=1, use_mtf=0, use_trig=0),      # HTF bias alone
        dict(use_htf=0, use_mtf=0, use_trig=0),      # NULL baseline = overnight drift
    ]),
    # minimal set for the cross-sectional (market-neutral) test
    "pair": dict(_arms=[dict(use_htf=1, use_mtf=1, use_trig=1),
                        dict(use_htf=0, use_mtf=1, use_trig=1),
                        dict(use_htf=0, use_mtf=0, use_trig=0)]),
    "tf": dict(_tfs=[(5, 15, 60), (5, 30, 1440), (15, 60, 1440), (1, 5, 15), (3, 15, 60)]),
    # friction is ~13bps round-trip; only arms whose R dwarfs that can survive
    "discover": dict(_tfs=[(5, 15, 60), (15, 60, 1440), (15, 30, 1440), (30, 60, 1440)],
                     target=["none", "dol_cap", "rr"], exit_mode=["eod", "next_open"]),
    "wide": dict(min_stop_atr=[0.0, 1.0, 2.0], stop_buf_atr=[0.25, 1.0]),
    # only the TF ladders where R >> friction are worth sweeping
    "sweep": dict(_tfs=[(30, 60, 1440), (15, 60, 1440)],
                  poi_types=[("fvg",), ("wick",), ("cisd",), ("fvg", "wick", "cisd")],
                  min_dol_atr=[0.5, 1.0, 2.0],
                  target=["none", "dol_cap"], exit_mode=["eod", "next_open"]),
    "sweep2": dict(_tfs=[(30, 60, 1440)],
                   full_body=[0, 1], trigger_window=[4, 12, 24],
                   min_gap_atr=[0.0, 0.25], trig_gap_atr=[0.0, 0.25],
                   exit_mode=["eod", "next_open"]),
    "poi": dict(poi_types=[("fvg",), ("wick",), ("cisd",), ("fvg", "wick"),
                           ("fvg", "wick", "cisd")]),
    "exit": dict(target=["rr", "dol", "dol_cap", "none"], exit_mode=["eod", "next_open"]),
    "rr": dict(target=["rr"], rr=[1.0, 1.5, 2.0, 3.0], exit_mode=["eod", "next_open"]),
    "strict": dict(full_body=[0, 1], min_dol_atr=[0.5, 1.0, 2.0],
                   trigger_window=[6, 12, 24]),
    "gap": dict(min_gap_atr=[0.0, 0.10, 0.25], trig_gap_atr=[0.0, 0.10, 0.25]),
}


def expand(name, base):
    g = dict(GRIDS[name])
    tfs = g.pop("_tfs", [(base["ltf"], base["mtf"], base["htf"])])
    arms = g.pop("_arms", None)
    combos = []
    for tf in tfs:
        rows = arms if arms else (
            [dict(zip(g, v)) for v in itertools.product(*g.values())] if g else [{}])
        for r in rows:
            c = dict(base)
            c["ltf"], c["mtf"], c["htf"] = tf
            c.update(r)
            for k in ("use_htf", "use_mtf", "use_trig", "full_body"):
                c[k] = bool(c[k])
            combos.append(c)
    return combos


def tag(p):
    ab = f"{int(p['use_htf'])}{int(p['use_mtf'])}{int(p['use_trig'])}"
    return (f"ab{ab} tf{p['ltf']}/{p['mtf']}/{p['htf']} poi={'+'.join(p['poi_types'])} "
            f"tgt={p['target']}{p['rr'] if p['target']=='rr' else ''} x={p['exit_mode']} "
            f"fb={int(p['full_body'])} dol={p['min_dol_atr']} tw={p['trigger_window']} "
            f"gap={p['min_gap_atr']}/{p['trig_gap_atr']}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--grid", default="base", choices=list(GRIDS))
    ap.add_argument("--universe", default="all210")
    ap.add_argument("--split", default="is", choices=["is", "oos", "full"])
    ap.add_argument("--side", default="both", choices=["both", "long", "short"])
    ap.add_argument("--slip", type=float, default=3.0)
    ap.add_argument("--workers", type=int, default=10)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out", default="")
    ap.add_argument("--dump-trades", action="store_true")
    ap.add_argument("--set", nargs="*", default=[])
    a = ap.parse_args()

    base = dict(DEFAULTS, side=a.side, slip_bp=a.slip)
    for kv in a.set:
        k, v = kv.split("=", 1)
        dv = DEFAULTS[k]
        base[k] = (tuple(v.split(",")) if isinstance(dv, tuple)
                   else bool(int(v)) if isinstance(dv, bool)
                   else type(dv)(v) if not isinstance(dv, str) else v)
    win = {"is": ("2022-01-01", "2025-01-01"),
           "oos": ("2025-01-01", "2026-12-31"),
           "full": (None, None)}[a.split]

    syms = universe(a.universe)
    if a.limit:
        syms = syms[:a.limit]
    combos = expand(a.grid, base)
    by_tf = defaultdict(list)
    for ci, p in enumerate(combos):
        by_tf[tuple(p[k] for k in TF_KEYS)].append((ci, p))
    print(f"[ict] {len(syms)} syms x {len(combos)} combos ({len(by_tf)} tf groups) "
          f"split={a.split} side={a.side} slip={a.slip}bp", flush=True)

    t0 = time.time()
    bag = defaultdict(list)
    errs = []
    jobs = [(s, tf, cs, win) for tf, cs in by_tf.items() for s in syms]
    with Pool(a.workers) as pool:
        for k, res in enumerate(pool.imap_unordered(run_symbol, jobs, chunksize=1)):
            if "__err__" in res:
                errs.append(res["__err__"])
                continue
            for ci, tr in res.items():
                bag[ci].extend(tr)
            if (k + 1) % 50 == 0:
                print(f"  [{k+1}/{len(jobs)}] {time.time()-t0:.0f}s", flush=True)

    results = []
    for ci, p in enumerate(combos):
        s = summarize(bag.get(ci, []), tag(p))
        s["params"] = {k: (list(v) if isinstance(v, tuple) else v) for k, v in p.items()}
        results.append(s)
    results.sort(key=lambda s: -(s.get("net_bps") or -1e9))
    for s in results:
        print(f"  n={s['trades']:<6} net={s.get('net_bps','-'):>8} "
              f"pf={s.get('pf','-'):>6} t={s.get('tstat','-'):>6} "
              f"win={s.get('win_pct','-'):>5}%  {s['label']}", flush=True)
    if errs:
        print(f"[ict] {len(errs)} symbol errors, first 3: {errs[:3]}")

    out = a.out or f"{RESULTS_DIR}/ict_{a.grid}_{a.split}_{a.side}_{a.universe}.json"
    with open(out, "w") as f:
        json.dump(dict(meta=dict(grid=a.grid, split=a.split, side=a.side, slip=a.slip,
                                 universe=a.universe, n_syms=len(syms),
                                 secs=round(time.time() - t0)), arms=results),
                  f, indent=1, default=str)
    if a.dump_trades:
        import gzip
        with gzip.open(out.replace(".json", "_trades.json.gz"), "wt") as f:
            json.dump({str(ci): v for ci, v in bag.items()}, f, default=str)
    print(f"[ict] {time.time()-t0:.0f}s -> {out}")


if __name__ == "__main__":
    main()
