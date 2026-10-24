"""I21 stock-futures event study: per-symbol bracket and chandelier walks,
costing, Newey-West t-stats and the gated stats block.

Moved out of i21_bt.py unchanged; i21_bt re-exports every name.
See docs/PREREG-I21.md."""

import math
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import i6_costs as ic  # noqa: E402
from engine.costs import futures_rt  # noqa: E402
from engine.data import load_1m  # noqa: E402
from i21_signals import (
    BASE_BP,
    FUT,
    IS_YEARS,
    MAX_HOLD_BRACKET,
    MAXRANK,
    NOTIONAL,
    SESSION_END,
    SESSION_START,
    SLIP,
    _wilder_atr,
    ex_key,
)


# ========================================================== simulation ======
class SymData:
    """Per-symbol minute arrays + daily structures for the exit walks."""

    def __init__(self, sym, grp):
        m1 = load_1m(sym, ca_adjust=True, muhurat_filter=True, cache=True)
        tod = m1["datetime"].dt.time.astype(str)
        m1 = m1[(tod >= SESSION_START) & (tod <= SESSION_END)].reset_index(drop=True)
        self.sym = sym
        self.o = m1["open"].to_numpy(float)
        self.h = m1["high"].to_numpy(float)
        self.l = m1["low"].to_numpy(float)
        self.c = m1["close"].to_numpy(float)
        self.ts = m1["datetime"].astype(str).to_numpy()
        days = m1["datetime"].dt.normalize().to_numpy()
        uniq, first = np.unique(days, return_index=True)
        self.day_first = first
        self.day_last = np.concatenate([first[1:] - 1, [len(days) - 1]])
        self.dates = pd.DatetimeIndex(uniq)
        self.n_days = len(self.dates)
        g = grp.set_index("date").reindex(self.dates)
        assert g["o"].notna().all(), f"{sym}: daily/minute session mismatch"
        self.dh = g["h"].to_numpy(float)
        self.dl = g["l"].to_numpy(float)
        self.dc = g["c"].to_numpy(float)
        self.atr = _wilder_atr(g["h"].to_numpy(float), self.dl, self.dc, 14)

    def day_of_bar(self, xb):
        return int(np.searchsorted(self.day_first, xb, side="right")) - 1


def _walk_bracket(sd, jday, direc, sl, tp, cap):
    """Days jday..jday+cap against fixed levels on 1m bars. Stop-first-if-both
    INCLUDING same-bar ties; gaps beyond the level fill at that bar's open.
    Returns (exit_day, exit_bar, raw_px, reason); EOD timeout -> that day's
    last-minute close."""
    end_day = min(jday + cap, sd.n_days - 1)
    for k in range(jday, end_day + 1):
        a, b = sd.day_first[k], sd.day_last[k]
        so, sh, sl_ = sd.o[a:b + 1], sd.h[a:b + 1], sd.l[a:b + 1]
        if direc == 1:
            stop = (so <= sl) | (sl_ <= sl)
            tgt = ((so >= tp) | (sh >= tp)) if tp is not None else stop
        else:
            stop = (so >= sl) | (sh >= sl)
            tgt = ((so <= tp) | (sl_ <= tp)) if tp is not None else stop
        tgt = tgt & ~stop                       # stop-first on ties
        if stop.any():
            i = int(np.argmax(stop))
            gap = (so[i] <= sl) if direc == 1 else (so[i] >= sl)
            return k, a + i, (so[i] if gap else sl), "sl"
        if tgt.any():
            i = int(np.argmax(tgt))
            gap = (so[i] >= tp) if direc == 1 else (so[i] <= tp)
            return k, a + i, (so[i] if gap else tp), "tp"
    xb = sd.day_first[end_day]
    return end_day, xb, sd.c[sd.day_last[end_day]], "eod"


