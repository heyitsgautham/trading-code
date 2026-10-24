"""SMC BOS/CHoCH strategy sweep — LuxAlgo smart-money-concepts.pine port.

Triggers: structure breaks (BOS/CHoCH) at pivot sizes 5..50 on 15m/60m/daily
bars. Entries: market next open / limit retest of broken level / order-block
edge. Stops: opposite swing, ATR multiple, OB distal edge. Targets: RR
multiple or none. Horizons: EOD, open+N days, opposite-structure flip.
Filters: swing-bias alignment, premium/discount zone, volume ratio, ADX.

Protocol: arms evaluated on IS 2022-24; OOS 2025-26 computed only for arms
passing IS gates (never tuned on OOS). Futures costs, 3bp/side slip.
Goal metric: WR>=60% with realized RR>=1.5 (avg win / avg loss), net.
"""
import argparse
import itertools
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from engine.costs import ROUTES
from engine.data import RESULTS_DIR, load_1m, resample, universe
from smc_core import BEARISH, BULLISH, detect_structure, equal_pivots, fvg_events, order_block
from smc_core import atr as atr_fn

NOTIONAL = 100_000
OOS_START = "2025-01-01"
FUT = ROUTES["futures"]["fn"]
SWING_SIZE = 50          # reference size for bias-alignment filter


def _rma(x, n):
    return pd.Series(x).ewm(alpha=1 / n, adjust=False).mean().to_numpy()


def adx_fn(h, l, c, n=14):
    up = np.concatenate([[0.0], h[1:] - h[:-1]])
    dn = np.concatenate([[0.0], l[:-1] - l[1:]])
    plus = np.where((up > dn) & (up > 0), up, 0.0)
    minus = np.where((dn > up) & (dn > 0), dn, 0.0)
    prev_c = np.concatenate([[c[0]], c[:-1]])
    tr = np.maximum(h - l, np.maximum(abs(h - prev_c), abs(l - prev_c)))
    atr_ = _rma(tr, n)
    with np.errstate(divide="ignore", invalid="ignore"):
        pdi = 100 * _rma(plus, n) / atr_
        mdi = 100 * _rma(minus, n) / atr_
        dx = 100 * np.abs(pdi - mdi) / (pdi + mdi)
    return _rma(np.nan_to_num(dx), n)


_REGIME = None


def load_regime():
    """Daily regime flags, shifted 1 day (no lookahead): vix_hi = INDIAVIX
    close > SMA10, mkt_up = NIFTY close > SMA20. Keyed by date string."""
    global _REGIME
    if _REGIME is not None:
        return _REGIME
    from engine.data import DATA_DIR
    idx_dir = DATA_DIR.parent / "idx_1m"
    out = {}
    for name, win, key in [("INDIAVIX", 10, "vix_hi"), ("NIFTY", 20, "mkt_up")]:
        df = pd.read_parquet(idx_dir / f"{name}.parquet")
        ts = (pd.to_datetime(df["timestamp"], unit="s", utc=True)
              .dt.tz_convert("Asia/Kolkata").dt.tz_localize(None))
        daily = df.groupby(ts.dt.normalize())["close"].last()
        flag = (daily > daily.rolling(win).mean()).shift(1)
        for dt, v in flag.items():
            out.setdefault(str(dt)[:10], {})[key] = bool(v) if v == v else None
    _REGIME = out
    return out


