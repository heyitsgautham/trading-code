"""FVG fill: standalone 3-bar fair-value-gap fill entry, house TP/SL exits.

    python3 backtest/fvg_bt.py --stage diag  --split is   # cheap kill-check
    python3 backtest/fvg_bt.py --stage sweep --split is    # full engine, IS selection
    python3 backtest/fvg_bt.py --stage sweep --split oos   # ONE OOS read, spend it once

Plan: ksi-plans/fvg.md. Brief: shared scratchpad BRIEF.md.

Stage 1 (diag) is the plan's "Cheapest first test": gross forward return from
the gap-fill bar at 5/15/60 bars, IS-only, no cost model, against a matched
market-entry-on-formation control (skip the wait). Three prior repo tests
(RESEARCH-LOG SS10, SS39b, SS12) found this exact "wait for the fill" step
destroys edge. If fill doesn't beat control here, the market is dead and
stage 2 does not run for it.

Non-repainting: a 3-bar gap at bar j is usable only from bar j+1 (ict_core.find_fvgs
convention == i25_engine.gap_after). Fill entry fires on the CLOSE of the first bar
that trades into the zone by >= fill_depth (closed-bar decision, no intrabar peek).
Control entry is the open of bar j+1 (market on formation, no wait).
"""
import argparse
import json
import os
import sys

import numpy as np
import pandas as pd
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "i25_core"))
sys.path.insert(0, HERE)

import i25_costs as C       # noqa: E402
import i25_data as D        # noqa: E402
import i25_engine as E      # noqa: E402
import ict_core as ic       # noqa: E402

RESULTS = os.path.join(HERE, "results")
SPLITS = {"is": ("2022-01-01", "2025-01-01"), "oos": ("2025-01-01", "2027-01-01")}
TF = 15

MARKETS = {
    "nse_stock": None,   # filled below from liquid_universe.json
    "nse_index": ["NIFTY", "BANKNIFTY", "FINNIFTY"],   # INDIAVIX is not a tradable price series
    "crypto": None,      # all 51 perps
    "fx": None,           # all 10 G10 pairs
}


def universe(market):
    if market == "nse_stock":
        with open(os.path.join(RESULTS, "liquid_universe.json")) as f:
            return json.load(f)[:50]
    if market == "nse_index":
        return MARKETS["nse_index"]
    return D.symbols(market)


# ------------------------------------------------------------ stage 1: diag

def _fill_index(l, h, j, dirn, bot, top, max_age, fill_depth, n):
    """First bar after j (exclusive) whose CLOSE-decided touch reaches fill_depth
    into the zone. fill_depth 0.0 = near edge, 1.0 = full fill. -1 if none within
    max_age bars."""
    out = np.full(len(j), -1, np.int64)
    for k in range(len(j)):
        start, end = j[k] + 1, min(j[k] + 1 + max_age, n)
        if start >= end:
            continue
        if dirn[k] == 1:            # bullish gap, zone [bot,top], price above -> must fall
            thresh = top[k] - fill_depth * (top[k] - bot[k])
            cond = l[start:end] <= thresh
        else:                       # bearish gap, zone [bot,top], price below -> must rise
            thresh = bot[k] + fill_depth * (top[k] - bot[k])
            cond = h[start:end] >= thresh
        if cond.any():
            out[k] = start + int(np.argmax(cond))
    return out


def _diag_one(market, sym, start, end, max_age, fill_depth, min_gap_atr):
    """Cheap kill-check for one symbol.

    The control MUST be measured over every gap that forms, entered at formation,
    whether or not it ever fills -- not just the subset that happened to fill.
    Restricting the control to filled gaps conditions it on an adverse move
    having already happened (a gap only fills if price moves back against the
    direction it points), which biases the control negative by construction and
    makes the fill entry look artificially good relative to it. The fill stats
    are still measured only on the subset that actually filled, since that is
    the population the fill entry would actually trade.
    """
    try:
        b = D.load(market, sym, tf=TF)
    except Exception as ex:  # noqa: BLE001
        return None
    b = b.slice(start, end)
    if b is None or len(b) < 500:
        return None
    n = len(b)
    idx, dirn, bot, top = ic.find_fvgs(b.h, b.l, b.atr, min_gap_atr)
    if len(idx) == 0:
        return None
    all_ok = (idx + 1) < n
    if not all_ok.any():
        return None
    idx, dirn, bot, top = (x[all_ok] for x in (idx, dirn, bot, top))

    # control: EVERY formed gap, entered at the open of the bar after formation,
    # whether or not it ever fills
    ctrl_i = np.minimum(idx + 1, n - 1)
    ctrl_px = b.o[ctrl_i]

    # fill: only the subset that traded back into the zone within max_age bars
    fill_i = _fill_index(b.l, b.h, idx, dirn, bot, top, max_age, fill_depth, n)
    fok = fill_i >= 0
    fill_dirn = dirn[fok]
    fill_px = b.c[fill_i[fok]]
    fill_ent_i = fill_i[fok]

    rows = []
    for hz in (5, 15, 60):
        c2f = np.minimum(fill_ent_i + hz, n - 1)
        c2c = np.minimum(ctrl_i + hz, n - 1)
        fwd_fill = fill_dirn * (b.c[c2f] - fill_px) / fill_px * 1e4
        fwd_ctrl = dirn * (b.c[c2c] - ctrl_px) / ctrl_px * 1e4
        rows.append((hz, fwd_fill, fwd_ctrl, fill_dirn, dirn))
    return dict(rows=rows, n_gaps=len(idx), n_filled=int(fok.sum()))


