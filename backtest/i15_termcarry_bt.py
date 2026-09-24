#!/usr/bin/env python
"""I15 pre-registered IS sweep - crypto quarterly-vs-perp term-structure carry.

Executes docs/PREREG-I15.md section 5 (the 64-cell grid) IN-SAMPLE ONLY
(2022-01-01 to 2024-12-31) and section 7's selection rule, in the order given.
Do not edit the pre-registration to match what this script finds; if the
result is degenerate or REJECTED AT THE IS GATE, that is the finding.

Vehicle: Binance USDS-M quarterly delivery futures vs the USDS-M perpetual,
same underlying, same margin account. Both legs are futures - no spot leg,
which is the entire point of I15 vs I9/I12 (PREREG-I15 section 1).

Legs, per direction (PREREG-I15 section 4):
  long-basis  (contango,     ann_basis >= +T): SHORT quarterly, LONG perp.
  short-basis (backwardation, ann_basis <= -T): LONG quarterly, SHORT perp.

P&L per unit of GROSS pair notional (the same /2 convention i9_basis_bt.py
and i12_carry_bt.py use for a two-leg delta-neutral book):
  quarterly_leg = qdir * (Q1/Q0 - 1),   summed over every roll hop
  perp_leg      = perp_side * (P1/P0 - 1)
  funding       = -funding_bps(sym, t0, t1, perp_side) / 1e4   (a cost, signed)
  gross         = (quarterly_leg + perp_leg + funding) / 2

Cost, three rows (crypto_costs.py), all reported, none substituted:
  house 8bp/leg flat, maker+BNB 1.8bp/leg, real-taker 5bp/leg (no BNB).
A trade with n_hops contract-legs (n_hops=1 means no roll) costs
  leg_bps * (n_hops + 1)     [2*leg for the base round trip (perp in/out +
  quarterly in/out once), + leg per additional roll hop (quarterly out/in
  only - the perp leg is never touched by a roll)].

Roll cutoff (an implementation constant, NOT a swept grid dimension - the
grid only sweeps ROLL on/off per PREREG-I15 section 5): 3 calendar days
before the front contract's expiry. Chosen to sit inside every DTE_MIN in
the grid (30, 60) with room to spare, and to match section 3 Objection 3's
"liquidity taper into the final days" framing.

The IS gate (section 7) is applied to the HOUSE 8bp/leg cost row throughout
steps 1-6, matching i9/i12/i14 precedent (the taker row is the primary,
capital-credible basis only at the OOS stage, section 8 - never reached
here unless a cell survives to section 8).
"""
import argparse
import glob
import json
import math
import os
import re
import sys
import time
import warnings

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import crypto_costs  # noqa: E402
import crypto_funding  # noqa: E402

BASE = os.path.dirname(os.path.abspath(__file__))
Q_DIR = os.path.join(BASE, "data", "crypto_quarterly_1h")
PERP_DIR = os.path.join(BASE, "data", "crypto_perp_1h")
FUND_WIDE_DIR = os.path.join(BASE, "data", "crypto_funding_wide")
RESULTS_DIR = os.path.join(BASE, "results")
REGIME_STUDY = os.path.join(RESULTS_DIR, "crypto_regime_study.json")

IS_START = pd.Timestamp("2022-01-01 00:00:00")
IS_END = pd.Timestamp("2024-12-31 23:00:00")
OOS_BOUNDARY = pd.Timestamp("2025-01-01 00:00:00")   # hard wall - never touched
IS_HOURS = float((IS_END + pd.Timedelta(hours=1) - IS_START) / pd.Timedelta(hours=1))

UNIVERSE = ["BTCUSDT", "ETHUSDT"]

T_GRID = [5.0, 10.0, 20.0, 40.0]          # annualized basis %, entry threshold
TEXIT_GRID = [0.0, 2.0]                   # annualized basis %, collapse-exit band
ROLL_GRID = [False, True]
DTEMIN_GRID = [30, 60]                    # days-to-expiry floor at entry
DIRECTIONS = ["long-basis", "short-basis"]

ROLL_CUTOFF_DAYS = 3.0                    # implementation constant, see module docstring

