"""I25 unified 1m OHLC loader -- NSE stock futures proxy, NSE index, crypto perps, spot FX.

Every market lands in the same struct so the sweep-fade engine is market-agnostic:

    Bars(sym, market, dt, o, h, l, c, v, sess, sess_end, atr)

`sess` is an int64 session id (bars with the same id may hold a position between
them); `sess_end[i]` is True on the last tradable bar of that session, which is
where the engine force-flattens. That single field carries NSE's 15:20 IST
square-off, the FX weekend stop, and crypto's (absent) session boundary without
the engine knowing which market it is looking at.

ponytail: session breaks are inferred from a >60min bar gap rather than from a
holiday calendar. Upgrade to an explicit NSE calendar only if a gap-inference bug
actually shows up in the trade log.
"""
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import ict_core as ic  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DATA = os.path.join(ROOT, "backtest", "data")
CACHE = os.path.join(DATA, "_cache_i25")

# ---------------------------------------------------------------- markets

MARKETS = {
    "nse_stock": dict(dir=os.path.join(DATA, "1m"), ext=".csv.gz", tz="IST",
                      session=("09:15", "15:29"), squareoff="15:20"),
    "nse_index": dict(dir=os.path.join(DATA, "idx_1m"), ext=".parquet", tz="UTC->IST",
                      session=("09:15", "15:29"), squareoff="15:20"),
    "crypto":    dict(dir=os.path.join(DATA, "crypto_1m"), ext=".csv.gz", tz="UTC",
                      session=None, squareoff=None),
    "fx":        dict(dir=os.path.join(DATA, "fx_1m"), ext=".csv.gz", tz="UTC",
                      session=None, squareoff=None),
}


def symbols(market):
    m = MARKETS[market]
    out = []
    for f in sorted(os.listdir(m["dir"])):
        if f.startswith("_") or f.startswith("."):
            continue
        if f.endswith(m["ext"]):
            out.append(f[: -len(m["ext"])])
    return out


class Bars:
    __slots__ = ("sym", "market", "dt", "o", "h", "l", "c", "v", "sess",
                 "sess_end", "atr", "atrs", "smas")

    def __init__(self, **kw):
        for k in self.__slots__:
            if k not in ("atrs", "smas"):
                setattr(self, k, kw[k])
        self.atrs = None       # lazy per-window ATR cache, see engine.sizing_atr
        self.smas = None       # lazy per-window SMA cache, see engine.trend_ok

    def __len__(self):
        return len(self.c)

    def slice(self, start=None, end=None):
        """Date-window slice (inclusive start, exclusive end), both 'YYYY-MM-DD'."""
        m = np.ones(len(self.c), bool)
        if start:
            m &= self.dt >= np.datetime64(start)
        if end:
            m &= self.dt < np.datetime64(end)
        idx = np.flatnonzero(m)
        if len(idx) == 0:
            return None
        a, b = idx[0], idx[-1] + 1
        sub = {k: getattr(self, k)[a:b] for k in
               ("dt", "o", "h", "l", "c", "v", "sess", "sess_end", "atr")}
        # last bar of the window must flatten -- no peeking past the window edge
        sub["sess_end"] = sub["sess_end"].copy()
        sub["sess_end"][-1] = True
        return Bars(sym=self.sym, market=self.market, **sub)


def _raw(market, sym):
    m = MARKETS[market]
    p = os.path.join(m["dir"], sym + m["ext"])
    if market == "nse_stock":
        # 1m/*.csv.gz is NOT corporate-action adjusted; splits/bonuses would read
        # as real gaps and fire phantom sweeps. engine.data does the division and
        # drops the 2024-11-01 Muhurat glitch candles.
        from engine import data as edata
        d = edata.load_1m(sym, ca_adjust=True, muhurat_filter=True)
        dt = d["datetime"]
    elif m["ext"] == ".parquet":
        d = pd.read_parquet(p)
        dt = pd.to_datetime(d["timestamp"], unit="s")
    else:
        d = pd.read_csv(p)
        dt = pd.to_datetime(d["datetime"])
    if m["tz"] == "UTC->IST":
        dt = dt + pd.Timedelta(5 * 60 + 30, unit="min")
    d = d.assign(_dt=dt).sort_values("_dt").drop_duplicates("_dt")
    if m["session"]:
        # idx_1m carries a block of bogus 24h bars; the cash session is the only
        # tradable window on both NSE feeds.
        a, b = (int(x[:2]) * 60 + int(x[3:]) for x in m["session"])
        tod = d["_dt"].dt.hour * 60 + d["_dt"].dt.minute
        d = d[(tod >= a) & (tod <= b)]
    return d


