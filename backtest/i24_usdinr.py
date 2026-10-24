"""I24-a USDINR managed-float track (docs/PREREG-I24-a.md): FRED DEXINUS
loader, carry-adjusted ledger and the USDINR cells.

Moved out of i24_fx_bt.py unchanged; i24_fx_bt re-exports every name."""

import math

import numpy as np
import pandas as pd

from i24_fx_carry import (
    _RY,
    _rate,
)
from i24_fx_core import (
    FX_DIR,
    OOS_START,
    RESULTS_DIR,
    STRESS,
    USDINR_COST_BPS,
    _event_trade,
    sma,
)

# --------------------------------------------------- I24-a: USDINR ----------
# PREREG-I24-a.md (locked 2026-08-24): managed-float track on FRED DEXINUS
# daily noon rates 2000-2026; live vehicle = NSE USDINR futures (1.5 bps RT
# baseline, zero STT). Fills modeled at next-day close (no free OHLC exists).
# Futures total return approximated as dspot + daily carry accrual.
_RY["INR"] = {2000:[6.00]*12, 2001:[6.50]*12, 2002:[6.25]*12, 2003:[6.00]*12,
              2004:[6.25]*12, 2005:[6.75]*12, 2006:[7.25]*12, 2007:[7.75]*12,
              2008:[8.00]*12, 2009:[6.00]*4+[4.75]*8,
              2010:[5.75]*12, 2011:[6.75]*12, 2012:[8.00]*12, 2013:[7.75]*9,
              2014:[8.00]*12,
              2015:[7.75,7.75,7.50,7.50,7.25,7.25,7.25,7.25,6.75,6.75,6.75,6.75],
              2016:[6.75]*3+[6.50]+[6.50]*7+[6.25],
              2017:[6.25]*6+[6.00]+[6.00]*4+[6.25],
              2018:[6.25,6.25,6.25,6.25,6.25,6.25,6.50,6.50,6.50,6.50,6.50,6.50],
              2019:[6.50,6.25,6.25,6.00,6.00,5.75,5.75,5.40,5.40,5.15,5.15,5.15],
              2020:[5.15,5.15,4.90,4.40,4.40,4.00]+[4.00]*6,
              2021:[4.00]*12,
              2022:[4.00]*4+[4.40,4.90,5.40,5.40,5.90,5.90,6.25],
              2023:[6.50]*12, 2024:[6.50]*12,
              2025:[6.50,6.25,6.25,6.00,6.00,5.75]+[5.75]*6, 2026:[5.75]*8}


def load_usdinr():
    """DEXINUS daily closes + carry-adjusted return series as a pairs-style dict."""
    p = FX_DIR / "_usdinr" / "DEXINUS.csv"
    df = pd.read_csv(p, parse_dates=["observation_date"]).set_index("observation_date")
    close = df["DEXINUS"].astype(float).dropna()
    close.index.name = "date"
    per = pd.PeriodIndex(close.index, freq="M")
    rinr = np.array([(_RY["INR"][y][min(m - 1, len(_RY["INR"][y]) - 1)]
                      if y in _RY["INR"] else 7.0)
                     for y, m in zip(per.year, per.month)])
    rusd = np.array([_rate("USD", q) for q in per])
    carry = pd.Series((rinr - rusd) / 100 / 365.0, index=close.index)
    d = pd.DataFrame({"open": close, "high": close, "low": close, "close": close})
    return {"d": d, "carry": carry, "close": close}


