"""I23-i: 1-minute intraday families, 4h-trend gated, long AND short arms.
51 coins with 1m data. Costs 1.8bp/side + funding at settlements. Outcome
tables: per-year and per-regime (bull/bear/flat via BTC daily SMA100)."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from i23_lib import DATA

ONE_M = DATA / "crypto_1m"
RES = DATA.parents[0] / "results" / "i23"
S = pd.Timestamp("2022-01-01")
E = pd.Timestamp("2026-08-18")
LEG = 1.8 / 1e4


def btc_regime():
    d = pd.read_csv(DATA / "crypto_daily_majors" / "BTCUSDT.csv.gz",
                    parse_dates=["datetime"]).set_index("datetime")["close"]
    d = d[d.index <= E]
    sma = d.rolling(100).mean()
    slope = sma.diff(10)
    reg = pd.Series("flat", index=d.index)
    reg[(d > sma) & (slope > 0)] = "bull"
    reg[(d < sma) & (slope < 0)] = "bear"
    return reg.dropna()


def load_coin(sym):
    df = pd.read_csv(ONE_M / f"{sym}.csv.gz", parse_dates=["datetime"])
    df = df.dropna(subset=["close"])
    df = df[(df.datetime >= S - pd.Timedelta(40, unit="D")) & (df.datetime <= E)]
    return df.sort_values("datetime").reset_index(drop=True)


def wilder_rsi(c, w=14):
    d = np.diff(c, prepend=c[0])
    au = pd.Series(np.clip(d, 0, None)).ewm(alpha=1 / w, min_periods=w,
                                            adjust=False).mean().to_numpy()
    ad = pd.Series(np.clip(-d, 0, None)).ewm(alpha=1 / w, min_periods=w,
                                             adjust=False).mean().to_numpy()
    rs = au / np.where(ad == 0, np.nan, ad)
    return 100 - 100 / (1 + rs)


def state_positions(ent, exi, allow):
    raw = np.where(~allow | exi, 0.0, np.where(ent, 1.0, np.nan))
    return pd.Series(raw).ffill().fillna(0.0).to_numpy()


def make_cells(o, h, l, c, v, ts):
    s_c = pd.Series(c, index=ts)
    s4 = s_c.resample("4h").last()
    ef = s4.ewm(span=30, adjust=False).mean()
    es = s4.ewm(span=120, adjust=False).mean()
    up4 = ef.gt(es).astype(float).reindex(ts, method="ffill").fillna(0).to_numpy()
    dn4 = es.lt(ef).astype(float).reindex(ts, method="ffill").fillna(0).to_numpy()

    rsi = wilder_rsi(c)
    x_up = np.zeros(len(c), bool)
    x_dn = np.zeros(len(c), bool)
    x_up[1:] = (rsi[:-1] < 30) & (rsi[1:] >= 30)
    x_dn[1:] = (rsi[:-1] > 70) & (rsi[1:] <= 70)

    ret30 = s_c.pct_change(30).to_numpy()
    sd30 = s_c.pct_change(30).rolling(360, min_periods=120).std().to_numpy()
    z = ret30 / np.where((sd30 == 0) | np.isnan(sd30), np.nan, sd30)
    z = np.nan_to_num(z, nan=0.0)

    tp = (h + l + c) / 3.0
    day = ts.normalize()
    cv = pd.Series(v, index=ts).groupby(day).cumsum()
    ctp = pd.Series(tp * v, index=ts).groupby(day).cumsum()
    vwap = (ctp / cv.replace(0, np.nan)).reindex(ts).to_numpy()
    sd1 = s_c.rolling(360, min_periods=120).std().to_numpy()

    cells = {}
    cells["A_pullback_L"] = state_positions(x_up & (up4 > 0),
                                            (rsi > 65) | (up4 == 0), up4 > 0)
    cells["A_pullback_S"] = state_positions(x_dn & (dn4 > 0),
                                            (rsi < 35) | (dn4 == 0), dn4 > 0)
    cells["B_impulse_L"] = state_positions((z > 2.5) & (up4 > 0),
                                           (z < -1.0) | (up4 == 0), up4 > 0)
    cells["B_impulse_S"] = state_positions((z < -2.5) & (dn4 > 0),
                                           (z > 1.0) | (dn4 == 0), dn4 > 0)
    below = c < vwap - 2.0 * np.nan_to_num(sd1)
    above = c > vwap + 2.0 * np.nan_to_num(sd1)
    cells["C_vwaprev_L"] = state_positions(below & (up4 > 0),
                                           (c >= vwap) | (up4 == 0), up4 > 0)
    cells["C_vwaprev_S"] = state_positions(above & (dn4 > 0),
                                           (c <= vwap) | (dn4 == 0), dn4 > 0)
    return cells


def fast_sim(o, c, pos, fd, ts):
    q = np.concatenate([[0.0], pos[:-1]])
    q_prev = np.concatenate([[0.0], q[:-1]])
    A = np.zeros(len(c))
    B = np.zeros(len(c))
    A[1:] = o[1:] / c[:-1] - 1.0
    B[1:] = c[1:] / o[1:] - 1.0
    r = q_prev * A + q * (1 + A) * B
    r -= LEG * np.abs(q - q_prev)
    if fd is not None:
        f = fd.reindex(ts).fillna(0.0).to_numpy()
        r -= f * q
    return pd.Series(r, index=ts)[lambda x: x.index >= S]


def outcome_tables(r, regime):
    r = r[r.index >= S]
    y = {int(k): round(float(v) * 100, 1) for k, v in
         ((1 + r).groupby(r.index.year).prod() - 1).items()}
    dayreg = regime.reindex(r.index.normalize()).fillna("flat").to_numpy()
    rr = {nm: (round(float((1 + r[dayreg == nm]).prod() - 1) * 100, 1)
               if (dayreg == nm).any() else None)
          for nm in ("bull", "bear", "flat")}
    return y, rr, round(float((1 + r).prod() - 1) * 100, 1)


def main():
    regime = btc_regime()
    files = sorted(ONE_M.glob("*.csv.gz"))
    print(f"{len(files)} coins with 1m data", flush=True)
    books = {}
    rows = []
    for fp in files:
        sym = fp.name[:-len(".csv.gz")]
        try:
            df = load_coin(sym)
            if len(df) < 500000:
                print(f"skip {sym}: {len(df)} bars", flush=True)
                continue
            o = df["open"].to_numpy(float)
            h = df["high"].to_numpy(float)
            l = df["low"].to_numpy(float)
            c = df["close"].to_numpy(float)
            v = df["volume"].to_numpy(float)
            ts = pd.DatetimeIndex(df["datetime"])
            try:
                fw = pd.read_csv(DATA / "crypto_funding_wide" / f"{sym}.csv.gz",
                                 parse_dates=["datetime"])
                fd = fw.set_index("datetime")["rate"]
            except Exception:
                fd = None
            cells = make_cells(o, h, l, c, v, ts)
            ndays = max(1.0, (ts >= S).sum() / 1440.0)
            for nm, pos in cells.items():
                r = fast_sim(o, c, pos, fd, ts)
                y, rr, cum = outcome_tables(r, regime)
                flips = int((pos[1:] != pos[:-1]).sum())
                rows.append({"cell": nm, "symbol": sym,
                             **{f"y{k}": y.get(k) for k in range(2022, 2027)},
                             **rr, "cum%": round(cum, 1),
                             "tr/day": round(flips / ndays, 2)})
                books.setdefault(nm, []).append(r)
            print(f"{sym} done ({len(df)} bars)", flush=True)
        except Exception as e:
            print(f"{sym} ERR {type(e).__name__} {str(e)[:60]}", flush=True)
    sdf = pd.DataFrame(rows)
    sdf.to_csv(RES / "intraday_cells.csv", index=False)
    brows = []
    for cell, rs in sorted(books.items()):
        wide = pd.DataFrame({i: s for i, s in enumerate(rs)}).fillna(0)
        book = wide.mean(axis=1)
        book = book[book.index >= S]
        y, rr, cum = outcome_tables(book, regime)
        brows.append({"cell": cell, **{f"y{k}": y.get(k) for k in range(2022, 2027)},
                      **rr, "book_cum%": cum})
    bdf = pd.DataFrame(brows)
    bdf.to_csv(RES / "intraday_books.csv", index=False)
    pd.set_option("display.width", 250)
    print("\n=== equal-weight coin books ===")
    print(bdf.to_string(index=False))


if __name__ == "__main__":
    main()