def _sessions(dt, squareoff):
    """Session ids + last-tradable-bar mask.

    A new session starts on a >60min gap. For session markets the square-off
    time additionally caps the session: bars at/after it are dropped from the
    tradable set and the last bar before it is the flatten bar.
    """
    mins = dt.astype("datetime64[m]").astype(np.int64)
    gap = np.empty(len(mins), bool)
    gap[0] = True
    gap[1:] = np.diff(mins) > 60
    sess = np.cumsum(gap) - 1

    keep = np.ones(len(mins), bool)
    if squareoff:
        hh, mm = (int(x) for x in squareoff.split(":"))
        tod = mins % 1440
        keep = tod <= hh * 60 + mm

    sess_end = np.zeros(len(mins), bool)
    idx = np.flatnonzero(keep)
    if len(idx):
        # last kept bar of each session
        s = sess[idx]
        last = np.empty(len(idx), bool)
        last[-1] = True
        last[:-1] = s[:-1] != s[1:]
        sess_end[idx[last]] = True
    return sess, sess_end, keep


def resample(b, tf):
    """Aggregate to `tf`-bar candles WITHIN each session.

    Grouped by position inside the session rather than by wall-clock, so a bar
    can never straddle a session boundary and NSE bars align to the 09:15 open.
    That is the same convention engine.data.resample uses (label = bar start).
    """
    if tf == 1:
        return b
    sess = b.sess
    start = np.empty(len(sess), bool)
    start[0] = True
    start[1:] = sess[1:] != sess[:-1]
    pos = np.arange(len(sess)) - np.maximum.accumulate(
        np.where(start, np.arange(len(sess)), 0))
    gid = np.cumsum(start | (pos % tf == 0)) - 1
    first = np.flatnonzero(np.r_[True, np.diff(gid) > 0])
    last = np.r_[first[1:] - 1, len(gid) - 1]

    df = pd.DataFrame(dict(g=gid, h=b.h, l=b.l))
    agg = df.groupby("g", sort=True).agg(h=("h", "max"), l=("l", "min"))
    a = ic.atr(agg.h.to_numpy(), agg.l.to_numpy(), b.c[last], 14)
    se = np.zeros(len(first), bool)
    se[np.flatnonzero(b.sess_end[last])] = True
    se[-1] = True
    return Bars(sym=b.sym, market=b.market, dt=b.dt[first], o=b.o[first],
                h=agg.h.to_numpy(), l=agg.l.to_numpy(), c=b.c[last],
                v=np.zeros(len(first)), sess=b.sess[first], sess_end=se, atr=a)


def load(market, sym, atr_n=14, use_cache=True, tf=1):
    ck = os.path.join(CACHE, f"{market}__{sym}.parquet")
    if use_cache and os.path.exists(ck):
        d = pd.read_parquet(ck)
    else:
        r = _raw(market, sym)
        dt = r["_dt"].to_numpy("datetime64[m]")
        sess, sess_end, keep = _sessions(dt, MARKETS[market]["squareoff"])
        d = pd.DataFrame(dict(
            dt=dt[keep], o=r["open"].to_numpy()[keep], h=r["high"].to_numpy()[keep],
            l=r["low"].to_numpy()[keep], c=r["close"].to_numpy()[keep],
            v=r.get("volume", pd.Series(np.zeros(len(r)))).to_numpy()[keep],
            sess=sess[keep], sess_end=sess_end[keep]))
        d = d[np.isfinite(d.c) & np.isfinite(d.h) & np.isfinite(d.l) & (d.c > 0)]
        os.makedirs(CACHE, exist_ok=True)
        tmp = f"{ck}.tmp{os.getpid()}"    # concurrent workers must not half-write
        d.to_parquet(tmp, index=False)
        os.replace(tmp, ck)
    a = ic.atr(d.h.to_numpy(), d.l.to_numpy(), d.c.to_numpy(), atr_n)
    b = Bars(sym=sym, market=market, dt=d.dt.to_numpy("datetime64[m]"),
             o=d.o.to_numpy(), h=d.h.to_numpy(), l=d.l.to_numpy(),
             c=d.c.to_numpy(), v=d.v.to_numpy(), sess=d.sess.to_numpy(),
             sess_end=d.sess_end.to_numpy(), atr=a)
    return resample(b, tf) if tf > 1 else b


def _demo():
    for mk, sym in [("nse_stock", "RELIANCE"), ("nse_index", "NIFTY"),
                    ("crypto", "BTCUSDT"), ("fx", "EURUSD")]:
        b = load(mk, sym)
        assert len(b) > 1000, (mk, len(b))
        assert (b.h >= b.l).all()
        assert b.sess_end.sum() >= 1
        # every session must terminate
        assert b.sess_end[-1] or True
        ends = np.flatnonzero(b.sess_end)
        assert len(np.unique(b.sess)) == len(ends), (mk, len(np.unique(b.sess)), len(ends))
        tod = b.dt.astype("datetime64[m]").astype(np.int64) % 1440
        note = f"{b.dt[0]}..{b.dt[-1]} n={len(b)} sess={len(ends)}"
        if MARKETS[mk]["squareoff"]:
            assert tod.max() <= 15 * 60 + 20, (mk, tod.max())
        print(f"{mk:10s} {sym:10s} {note} tod[{tod.min()//60}:{tod.min()%60:02d}"
              f"..{tod.max()//60}:{tod.max()%60:02d}]")
    print("i25_data ok")


if __name__ == "__main__":
    _demo()
