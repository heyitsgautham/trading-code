"""I23-g cross-market lead-lag NASDAQ(QQQ)->BTC, daily, IS sweep + lock."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from i23_lib import RES, bh_baseline, load_daily, load_funding_daily
from i23_lib2 import metrics2, random_null2, simulate2

IS_START = pd.Timestamp("2022-01-01")
IS_END = pd.Timestamp("2024-12-31")


def strict(df):
    return df[(df["datetime"] >= IS_START) & (df["datetime"] <= IS_END)].reset_index(drop=True)


def qqq_daily():
    q = pd.read_csv(RES.parents[1] / "data" / "nas100_1h.csv.gz", parse_dates=["datetime"])
    q["date"] = q["datetime"].dt.normalize()
    return q.groupby("date")["close"].last()


def btc_signal(qq, lookback):
    """sig for BTC day t uses QQQ sessions strictly before t's 00:00 UTC."""
    r = qq.pct_change()
    if int(lookback) > 1:
        r = qq.pct_change(int(lookback))
    return r


def main():
    btc = load_daily("BTCUSDT")
    fd = load_funding_daily("BTCUSDT")
    qq = qqq_daily()

    bt = btc.set_index("datetime")["close"]
    bret_next = bt.pct_change().shift(-1)
    qprev = qq.reindex(pd.to_datetime(btc["datetime"]) - pd.Timedelta(1, unit="D")).to_numpy()
    qprev2 = qq.reindex(pd.to_datetime(btc["datetime"]) - pd.Timedelta(2, unit="D")).to_numpy()
    qcur_prev = np.append(np.nan, qprev[:-1])
    m = ~np.isnan(qprev) & ~np.isnan(qprev2)
    x = qprev[m] / qprev2[m] - 1.0
    y = bret_next.to_numpy()[m]
    ok = ~np.isnan(y)
    beta, tstat = np.polyfit(x[ok], y[ok], 1, cov=True)[0][0], None
    corr = np.corrcoef(x[ok], y[ok])[0, 1]
    n = ok.sum()
    t_beta = beta / (np.std(y[ok] - beta * x[ok], ddof=2)
                     / np.std(x[ok], ddof=1) / np.sqrt(n))
    yrev = None
    print(f"SCREEN (full-history descriptive): QQQ_t -> BTC_(t+1): beta={beta:.4f} "
          f"t={t_beta:.2f} corr={corr:.3f} n={n}")

    rows = []
    for name, lookback, side in (("G1_qq1d_L", 1, 1), ("G1-S_qq1d_S", 1, -1),
                                 ("G2_qq3d_L", 3, 1)):
        sig = btc_signal(qq, lookback)
        s_for_day = sig.reindex(pd.to_datetime(btc["datetime"]) - pd.Timedelta(1, unit="D"))
        pos_full = pd.Series(((s_for_day > 0).astype(float) if side == 1
                              else (s_for_day < 0).astype(float)).to_numpy(),
                             index=btc.index).fillna(0.0)
        sl = strict(btc)
        p = pos_full.iloc[len(btc) - len(sl):].reset_index(drop=True)
        res = simulate2(sl, p, funding_daily=fd)
        st = metrics2(res)
        tag = "PRIMARY" if name.startswith("G1_qq") else ""
        rows.append({"family": "G-leadlag", "name": name, "tag": tag,
                     **{k: st[k] for k in ("cagr", "sharpe", "maxdd", "mar", "pf",
                                           "n_trades", "n_long", "n_short",
                                           "net_long", "net_short", "time_exit_pct",
                                           "t_stat", "per_year")},
                     "bh_cagr": bh_baseline(sl)["cagr"],
                     "bh_mar": bh_baseline(sl)["mar"]})
        print(f"{name} CAGR={st['cagr']:+.1%} Sharpe={st['sharpe']} DD={st['maxdd']:+.0%} "
              f"MAR={st['mar']} PF={st['pf']} n={st['n_trades']} t={st['t_stat']} "
              f"py={st['per_year']} {tag}")
    df = pd.DataFrame(rows)
    df.to_csv(RES / "is_sweep_g.csv", index=False)

    def qualifies(r_):
        yrs = list(r_["per_year"].values())
        return (r_["cagr"] > 0 and r_["n_trades"] >= 8
                and sum(1 for v in yrs if v > 0) >= 2)

    prim = next(r for r in rows if r["tag"] == "PRIMARY")
    if qualifies(prim):
        pick, how = prim, "primary"
    else:
        okr = [r for r in rows if qualifies(r)]
        pick = sorted(okr, key=lambda x: -(x["cagr"] / abs(x["maxdd"])))[0] \
            if okr else None
        how = "best-by-MAR"
    if pick:
        null = random_null2(strict(btc), pick["n_trades"], funding_daily=fd)
        print(f"LOCK-g: {pick['name']} via {how} CAGR={pick['cagr']:+.1%} "
              f"MAR={pick['mar']} bh_mar={pick['bh_mar']} null_is={null}")
        locked = {"letter": "g", "cell": {"name": pick["name"]}, "how": how,
                  **{k: pick[k] for k in ("cagr", "sharpe", "maxdd", "mar", "pf",
                                          "n_trades", "t_stat", "per_year")},
                  "null_is": null}
        with open(RES / "locked_g.json", "w") as f:
            json.dump(locked, f, indent=2, default=str)
    else:
        print("LOCK-g: DEAD (nothing qualifies)")


if __name__ == "__main__":
    main()