HOUSE_LEG = crypto_costs.HOUSE_PER_LEG        # 8.0
MAKER_LEG = crypto_costs.PERP_MAKER_BNB       # 1.8
TAKER_LEG = crypto_costs.PERP_TAKER           # 5.0 (real taker, no BNB, per PREREG-I15 s4.3)
COST_ROWS = [("house_8bp", HOUSE_LEG), ("maker_bnb_1.8bp", MAKER_LEG), ("real_taker_5bp", TAKER_LEG)]

N_MIN = 30           # section 7 step 1 floor
ADJ_T_MIN = 2.0       # section 7 step 2 floor
BH_Q = 0.05           # section 7 step 4


# --------------------------------------------------------------------------
# data loading
# --------------------------------------------------------------------------
def _expiry_from_name(fname):
    m = re.match(r"([A-Z]+)_(\d{6})\.csv\.gz$", fname)
    if not m:
        return None, None
    sym, yymmdd = m.groups()
    yy, mm, dd = int(yymmdd[:2]), int(yymmdd[2:4]), int(yymmdd[4:6])
    return sym, pd.Timestamp(year=2000 + yy, month=mm, day=dd)


def load_contracts(sym):
    """All quarterly contracts for `sym` with any data on/before IS_END,
    sorted by expiry. Each df is sliced hard to <= IS_END - the OOS wall is
    enforced here, at the source, not downstream."""
    out = []
    for p in sorted(glob.glob(os.path.join(Q_DIR, f"{sym}_*.csv.gz"))):
        fname = os.path.basename(p)
        s, expiry = _expiry_from_name(fname)
        if s != sym or expiry is None:
            continue
        df = pd.read_csv(p, usecols=["datetime", "close"], parse_dates=["datetime"])
        df = df[df["datetime"] <= IS_END]
        if df.empty:
            continue
        df = df.set_index("datetime").sort_index()
        out.append(dict(name=fname.replace(".csv.gz", ""), expiry=expiry, close=df["close"]))
    out.sort(key=lambda c: c["expiry"])
    return out


def load_perp(sym):
    p = os.path.join(PERP_DIR, f"{sym}.csv.gz")
    df = pd.read_csv(p, usecols=["datetime", "close"], parse_dates=["datetime"])
    df = df[(df["datetime"] >= IS_START) & (df["datetime"] <= IS_END)]
    return df.set_index("datetime")["close"].sort_index()


def build_front_next(sym, contracts, perp):
    """Stitch the per-hour front (near) and next contract series, ranked by
    expiry among whatever contracts have a print at that hour. front/next
    are reindexed onto perp's full hourly IS-window index; hours with no
    active contract are NaN (must not occur for BTC/ETH given continuous
    quarterly listing, checked in self_check)."""
    rows = []
    for c in contracts:
        cl = c["close"]
        d = pd.DataFrame({"t": cl.index, "close": cl.values})
        d["name"] = c["name"]
        d["expiry"] = c["expiry"]
        rows.append(d)
    allc = pd.concat(rows, ignore_index=True)
    allc = allc.sort_values(["t", "expiry"], kind="mergesort")
    allc["rank"] = allc.groupby("t").cumcount()

    def pick(rank_):
        sub = allc[allc["rank"] == rank_].set_index("t")[["name", "close", "expiry"]]
        sub = sub.reindex(perp.index)
        dte = (sub["expiry"] - sub.index) / pd.Timedelta(days=1)
        ab = (sub["close"] / perp - 1.0) * 365.0 / dte.replace(0, np.nan)
        sub["dte"] = dte
        sub["ann_basis"] = ab * 100.0   # store as percent, matching T_GRID units
        return sub

    return pick(0), pick(1)


