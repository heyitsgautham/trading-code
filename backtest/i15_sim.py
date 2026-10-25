"""I15 crypto quarterly term-carry: per-symbol basis simulation, random-entry
null, cell metrics, BH correction and the regime split.

Moved out of i15_termcarry_bt.py unchanged; i15_termcarry_bt re-exports every name.
See docs/PREREG-I15.md."""

import json
import math
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import crypto_funding  # noqa: E402
from i15_data import (
    BH_Q,
    FUND_WIDE_DIR,
    HOUSE_LEG,
    IS_END,
    IS_HOURS,
    REGIME_STUDY,
    ROLL_CUTOFF_DAYS,
    UNIVERSE,
)


# --------------------------------------------------------------------------
# simulation
# --------------------------------------------------------------------------
def simulate_symbol(sym, front, nxt, perp, T, T_exit, roll, dte_min, direction, flip=False):
    """Walk the hourly front-contract series once for this symbol+cell.
    flip=True inverts the economic exposure (qdir/perp_side) while keeping
    the entry/roll timing identical - PREREG-I15's null_flip control."""
    idx = front.index.values
    f_name = front["name"].to_numpy(dtype=object)
    f_close = front["close"].to_numpy(dtype=float)
    f_expiry = front["expiry"].to_numpy()
    f_dte = front["dte"].to_numpy(dtype=float)
    f_ab = front["ann_basis"].to_numpy(dtype=float)
    n_name = nxt["name"].to_numpy(dtype=object)
    n_close = nxt["close"].to_numpy(dtype=float)
    n_dte = nxt["dte"].to_numpy(dtype=float)
    n_ab = nxt["ann_basis"].to_numpy(dtype=float)
    p_close = perp.to_numpy(dtype=float)

    long_basis = direction == "long-basis"
    qdir = (-1 if long_basis else +1) * (-1 if flip else 1)
    perp_side = (+1 if long_basis else -1) * (-1 if flip else 1)

    def fires(ab):
        if np.isnan(ab):
            return False
        return ab >= T if long_basis else ab <= -T

    trades = []
    pos = None
    N = len(idx)
    for i in range(N):
        if pos is None:
            if not np.isnan(f_dte[i]) and f_dte[i] >= dte_min and fires(f_ab[i]):
                pos = dict(t0=idx[i], p0=p_close[i], entry_ab=f_ab[i],
                           hops=[dict(contract=f_name[i], q0=f_close[i])])
            continue

        hop = pos["hops"][-1]
        if f_name[i] == hop["contract"]:
            dte_now, ab_now, close_now = f_dte[i], f_ab[i], f_close[i]
        elif n_name[i] == hop["contract"]:
            # rolled into the next quarter while the old front still prints:
            # the position now lives in the next series until that contract
            # becomes the front
            dte_now, ab_now, close_now = n_dte[i], n_ab[i], n_close[i]
        else:
            # contract fell out of front and next coverage without our
            # settlement/roll branch catching it - should not happen given
            # continuous listing (asserted in load_universe); drop the
            # dangling trade.
            pos = None
            continue

        # 1) settlement - hold to contractual expiry, basis forced to 0
        if dte_now <= 1e-9:
            hop["q1"] = close_now
            pos["t_exit"], pos["p1"] = idx[i], p_close[i]
            trades.append(_finalize(pos, sym, qdir, perp_side))
            pos = None
            continue

        # 2) basis-collapse exit
        if not np.isnan(ab_now) and -T_exit <= ab_now <= T_exit:
            hop["q1"] = close_now
            pos["t_exit"], pos["p1"] = idx[i], p_close[i]
            trades.append(_finalize(pos, sym, qdir, perp_side))
            pos = None
            continue

        # 3) roll, ROLL=on cells only
        if roll and dte_now <= ROLL_CUTOFF_DAYS:
            can_roll = (isinstance(n_name[i], str) and n_name[i] != hop["contract"]
                        and n_dte[i] > 0
                        and not np.isnan(n_ab[i]) and fires(n_ab[i]))
            if can_roll:
                hop["q1"] = close_now
                pos["hops"].append(dict(contract=n_name[i], q0=n_close[i]))
            # else: no qualifying next contract - fall through and ride to settlement

    return trades