def stage_diag(split, max_age=40, fill_depth=0.0, min_gap_atr=0.0):
    start, end = SPLITS[split]
    out = {}
    for market in MARKETS:
        syms = universe(market)
        with ProcessPoolExecutor(max_workers=6) as ex:
            res = list(ex.map(_diag_one, [market] * len(syms), syms,
                               [start] * len(syms), [end] * len(syms),
                               [max_age] * len(syms), [fill_depth] * len(syms),
                               [min_gap_atr] * len(syms)))
        res = [r for r in res if r]
        if not res:
            out[market] = {"n_symbols": 0}
            continue
        table = {}
        for hi, hz in enumerate((5, 15, 60)):
            fill_all = np.concatenate([r["rows"][hi][1] for r in res])
            ctrl_all = np.concatenate([r["rows"][hi][2] for r in res])
            fdirn_all = np.concatenate([r["rows"][hi][3] for r in res])
            cdirn_all = np.concatenate([r["rows"][hi][4] for r in res])

            def stats(x):
                m, s, n = float(np.mean(x)), float(np.std(x, ddof=1)), len(x)
                t = m / (s / np.sqrt(n)) if s > 0 and n > 1 else 0.0
                return {"n": n, "mean_bps": round(m, 3), "t": round(t, 2)}

            table[f"fwd{hz}"] = {
                "fill": stats(fill_all),
                "control_no_wait": stats(ctrl_all),
                "fill_long": stats(fill_all[fdirn_all == 1]),
                "fill_short": stats(fill_all[fdirn_all == -1]),
                "control_long": stats(ctrl_all[cdirn_all == 1]),
                "control_short": stats(ctrl_all[cdirn_all == -1]),
            }
        n_gaps = sum(r["n_gaps"] for r in res)
        n_filled = sum(r["n_filled"] for r in res)
        out[market] = {
            "n_symbols": len(res),
            "n_gaps_total": int(n_gaps),
            "n_filled_total": int(n_filled),
            "fill_rate": round(n_filled / n_gaps, 4) if n_gaps else None,
            "horizons": table,
        }
    return out


# --------------------------------------------------------- stage 2: full sweep

def _run_one(market, sym, start, end, cfg):
    try:
        b = D.load(market, sym, tf=TF)
    except Exception:  # noqa: BLE001
        return None
    b = b.slice(start, end)
    if b is None or len(b) < 500:
        return None
    n = len(b)
    idx, dirn, bot, top = ic.find_fvgs(b.h, b.l, b.atr, cfg["min_gap_atr"])
    if len(idx) == 0:
        return None
    fill_i = _fill_index(b.l, b.h, idx, dirn, bot, top, cfg["max_age"], cfg["fill_depth"], n)
    ok = fill_i >= 0
    idx, dirn, bot, top, fill_i = (x[ok] for x in (idx, dirn, bot, top, fill_i))
    if len(idx) == 0:
        return None

    ent_i = fill_i
    ent_px = b.c[ent_i]
    far_edge = np.where(dirn == 1, bot, top)   # SL side: away from fill direction
    buf = cfg["stop_buf"] * b.atr[idx]
    sl = np.where(dirn == 1, far_edge - buf, far_edge + buf)
    r = np.abs(ent_px - sl)
    good = np.isfinite(r) & (r > 0)
    idx, dirn, ent_i, ent_px, sl, r = (x[good] for x in (idx, dirn, ent_i, ent_px, sl, r))
    if len(idx) == 0:
        return None
    tp = np.where(dirn == 1, ent_px + cfg["rr"] * r, ent_px - cfg["rr"] * r)

    ex_i, ex_px, reason = E.resolve(b, ent_i, ent_px, sl, tp, dirn, cfg["max_hold"])
    order = np.argsort(ent_i, kind="stable")
    keep = E.dedupe(ent_i, ex_i, order)
    if not keep.any():
        return None
    sel = np.flatnonzero(keep)
    sel = sel[np.argsort(ent_i[sel], kind="stable")]
    d, ei = dirn[sel], ent_i[sel]
    epx, xpx = ent_px[sel], ex_px[sel]
    bps = d * (xpx - epx) / epx * 1e4
    cost = C.rt_bps(market, sym, float(np.median(epx)))
    return dict(sym=sym, market=market, dt=b.dt[ei], dirn=d, bps=bps,
                bps_net=bps - cost, reason=reason[sel], cost=cost)


