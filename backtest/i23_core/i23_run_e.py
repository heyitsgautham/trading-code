"""I23-e BTC/ETH log-spread pair reversion — IS sweep + lock."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from i23_lib import RES, bh_baseline, load_daily, load_funding_daily

IS_START = pd.Timestamp("2022-01-01")
IS_END = pd.Timestamp("2024-12-31")
LEG_COST = 8.0  # bp per one-way leg


def strict(df):
    return df[(df["datetime"] >= IS_START) & (df["datetime"] <= IS_END)].reset_index(drop=True)


def spread_z(btc, eth, W):
    b = btc.set_index("datetime")["logp"]
    e = eth.set_index("datetime")["logp"]
    idx = b.index.intersection(e.index)
    s = (b - e).reindex(idx).dropna()
    mu = s.rolling(int(W)).mean()
    sd = s.rolling(int(W)).std()
    z = ((s - mu) / sd).dropna()
    return z.reindex(pd.to_datetime(btc["datetime"])).bfill().fillna(0.0)


def pair_positions(zd, Z):
    out = np.zeros(len(zd))
    st = 0
    for i, zz in enumerate(zd.to_numpy()):
        if st == 1 and zz >= -Z / 2:
            st = 0
        elif st == -1 and zz <= Z / 2:
            st = 0
        if st == 0:
            if zz >= Z:
                st = -1
            elif zz <= -Z:
                st = 1
        out[i] = st
    return pd.Series(out, index=zd.index)


def simulate_pair(btc, eth, pos, fd_btc, fd_eth, cost_leg=LEG_COST):
    """pos[i]=+1: long BTC/short ETH; -1 mirror. Book = 0.5*r_btc + 0.5*r_eth
    with per-leg funding; pair round-trip cost = 4 legs."""
    oB, cB = btc["open"].to_numpy(), btc["close"].to_numpy()
    oE, cE = eth["open"].to_numpy(), eth["close"].to_numpy()
    p = pos.to_numpy()
    dt = pd.to_datetime(btc["datetime"])
    n = len(dt)
    leg = cost_leg / 1e4
    fdB = fd_btc.reindex(dt).fillna(0).to_numpy()
    fdE = fd_eth.reindex(dt).fillna(0).to_numpy()
    r = np.zeros(n)
    fills = []
    held = 0.0
    for t in range(1, n):
        tgt = p[t - 1]
        if tgt != held:
            r[t] += 0.5 * held * (oB[t] / cB[t - 1] - 1) + 0.5 * (-held) * (oE[t] / cE[t - 1] - 1)
            r[t] += 0.5 * tgt * (cB[t] / oB[t] - 1) + 0.5 * (-tgt) * (cE[t] / oE[t] - 1)
            r[t] -= leg * abs(tgt - held)
            fills.append((dt.iloc[t], held, tgt))
            held = tgt
        else:
            r[t] += 0.5 * tgt * (cB[t] / cB[t - 1] - 1) + 0.5 * (-tgt) * (cE[t] / cE[t - 1] - 1)
        if tgt != 0:
            r[t] -= 0.5 * fdB[t] * tgt - 0.5 * fdE[t] * tgt
    eq = np.cumprod(1 + r)

    trades = []
    k = 0
    while k < len(fills):
        i0 = int(np.searchsorted(dt.to_numpy(), np.datetime64(fills[k][0])))
        j = next((j for j in range(k + 1, len(fills)) if fills[j][2] != fills[k][2]), None)
        i1 = int(np.searchsorted(dt.to_numpy(), np.datetime64(fills[j][0]))) if j else n
        seg = r[i0:i1]
        tr = float(np.prod(1 + seg) - 1)
        trades.append({"ret_net": tr, "days": int(i1 - i0),
                       "side": int(fills[k][2])})
        if j is None:
            break
        k = j + 1
    return {"r": pd.Series(r, index=dt), "equity": pd.Series(eq, index=dt),
            "trades": trades, "n_fills": len(fills), "fills": fills}


def stats(res):
    r, eq = res["r"], res["equity"]
    yrs = (eq.index[-1] - eq.index[0]).days / 365.25
    end = eq.iloc[-1]
    cagr = end ** (1 / yrs) - 1 if end > 0 else -1.0
    mu, sd = r.mean(), r.std(ddof=1)
    dd = (eq / eq.cummax() - 1).min()
    closed = res["trades"]
    wins = [t["ret_net"] for t in closed[:-1] if t["ret_net"] > 0]
    losses = [t["ret_net"] for t in closed[:-1] if t["ret_net"] <= 0]
    pf = sum(wins) / abs(sum(losses)) if losses else np.inf
    py = (1 + r).groupby(r.index.year).prod() - 1
    return {"cagr": round(float(cagr), 4),
            "sharpe": round(float(mu / sd * np.sqrt(365.25)), 2) if sd > 0 else 0,
            "maxdd": round(float(dd), 4),
            "mar": round(float(cagr / abs(dd)), 2) if dd < 0 else None,
            "t_stat": round(float(mu / sd * np.sqrt(len(r))), 2) if sd > 0 else 0,
            "pf": round(pf, 2) if pf != np.inf and closed[:-1] else None,
            "n_trades": max(0, len(closed) - 1),
            "per_year": {int(k): round(float(v), 4) for k, v in py.items()}}


def main():
    btc = load_daily("BTCUSDT")
    eth = load_daily("ETHUSDT")
    btc["logp"] = np.log(btc["close"])
    eth["logp"] = np.log(eth["close"])
    fdB, fdE = load_funding_daily("BTCUSDT"), load_funding_daily("ETHUSDT")

    rows = []
    for W in (30, 60, 90):
        zd_full = spread_z(btc, eth, W)
        for Z in (1.5, 2.0, 2.5):
            for MAXH in (20, 40):
                pos_full = pair_positions_with_cap(zd_full, Z, MAXH)
                sl_b, sl_e = strict(btc), strict(eth)
                p = pos_full.reindex(pd.to_datetime(sl_b["datetime"])).fillna(0).reset_index(drop=True)
                res = simulate_pair(sl_b, sl_e, p, fdB, fdE)
                st = stats(res)
                tag = "PRIMARY" if (W, Z, MAXH) == (60, 2.0, 40) else ""
                rows.append({"W": W, "Z": Z, "MAXH": MAXH, "tag": tag, **st})
                print(f"W={W} Z={Z} H={MAXH} CAGR={st['cagr']:+.2%} Sharpe={st['sharpe']} "
                      f"DD={st['maxdd']:+.1%} MAR={st['mar']} PF={st['pf']} "
                      f"n={st['n_trades']} t={st['t_stat']} py={st['per_year']} {tag}")
    df = pd.DataFrame(rows)
    df.to_csv(RES / "is_sweep_e.csv", index=False)

    def qualifies(r_):
        yrs = list(r_["per_year"].values())
        return (r_["cagr"] > 0 and r_["n_trades"] >= 8
                and sum(1 for v in yrs if v > 0) >= 2)

    prim = next(r for r in rows if r["tag"] == "PRIMARY")
    if qualifies(prim):
        pick, how = prim, "primary"
    else:
        ok = [r for r in rows if qualifies(r)]
        pick = sorted(ok, key=lambda x: -(x["cagr"] / abs(x["maxdd"])))[0] if ok else None
        how = "best-by-MAR"
    bh_mar = float(np.mean([bh_baseline(strict(load_daily(s)))["mar"]
                            for s in ("BTCUSDT", "ETHUSDT")]))
    if pick and pick["mar"] is not None and pick["mar"] > bh_mar:
        print(f"LOCK-e: W={pick['W']} Z={pick['Z']} MAXH={pick['MAXH']} via {how} "
              f"CAGR={pick['cagr']:+.2%} MAR={pick['mar']} bh={bh_mar}")
        locked = {"letter": "e", "cell": {"W": pick["W"], "Z": pick["Z"],
                                          "MAXH": pick["MAXH"]}, "how": how,
                  "bh_mar": bh_mar,
                  **{k: pick[k] for k in ("cagr", "sharpe", "maxdd", "mar",
                                          "t_stat", "n_trades", "per_year")}}
        with open(RES / "locked_e.json", "w") as f:
            json.dump(locked, f, indent=2, default=str)
    else:
        print("LOCK-e: DEAD (nothing qualifies or MAR<=B&H)")


def pair_positions_with_cap(zd, Z, MAXH):
    out = np.zeros(len(zd))
    st = 0
    days = 0
    idx = zd.index
    for i, zz in enumerate(zd.to_numpy()):
        if st != 0:
            days += 1
            flip_exit = (st == 1 and zz >= -Z / 2) or (st == -1 and zz <= Z / 2)
            if flip_exit or days >= int(MAXH):
                st = 0
                days = 0
        if st == 0:
            if zz >= Z:
                st = -1
                days = 0
            elif zz <= -Z:
                st = 1
                days = 0
        out[i] = st
    _ = idx
    return pd.Series(out, index=idx)


if __name__ == "__main__":
    main()
