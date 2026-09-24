"""Plain opening-range bracket -- OCO stop above/below the first N minutes,
SL at the opposite range edge, TP at a multiple of range width.

Faithful to ksi-plans/opening-range-bracket.md. No VWAP/RSI filter, no retest
requirement (unlike orb_bt.py, which this script does NOT touch or overwrite).

Market-agnostic "session" is built from a per-market anchor time-of-day rather
than reusing i25_data's gap-inferred sess/sess_end field, because that field is
daily only for nse_stock/nse_index -- fx and crypto need their own anchor
(London open, NY open, UTC midnight). A synthetic sess_end is substituted into
a copy of the Bars struct so i25_engine.resolve's vectorised TP/SL/flatten walk
can still be reused unmodified.

Usage:
    python3 orb_bracket_bt.py --mode cheapest            # the plan's first gate
    python3 orb_bracket_bt.py --mode sweep --split is
    python3 orb_bracket_bt.py --mode sweep --split oos    # only after an IS pass
"""
import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "i25_core"))
import i25_core.i25_costs as C   # noqa: E402
import i25_core.i25_data as D    # noqa: E402
import i25_core.i25_engine as E  # noqa: E402

RESULTS = os.path.join(HERE, "results")
SPLITS = {"is": ("2022-01-01", "2025-01-01"), "oos": ("2025-01-01", "2027-01-01")}

# anchor = minutes-from-naive-midnight where the opening range starts
ANCHORS = {
    ("nse_stock", "open"): 9 * 60 + 15,
    ("nse_index", "open"): 9 * 60 + 15,
    ("fx", "london"): 7 * 60,
    ("fx", "ny"): 13 * 60,
    ("crypto", "utc0"): 0,
}

LIQUID50 = json.load(open(os.path.join(RESULTS, "liquid_universe.json")))[:50]


def universe(market, full=False):
    if market == "nse_stock":
        return D.symbols("nse_stock") if full else LIQUID50
    if market == "nse_index":
        return [s for s in D.symbols("nse_index") if s != "INDIAVIX"]
    if market == "fx":
        return D.symbols("fx")
    if market == "crypto":
        return D.symbols("crypto")
    raise ValueError(market)


def day_groups(b, anchor):
    minutes = b.dt.astype("datetime64[m]").astype(np.int64)
    shifted = minutes - anchor
    day_id = shifted // 1440
    pos = shifted % 1440
    return day_id, pos


def find_trades(b, day_id, pos, N, buffer_bps):
    """One row per day with a qualifying opening range: dir, entry idx/px,
    range hi/lo, day's last bar idx (forced-flatten point). dir=0 = no trade
    that day (ambiguous same-bar double-touch, or range too short)."""
    n = len(b)
    idx = np.arange(n)
    open_mask = pos < N
    if not open_mask.any():
        return pd.DataFrame()
    odf = pd.DataFrame(dict(day=day_id[open_mask], h=b.h[open_mask],
                             l=b.l[open_mask], idx=idx[open_mask]))
    rng = odf.groupby("day").agg(hi=("h", "max"), lo=("l", "min"),
                                  n=("idx", "size"), open_end=("idx", "max"))
    rng = rng[rng["n"] >= max(3, int(N * 0.6))]
    if rng.empty:
        return pd.DataFrame()
    day_last = pd.Series(idx).groupby(day_id).max()

    rows = []
    buf = buffer_bps / 1e4
    for day, r in rng.iterrows():
        end_idx = int(day_last.get(day, r.open_end))
        start = int(r.open_end) + 1
        if start > end_idx:
            continue
        seg_h = b.h[start:end_idx + 1]
        seg_l = b.l[start:end_idx + 1]
        buy_trig = r.hi * (1 + buf)
        sell_trig = r.lo * (1 - buf)
        buy_hit = seg_h >= buy_trig
        sell_hit = seg_l <= sell_trig
        bi = np.argmax(buy_hit) if buy_hit.any() else -1
        si = np.argmax(sell_hit) if sell_hit.any() else -1
        if bi < 0 and si < 0:
            continue
        if bi >= 0 and (si < 0 or bi < si):
            dirn, ent_off, ent_px = 1, bi, buy_trig
        elif si >= 0 and (bi < 0 or si < bi):
            dirn, ent_off, ent_px = -1, si, sell_trig
        else:
            continue  # same-bar ambiguous double touch, skip
        rows.append(dict(day=day, dirn=dirn, ent_i=start + ent_off, ent_px=ent_px,
                          hi=r.hi, lo=r.lo, width=r.hi - r.lo, day_end=end_idx))
    return pd.DataFrame(rows)


def synth_sess_end(b, day_id):
    se = np.zeros(len(b), bool)
    change = np.empty(len(day_id), bool)
    change[:-1] = day_id[:-1] != day_id[1:]
    change[-1] = True
    se[change] = True
    return se


def resolve_trades(b, day_id, trades, tp_mult, max_hold=1500):
    if trades.empty:
        return trades.assign(exit_px=[], reason=[])
    se = synth_sess_end(b, day_id)
    b2 = D.Bars(sym=b.sym, market=b.market, dt=b.dt, o=b.o, h=b.h, l=b.l, c=b.c,
                v=b.v, sess=b.sess, sess_end=se, atr=b.atr)
    ent_i = trades.ent_i.to_numpy()
    ent_px = trades.ent_px.to_numpy()
    dirn = trades.dirn.to_numpy().astype(np.int8)
    sl = np.where(dirn == 1, trades.lo.to_numpy(), trades.hi.to_numpy())
    tp = ent_px + dirn * tp_mult * trades.width.to_numpy()
    xi, xp, reason = E.resolve(b2, ent_i, ent_px, sl, tp, dirn, max_hold)
    out = trades.copy()
    out["exit_px"] = xp
    out["reason"] = reason  # 0=TP 1=SL 2=time/session
    return out