# ---------------------------------------------------------------- data prep
def prep(sym, tf):
    raw = load_1m(sym, ca_adjust=True, muhurat_filter=True, cache=True)
    if tf == "D":
        raw["date"] = raw["datetime"].dt.normalize()
        df = raw.groupby("date").agg(open=("open", "first"), high=("high", "max"),
                                     low=("low", "min"), close=("close", "last"),
                                     volume=("volume", "sum")).reset_index()
        df["datetime"] = df["date"]
        min_bars, val = 300, 5
    else:
        df = resample(raw, int(tf), session_filter=True)
        min_bars, val = 500, 16
    if len(df) < min_bars:
        return None
    o = df["open"].to_numpy(float); h = df["high"].to_numpy(float)
    l = df["low"].to_numpy(float); c = df["close"].to_numpy(float)
    v = df["volume"].to_numpy(float)
    ts = df["datetime"]
    if tf == "D":
        mod = np.full(len(c), 600)
        day_id = np.arange(len(c))
    else:
        mod = (ts.dt.hour * 60 + ts.dt.minute).to_numpy()
        day = ts.dt.normalize()
        day_id = (day != day.shift()).cumsum().to_numpy() - 1
    n_days = day_id[-1] + 1
    day_last = np.zeros(n_days, dtype=int)
    day_first = np.full(n_days, -1, dtype=int)
    for i, d in enumerate(day_id):
        day_last[d] = i
        if day_first[d] < 0:
            day_first[d] = i
    d = dict(sym=sym, o=o, h=h, l=l, c=c, v=v, ts=ts.astype(str).to_numpy(),
             mod=mod, day_id=day_id, day_last=day_last, day_first=day_first,
             a14=atr_fn(h, l, c, 14), a200=atr_fn(h, l, c, 200),
             adx=adx_fn(h, l, c, 14),
             vsma=pd.Series(v).rolling(20).mean().to_numpy(),
             n=len(c), val=val)
    if tf != "D":
        # daily structure bias per intraday bar (previous day's bias — no
        # lookahead), for HTF-alignment filters
        raw["date"] = raw["datetime"].dt.normalize()
        dd = raw.groupby("date").agg(open=("open", "first"), high=("high", "max"),
                                     low=("low", "min"), close=("close", "last"))
        do, dh = dd["open"].to_numpy(float), dd["high"].to_numpy(float)
        dl, dc = dd["low"].to_numpy(float), dd["close"].to_numpy(float)
        d["dbias"] = {}
        for s in (3, 5):
            _, b = detect_structure(do, dh, dl, dc, s)
            prev = np.concatenate([[0], b[:-1]])          # yesterday's bias
            d["dbias"][s] = prev[np.minimum(day_id, len(prev) - 1)]
    return d


def build_events(d, sizes):
    evs, biases, opp_next = {}, {}, {}
    need = sorted(set(sizes) | {SWING_SIZE})
    fvgs = fvg_events(d["o"], d["h"], d["l"], d["c"])
    fvg_bull = np.array(sorted(f[0] for f in fvgs if f[1] == BULLISH))
    fvg_bear = np.array(sorted(f[0] for f in fvgs if f[1] == BEARISH))
    eqs = equal_pivots(d["h"], d["l"], d["a200"])
    eql = [(b, lvl) for b, k, lvl in eqs if k == 'EQL']
    eqh = [(b, lvl) for b, k, lvl in eqs if k == 'EQH']
    for s in need:
        ev, bias = detect_structure(d["o"], d["h"], d["l"], d["c"], s)
        for e in ev:
            i = e["i"]
            rng = e["trail_top"] - e["trail_bottom"]
            e["zone"] = (d["c"][i] - e["trail_bottom"]) / rng if rng > 0 else 0.5
            e["vr"] = d["v"][i] / d["vsma"][i] if d["vsma"][i] > 0 else 0.0
            a = d["a14"][i]
            e["brk"] = e["dir"] * (d["c"][i] - e["level"]) / a if a == a and a > 0 else 0.0
            e["ob_top"], e["ob_bottom"], _ = order_block(
                d["o"], d["h"], d["l"], d["c"], d["a200"],
                e["pivot_i"], i, e["dir"])
            # FVG in the break leg (displacement confluence)
            fb = fvg_bull if e["dir"] == BULLISH else fvg_bear
            k0 = np.searchsorted(fb, e["pivot_i"])
            e["fvg"] = bool(k0 < len(fb) and fb[k0] <= i)
            # liquidity sweep: EQL(EQH) confirmed <=60 bars back whose level
            # was pierced after confirmation, before this break
            # nearest liquidity pool beyond close (EQH above for longs)
            if e["dir"] == BULLISH:
                cands = [lvl for b, lvl in eqh if i - 200 <= b <= i and lvl > d["c"][i]]
                e["tgt_liq"] = min(cands) if cands else None
            else:
                cands = [lvl for b, lvl in eql if i - 200 <= b <= i and lvl < d["c"][i]]
                e["tgt_liq"] = max(cands) if cands else None
            e["sweep"] = False
            eq = eql if e["dir"] == BULLISH else eqh
            for b, lvl in reversed(eq):
                if b > i:
                    continue
                if b < i - 60:
                    break
                if e["dir"] == BULLISH and d["l"][b:i + 1].min() < lvl:
                    e["sweep"] = True; break
                if e["dir"] == BEARISH and d["h"][b:i + 1].max() > lvl:
                    e["sweep"] = True; break
        evs[s], biases[s] = ev, bias
        # next opposite-event bar index, per direction, for flip exits
        bull_bars = [e["i"] for e in ev if e["dir"] == BULLISH]
        bear_bars = [e["i"] for e in ev if e["dir"] == BEARISH]
        opp_next[s] = {BULLISH: np.array(bear_bars), BEARISH: np.array(bull_bars)}
    return evs, biases, opp_next