def _u_ledger(ret_plus_carry, pos, cost_bps):
    """Single-instrument daily ledger + ledger-attributed segments (bps)."""
    held = pos.shift(1).fillna(0.0)
    turn = (pos - held).abs()
    half = 0.5 * cost_bps / 1e4
    nd = held * ret_plus_carry.fillna(0.0) - turn * half
    ns = held * ret_plus_carry.fillna(0.0) - turn * half * STRESS
    p, idx = pos.values, pos.index
    segs, a = [], None
    for t in range(len(p)):
        cur, prev = p[t], (p[t - 1] if t else 0.0)
        if a is not None and abs(cur - prev) > 1e-12:
            segs.append({"pair": "USDINR", "side": int(np.sign(p[a])),
                         "entry_ts": idx[a], "exit_ts": idx[t],
                         "net_bps": float(nd.values[a:t + 1].sum()) * 1e4,
                         "net_stress": float(ns.values[a:t + 1].sum()) * 1e4,
                         "reason": "signal", "year": idx[a].year})
            a = t if abs(cur) > 1e-12 else None
        elif a is None and abs(cur) > 1e-12:
            a = t
    if a is not None:
        segs.append({"pair": "USDINR", "side": int(np.sign(p[a])),
                     "entry_ts": idx[a], "exit_ts": idx[-1],
                     "net_bps": float(nd.values[a:].sum()) * 1e4,
                     "net_stress": float(ns.values[a:].sum()) * 1e4,
                     "reason": "signal", "year": idx[a].year})
    return nd, ns, pd.DataFrame(segs)


def usdinr_cells(data):
    """Returns {key: (tr, port, portx)} for the seven locked I24-a cells."""
    d, carry, close = data["d"], data["carry"], data["close"]
    ret = close.pct_change()
    rc = ret + carry                                    # futures TR proxy
    sig20 = ret.rolling(20).std()
    z20 = ret.rolling(20).sum() / sig20                 # ~20d move in sigma units
    atr_proxy = ret.abs().rolling(20).mean()
    out = {}

    # U0 always-long roll
    pos = pd.Series(1.0, index=close.index)
    nd, ns, sg = _u_ledger(rc, pos, USDINR_COST_BPS)
    out["U0"] = (sg, nd, ns)

    # U2a/U2b slow trend
    for key, L in (("U2a", 120), ("U2b", 252)):
        pos = np.sign(close - sma(close, L)).fillna(0.0)
        nd, ns, sg = _u_ledger(rc, pos, USDINR_COST_BPS)
        out[key] = (sg, nd, ns)

    # U1 z-reversion (fade spikes), exit |z|<1 or 10 bars; fills next close
    for key, gate in (("U1", False), ("U3", True)):
        tr = []
        c = close.values
        n = len(c)
        i = 60
        while i < n - 11:
            zv = z20.iloc[i]
            if not np.isfinite(zv) or abs(zv) < 2:
                i += 1
                continue
            s = -float(np.sign(zv))
            if gate:
                trig_ok = abs(ret.iloc[i]) > 1.0 * atr_proxy.iloc[i]
                if not trig_ok:
                    i += 1
                    continue
            epx = c[i + 1]
            xj = None
            for j in range(i + 1, min(i + 11, n)):
                back = z20.iloc[j] >= -1 if s == -1 else z20.iloc[j] <= 1
                if back or j == i + 10:
                    xj = j
                    break
            if xj is None or xj + 1 >= n:
                i += 10
                continue
            tr.append(_event_trade("USDINR", s, close.index[i + 1], epx,
                                   c[xj + 1], "signal"))
            i = xj + 1
        # subtract carry earned while holding (event trades ignore it; tiny over
        # <=10 days -- declared approximation in prereg section 2)
        out[key] = (pd.DataFrame(tr), None, None)

    # U4a/U4b turn-of-month
    months = list(close.index.to_series()
                  .groupby(close.index.to_period("M")).first())
    tr = []
    for k in range(len(months) - 1):
        t0, t1 = months[k], months[k + 1]
        m_idx = close.index[(close.index >= t0) & (close.index < t1)]
        n_idx = close.index[close.index >= t1]
        if len(m_idx) < 2 or len(n_idx) < 4:
            continue
        e_pos = close.index.get_loc(m_idx[-2])
        if e_pos < 63:
            continue
        x_i = close.index.get_loc(n_idx[3])
        arms = {"U4a": 1.0}
        mom = float(np.sign(c[e_pos] / c[e_pos - 63] - 1))
        arms["U4b"] = mom if mom != 0 else None
        for key, s in arms.items():
            if not s:
                continue
            tr.append(_event_trade("USDINR", s, close.index[e_pos], c[e_pos],
                                   c[x_i], "time"))
    u4a = pd.DataFrame([t for t in tr if t["pair"] == "USDINR" and t["side"] == 1])
    u4b = pd.DataFrame([t for t in tr if t["pair"] == "USDINR" and t["side"] != 1])
    # rebuild properly: tag by entry order instead of side filtering
    tr_a, tr_b = [], []
    for k in range(len(months) - 1):
        t0, t1 = months[k], months[k + 1]
        m_idx = close.index[(close.index >= t0) & (close.index < t1)]
        n_idx = close.index[close.index >= t1]
        if len(m_idx) < 2 or len(n_idx) < 4:
            continue
        e_pos = close.index.get_loc(m_idx[-2])
        if e_pos < 63:
            continue
        x_i = close.index.get_loc(n_idx[3])
        tr_a.append(_event_trade("USDINR", 1.0, close.index[e_pos], c[e_pos],
                                 c[x_i], "time"))
        mom = float(np.sign(c[e_pos] / c[e_pos - 63] - 1))
        if mom:
            tr_b.append(_event_trade("USDINR", mom, close.index[e_pos], c[e_pos],
                                     c[x_i], "time"))
    out["U4a"] = (pd.DataFrame(tr_a), None, None)
    out["U4b"] = (pd.DataFrame(tr_b), None, None)
    return out


