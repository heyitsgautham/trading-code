"""I23-h multicoin outcome sweep: ~297 perps x 5 families x long/short arms.
Costs 3.6 bp RT (1.8 bp/side) + real funding. Outcome-ranked, no t-gating."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from i23_lib import DATA

DAILY = DATA / "cache_crypto_daily"
FUNDW = DATA / "crypto_funding_wide"
RES = DATA.parents[0] / "results" / "i23"

S = pd.Timestamp("2022-01-01")
E = pd.Timestamp("2026-08-22")
LEG = 3.6 / 2 / 1e4


def wilder_rsi(close, w=14):
    d = close.diff()
    au = d.clip(lower=0).ewm(alpha=1 / w, min_periods=w, adjust=False).mean()
    ad = (-d.clip(upper=0)).ewm(alpha=1 / w, min_periods=w, adjust=False).mean()
    return 100 - 100 / (1 + au / ad.replace(0, np.nan))


def signals(o, h, l, c):
    out = {}
    for L in (100, 200):
        sma = c.rolling(L).mean()
        up, dn = (c > sma).astype(float), (c < sma).astype(float)
        out[f"SMA{L}_L"] = up.where(sma.notna(), 0.0)
        out[f"SMA{L}_S"] = -dn.where(sma.notna(), 0.0)
        out[f"SMA{L}_LS"] = np.sign(c - sma).where(sma.notna(), 0.0)
    hi20, lo10 = h.rolling(20).max().shift(1), l.rolling(10).min().shift(1)
    lo20, hi10 = l.rolling(20).min().shift(1), h.rolling(10).max().shift(1)
    dch = pd.Series(np.nan, index=c.index)
    dch[c > hi20] = 1.0
    dch[c < lo10] = 0.0
    out["DON_L"] = dch.ffill().fillna(0.0)
    dcs = pd.Series(np.nan, index=c.index)
    dcs[c < lo20] = -1.0
    dcs[c > hi10] = 0.0
    out["DON_S"] = dcs.ffill().fillna(0.0)
    rsi = wilder_rsi(c)
    out["RSI_L"] = (rsi > 50).astype(float).where(rsi.notna(), 0.0)
    out["RSI_S"] = -(rsi < 50).astype(float).where(rsi.notna(), 0.0)
    wk = c.resample("W-SUN").last().pct_change(4)
    sg = np.sign(wk).shift(1)
    sg.index = wk.index - pd.Timedelta(6, unit="D")
    out["WTSMOM"] = pd.Series(sg.reindex(pd.to_datetime(o.index), method="ffill").fillna(0).to_numpy(), index=o.index)
    mb, tb = c.rolling(20).mean(), c.rolling(20).std()
    lower, upper = mb - 2 * tb, mb + 2 * tb
    revl = pd.Series(np.nan, index=c.index)
    revl[c < lower] = 1.0
    revl[c >= mb] = 0.0
    out["BBREV_L"] = revl.ffill().fillna(0.0)
    revs = pd.Series(np.nan, index=c.index)
    revs[c > upper] = -1.0
    revs[c <= mb] = 0.0
    out["BBREV_S"] = revs.ffill().fillna(0.0)
    return out


def fast_sim(df, pos, fd):
    """Exact next-open-fill accounting, vectorised. Signal at close t is held
    from open t+1: shift pos by one bar BEFORE applying."""
    o = df["open"].to_numpy()
    c = df["close"].to_numpy()
    p = pos.reindex(df["datetime"]).fillna(0.0).to_numpy()
    q = np.concatenate([[0.0], p[:-1]])            # held during day t
    q_prev = np.concatenate([[0.0], q[:-1]])       # held over prior overnight
    A = o[1:] / c[:-1] - 1.0
    B = c[1:] / o[1:] - 1.0
    r = np.zeros(len(c))
    r[1:] = q_prev[1:] * A + q[1:] * (1 + A) * B
    r[1:] -= LEG * np.abs(q[1:] - q_prev[1:])
    f = fd.reindex(pd.to_datetime(df["datetime"])).fillna(0.0).to_numpy()
    r[1:] -= f[1:] * q[1:]
    return pd.Series(r, index=pd.to_datetime(df["datetime"]))[lambda x: x.index >= S]


def main():
    files = sorted(DAILY.glob("perp_1h__*.csv.gz"))
    cells = {}
    meta = []
    for i, fp in enumerate(files):
        sym = fp.name[len("perp_1h__"):-len(".csv.gz")]
        try:
            df = pd.read_csv(fp, parse_dates=["datetime"]).sort_values("datetime")
            df = df[(df.datetime >= S - pd.Timedelta(140, unit="D")) & (df.datetime <= E)]
            df = df.dropna(subset=["close"]).reset_index(drop=True)
        except Exception:
            continue
        if len(df) < 500:
            continue
        df = df[df.datetime >= S - pd.Timedelta(130, unit="D")]
        if len(df) < 450:
            continue
        try:
            fw = pd.read_csv(FUNDW / f"{sym}.csv.gz", parse_dates=["datetime"])
            fd = fw.set_index("datetime")["rate"].groupby(
                fw["datetime"].dt.normalize()).sum()
        except Exception:
            fd = pd.Series(dtype=float)
        o, h, l, c = df.set_index("datetime")["open"], df.set_index("datetime")["high"], \
            df.set_index("datetime")["low"], df.set_index("datetime")["close"]
        sigs = signals(o, h, l, c)
        liq = float(df["quote_volume"].median()) if "quote_volume" in df else 0.0
        meta.append({"symbol": sym, "bars": len(df), "med_qvol_usd": liq,
                     "bh_long": None})
        for name, pos in sigs.items():
            r = fast_sim(df, pos, fd)
            y = {int(k): float(v) for k, v in
                 ((1 + r).groupby(r.index.year).prod() - 1).items()}
            cells.setdefault(name, {})[sym] = {
                "years": y, "cum": float((1 + r).prod() - 1),
                "neg_years": sum(v < 0 for v in y.values()),
                "n_years": len(y),
                "exposure": float((pos.reindex(df["datetime"]).fillna(0) != 0).mean()),
                "fills": int((pos.reindex(df["datetime"]).fillna(0).diff().abs() > 0).sum()),
                "daily_r": r}
        if (i + 1) % 50 == 0:
            print(f"{i+1}/{len(files)} symbols", flush=True)

    rows = []
    for cell, syms in cells.items():
        for sym, m in syms.items():
            rows.append({"cell": cell, "symbol": sym, **{k: v for k, v in m.items()
                                                          if k != "daily_r"},
                         **{f"y{k}": round(v * 100, 1) for k, v in m["years"].items()}})
    pd.DataFrame(rows).to_csv(RES / "multicoin_cells.csv", index=False)

    books = []
    for cell, syms in sorted(cells.items()):
        wide = pd.DataFrame({s: m["daily_r"] for s, m in syms.items()})
        book = wide.mean(axis=1, skipna=True).dropna()
        y = {int(k): round(float(v) * 100, 1) for k, v in
             ((1 + book).groupby(book.index.year).prod() - 1).items()}
        cum = float((1 + book).prod() - 1)
        med_cum = float(np.median([m["cum"] for m in syms.values()]))
        posy = max((sum(v > 0 for v in m["years"].values()), len(syms))
                   for m in [list(syms.values())[0]])  # placeholder replaced below
        frac_pos_symbols = float(np.mean([m["cum"] > 0 for m in syms.values()]))
        books.append({"cell": cell, "n_syms": len(syms),
                      **{f"y{k}": v for k, v in y.items()},
                      "book_cum%": round(cum * 100, 1),
                      "median_sym_cum%": round(med_cum * 100, 1),
                      "frac_syms_pos": round(frac_pos_symbols, 2)})
    bdf = pd.DataFrame(books).sort_values("book_cum%", ascending=False)
    bdf.to_csv(RES / "multicoin_books.csv", index=False)
    pd.DataFrame(meta).to_csv(RES / "multicoin_meta.csv", index=False)
    print("\n=== equal-weight universe books per cell ===")
    print(bdf.to_string(index=False))

    cdf = pd.read_csv(RES / "multicoin_cells.csv")
    cdf["pos_years"] = cdf[[c for c in cdf.columns if c.startswith("y")]].gt(0).sum(axis=1)
    top = cdf.sort_values(["pos_years", "cum"], ascending=[False, False]).head(25)
    cols = ["cell", "symbol", "pos_years", "neg_years", "cum",
            *[f"y{k}" for k in range(2022, 2027)], "exposure"]
    print("\n=== top individual symbol-cells by consistency ===")
    print(top[cols].to_string(index=False))


if __name__ == "__main__":
    main()