# ---------------------------------------------------------------- simulation
def bracket_walk(d, j, end_j, direc, sl, tp):
    """Bars j..end_j with active SL/TP; entry filled at open[j]. Gaps fill at
    open, stop-first on ambiguous bars. Returns (idx, raw_px, reason)."""
    o, h, l = d["o"], d["h"], d["l"]
    end_j = min(end_j, d["n"] - 1)
    for k in range(j, end_j + 1):
        if direc == 1:
            if o[k] <= sl: return k, o[k], "sl"
            if l[k] <= sl: return k, sl, "sl"
            if tp is not None:
                if o[k] >= tp: return k, o[k], "tp"
                if h[k] >= tp: return k, tp, "tp"
        else:
            if o[k] >= sl: return k, o[k], "sl"
            if h[k] >= sl: return k, sl, "sl"
            if tp is not None:
                if o[k] <= tp: return k, o[k], "tp"
                if l[k] <= tp: return k, tp, "tp"
    return None


def simulate(d, evs, biases, opp_next, arm, slip):
    """arm: size, tag(BOS|CHoCH|ANY), dir, entry(mkt|retest|ob), stop(swing|
    atrK|ob), rr(float|None), hor(eod|oN|flip), win, zone, vr, adx, align."""
    trades = []
    n = d["n"]
    busy_until = -1
    last_entry_day = -1
    sbias = biases[SWING_SIZE]
    opp = opp_next[arm["size"]][arm["dir"]]
    for e in evs[arm["size"]]:
        if arm["tag"] != "ANY" and e["tag"] != arm["tag"]:
            continue
        if e["dir"] != arm["dir"]:
            continue
        i = e["i"]
        if i <= busy_until or i + 1 >= n:
            continue
        if arm["win"] and not (arm["win"][0] <= d["mod"][i] <= arm["win"][1]):
            continue
        if arm["zone"] is not None:
            z = e["zone"]
            if arm["dir"] == 1 and z > arm["zone"]:
                continue
            if arm["dir"] == -1 and z < 1 - arm["zone"]:
                continue
        if arm["vr"] is not None and e["vr"] < arm["vr"]:
            continue
        if arm["adx"] is not None and not (d["adx"][i] >= arm["adx"]):
            continue
        if arm.get("sweep") and not e["sweep"]:
            continue
        if arm.get("fvg") and not e["fvg"]:
            continue
        if arm.get("brk") is not None and e["brk"] < arm["brk"]:
            continue
        if arm.get("vix") or arm.get("mkt"):
            fl = load_regime().get(d["ts"][i][:10], {})
            if arm.get("vix") and fl.get("vix_hi") is not True:
                continue
            if arm.get("mkt") and fl.get("mkt_up") is not True:
                continue
        if arm.get("gapc") and d["o"][i + 1] <= d["c"][i]:
            continue
        if arm.get("dbias") and d["dbias"][arm["dbias"]][i] != arm["dir"]:
            continue
        if arm["align"] and arm["size"] != SWING_SIZE and sbias[i] != arm["dir"]:
            continue
        eday = d["day_id"][i]
        if eday == last_entry_day:                      # 1 entry/symbol/day
            continue

        direc = arm["dir"]
        # ---- entry fill
        if arm["entry"] == "mkt":
            j, raw_entry = i + 1, d["o"][i + 1]
        elif arm["entry"] == "eodE":            # enter at open of day's last bar
            j = d["day_last"][eday]
            if j <= i:
                continue
            raw_entry = d["o"][j]
        else:
            if arm["entry"].startswith("dip"):
                lim = d["o"][i + 1] * (1 - direc * float(arm["entry"][3:]) / 100)
            else:
                lim = e["level"] if arm["entry"] == "retest" else (
                    e["ob_top"] if direc == 1 else e["ob_bottom"])
            if direc == 1 and lim >= d["c"][i]:
                lim = min(lim, e["level"])
            if direc == -1 and lim <= d["c"][i]:
                lim = max(lim, e["level"])
            j = None
            for k in range(i + 1, min(i + d["val"], n - 1) + 1):
                if direc == 1:
                    if d["o"][k] <= lim: j, raw_entry = k, d["o"][k]; break
                    if d["l"][k] <= lim: j, raw_entry = k, lim; break
                else:
                    if d["o"][k] >= lim: j, raw_entry = k, d["o"][k]; break
                    if d["h"][k] >= lim: j, raw_entry = k, lim; break
            if j is None:
                continue
        jd = d["day_id"][j]
        if arm["hor"] == "eod" and j >= d["day_last"][jd]:
            continue
        if arm.get("pmin") and raw_entry < arm["pmin"]:
            continue

        entry = raw_entry * (1 + direc * slip)
        # ---- stop
        if arm["stop"] == "swing":
            sl_raw = e["opp_level"]
        elif arm["stop"] == "ob":
            sl_raw = e["ob_bottom"] if direc == 1 else e["ob_top"]
        else:
            a = d["a14"][i]
            sl_raw = raw_entry - direc * float(arm["stop"][3:]) * a if a == a else np.nan
        if np.isnan(sl_raw):
            continue
        risk = direc * (raw_entry - sl_raw)
        if risk <= 0 or risk / raw_entry > 0.10:
            continue
        if arm.get("tgt") == "eqh":
            lvl = e["tgt_liq"]     # liquidity-pool target, rr = min-RR floor
            if lvl is None or direc * (lvl - raw_entry) < (arm["rr"] or 1.5) * risk:
                continue
            tp_raw = lvl
        else:
            tp_raw = raw_entry + direc * arm["rr"] * risk if arm["rr"] else None

        # ---- horizon
        if arm["hor"][0] == "c":          # conditional hold: losers out at
            N = int(arm["hor"][1:])       # next open, winners ride to day N
            cur, done = j, None
            for dstep in range(1, N + 1):
                tgt_day = jd + dstep
                if tgt_day > len(d["day_first"]) - 1:
                    done = (n - 1, d["o"][n - 1], "time"); break
                xbar = d["day_first"][tgt_day]
                hit = bracket_walk(d, cur, xbar - 1, direc, sl_raw, tp_raw)
                if hit:
                    done = hit; break
                if dstep == N or direc * (d["o"][xbar] - raw_entry) <= 0:
                    done = (xbar, d["o"][xbar], "time"); break
                cur = xbar
            x, raw_exit, reason = done
            exit_px = raw_exit * (1 - direc * slip)
            qty = NOTIONAL / entry
            gross = direc * (exit_px - entry) * qty
            costs = FUT(entry * qty, exit_px * qty)
            trades.append(dict(sym=d["sym"], dir=direc,
                               entry_time=d["ts"][j], exit_time=d["ts"][x],
                               entry=entry, exit=exit_px, reason=reason,
                               gross=gross, costs=costs, net=gross - costs,
                               net_bps=(gross - costs) / NOTIONAL * 1e4,
                               i=e["i"]))  # ponytail: additive metadata for downstream flag-joining
            busy_until = x
            last_entry_day = eday
            continue
        if arm["hor"] == "eod":
            end_j = d["day_last"][jd] - 1
            tstop_j = d["day_last"][jd]
        elif arm["hor"] == "flip":
            nxt = opp[np.searchsorted(opp, j)] if np.searchsorted(opp, j) < len(opp) else None
            cap_day = min(jd + 20, len(d["day_first"]) - 1)
            cap_j = d["day_first"][cap_day] if cap_day > jd else n - 1
            tstop_j = min(nxt + 1, cap_j) if nxt is not None else cap_j
            end_j = tstop_j - 1
        elif arm["hor"][0] == "m":       # next day, exit K bars after open
            if jd + 1 > len(d["day_first"]) - 1:
                continue
            tstop_j = min(d["day_first"][jd + 1] + int(arm["hor"][1:]),
                          d["day_last"][jd + 1])
            end_j = tstop_j - 1
        else:
            tgt_day = jd + int(arm["hor"][1:])
            if tgt_day > len(d["day_first"]) - 1:
                continue
            tstop_j = d["day_first"][tgt_day]
            end_j = tstop_j - 1
        hit = bracket_walk(d, j, end_j, direc, sl_raw, tp_raw)
        if hit is None:
            x = min(tstop_j, n - 1)
            raw_exit, reason = d["o"][x], "time"
        else:
            x, raw_exit, reason = hit
        exit_px = raw_exit * (1 - direc * slip)

        qty = NOTIONAL / entry
        gross = direc * (exit_px - entry) * qty
        costs = FUT(entry * qty, exit_px * qty)
        net = gross - costs
        trades.append(dict(sym=d["sym"], dir=direc,
                           entry_time=d["ts"][j], exit_time=d["ts"][x],
                           entry=entry, exit=exit_px, reason=reason,
                           gross=gross, costs=costs, net=net,
                           net_bps=net / NOTIONAL * 1e4,
                           risk_pct=risk / raw_entry,
                           i=e["i"]))  # ponytail: additive metadata for downstream flag-joining
        busy_until = x
        last_entry_day = eday
    return trades