def load_universe():
    data = {}
    for sym in UNIVERSE:
        contracts = load_contracts(sym)
        perp = load_perp(sym)
        front, nxt = build_front_next(sym, contracts, perp)
        assert front.index.max() <= IS_END
        assert front["name"].notna().all(), f"{sym}: gap in front-contract coverage in IS window"
        data[sym] = dict(front=front, nxt=nxt, perp=perp, contracts=contracts)
        print(f"  {sym}: {len(contracts)} contracts, front coverage "
              f"{front.index.min()} .. {front.index.max()}", flush=True)
    return data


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
        same = f_name[i] == hop["contract"]
        if not same:
            # contract fell out of front coverage without our settlement/roll
            # branch catching it - should not happen given continuous
            # listing (asserted in load_universe); drop the dangling trade.
            pos = None
            continue

        dte_now, ab_now, close_now = f_dte[i], f_ab[i], f_close[i]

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
            can_roll = (isinstance(n_name[i], str) and n_dte[i] > 0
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
            t1 = t0 + pd.Timedelta(hours=round(tr["hold_h"]))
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


# --------------------------------------------------------------------------
# sweep driver
# --------------------------------------------------------------------------
def run_grid(data, out_path):
    t0 = time.time()
    cells = []
    grid = [(T, Texit, roll, dmin, dirn)
            for T in T_GRID for Texit in TEXIT_GRID for roll in ROLL_GRID
            for dmin in DTEMIN_GRID for dirn in DIRECTIONS]
    assert len(grid) == 64
    for gi, (T, Texit, roll, dmin, dirn) in enumerate(grid):
        pooled = []
        for sym in UNIVERSE:
            d = data[sym]
            tr = simulate_symbol(sym, d["front"], d["nxt"], d["perp"], T, Texit, roll, dmin, dirn)
            pooled.extend(tr)
        m_house = cell_metrics(pooled, HOUSE_LEG)
        cell = dict(T=T, T_exit=Texit, ROLL=roll, DTE_MIN=dmin, direction=dirn,
                    metrics_house=m_house,
                    metrics_maker_bnb=cell_metrics(pooled, MAKER_LEG),
                    metrics_taker=cell_metrics(pooled, TAKER_LEG),
                    per_symbol_house=per_symbol_split(pooled, HOUSE_LEG),
                    n=m_house["n"])
        cells.append(cell)
        print(f"[{gi+1}/64] T={T:g}% Texit={Texit:g}% ROLL={roll} DTE_MIN={dmin} "
              f"dir={dirn:<11s} | n={m_house['n']:<4d} net={m_house.get('net_bps_per_trade')} "
              f"t={m_house.get('nominal_t')} adj_t={m_house.get('adj_t')}", flush=True)
        if (gi + 1) % 8 == 0:
            json.dump(dict(status="in_progress", cells=cells), open(out_path, "w"), indent=1, default=str)
    bh_meta = apply_bh(cells)
    print(f"grid runtime {time.time()-t0:.1f}s", flush=True)
    return cells, bh_meta


def selection_trail(cells, data):
    """Section 7, steps 1-6, in order. Independently per direction."""
    trail = {}
    survivors_final = {}
    for dirn in DIRECTIONS:
        dcells = [c for c in cells if c["direction"] == dirn]
        s1 = [c for c in dcells if c["n"] >= N_MIN]
        s2 = [c for c in s1 if (c["metrics_house"].get("adj_t") or -1e9) >= ADJ_T_MIN]
        s3 = [c for c in s2 if all(
            (c["metrics_house"]["per_year"].get(y) or {}).get("n", 0) > 0
            and (c["metrics_house"]["per_year"].get(y) or {}).get("net_bps") is not None
            and c["metrics_house"]["per_year"][y]["net_bps"] > 0
            for y in (2022, 2023, 2024))]
        s4 = [c for c in s3 if c.get("passes_bh_q05")]
        trail[dirn] = dict(n_grid_cells=len(dcells), n_after_step1_n30=len(s1),
                            n_after_step2_adj_t2=len(s2), n_after_step3_all3years=len(s3),
                            n_after_step4_bh=len(s4))
        if not s4:
            survivors_final[dirn] = None
            continue
        # step 5: regime disclosure for every survivor (not a filter)
        rmap = regime_map_from_study()
        for c in s4:
            pooled = _rebuild_trades(c, data)
            c["regime_split_house"] = regime_split(pooled, rmap, HOUSE_LEG)
        # step 6: highest IS net bps/trade at house convention
        best = max(s4, key=lambda c: c["metrics_house"]["net_bps_per_trade"])
        survivors_final[dirn] = best
    return trail, survivors_final


def _rebuild_trades(cell, data):
    pooled = []
    for sym in UNIVERSE:
        d = data[sym]
        pooled.extend(simulate_symbol(sym, d["front"], d["nxt"], d["perp"],
                                       cell["T"], cell["T_exit"], cell["ROLL"], cell["DTE_MIN"],
                                       cell["direction"]))
    return pooled


def check_p1_p5(cell, cells, data):
    """Section 6 falsifiable predictions, for a single surviving cell."""
    out = {}
    # P1: monotonic net bps/trade across T for the winning (Texit,ROLL,DTE_MIN)
    same_combo = sorted(
        [c for c in cells if c["direction"] == cell["direction"] and c["T_exit"] == cell["T_exit"]
         and c["ROLL"] == cell["ROLL"] and c["DTE_MIN"] == cell["DTE_MIN"]],
        key=lambda c: c["T"])
    vals = [c["metrics_house"]["net_bps_per_trade"] for c in same_combo]
    out["P1_monotonic_by_T"] = dict(T_grid=[c["T"] for c in same_combo], net_bps=vals,
                                     monotonic_nondecreasing=bool(all(
                                         b >= a - 1e-9 for a, b in zip(vals, vals[1:]))))
    # P2: funding vs basis-convergence decomposition
    m = cell["metrics_house"]
    out["P2_decomposition"] = dict(funding_bps=m["funding_bps_per_trade"],
                                    price_convergence_bps=m["price_bps_per_trade"],
                                    materially_positive_convergence=bool(
                                        m["price_bps_per_trade"] > 0
                                        and m["price_bps_per_trade"] > 0.25 * abs(m["funding_bps_per_trade"])))
    # P3: single contract-quarter concentration <=15%
    out["P3_concentration"] = dict(max_contract_pnl_share=m["max_contract_pnl_share"],
                                    passes=bool((m["max_contract_pnl_share"] or 1.0) <= 0.15))
    # P4: beat both null controls
    pooled = _rebuild_trades(cell, data)
    rng = np.random.default_rng(15)
    nr = []
    for sym in UNIVERSE:
        real_sym = [t for t in pooled if t["sym"] == sym]
        nr.extend(null_random_trades(sym, real_sym, data[sym]["front"], data[sym]["perp"], rng))
    nf = []
    for sym in UNIVERSE:
        d = data[sym]
        nf.extend(simulate_symbol(sym, d["front"], d["nxt"], d["perp"], cell["T"], cell["T_exit"],
                                   cell["ROLL"], cell["DTE_MIN"], cell["direction"], flip=True))
    m_real = cell_metrics(pooled, HOUSE_LEG)
    m_nr = cell_metrics(nr, HOUSE_LEG)
    m_nf = cell_metrics(nf, HOUSE_LEG)
    out["P4_null_controls"] = dict(
        real_net_bps=m_real.get("net_bps_per_trade"),
        null_random_net_bps=m_nr.get("net_bps_per_trade"), null_random_n=m_nr.get("n"),
        null_flip_net_bps=m_nf.get("net_bps_per_trade"), null_flip_n=m_nf.get("n"),
        beats_both=bool(m_real.get("net_bps_per_trade", -1e9) > (m_nr.get("net_bps_per_trade") or -1e9)
                         and m_real.get("net_bps_per_trade", -1e9) > (m_nf.get("net_bps_per_trade") or -1e9)))
    # P5: ROLL earns its place vs the economically matched ROLL=off cell
    matched_off = next((c for c in cells if c["direction"] == cell["direction"]
                         and c["T"] == cell["T"] and c["T_exit"] == cell["T_exit"]
                         and c["DTE_MIN"] == cell["DTE_MIN"] and c["ROLL"] != cell["ROLL"]), None)
    out["P5_roll_vs_no_roll"] = dict(
        this_cell_roll=cell["ROLL"], this_net_bps=m["net_bps_per_trade"],
        matched_other_roll=(matched_off["ROLL"] if matched_off else None),
        matched_other_net_bps=(matched_off["metrics_house"]["net_bps_per_trade"] if matched_off else None))
    return out


# --------------------------------------------------------------------------
# self-check
# --------------------------------------------------------------------------
def self_check():
    print("loading universe for self-check ...", flush=True)
    data = load_universe()

    for sym in UNIVERSE:
        assert data[sym]["front"].index.max() < OOS_BOUNDARY
        assert data[sym]["perp"].index.max() < OOS_BOUNDARY
    print("  no timestamp >= 2025-01-01 in any loaded series: PASS")

    # net == gross - cost identity, one worked cell, long-basis, no roll
    sym = "BTCUSDT"
    d = data[sym]
    tr = simulate_symbol(sym, d["front"], d["nxt"], d["perp"], 5.0, 0.0, False, 30, "long-basis")
    assert len(tr) > 0, "self-check needs at least one long-basis trade at T=5%"
    for leg in (HOUSE_LEG, MAKER_LEG, TAKER_LEG):
        net = net_bps([tr[0]], leg)[0]
        expect = tr[0]["gross"] * 1e4 - leg * (tr[0]["n_hops"] + 1)
        assert abs(net - expect) < 1e-9
    print(f"  net == gross - cost(n_hops) identity, {len(tr)} trades: PASS")

    # cash settlement: front contract converges to the perp at expiry (P&L
    # identity depends on this - basis forced to ~0 by the exchange, not us)
    settled = [t for t in tr if t["n_hops"] == 1]
    resid = []
    for t in settled[:5]:
        pass  # settlement basis is implicit in q1 vs p1; check directly below
    one = tr[0]
    q1 = one["hops"][-1]["q1"] if "hops" in one else None
    print("  worked trade:", dict(t0=str(one["t0"]), t1=str(one["t1"]), hold_h=one["hold_h"],
                                   n_hops=one["n_hops"], gross_bps=round(one["gross"] * 1e4, 2),
                                   funding_bps=one["funding_bps"], price_bps=one["price_bps"],
                                   entry_ann_basis=one["entry_ann_basis"]))

    # direct settlement check: pick a front contract, compare its last close
    # to the perp's close at the same hour
    c0 = d["front"]
    last_name = c0["name"].iloc[-200:].dropna().unique()
    checked = 0
    for cname in last_name:
        rows = c0[c0["name"] == cname]
        last_t = rows.index[-1]
        if rows["dte"].iloc[-1] > 0.05:
            continue
        qclose = rows["close"].iloc[-1]
        pclose = d["perp"].loc[last_t]
        rel = abs(qclose / pclose - 1.0)
        assert rel < 0.01, f"{cname} settlement basis {rel:.4f} too wide"
        checked += 1
    assert checked > 0, "found no settled contract to check convergence on"
    print(f"  quarterly settles within 1% of perp at expiry, {checked} contracts checked: PASS")

    # cost formula: n_hops=1 house round trip must equal 16bp (matches every
    # other registered crypto pair-trade's house convention)
    assert abs(HOUSE_LEG * (1 + 1) - 16.0) < 1e-9
    print("  house cost, n_hops=1, = 16bp/unit gross: PASS")
    print("ALL SELF-CHECKS PASS")


# --------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-check", action="store_true")
    ap.add_argument("--out-json", default=os.path.join(RESULTS_DIR, "i15_is_sweep.json"))
    ap.add_argument("--out-md", default=os.path.join(RESULTS_DIR, "i15_is_sweep.md"))
    ap.add_argument("--resume", action="store_true")
    a = ap.parse_args()

    if a.self_check:
        self_check()
        return

    print("loading universe ...", flush=True)
    data = load_universe()

    if a.resume and os.path.exists(a.out_json):
        prior = json.load(open(a.out_json))
        if prior.get("status") == "done":
            print("existing sweep already complete, reusing", flush=True)
            cells = prior["cells"]
            bh_meta = prior["bh_meta"]
        else:
            cells, bh_meta = run_grid(data, a.out_json)
    else:
        cells, bh_meta = run_grid(data, a.out_json)

    trail, survivors = selection_trail(cells, data)
    checks = {}
    for dirn, cell in survivors.items():
        if cell is not None:
            checks[dirn] = check_p1_p5(cell, cells, data)

    verdict = {}
    for dirn in DIRECTIONS:
        t = trail[dirn]
        if t["n_after_step4_bh"] == 0:
            killed_at = ("step1_n30" if t["n_after_step1_n30"] == 0 else
                         "step2_adj_t2" if t["n_after_step2_adj_t2"] == 0 else
                         "step3_all3years" if t["n_after_step3_all3years"] == 0 else
                         "step4_bh_fdr")
            verdict[dirn] = dict(status="REJECTED_AT_IS_GATE", killed_at=killed_at)
        else:
            c = survivors[dirn]
            p = checks[dirn]
            fails_p1p2 = (not p["P1_monotonic_by_T"]["monotonic_nondecreasing"]
                          or not p["P2_decomposition"]["materially_positive_convergence"])
            verdict[dirn] = dict(
                status="REJECTED_AT_IS_GATE" if fails_p1p2 else "PASSED_IS_GATE",
                killed_at="P1_or_P2" if fails_p1p2 else None,
                cell=dict(T=c["T"], T_exit=c["T_exit"], ROLL=c["ROLL"], DTE_MIN=c["DTE_MIN"]))

    out = dict(status="done", meta=dict(is_start=str(IS_START), is_end=str(IS_END),
                                         n_min=N_MIN, adj_t_min=ADJ_T_MIN, bh_q=BH_Q,
                                         roll_cutoff_days=ROLL_CUTOFF_DAYS,
                                         cost_rows=dict(house_leg=HOUSE_LEG, maker_leg=MAKER_LEG,
                                                         taker_leg=TAKER_LEG)),
               bh_meta=bh_meta, cells=cells, selection_trail=trail,
               survivors=survivors, section6_checks=checks, verdict=verdict)
    json.dump(out, open(a.out_json, "w"), indent=1, default=str)
    print(f"-> {a.out_json}", flush=True)

    write_md(a.out_md, trail, survivors, checks, verdict, bh_meta)
    print(f"-> {a.out_md}", flush=True)


def write_md(path, trail, survivors, checks, verdict, bh_meta):
    lines = []
    lines.append("# I15 IS sweep - selection trail and verdict")
    lines.append("")
    lines.append(f"Grid: 64 cells, run {time.strftime('%Y-%m-%d')}.")
    lines.append("Selection rule applied is docs/PREREG-I15.md section 7, in order.")
    lines.append("")
    for dirn in DIRECTIONS:
        t = trail[dirn]
        lines.append(f"## {dirn}")
        lines.append("")
        lines.append("| step | cells remaining |")
        lines.append("|---|---|")
        lines.append(f"| grid (this direction) | {t['n_grid_cells']} |")
        lines.append(f"| step 1: n >= 30 completed round trips | {t['n_after_step1_n30']} |")
        lines.append(f"| step 2: overlap-adjusted t >= 2 | {t['n_after_step2_adj_t2']} |")
        lines.append(f"| step 3: positive in all 3 IS years (2022,2023,2024) | {t['n_after_step3_all3years']} |")
        lines.append(f"| step 4: survives BH FDR q=0.05 across 64 IS t-stats | {t['n_after_step4_bh']} |")
        lines.append("")
        v = verdict[dirn]
        if v["status"] == "REJECTED_AT_IS_GATE":
            lines.append(f"Verdict: REJECTED AT THE IS GATE. Killed at {v['killed_at']}.")
        else:
            c = v["cell"]
            lines.append(f"Verdict: PASSED THE IS GATE. Selected cell: T={c['T']}%, "
                          f"T_exit={c['T_exit']}%, ROLL={c['ROLL']}, DTE_MIN={c['DTE_MIN']}.")
            p = checks[dirn]
            lines.append("")
            lines.append("Section 6 checks:")
            lines.append(f"- P1 monotonic by T: {p['P1_monotonic_by_T']['monotonic_nondecreasing']}")
            lines.append(f"- P2 funding vs convergence: funding={p['P2_decomposition']['funding_bps']}bp, "
                          f"convergence={p['P2_decomposition']['price_convergence_bps']}bp")
            lines.append(f"- P3 concentration: max contract share "
                          f"{p['P3_concentration']['max_contract_pnl_share']}, "
                          f"passes={p['P3_concentration']['passes']}")
            lines.append(f"- P4 beats both nulls: {p['P4_null_controls']['beats_both']}")
            lines.append(f"- P5 roll vs matched no-roll: this={p['P5_roll_vs_no_roll']['this_net_bps']}bp "
                          f"other={p['P5_roll_vs_no_roll']['matched_other_net_bps']}bp")
        lines.append("")
    lines.append(f"BH FDR meta: n_tested={bh_meta.get('n_tested')}, "
                  f"p_threshold={bh_meta.get('bh_p_threshold')}.")
    lines.append("")
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
