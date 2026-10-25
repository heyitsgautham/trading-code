"""I23-j tuning sweep: maximise I23-i dip-buy across structural knobs.
Grid: k_ent x k_ex x stop x hold-cap x trend-strength gate. Multiprocess
over coins; each worker evaluates every cell for its coin via an O(runs)
greedy runner with exact next-open fills."""
import itertools
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from i23_intraday import DATA, ONE_M, E, S, btc_regime

LEG = 1.8 / 1e4
K_ENTS = (3.0, 3.5, 4.0)
K_EXS = (0.5, 1.0, 1.5)
STOPS = (None, 0.015, 0.025)
CAPS = (None, 480, 1440)
GATES = ("any", "strong")

CELLS = list(itertools.product(K_ENTS, K_EXS, STOPS, CAPS, GATES))
CIDX = {cfg: i for i, cfg in enumerate(CELLS)}


def prepare(sym):
    fp = ONE_M / f"{sym}.csv.gz"
    df = pd.read_csv(fp, parse_dates=["datetime"]).dropna(subset=["close"])
    df = df[(df.datetime >= S - pd.Timedelta(40, unit="D")) & (df.datetime <= E)]
    df = df.sort_values("datetime").reset_index(drop=True)
    if len(df) < 500000:
        return None
    o = df["open"].to_numpy(float)
    h = df["high"].to_numpy(float)
    l = df["low"].to_numpy(float)
    c = df["close"].to_numpy(float)
    v = df["volume"].to_numpy(float)
    ts = pd.DatetimeIndex(df["datetime"])
    s_c = pd.Series(c, index=ts)
    s4 = s_c.resample("4h").last()
    ef = s4.ewm(span=30, adjust=False).mean()
    es = s4.ewm(span=120, adjust=False).mean()
    up4 = ef.gt(es).reindex(ts, method="ffill").fillna(False).to_numpy()
    dn4 = es.lt(ef).astype(float).reindex(ts, method="ffill").fillna(0).to_numpy()
    spread = ((es - ef) / ef).abs().reindex(ts, method="ffill").fillna(0).to_numpy()
    ret30 = s_c.pct_change(30).to_numpy()
    sd30 = s_c.pct_change(30).rolling(360, min_periods=120).std().to_numpy()
    z_all = {}
    for zwin in (30,):
        r = s_c.pct_change(zwin).to_numpy()
        sdz = pd.Series(r, index=ts).rolling(360, min_periods=120).std().to_numpy()
        z_all[zwin] = np.nan_to_num(r / np.where((sdz == 0) | np.isnan(sdz), np.nan,
                                                 sdz), nan=0.0)
    return {"o": o, "h": h, "l": l, "c": c, "v": v, "ts": ts, "dn4": dn4,
            "up4": up4, "spread": spread, "z": z_all[30]}


def run_config(P, k_ent, k_ex, stop, cap, gate):
    """Greedy runner: entries z<=-k_ent & dn4 & gate; exits z>=k_ex | trend flip |
    stop | cap. Fill at next bar open. Returns (daily_r Series, n_trades)."""
    o, c, ts = P["o"], P["c"], P["ts"]
    dn4, z = P["dn4"], P["z"]
    allow = (dn4 > 0) & ((gate == "any") | (P["spread"] > 0.01))
    n = len(c)
    ent_ok = np.zeros(n, bool)
    cand = np.where((z <= -k_ent) & allow)[0]
    ex_ev = np.where((z >= k_ex) | ~allow)[0]
    off_starts = np.where(~allow)[0]

    def next_off(i):
        j = np.searchsorted(off_starts, i)
        return int(off_starts[j]) if j < len(off_starts) else n

    def next_ex(i):
        j = np.searchsorted(ex_ev, i)
        return int(ex_ev[j]) if j < len(ex_ev) else n

    r = np.zeros(n)
    trades = 0
    i = 0
    nn1 = n - 1
    while True:
        j = np.searchsorted(cand, i)
        if j >= len(cand):
            break
        sig = cand[j]
        a = sig + 1                      # entry fill at open[a]
        if a > nn1:
            break
        entry_px = o[a]
        # walk the hold: earliest of z-exit, trend-off, stop(close), cap
        t = a
        end = None
        ze = next_ex(a)
        of = next_off(a)
        limit = min(ze, of)
        while t <= nn1:
            if t >= limit:
                end = min(t, nn1)
                break
            if stop is not None and c[t] < entry_px * (1 - stop):
                end = min(t + 1, nn1)
                break
            if cap is not None and (t - a) >= cap:
                end = min(t + 1, nn1)
                break
            t += 1
        else:
            end = nn1
        b = end                          # exit fill at open[b] (or last bar close-ish)
        px_end = o[b] if b <= nn1 else c[-1]
        gross = px_end / entry_px - 1.0
        rr = q_contrib(o, c, a, b, gross)
        r[a:b] += rr[: b - a]
        r[a] -= LEG
        r[min(b, nn1)] -= LEG
        trades += 1
        i = b
    return pd.Series(r, index=pd.DatetimeIndex(ts))[lambda x: x.index >= S], trades