def _finalize(pos, sym, qdir, perp_side):
    hops = pos["hops"]
    q_leg = sum(qdir * (h["q1"] / h["q0"] - 1.0) for h in hops)
    p_leg = perp_side * (pos["p1"] / pos["p0"] - 1.0)
    fund_cost_bps = crypto_funding.funding_bps(sym, pos["t0"], pos["t_exit"], perp_side,
                                                data_dir=FUND_WIDE_DIR)
    fund_dec = -fund_cost_bps / 1e4
    gross = (q_leg + p_leg + fund_dec) / 2.0
    hold_h = (pos["t_exit"] - pos["t0"]) / np.timedelta64(1, "h")
    return dict(sym=sym, t0=pd.Timestamp(pos["t0"]), t1=pd.Timestamp(pos["t_exit"]),
                hold_h=float(hold_h), gross=gross,
                funding_bps=round(fund_dec / 2.0 * 1e4, 4),
                price_bps=round((q_leg + p_leg) / 2.0 * 1e4, 4),
                n_hops=len(hops), entry_contract=hops[0]["contract"],
                entry_ann_basis=round(float(pos["entry_ab"]), 4))


def null_random_trades(sym, real_trades, front, perp, rng):
    """Matched trade count and hold-length distribution, entry timing
    randomized over the valid front-contract window (same symbol)."""
    idx = front.index
    n = len(idx)
    out = []
    for tr in real_trades:
        for _ in range(20):  # a handful of retries if we fall off the front window
            j = int(rng.integers(0, n))
            t0 = idx[j]
            hop_contract = front["name"].iat[j]
            dte0 = front["dte"].iat[j]
            if np.isnan(dte0) or dte0 <= 0:
                continue
            t1 = t0 + pd.Timedelta(round(tr["hold_h"]), unit="h")
            if t1 > IS_END or t1 not in idx:
                continue
            if front["name"].loc[t1] != hop_contract:
                continue  # would have crossed a contract boundary; skip, matches "no roll" null
            q0, q1 = front["close"].iat[j], front["close"].loc[t1]
            p0, p1 = perp.iat[j], perp.loc[t1]
            qdir = 1 if rng.random() < 0.5 else -1
            perp_side = -qdir
            q_leg = qdir * (q1 / q0 - 1.0)
            p_leg = perp_side * (p1 / p0 - 1.0)
            fund_dec = -crypto_funding.funding_bps(sym, t0, t1, perp_side,
                                                     data_dir=FUND_WIDE_DIR) / 1e4
            gross = (q_leg + p_leg + fund_dec) / 2.0
            out.append(dict(sym=sym, t0=t0, t1=t1, hold_h=float((t1 - t0) / np.timedelta64(1, "h")),
                             gross=gross, funding_bps=round(fund_dec / 2 * 1e4, 4),
                             price_bps=round((q_leg + p_leg) / 2 * 1e4, 4),
                             n_hops=1, entry_contract=str(hop_contract), entry_ann_basis=None))
            break
    return out