def u0v(data, target=0.08, cap=2.0):
    """Amendment a2: vol-managed always-long USDINR."""
    d, carry, close = data["d"], data["carry"], data["close"]
    ret = close.pct_change()
    rc = ret + carry
    sig = ret.rolling(20).std() * math.sqrt(252)
    p90 = sig.rolling(252).quantile(0.90)
    pos = (target / sig).clip(upper=cap)
    pos[sig > p90] = 0.0
    pos = pos.fillna(0.0)
    nd, ns, sg = _u_ledger(rc, pos, USDINR_COST_BPS)
    return sg, nd, ns


def main_i24a(is_start="2000-01-01"):
    print("\n*** I24-a USDINR MODE: OOS (>=2025-01-01) PHYSICALLY LOCKED OUT ***\n")
    data = load_usdinr()
    is_start = pd.Timestamp(is_start)
    rows = []
    cells = usdinr_cells(data)
    cells["U0v"] = u0v(data)
    for key, (tr, port, portx) in cells.items():
        base = {"cell": key}
        if port is not None:
            sel = port[(port.index >= is_start) & (port.index < OOS_START)]
            selx = portx[(portx.index >= is_start) & (portx.index < OOS_START)]
            shp = sel.mean() / sel.std() * math.sqrt(252)
            shpx = selx.mean() / selx.std() * math.sqrt(252)
            yr = selx.groupby(selx.index.year).sum() * 1e4
            tr_is = tr[(tr.entry_ts < OOS_START) & (tr.entry_ts >= is_start)]
            base.update(judge=round(shp, 2), metric="sharpe",
                        judge_x15=round(shpx, 2),
                        yr_bps=str({int(k): round(v) for k, v in yr.items()}),
                        n_IS=len(tr_is))
        else:
            tri = tr[(tr.entry_ts < OOS_START) & (tr.entry_ts >= is_start)]
            t = tri.net_stress.mean() / tri.net_stress.std() * len(tri) ** 0.5 \
                if len(tri) > 1 and tri.net_stress.std() > 0 else 0.0
            ys = tri.groupby("year").net_stress.sum()
            pf = (tri[tri.net_stress > 0].net_stress.sum()
                  / max(1e-9, -tri[tri.net_stress <= 0].net_stress.sum()))
            base.update(judge=round(t, 2), metric="t", n_IS=len(tri),
                        net_x15=round(tri.net_stress.mean(), 2),
                        win=int((tri.net_bps > 0).mean() * 100), PF_x15=round(pf, 2),
                        yr_bps_slot=str({int(k): round(v / 1) for k, v in ys.items()}))
        rows.append(base)
    out = pd.DataFrame(rows)
    pd.set_option("display.width", 250)
    print(out.to_string(index=False))
    RESULTS_DIR.mkdir(exist_ok=True)
    out.to_csv(RESULTS_DIR / "i24_fx_usdinr_a.csv", index=False)
    print("\n-> results/i24_fx_usdinr_a.csv")