GRID = [dict(min_gap_atr=g, max_age=a, fill_depth=fd, stop_buf=sb, rr=rr, max_hold=mh)
        for g in (0.10, 0.25) for a in (20, 40) for fd in (0.0, 0.5)
        for sb in (0.1, 0.25) for rr in (1.0, 2.0) for mh in (60,)]


def stage_sweep(split, market):
    start, end = SPLITS[split]
    syms = universe(market)
    best = None
    for cfg in GRID:
        with ProcessPoolExecutor(max_workers=6) as ex:
            res = list(ex.map(_run_one, [market] * len(syms), syms,
                               [start] * len(syms), [end] * len(syms), [cfg] * len(syms)))
        res = [r for r in res if r]
        if not res:
            continue
        bps = np.concatenate([r["bps_net"] for r in res])
        yrs = pd.to_datetime(np.concatenate([r["dt"] for r in res])).year
        m, sN, n = float(np.mean(bps)), float(np.std(bps, ddof=1)), len(bps)
        t = m / (sN / np.sqrt(n)) if sN > 0 and n > 1 else 0.0
        yearly_pos = all(float(np.mean(bps[yrs == y])) > 0 for y in np.unique(yrs))
        cell = dict(cfg=cfg, n=n, mean_bps=round(m, 3), t=round(t, 2),
                    yearly_pos=bool(yearly_pos))
        if best is None or (cell["t"] >= 2.0 and cell["yearly_pos"] and
                             cell["mean_bps"] > best["mean_bps"]):
            if cell["t"] >= 2.0 and cell["yearly_pos"]:
                best = cell
    return best


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=["diag", "sweep"], default="diag")
    ap.add_argument("--split", choices=["is", "oos"], default="is")
    ap.add_argument("--market", default=None)
    args = ap.parse_args()

    if args.stage == "diag":
        out = stage_diag(args.split)
        path = os.path.join(RESULTS, f"fvg_diag_{args.split}.json")
        with open(path, "w") as f:
            json.dump(out, f, indent=2, default=str)
        print(json.dumps(out, indent=2, default=str))
        print(f"\nwrote {path}")
    else:
        markets = [args.market] if args.market else list(MARKETS)
        out = {}
        for m in markets:
            out[m] = stage_sweep(args.split, m)
        path = os.path.join(RESULTS, f"fvg_sweep_{args.split}.json")
        with open(path, "w") as f:
            json.dump(out, f, indent=2, default=str)
        print(json.dumps(out, indent=2, default=str))
        print(f"\nwrote {path}")


def _demo():
    """Self-check: a synthetic bullish gap must be detected and filled correctly."""
    n = 30
    # price runs well above the eventual gap zone [100, 103] throughout,
    # except at the bar that returns to fill it.
    h = np.full(n, 106.0)
    l = np.full(n, 105.0)
    c = np.full(n, 105.5)
    o = np.full(n, 105.5)
    # bars 9,10,11 form a bullish gap: low[11] > high[9]
    h[9], l[9] = 100.0, 99.0
    h[10], l[10] = 102.0, 101.0
    h[11], l[11] = 104.0, 103.0
    # bar 15 trades back down into [100, 103]
    h[15], l[15] = 102.5, 101.5
    c[15] = 102.0
    a = np.full(n, 1.0)
    idx, dirn, bot, top = ic.find_fvgs(h, l, a, 0.0)
    assert 11 in idx, "gap must form at bar 11 (3rd bar of the pattern)"
    i11 = np.flatnonzero(idx == 11)[0]
    assert dirn[i11] == 1
    assert abs(bot[i11] - 100.0) < 1e-9 and abs(top[i11] - 103.0) < 1e-9
    fill_i = _fill_index(l, h, idx[[i11]], dirn[[i11]], bot[[i11]], top[[i11]],
                          max_age=10, fill_depth=0.0, n=n)
    assert fill_i[0] == 15, f"expected fill at bar 15, got {fill_i[0]}"
    print("fvg_bt._demo OK")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        _demo()
    else:
        main()