def q_contrib(o, c, a, b, gross):
    """Distribute gross log-less simple return across held bars so that the
    product of (1+r) over [a,b) equals (1+gross): scale intrabar B legs."""
    seg_o = o[a:b + 1]
    seg_c = c[a:b]
    A = seg_o[1:] / c[a:b] - 1.0 if b > a else np.zeros(0)
    Bv = seg_c / seg_o[1:] - 1.0 if b > a else np.zeros(0)
    base = (A + (1 + A) * Bv)
    out = np.zeros(b - a)
    out[: len(base)] = base
    s = float(np.prod(1 + out))
    if s != 0:
        out *= (1 + gross) / s
    return out


def worker(args):
    sym, regime_json = args
    try:
        P = prepare(sym)
    except Exception as e:
        return sym, None, f"{type(e).__name__} {str(e)[:50]}"
    if P is None:
        return sym, None, "short"
    regime = pd.Series(json.loads(regime_json))
    regime.index = pd.to_datetime(regime.index)
    regime = regime.sort_index().dropna()
    out = []
    for cfg in CELLS:
        try:
            r, nt = run_config(P, *cfg)
        except Exception as e:
            return sym, None, f"{type(e).__name__} {str(e)[:50]} cfg={cfg}"
        r = r[r.index >= S]
        if len(r) == 0:
            continue
        y = {int(k): round(float(v) * 100, 1) for k, v in
             ((1 + r).groupby(r.index.year).prod() - 1).items()}
        dayreg = regime.reindex(r.index.normalize()).fillna("flat").to_numpy()
        rr = {nm: round(float((1 + r[dayreg == nm]).prod() - 1) * 100, 1)
              for nm in ("bull", "bear", "flat")}
        nd = max(1.0, (pd.Series(ts_idx := r.index, index=r.index) >= S).sum() / 1440.0)
        out.append({"cell": CIDX[cfg], "symbol": sym,
                    **{f"y{k}": y.get(k) for k in range(2022, 2027)},
                    **rr, "cum%": round(float((1 + r).prod() - 1) * 100, 1),
                    "tr/day": round(nt / nd, 2)})
    return sym, out, None


def main():
    import multiprocessing as mp
    regime = btc_regime()
    regime_json = json.dumps({str(k.date()): v for k, v in regime.items()})
    files = sorted(ONE_M.glob("*.csv.gz"))
    syms = [fp.name[: -len(".csv.gz")] for fp in files]
    rows = []
    with mp.Pool(7) as pool:
        for k, (sym, out, err) in enumerate(pool.imap_unordered(
                worker, [(s, regime_json) for s in syms])):
            if err:
                print(f"{sym}: {err}", flush=True)
            elif out:
                rows.extend(out)
            if (k + 1) % 10 == 0:
                print(f"{k+1}/{len(syms)} coins", flush=True)
    df = pd.DataFrame(rows)
    df.to_csv(DATA.parents[0] / "results" / "i23" / "tune_cells.csv", index=False)

    agg = []
    for ci, cfg in enumerate(CELLS):
        sub = df[df.cell == ci]
        if sub.empty:
            continue
        yr = {f"y{k}": round(sub[f"y{k}"].median(), 1) for k in range(2022, 2027)}
        agg.append({"cell": ci, "cfg": str(cfg), **yr,
                    "med_cum": round(sub["cum%"].median(), 1),
                    "frac_pos": round((sub["cum%"] > 0).mean(), 2),
                    "bull": round(sub.bull.mean(), 1), "bear": round(sub.bear.mean(), 1),
                    "flat": round(sub["flat"].mean(), 1),
                    "tr_day": round(sub["tr/day"].median(), 2)})
    a = pd.DataFrame(agg)
    a["min_year"] = a[[f"y{k}" for k in range(2022, 2027)]].min(axis=1)
    a = a.sort_values("med_cum", ascending=False)
    a.to_csv(DATA.parents[0] / "results" / "i23" / "tune_agg.csv", index=False)
    pd.set_option("display.width", 260)
    print("\n=== TOP 20 cells by median-coin cum (all must-see cols) ===")
    print(a.head(20).to_string(index=False))


if __name__ == "__main__":
    main()