def _walk_chandelier(sd, jday, direc, cap):
    """Chandelier 3xATR14d off running high (long) / running low (short),
    completed-session data only: during day jday+k the level uses extremes
    through jday+k-1 and yesterday's completed ATR; ratchets monotonically;
    entry day anchors on the entry print with atr[jday-1]. NaN-ATR early
    history leaves the trail INACTIVE (never lookahead)."""
    atr = sd.atr
    lvl = hh = None
    end_day = min(jday + cap, sd.n_days - 1)
    for k in range(jday, end_day + 1):
        a, b = sd.day_first[k], sd.day_last[k]
        if k == jday:
            hh = sd.o[a]
            ay = atr[max(k - 1, 0)]
            lvl = hh - 3 * ay if direc == 1 else hh + 3 * ay
        elif direc == 1:
            hh = max(hh, float(np.nanmax(sd.dh[jday:k])))
            cand = hh - 3 * atr[k - 1]
            lvl = max(lvl, cand) if cand == cand else lvl
        else:
            hh = min(hh, float(np.nanmin(sd.dl[jday:k])))
            cand = hh + 3 * atr[k - 1]
            lvl = min(lvl, cand) if cand == cand else lvl
        if lvl != lvl:
            continue
        so, sh, sl_ = sd.o[a:b + 1], sd.h[a:b + 1], sd.l[a:b + 1]
        hit = (sl_ <= lvl) if direc == 1 else (sh >= lvl)
        if hit.any():
            i = int(np.argmax(hit))
            gap = (so[i] <= lvl) if direc == 1 else (so[i] >= lvl)
            return k, a + i, (so[i] if gap else lvl), "trail"
    return end_day, sd.day_first[end_day], sd.c[sd.day_last[end_day]], "eod"


def run_stream(sd, sig_rows, exit_spec, direc):
    """ONE (signal-config, exit) stream for this symbol. Entries at the next
    traded session's first-bar open; one concurrent position per symbol.
    Raw trade tuples: (sym, dir, entry_time, exit_time, entry, exit, reason,
    gross0_bps, hold_days) — flat 3bp slip baked into entry/exit."""
    trades = []
    ek = ex_key(exit_spec)
    busy_until = -1                            # last exit DAY index
    for sig_row in sig_rows:
        jday = sig_row + 1
        if jday >= sd.n_days or jday <= busy_until:
            continue
        # SELF-CHECK (c): entry strictly after the signal date
        assert sd.dates[jday] > sd.dates[sig_row]
        raw_e = sd.o[sd.day_first[jday]]
        if exit_spec == "o1":
            if jday + 1 >= sd.n_days:
                continue
            xday, xb = jday + 1, sd.day_first[jday + 1]
            raw_x, reason = sd.o[xb], "o1"
        elif exit_spec == "o3":
            if jday + 3 >= sd.n_days:
                continue
            xday, xb = jday + 3, sd.day_first[jday + 3]
            raw_x, reason = sd.o[xb], "o3"
        elif exit_spec[0] == "hold":
            H = exit_spec[1]
            if jday + H >= sd.n_days:
                continue
            xday, xb = jday + H, sd.day_first[jday + H]
            raw_x, reason = sd.o[xb], f"h{H}"
        elif exit_spec[0] == "brk":
            _, slp, tpp, cap = exit_spec
            sl = raw_e * (1 - direc * slp / 100.0)
            tp = raw_e * (1 + direc * tpp / 100.0)
            xday, xb, raw_x, reason = _walk_bracket(sd, jday, direc, sl, tp, cap)
        elif exit_spec == "chl":
            xday, xb, raw_x, reason = _walk_chandelier(sd, jday, direc,
                                                       MAX_HOLD_BRACKET)
        else:
            raise ValueError(exit_spec)
        entry = raw_e * (1 + SLIP)
        exit_px = raw_x * (1 - SLIP)
        qty = NOTIONAL / entry
        gross = direc * (exit_px - entry) * qty
        gross0 = round(direc * (raw_x - raw_e) / raw_e * 1e4, 3)
        costs = FUT(entry * qty, exit_px * qty)     # reprice() expects these
        trades.append((sd.sym, direc, str(sd.ts[sd.day_first[jday]]),
                       str(sd.ts[xb]), entry, exit_px, reason,
                       gross0, xday - jday, gross, costs))
        busy_until = xday
    return trades