# ---------------------------------------------------------------- metrics
def stats(trades):
    if not trades:
        return dict(n=0)
    nb = np.array([t["net_bps"] for t in trades])
    wins = nb[nb > 0]; losses = nb[nb <= 0]
    wr = len(wins) / len(nb) * 100
    rr = (wins.mean() / abs(losses.mean())) if len(wins) and len(losses) and losses.mean() != 0 else np.nan
    pf = wins.sum() / abs(losses.sum()) if len(losses) and losses.sum() != 0 else np.inf
    t = nb.mean() / (nb.std(ddof=1) / np.sqrt(len(nb))) if len(nb) > 1 and nb.std() > 0 else 0.0
    per_year = {}
    for tr in trades:
        per_year.setdefault(tr["entry_time"][:4], []).append(tr["net_bps"])
    py = {y: dict(n=len(v), net=round(float(np.mean(v)), 1),
                  wr=round(sum(1 for x in v if x > 0) / len(v) * 100, 1))
          for y, v in sorted(per_year.items())}
    return dict(n=len(nb), wr=round(wr, 1), rr=round(float(rr), 2) if rr == rr else None,
                pf=round(float(pf), 2), net_bps=round(float(nb.mean()), 1),
                tstat=round(float(t), 2), per_year=py)


def split(trades):
    return ([t for t in trades if t["entry_time"] < OOS_START],
            [t for t in trades if t["entry_time"] >= OOS_START])


