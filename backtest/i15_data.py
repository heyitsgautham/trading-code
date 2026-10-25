"""I15 crypto quarterly term-carry: paths, IS/OOS walls, grids, cost rows, and
the quarterly, perp and front/next contract loaders.

Moved out of i15_termcarry_bt.py unchanged; i15_termcarry_bt re-exports every name.
See docs/PREREG-I15.md."""

import glob
import os
import re
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import crypto_costs  # noqa: E402

BASE = os.path.dirname(os.path.abspath(__file__))


Q_DIR = os.path.join(BASE, "data", "crypto_quarterly_1h")
PERP_DIR = os.path.join(BASE, "data", "crypto_perp_1h")
FUND_WIDE_DIR = os.path.join(BASE, "data", "crypto_funding_wide")
RESULTS_DIR = os.path.join(BASE, "results")
REGIME_STUDY = os.path.join(RESULTS_DIR, "crypto_regime_study.json")

IS_START = pd.Timestamp("2022-01-01 00:00:00")
IS_END = pd.Timestamp("2024-12-31 23:00:00")
OOS_BOUNDARY = pd.Timestamp("2025-01-01 00:00:00")   # hard wall - never touched
IS_HOURS = float((IS_END + pd.Timedelta(1, unit="h") - IS_START) / pd.Timedelta(1, unit="h"))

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
        dte = (sub["expiry"] - sub.index) / pd.Timedelta(1, unit="D")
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