# ============================================================ costing =======
def price_trades(raw_trades):
    """House pipeline: back out the flat 3bp, apply PIT-160 + tiered slip via
    i6_costs.reprice, re-cost from scratch with futures_rt @ Rs1L notional
    (the vehicle_bt.priced method proven against the registry numbers)."""
    pit = ic.pit_ranks()
    dicts = [dict(sym=t[0], dir=t[1], entry_time=t[2], exit_time=t[3],
                  entry=t[4], exit=t[5], reason=t[6], gross0_bps=t[7],
                  hold_days=t[8], gross=t[9], costs=t[10])
             for t in raw_trades]
    repriced, dropped = ic.reprice(dicts, pit, base_bp=BASE_BP,
                                   max_rank=MAXRANK, tiers=ic.TIERS)
    out = []
    for t in repriced:
        qty, d = NOTIONAL / t["entry"], t["dir"]
        bv, sv = ((t["entry"] * qty, t["exit"] * qty) if d > 0
                  else (t["exit"] * qty, t["entry"] * qty))
        net_bps = (d * (t["exit"] - t["entry"]) * qty - futures_rt(bv, sv)) \
            / NOTIONAL * 1e4
        out.append(dict(sym=t["sym"], dir=d, entry_time=t["entry_time"],
                        exit_time=t["exit_time"], reason=t["reason"],
                        net_bps=net_bps, gross0_bps=t["gross0_bps"],
                        hold_days=t["hold_days"], slip_bp=t.get("slip_bp")))
    return out, dropped


# ============================================================== stats =======
def newey_west_t(series, lag):
    """HAC (Bartlett kernel) t of the mean — i7_robustness port."""
    x = np.asarray(series, float)
    n = len(x)
    if n < 3:
        return None
    e = x - x.mean()
    lrv = float(np.dot(e, e)) / n
    for j in range(1, min(lag, n - 1) + 1):
        w = 1.0 - j / (lag + 1)
        lrv += 2 * w * float(np.dot(e[j:], e[:-j])) / n
    var = lrv / n
    return round(x.mean() / math.sqrt(var), 2) if var > 0 else None


def stats(rows, nw_lag=None, years=IS_YEARS, gates=True):
    if not rows:
        return dict(n=0)
    nb = np.array([r["net_bps"] for r in rows])
    wins, losses = nb[nb > 0], nb[nb <= 0]
    wr = len(wins) / len(nb) * 100
    if len(losses) and losses.sum() != 0:
        pf = min(wins.sum() / abs(losses.sum()), 999.0)
    else:
        pf = 999.0 if len(wins) else None
    t = nb.mean() / (nb.std(ddof=1) / math.sqrt(len(nb))) \
        if len(nb) > 1 and nb.std(ddof=1) > 0 else 0.0
    by_year, by_date = defaultdict(list), defaultdict(list)
    for r in rows:
        by_year[r["entry_time"][:4]].append(r["net_bps"])
        by_date[r["entry_time"][:10]].append(r["net_bps"])
    py = {y: dict(n=len(v), net=round(float(np.mean(v)), 2),
                  wr=round(100 * sum(1 for x in v if x > 0) / len(v), 1),
                  pos=bool(np.mean(v) > 0))
          for y, v in sorted(by_year.items())}
    date_means = [float(np.mean(by_date[d])) for d in sorted(by_date)]
    contrib = defaultdict(float)
    for r in rows:
        contrib[r["sym"]] += r["net_bps"]
    top = sorted(contrib, key=lambda s: -contrib[s])[:10]
    rem = [r["net_bps"] for r in rows if r["sym"] not in set(top)]
    mix = defaultdict(int)
    for r in rows:
        mix[r["reason"]] += 1
    st = dict(
        n=int(len(nb)),
        net_bps=round(float(nb.mean()), 2),
        tstat=round(float(t), 2),
        pf=round(float(pf), 2) if pf is not None else None,
        wr=round(wr, 1),
        gross0_bps=round(float(np.mean([r["gross0_bps"] for r in rows])), 2),
        date_mean_net=round(float(np.mean(date_means)), 2),
        n_dates=len(date_means),
        drop_top10_net=round(float(np.mean(rem)), 2) if rem else None,
        drop_top10_syms=top,
        median_hold=round(float(np.median([r["hold_days"] for r in rows])), 1),
        exit_mix={k: round(100.0 * v / len(rows), 1)
                  for k, v in sorted(mix.items())},
        per_year=py,
    )
    if nw_lag is not None:
        st["nw_t_lagH_on_date_means"] = newey_west_t(date_means, nw_lag)
    if gates:
        pos_years = sum(1 for y in years if py.get(y, {}).get("pos"))
        st["n_pos_is_years"] = pos_years
        st["score"] = round(st["net_bps"] * pos_years, 2)
        st["gate_every_is_year_pos"] = pos_years == len(years)
        st["gate_drop10_pos"] = bool(st["drop_top10_net"] is not None
                                     and st["drop_top10_net"] > 0)
        st["gate_pass"] = st["gate_every_is_year_pos"] and st["gate_drop10_pos"]
    return st