# ---------------------------------------------------------------- grids
FILTER_SETS = [
    dict(),
    dict(align=True),
    dict(zone=0.5),
    dict(vr=1.5),
    dict(adx=20),
    dict(align=True, zone=0.5),
    dict(align=True, adx=20),
]


def make_grid(phase, tf):
    base = dict(val=16, win=(600, 870) if tf != "D" else None,
                zone=None, vr=None, adx=None, align=False)
    grid = []
    if phase == 1:
        for size, tag, direc, ent, stop, rr, hor in itertools.product(
                [5, 50], ["BOS", "CHoCH"], [1, -1], ["mkt", "retest"],
                ["swing", "atr1.5"], [1.5, 2.0], ["eod", "o1", "o3"]):
            grid.append(dict(base, size=size, tag=tag, dir=direc, entry=ent,
                             stop=stop, rr=rr, hor=hor))
        return grid
    if phase == 10:
        # RR uncapping on the high-displacement cells
        for brk, adx, pmin, rr, hor in itertools.product(
                [0.7, 0.75, 0.8, 0.85, 0.9], [22, 25], [None, 50],
                [1.5, 1.75, 2.0, None], ["o1", "m2"]):
            grid.append(dict(base, size=25, tag="CHoCH", dir=1, entry="mkt",
                             stop="swing", rr=rr, hor=hor, vr=1.5, adx=adx,
                             align=True, brk=brk, pmin=pmin))
        return grid
    if phase == 9:
        # displacement axis extension: brk 0.6-1.0 on the plateau
        for align, brk, pmin, vr, adx in itertools.product(
                [False, True], [0.6, 0.65, 0.7, 0.75, 0.8, 0.9, 1.0],
                [None, 50], [1.4, 1.5, 1.6], [20, 25]):
            grid.append(dict(base, size=25, tag="CHoCH", dir=1, entry="mkt",
                             stop="swing", rr=1.5, hor="o1", vr=vr, adx=adx,
                             align=align, brk=brk, pmin=pmin))
        return grid
    if phase == 8:
        # HTF (daily) structure bias gate on the candidate family
        for align, brk, pmin, dbias, hor in itertools.product(
                [False, True], [0.5, 0.6], [None, 50], [None, 3, 5],
                ["o1", "m2"]):
            grid.append(dict(base, size=25, tag="CHoCH", dir=1, entry="mkt",
                             stop="swing", rr=1.5, hor=hor, vr=1.5, adx=20,
                             align=align, brk=brk, pmin=pmin, dbias=dbias))
        return grid
    if phase == 7:
        # liquidity-pool targets + morning-extended exits on the plateau
        for align, brk, hor, pmin, (tgt, rr) in itertools.product(
                [False, True], [0.5, 0.6], ["o1", "m1", "m2"], [None, 50],
                [(None, 1.5), ("eqh", 1.5), ("eqh", 2.0)]):
            grid.append(dict(base, size=25, tag="CHoCH", dir=1, entry="mkt",
                             stop="swing", rr=rr, hor=hor, vr=1.5, adx=20,
                             align=align, brk=brk, pmin=pmin, tgt=tgt))
        return grid
    if phase == 6:
        # final: tick-size realism (price floor) + last WR levers on the
        # brk plateau
        for size, align, brk, gp, mk, pmin, win, rr in itertools.product(
                [25, 50], [False, True], [0.5, 0.6], [False, True],
                [False, True], [None, 50, 100], [(600, 870), (600, 780)],
                [1.5]):
            if align and size == SWING_SIZE:
                continue
            grid.append(dict(base, size=size, tag="CHoCH", dir=1, entry="mkt",
                             stop="swing", rr=rr, hor="o1", vr=1.5, adx=20,
                             align=align, brk=brk, gapc=gp, mkt=mk, pmin=pmin,
                             win=win))
        return grid
    if phase == 5:
        # candidate neighborhood: s25 CHoCH-L mkt swing rr1.5 o1 — parameter
        # stability + (fixed) VIX/NIFTY regime filters
        for size, align, brk, vr, adx, vix, mkt, rr in itertools.product(
                [25, 50], [False, True], [0.25, 0.4, 0.5, 0.6], [1.3, 1.5, 1.7],
                [15, 20, 25], [False, True], [False, True], [1.5, 2.0]):
            if align and size == SWING_SIZE:
                continue
            grid.append(dict(base, size=size, tag="CHoCH", dir=1, entry="mkt",
                             stop="swing", rr=rr, hor="o1", vr=vr, adx=adx,
                             align=align, brk=brk, vix=vix, mkt=mkt))
        return grid
    if phase == 4:
        # WR push on the surviving family: 15m CHoCH-L o1, vr1.5+adx20 core.
        # New: displacement (brk), gap-confirm, VIX/NIFTY regime, eodE entry,
        # am/pm windows.
        for size, align, ent, rr, brk, gapc, vix, mkt, win in itertools.product(
                [25, 50], [False, True], ["mkt", "eodE"], [None, 1.5, 2.0],
                [None, 0.25, 0.5], [False, True], [False, True], [False, True],
                [(600, 870), (600, 720), (720, 870)]):
            if align and size == SWING_SIZE:
                continue
            if ent == "eodE" and gapc:
                continue                      # gap-confirm only for mkt entry
            grid.append(dict(base, size=size, tag="CHoCH", dir=1, entry=ent,
                             stop="swing", rr=rr, hor="o1", vr=1.5, adx=20,
                             align=align, brk=brk, gapc=gapc, vix=vix, mkt=mkt,
                             win=win))
        return grid
    if phase == 3:
        # focused on the phase-2 winner family: CHoCH long, mkt/dip entries,
        # RR via conditional holds, WR via confluence filters
        fsets = [dict(vr=1.5), dict(vr=2.0), dict(vr=1.5, adx=20),
                 dict(vr=1.5, zone=0.618), dict(vr=1.5, sweep=True),
                 dict(vr=1.5, fvg=True), dict(vr=1.5, sweep=True, fvg=True),
                 dict(vr=2.0, adx=20), dict(align=True, adx=20),
                 dict(align=True, adx=20, vr=1.5), dict(adx=20),
                 dict(vr=1.5, adx=20, zone=0.618)]
        for size, ent, stop, rr, hor, fs in itertools.product(
                [10, 25, 50], ["mkt", "dip0.3", "dip0.5"],
                ["swing", "atr1.5", "ob"], [None, 1.5],
                ["o1", "o3", "c3", "c5"], fsets):
            if fs.get("align") and size == SWING_SIZE:
                continue
            grid.append(dict(base, size=size, tag="CHoCH", dir=1, entry=ent,
                             stop=stop, rr=rr, hor=hor, **fs))
        return grid
    sizes = [3, 5, 10] if tf == "D" else [10, 25, 50]
    hors = ["o1", "o3", "o5", "flip"] if tf == "D" else ["o1", "o3", "flip"]
    for size, tag, direc, ent, stop, rr, hor, fs in itertools.product(
            sizes, ["BOS", "CHoCH"], [1, -1], ["mkt", "retest", "ob"],
            ["swing", "atr1.5", "ob"], [1.5, 2.0, None], hors, FILTER_SETS):
        if fs.get("align") and size == SWING_SIZE:
            continue
        grid.append(dict(base, size=size, tag=tag, dir=direc, entry=ent,
                         stop=stop, rr=rr, hor=hor, **fs))
    return grid