def gross_check(market, sess, N, split="is", full=True):
    anchor = ANCHORS[(market, sess)]
    syms = universe(market, full=full)
    start, end = SPLITS[split]
    rows = []
    for sym in syms:
        try:
            b = D.load(market, sym, tf=1).slice(start, end)
        except Exception:
            continue
        if b is None or len(b) < 500:
            continue
        day_id, pos = day_groups(b, anchor)
        tr = find_trades(b, day_id, pos, N, 0.0)
        if tr.empty:
            continue
        se = synth_sess_end(b, day_id)
        day_end_c = b.c[tr.day_end.to_numpy()]
        gross_bps = tr.dirn.to_numpy() * (day_end_c - tr.ent_px.to_numpy()) / tr.ent_px.to_numpy() * 1e4
        for d, g in zip(tr.dirn, gross_bps):
            rows.append((sym, d, g))
    df = pd.DataFrame(rows, columns=["sym", "dirn", "gross_bps"])
    return df


def summarize(trades_with_cost, market):
    """trades_with_cost: DataFrame with net_bps, dirn, exit_i (or day) for year grouping."""
    n = len(trades_with_cost)
    if n == 0:
        return dict(trades=0)
    net = trades_with_cost["net_bps"].to_numpy()
    mean = float(net.mean())
    se = float(net.std(ddof=1) / np.sqrt(n)) if n > 1 else float("nan")
    t = mean / se if se and se == se and se > 0 else float("nan")
    reasons = trades_with_cost["reason"].value_counts(normalize=True) * 100
    exit_mix = {"tp_pct": float(reasons.get(0, 0.0)), "sl_pct": float(reasons.get(1, 0.0)),
                "time_pct": float(reasons.get(2, 0.0))}
    return dict(trades=n, mean_net_bps=mean, tstat=t, exit_mix=exit_mix)


def run_market_sweep(market, sessions, Ns, buffers, tps, split="is"):
    start, end = SPLITS[split]
    results = {}
    for sess in sessions:
        anchor = ANCHORS[(market, sess)]
        syms = universe(market, full=False)
        # cache per-symbol bars once
        bars_cache = {}
        for sym in syms:
            try:
                b = D.load(market, sym, tf=1).slice(start, end)
            except Exception:
                continue
            if b is None or len(b) < 500:
                continue
            bars_cache[sym] = b
        for N in Ns:
            for buf in buffers:
                entries_by_sym = {}
                for sym, b in bars_cache.items():
                    day_id, pos = day_groups(b, anchor)
                    tr = find_trades(b, day_id, pos, N, buf)
                    if not tr.empty:
                        entries_by_sym[sym] = (b, day_id, tr)
                for tp in tps:
                    all_rows = []
                    for sym, (b, day_id, tr) in entries_by_sym.items():
                        rt = resolve_trades(b, day_id, tr, tp)
                        cost = C.rt_bps(market, sym, float(np.median(rt.ent_px))) if len(rt) else 0.0
                        gross_bps = rt.dirn.to_numpy() * (rt.exit_px.to_numpy() - rt.ent_px.to_numpy()) / rt.ent_px.to_numpy() * 1e4
                        rt = rt.assign(gross_bps=gross_bps, net_bps=gross_bps - cost, sym=sym,
                                       year=pd.to_datetime(b.dt[rt.ent_i.to_numpy()]).year)
                        all_rows.append(rt)
                    if not all_rows:
                        continue
                    full = pd.concat(all_rows, ignore_index=True)
                    key = f"{market}|{sess}|N{N}|buf{buf}|tp{tp}"
                    both = summarize(full, market)
                    longs = summarize(full[full.dirn == 1], market)
                    shorts = summarize(full[full.dirn == -1], market)
                    by_year = {int(y): summarize(g, market) for y, g in full.groupby("year")}
                    results[key] = dict(both=both, long=longs, short=shorts, by_year=by_year)
    return results


def _demo():
    # sanity: day_groups anchored at 0 puts midnight-aligned bars at pos 0
    dt = np.array(["2024-01-01T00:00", "2024-01-01T00:05", "2024-01-02T00:00"], dtype="datetime64[m]")
    class Fake:
        pass
    f = Fake(); f.dt = dt
    day_id, pos = day_groups(f, 0)
    assert pos[0] == 0 and pos[1] == 5 and pos[2] == 0
    assert day_id[0] == day_id[1] and day_id[2] == day_id[0] + 1
    print("orb_bracket_bt _demo ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["cheapest", "sweep", "demo"], default="demo")
    ap.add_argument("--split", choices=["is", "oos"], default="is")
    a = ap.parse_args()
    if a.mode == "demo":
        _demo()
    elif a.mode == "cheapest":
        df = gross_check("nse_stock", "open", 15, split="is", full=True)
        gross = df.gross_bps.to_numpy()
        n = len(gross)
        mean = gross.mean()
        se = gross.std(ddof=1) / np.sqrt(n)
        t = mean / se
        print(f"CHEAPEST TEST nse_stock N=15 buf=0 IS full210: n={n} gross_bps/trade={mean:.2f} t={t:.2f}")
        out = dict(n=n, gross_bps=float(mean), tstat=float(t),
                    by_side={str(d): dict(n=int((df.dirn == d).sum()),
                                           gross_bps=float(df[df.dirn == d].gross_bps.mean()))
                             for d in (1, -1)})
        json.dump(out, open(os.path.join(RESULTS, "orb_bracket_cheapest_is.json"), "w"), indent=1)
