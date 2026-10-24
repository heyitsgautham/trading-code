"""SMC structure-break backtest: constants, Wilder ADX, the regime table,
per-symbol bar prep and structure event extraction.

Moved out of smc_bt.py unchanged; smc_bt re-exports every name."""

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from engine.costs import ROUTES
from engine.data import load_1m, resample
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