# --------------------------------------------------------------------------
# metrics
# --------------------------------------------------------------------------
def norm_cdf(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def two_sided_p(t):
    if t is None:
        return None
    return 2.0 * (1.0 - norm_cdf(abs(t)))


def net_bps(trades, leg_bps):
    return np.array([t["gross"] * 1e4 - leg_bps * (t["n_hops"] + 1) for t in trades])


def cell_metrics(trades, cost_leg_bps=HOUSE_LEG):
    n = len(trades)
    out = dict(n=n)
    if n == 0:
        return out
    net = net_bps(trades, cost_leg_bps)
    sd = float(net.std(ddof=1)) if n > 1 else 0.0
    tstat = float(net.mean() / (sd / math.sqrt(n))) if sd > 0 else None
    avg_hold_h = float(np.mean([t["hold_h"] for t in trades]))
    eff_n = IS_HOURS / avg_hold_h if avg_hold_h > 0 else n
    adj_t = tstat * math.sqrt(min(eff_n, n) / n) if tstat is not None else None
    years = pd.Series([t["t1"].year for t in trades])
    py = {}
    for y in (2022, 2023, 2024):
        m = years == y
        cnt = int(m.sum())
        py[y] = dict(n=cnt, net_bps=round(float(net[m.values].mean()), 3) if cnt else None)
    concentration = {}
    for t, v in zip(trades, net):
        concentration.setdefault(t["entry_contract"], 0.0)
        concentration[t["entry_contract"]] += float(v)
    tot = float(net.sum())
    max_share = max((abs(v) / abs(tot) for v in concentration.values()), default=None) if tot != 0 else None
    out.update(
        net_bps_per_trade=round(float(net.mean()), 3),
        gross_bps_per_trade=round(float(np.mean([t["gross"] for t in trades]) * 1e4), 3),
        funding_bps_per_trade=round(float(np.mean([t["funding_bps"] for t in trades])), 3),
        price_bps_per_trade=round(float(np.mean([t["price_bps"] for t in trades])), 3),
        cost_bps_per_trade=round(float(np.mean([cost_leg_bps * (t["n_hops"] + 1) for t in trades])), 3),
        nominal_t=round(tstat, 4) if tstat is not None else None,
        eff_n=round(eff_n, 2),
        adj_t=round(adj_t, 4) if adj_t is not None else None,
        frac_pos=round(float((net > 0).mean()), 4),
        avg_hold_h=round(avg_hold_h, 2),
        per_year=py,
        max_contract_pnl_share=round(max_share, 4) if max_share is not None else None,
        n_symbols=int(pd.Series([t["sym"] for t in trades]).nunique()),
        n_hops_gt1=int(sum(1 for t in trades if t["n_hops"] > 1)),
    )
    return out


def per_symbol_split(trades, cost_leg_bps=HOUSE_LEG):
    out = {}
    for sym in UNIVERSE:
        sub = [t for t in trades if t["sym"] == sym]
        out[sym] = cell_metrics(sub, cost_leg_bps)
    return out


def apply_bh(cells):
    idxs = [i for i, c in enumerate(cells) if c["metrics_house"].get("nominal_t") is not None]
    pvals = [two_sided_p(cells[i]["metrics_house"]["nominal_t"]) for i in idxs]
    for c in cells:
        c["p_value_normal_approx"] = None
        c["passes_bh_q05"] = False
    if not idxs:
        return dict(n_tested=0, bh_p_threshold=None)
    m = len(pvals)
    pv = np.array(pvals)
    order = np.argsort(pv)
    ranked = pv[order]
    crit = (np.arange(1, m + 1) / m) * BH_Q
    passed = ranked <= crit
    thresh = float(ranked[np.max(np.where(passed)[0])]) if passed.any() else None
    for i, p in zip(idxs, pvals):
        cells[i]["p_value_normal_approx"] = round(p, 6)
        cells[i]["passes_bh_q05"] = bool(thresh is not None and p <= thresh)
    return dict(n_tested=m, bh_p_threshold=round(thresh, 6) if thresh is not None else None)


def regime_map_from_study():
    if not os.path.exists(REGIME_STUDY):
        return {}
    d = json.load(open(REGIME_STUDY))
    eps = d.get("regime_equal_weight", {}).get("episodes", [])
    out = {}
    for e in eps:
        for dt in pd.date_range(e["start"], e["end"], freq="D"):
            out[dt.strftime("%Y-%m-%d")] = e["regime"]
    return out


def regime_split(trades, rmap, cost_leg_bps=HOUSE_LEG):
    out = {}
    for label in ("BULL", "BEAR", "FLAT"):
        sub = [t for t in trades if rmap.get(t["t0"].strftime("%Y-%m-%d")) == label]
        out[label] = cell_metrics(sub, cost_leg_bps)
    out["_unmapped_n"] = sum(1 for t in trades if t["t0"].strftime("%Y-%m-%d") not in rmap)
    return out
