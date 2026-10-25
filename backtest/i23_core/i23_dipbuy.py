"""I23-i: capitulation dip-buy, 4h-downtrend gated, 51-coin universe.
Enter LONG at next 1m open when a coin's own 30-min return <= -3 sigma
(sigma = trailing 6h std of 30-min returns) while its 4h EMA30 < EMA120;
exit when z recovers to >= +0.5 or the 4h trend flips. Costs 1.8bp/side.
Funding excluded (longs in dumps often RECEIVE it - conservative)."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from i23_intraday import DATA, ONE_M, E, S, btc_regime

LEG = 1.8 / 1e4
K_ENT, K_EX = 3.0, 0.5


def run_coin(sym, regime):
    df = pd.read_csv(ONE_M / f"{sym}.csv.gz", parse_dates=["datetime"]).dropna(
        subset=["close"])
    df = df[(df.datetime >= S - pd.Timedelta(40, unit="D")) & (df.datetime <= E)]
    df = df.sort_values("datetime").reset_index(drop=True)
    if len(df) < 500000:
        return None
    o = df["open"].to_numpy(float)
    c = df["close"].to_numpy(float)
    ts = pd.DatetimeIndex(df["datetime"])
    s_c = pd.Series(c, index=ts)
    s4 = s_c.resample("4h").last()
    ef = s4.ewm(span=30, adjust=False).mean()
    es = s4.ewm(span=120, adjust=False).mean()
    dn4 = es.lt(ef).astype(float).reindex(ts, method="ffill").fillna(0).to_numpy()
    ret30 = s_c.pct_change(30).to_numpy()
    sd30 = s_c.pct_change(30).rolling(360, min_periods=120).std().to_numpy()
    z = np.nan_to_num(ret30 / np.where((sd30 == 0) | np.isnan(sd30), np.nan,
                                       sd30), nan=0.0)
    ent = (z <= -K_ENT) & (dn4 > 0)
    exi = (z >= K_EX) | (dn4 == 0)
    raw = np.where(~(dn4 > 0) | exi, 0.0, np.where(ent, 1.0, np.nan))
    pos = pd.Series(raw).ffill().fillna(0).to_numpy()
    q = np.concatenate([[0.0], pos[:-1]])
    qp = np.concatenate([[0.0], q[:-1]])
    A = np.zeros(len(c))
    B = np.zeros(len(c))
    A[1:] = o[1:] / c[:-1] - 1.0
    B[1:] = c[1:] / o[1:] - 1.0
    r = qp * A + q * (1 + A) * B
    r -= LEG * np.abs(q - qp)
    r = pd.Series(r, index=ts)[lambda x: x.index >= S]
    y = {int(k): round(float(v) * 100, 1) for k, v in
         ((1 + r).groupby(r.index.year).prod() - 1).items()}
    dayreg = regime.reindex(r.index.normalize()).fillna("flat").to_numpy()
    rr = {nm: round(float((1 + r[dayreg == nm]).prod() - 1) * 100, 1)
          for nm in ("bull", "bear", "flat")}
    cum = round(float((1 + r).prod() - 1) * 100, 1)
    nd = max(1.0, (ts >= S).sum() / 1440.0)
    td = round(int((pos[1:] != pos[:-1]).sum()) / nd, 2)
    return {"symbol": sym, **{f"y{k}": y.get(k) for k in range(2022, 2027)},
            **rr, "cum%": cum, "tr/day": td, "daily_r": r}


def main():
    regime = btc_regime()
    rows, books = [], {}
    for fp in sorted(ONE_M.glob("*.csv.gz")):
        sym = fp.name[: -len(".csv.gz")]
        try:
            m = run_coin(sym, regime)
        except Exception as e:
            print("ERR", sym, str(e)[:50], flush=True)
            continue
        if m is None:
            continue
        books[sym] = m.pop("daily_r")
        rows.append(m)
        print(sym, m["cum%"], flush=True)
    d = pd.DataFrame(rows)
    d.to_csv(DATA.parents[0] / "results" / "i23" / "dipbuy_cells.csv", index=False)
    wide = pd.DataFrame(books).fillna(0)
    book = wide.mean(axis=1)
    book = book[book.index >= S]
    y = {int(k): round(float(v) * 100, 1) for k, v in
         ((1 + book).groupby(book.index.year).prod() - 1).items()}
    dayreg = regime.reindex(book.index.normalize()).fillna("flat").to_numpy()
    rr = {nm: round(float((1 + book[dayreg == nm]).prod() - 1) * 100, 1)
          for nm in ("bull", "bear", "flat")}
    out = {"book_cum%": round(float((1 + book).prod() - 1) * 100, 1),
           "years": y, "regimes": rr, "n_coins": wide.shape[1]}
    print("\nBOOK:", json.dumps(out))


if __name__ == "__main__":
    main()
