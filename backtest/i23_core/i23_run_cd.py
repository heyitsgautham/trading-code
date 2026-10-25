"""I23-c (XS weekly rotation) + I23-d (consensus gate) IS sweeps."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from i23_lib import RES, bh_baseline, load_daily, load_funding_daily, simulate

IS_START = pd.Timestamp("2022-01-01")
IS_END = pd.Timestamp("2024-12-31")
UNI = ["BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT",
       "ADAUSDT", "DOGEUSDT", "AVAXUSDT", "DOTUSDT", "LINKUSDT"]


def strict(df):
    return df[(df["datetime"] >= IS_START) & (df["datetime"] <= IS_END)].reset_index(drop=True)


def load_universe():
    daily = {}
    for s in UNI:
        try:
            daily[s] = load_daily(s)
        except FileNotFoundError:
            print(f"  {s}: no daily archive, skipped")
    return daily


def book_stats(tot_r, n_fills):
    eq = (1 + tot_r.fillna(0)).cumprod()
    yrs = (tot_r.index[-1] - tot_r.index[0]).days / 365.25
    cagr = eq.iloc[-1] ** (1 / yrs) - 1 if eq.iloc[-1] > 0 else -1.0
    mu, sd = tot_r.mean(), tot_r.std(ddof=1)
    dd = (eq / eq.cummax() - 1).min()
    py = (1 + tot_r.fillna(0)).groupby(tot_r.index.year).prod() - 1
    return {"cagr": round(float(cagr), 4),
            "sharpe": round(float(mu / sd * np.sqrt(365.25)), 2) if sd > 0 else 0.0,
            "maxdd": round(float(dd), 4),
            "mar": round(float(cagr / abs(dd)), 2) if dd < 0 else None,
            "t_stat": round(float(mu / sd * np.sqrt(len(tot_r))), 2) if sd > 0 else 0.0,
            "n_fills": int(n_fills),
            "per_year": {int(k): round(float(v), 4) for k, v in py.items()}}


def run_book(daily, positions):
    tot_r, nf = None, 0
    for s, dfl in daily.items():
        sl = strict(dfl)
        p = positions[s].reindex(sl["datetime"]).fillna(0.0).reset_index(drop=True)
        res = simulate(sl, p, funding_daily=load_funding_daily(s))
        tot_r = res["r"] if tot_r is None else tot_r.add(res["r"], fill_value=0)
        nf += len(res["fills"])
    return tot_r, nf


def rotation_positions(daily, F, K):
    closes = {}
    for s, df in daily.items():
        ser = df.set_index("datetime")["close"]
        closes[s] = ser[ser.index >= IS_START - pd.Timedelta(12, unit="W")]
    px = pd.DataFrame(closes).sort_index()
    wk = px.resample("W-SUN").last()
    mom = wk.pct_change(int(F))
    dates = wk.index
    tgt = {s: pd.Series(0.0, index=df["datetime"]) for s, df in daily.items()}
    for i in range(int(F) + 1, len(dates)):
        m = mom.iloc[i - 1].dropna().sort_values(ascending=False).head(K)
        m = m[m > 0]
        if m.empty:
            continue
        wstart = dates[i - 1] + pd.Timedelta(1, unit="D")
        wend = dates[i]
        for s in m.index:
            t = tgt[s]
            t.loc[(t.index >= wstart) & (t.index < wend)] = 1.0 / K
    return tgt


def consensus_positions(daily, L):
    out = {}
    frames = {}
    for s in ("BTCUSDT", "ETHUSDT"):
        cl = daily[s].set_index("datetime")["close"]
        frames[s] = {"px": cl, "sma": cl.rolling(int(L)).mean()}
    for s in ("BTCUSDT", "ETHUSDT"):
        df = daily[s]
        other = "ETHUSDT" if s == "BTCUSDT" else "BTCUSDT"
        idx = pd.DatetimeIndex(pd.to_datetime(df["datetime"]))
        px_own = frames[s]["px"].reindex(idx).to_numpy()
        sma_own = frames[s]["sma"].reindex(idx).to_numpy()
        px_other = frames[other]["px"].reindex(idx).to_numpy()
        sma_other = frames[other]["sma"].reindex(idx).to_numpy()
        ok = ((px_own > sma_own) & (px_other > sma_other))
        ok &= ~np.isnan(sma_own) & ~np.isnan(sma_other)
        out[s] = pd.Series(ok.astype(float), index=df["datetime"])
    return out


def main():
    daily = load_universe()
    locked = {}

    print("=== I23-c XS rotation ===")
    rows = []
    best = None
    for F in (1, 2, 4, 8):
        for K in (1, 3):
            tot_r, nf = run_book(daily, rotation_positions(daily, F, K))
            st = book_stats(tot_r, nf)
            tag = "PRIMARY" if (F, K) == (4, 3) else ""
            rows.append({"family": "C-xsrot", "F": F, "K": K, "tag": tag, **st})
            print(f"F={F} K={K} CAGR={st['cagr']:+.1%} Sharpe={st['sharpe']} "
                  f"DD={st['maxdd']:+.0%} MAR={st['mar']} t={st['t_stat']} "
                  f"fills={nf} py={st['per_year']} {tag}")
    pd.DataFrame(rows).to_csv(RES / "is_sweep_c.csv", index=False)

    def qualifies(st, min_n):
        yrs = [st["per_year"].get(y) for y in (2022, 2023, 2024)]
        return (st["cagr"] > 0 and st["mar"] is not None
                and st["n_fills"] >= min_n
                and sum(1 for v in yrs if v is not None and v > 0) >= 2)

    prim_c = next(r for r in rows if r["tag"] == "PRIMARY")
    ok_c = [r for r in rows if qualifies(r, 10)]
    pick_c = None
    if qualifies(prim_c, 10):
        pick_c, how = prim_c, "primary"
    elif ok_c:
        pick_c = sorted(ok_c, key=lambda r: -(r["cagr"] / abs(r["maxdd"])))[0]
        how = "best-by-MAR"
    if pick_c:
        bhs = {s: bh_baseline(strict(daily[s])) for s in ("BTCUSDT", "ETHUSDT")}
        bh_mar = float(np.mean([bhs[s]["mar"] for s in bhs]))
        if pick_c["mar"] > bh_mar:
            tot_r, _ = run_book(daily, rotation_positions(daily, pick_c["F"], pick_c["K"]))
            nul = random_null_book(tot_r, pick_c["n_fills"])
            print(f"LOCK-c: F={pick_c['F']} K={pick_c['K']} via {how} "
                  f"CAGR={pick_c['cagr']:+.1%} MAR={pick_c['mar']} bh_mar={bh_mar} null={nul}")
            locked.update({"letter": "c", "cell": {"F": pick_c["F"], "K": pick_c["K"]},
                           "how": how, "bh_mar": bh_mar, "null_is": nul,
                           **{k: pick_c[k] for k in ("cagr", "sharpe", "maxdd", "mar",
                                                     "t_stat", "per_year")}})
        else:
            print(f"LOCK-c: DEAD (best MAR {pick_c['mar']} <= B&H MAR {bh_mar})")
    else:
        print("LOCK-c: DEAD (nothing qualifies)")

    print("\n=== I23-d consensus gate ===")
    rows_d = []
    bhs_d = {s: bh_baseline(strict(daily[s])) for s in ("BTCUSDT", "ETHUSDT")}
    bh_mar_d = float(np.mean([bhs_d[s]["mar"] for s in bhs_d]))
    for L in (50, 100, 150, 200):
        tot_r, nf = run_book({s: daily[s] for s in ("BTCUSDT", "ETHUSDT")},
                             consensus_positions(daily, L))
        st = book_stats(tot_r, nf // 2)
        tag = "PRIMARY" if L == 100 else ""
        rows_d.append({"family": "D-consensus", "L": L, "tag": tag, **st})
        print(f"L={L} CAGR={st['cagr']:+.1%} Sharpe={st['sharpe']} DD={st['maxdd']:+.0%} "
              f"MAR={st['mar']} t={st['t_stat']} fills/sym={nf//2} "
              f"py={st['per_year']} {tag}")
    pd.DataFrame(rows_d).to_csv(RES / "is_sweep_d.csv", index=False)

    prim_d = next(r for r in rows_d if r["tag"] == "PRIMARY")
    ok_d = [r for r in rows_d if qualifies(r, 16)]
    pick_d = None
    if qualifies(prim_d, 16):
        pick_d, how = prim_d, "primary"
    elif ok_d:
        pick_d = sorted(ok_d, key=lambda r: -(r["cagr"] / abs(r["maxdd"])))[0]
        how = "best-by-MAR"
    if pick_d and pick_d["mar"] > bh_mar_d:
        nul = random_null_book(
            run_book({s: daily[s] for s in ("BTCUSDT", "ETHUSDT")},
                     consensus_positions(daily, pick_d["L"]))[0], pick_d["n_fills"] * 2)
        print(f"LOCK-d: L={pick_d['L']} via {how} CAGR={pick_d['cagr']:+.1%} "
              f"null={nul}")
        locked.update({"letter": "d", "cell": {"L": pick_d["L"]}, "how": how,
                       "bh_mar": bh_mar_d, "null_is": nul,
                       **{k: pick_d[k] for k in ("cagr", "sharpe", "maxdd", "mar",
                                                 "t_stat", "per_year")}})
    else:
        reason = f"MAR<=B&H({bh_mar_d})" if pick_d else "nothing qualifies"
        print(f"LOCK-d: DEAD ({reason})")

    if locked:
        with open(RES / "locked_cd.json", "w") as f:
            json.dump(locked, f, indent=2, default=str)


def random_null_book(book_r, n_fills, n_draws=200, seed0=11):
    """Random long/cash entries applied to the BOOK's own daily return stream,
    matched one-way fill count."""
    rng = np.random.default_rng(seed0)
    r = book_r.fillna(0).to_numpy()
    o = r  # apply same-day book return on switch days (conservative vs open-fill)
    n = len(r)
    days = n / 365.25
    cagrs = []
    for _ in range(n_draws):
        held = 0.0
        rr = np.zeros(n)
        sw = set(rng.choice(np.arange(1, n), size=min(n_fills, n - 1), replace=False))
        for t in range(n):
            if t in sw:
                tgt = 1.0 - held
                rr[t] = tgt * r[t] - 0.0008
                held = tgt
            else:
                rr[t] = held * r[t]
        eq = np.prod(1 + rr)
        cagrs.append(eq ** (1 / days) - 1 if eq > 0 else -1.0)
    arr = np.array(cagrs)
    return {"median_cagr": round(float(np.median(arr)), 4),
            "q05": round(float(np.quantile(arr, .05)), 4),
            "q95": round(float(np.quantile(arr, .95)), 4)}


if __name__ == "__main__":
    main()