def arm_key(a):
    return (f"s{a['size']}_{a['tag']}_{'L' if a['dir']==1 else 'S'}_{a['entry']}"
            f"_{a['stop']}_rr{a['rr']}_{a['hor']}"
            + ("_al" if a.get("align") else "")
            + (f"_z{a['zone']}" if a['zone'] is not None else "")
            + (f"_vr{a['vr']}" if a['vr'] is not None else "")
            + (f"_adx{a['adx']}" if a['adx'] is not None else "")
            + ("_sw" if a.get("sweep") else "")
            + ("_fvg" if a.get("fvg") else "")
            + (f"_brk{a['brk']}" if a.get("brk") is not None else "")
            + ("_gp" if a.get("gapc") else "")
            + ("_vx" if a.get("vix") else "")
            + ("_mk" if a.get("mkt") else "")
            + (f"_p{a['pmin']}" if a.get("pmin") else "")
            + ("_teqh" if a.get("tgt") else "")
            + (f"_db{a['dbias']}" if a.get("dbias") else "")
            + (f"_w{a['win'][0]}-{a['win'][1]}" if a.get("win") and a["win"] != (600, 870) else ""))


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--universe", default="liquid50")
    ap.add_argument("--tf", default="15")
    ap.add_argument("--slip-bp", type=float, default=3.0)
    ap.add_argument("--phase", type=int, default=2)
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--out", default=None)
    ap.add_argument("--dump-trades", action="store_true",
                    help="also write per-arm trade lists (gz) for robustness slicing")
    a = ap.parse_args()
    slip = a.slip_bp / 1e4
    tf = a.tf if a.tf == "D" else a.tf

    syms = universe(a.universe) if "," not in a.universe else a.universe.split(",")
    if a.quick:
        syms = syms[:3]
    grid = make_grid(a.phase, tf)
    sizes = sorted({g["size"] for g in grid})
    print(f"universe={len(syms)} syms, grid={len(grid)} arms, sizes={sizes}, tf={tf}")

    all_trades = {arm_key(g): [] for g in grid}
    assert len(all_trades) == len(grid), "arm_key collision"
    t0 = time.time()
    for si, sym in enumerate(syms):
        try:
            d = prep(sym, tf)
        except Exception as ex:
            print(f"  {sym}: LOAD FAIL {ex}"); continue
        if d is None:
            continue
        evs, biases, opp_next = build_events(d, sizes)
        for g in grid:
            all_trades[arm_key(g)].extend(simulate(d, evs, biases, opp_next, g, slip))
        if (si + 1) % 10 == 0 or si == len(syms) - 1:
            print(f"  [{si+1}/{len(syms)}] {sym} elapsed={time.time()-t0:.0f}s", flush=True)

    report = {}
    for g in grid:
        k = arm_key(g)
        is_t, oos_t = split(all_trades[k])
        report[k] = dict(arm={kk: vv for kk, vv in g.items() if kk not in ("val", "win")},
                         IS=stats(is_t))
        s = report[k]["IS"]
        if s.get("n", 0) >= 80 and s.get("net_bps", -1) > 0:
            report[k]["OOS"] = stats(oos_t)

    out = Path(a.out) if a.out else RESULTS_DIR / f"smc_phase{a.phase}_{a.universe}_{tf}{'m' if tf!='D' else ''}.json"
    out.write_text(json.dumps(dict(
        meta=dict(universe=a.universe, tf=tf, slip_bp=a.slip_bp,
                  n_syms=len(syms), phase=a.phase, notional=NOTIONAL,
                  goal="WR>=60 & realized RR>=1.5 net"),
        arms=report), indent=1, default=str))
    print(f"wrote {out}")
    if a.dump_trades:
        import gzip
        tp = str(out).replace(".json", "_trades.json.gz")
        with gzip.open(tp, "wt") as f:
            json.dump(all_trades, f, default=str)
        print(f"wrote {tp}")

    rows = [(k, v["IS"]) for k, v in report.items() if v["IS"].get("n", 0) >= 80]
    rows.sort(key=lambda r: -(r[1].get("wr") or 0))
    print("\ntop-10 IS by WR (n>=80):")
    for k, s in rows[:10]:
        print(f"  {k:60s} n={s['n']:5d} wr={s['wr']:5.1f} rr={s['rr']} pf={s['pf']} net={s['net_bps']:+7.1f} t={s['tstat']}")


if __name__ == "__main__":
    main()
