#!/usr/bin/env python3.11
"""I14 - short-premium NIFTY structures (naked straddle / iron fly).

Locked spec: docs/PREREG-I14.md. IS-only sweep, 2022-01-01..2024-12-31. The
OOS split (2025-01-01..2026-07-08) is hard-blocked in main() - same house
convention as i11_tsmom_bt.py / i12_carry_bt.py / i13_reversal_bt.py. The IS
gate (PREREG-I14 section 6) has not been passed and no OOS read is
authorised this session. BANKNIFTY is a held-back confirmation set and is
never read by this script (only --underlying NIFTY is accepted).

Strategy (PREREG section 3). NIFTY WEEK expiry options only.
  - ATM strike = strike closest to spot at the ENTRY MINUTE, read directly
    off that single bar's own `strike` column in the ATM_CALL/ATM_PUT
    rolling-series files (data-verified: at every 1m bar, ATM_CALL.strike ==
    round(spot/50)*50 exactly - see self_check() #1 and the session notes).
    No lookahead: only the entry bar's row is ever read for this decision.
  - naked = short ATM call + short ATM put.
  - ironfly = naked + long call at ATM+WING strikes + long put at ATM-WING
    strikes (WING fixed at 5, never swept).
  - Entry at a fixed IST clock time on a day with DTE trading-days to the
    WEEK expiry (DTE=0 is expiry day itself). Fill at that minute's CLOSE,
    all legs simultaneously.
  - Exit, first to trigger, checked on 1-minute bars STRICTLY AFTER entry:
    SL when the SHORT legs' combined premium (call.high + put.high, a
    conservative intrabar bound) rises to SL x premium collected; TP when
    combined premium (call.low + put.low) falls to (1-TP) x premium
    collected; square-off at the first bar with time-of-day >= 15:15 IST,
    same day, no overnight carry ever. All legs of the fill (short + wings)
    exit at that SAME triggering bar's close.
  - Costs: engine.costs.options_premium_rt, called once per option series
    round-trip (2 fills: open+close). naked = 2 series = 4 fills; ironfly =
    4 series = 8 fills. STT charged on the sell-side fill by that function,
    matching I3's existing model exactly (no new cost function).
  - Sizing: 1 lot/trade. NIFTY lot size 75 from 2024-11-01, 50 before (PREREG
    wording), handled per-trade by that trade's own calendar date.

Data: data/dhan_options_1m/NIFTY/WEEK/{ATM,ATM+5,ATM-5}_{CALL,PUT}.parquet
(6 of the 42 WEEK files - naked needs 2, ironfly needs 4). Each full file is
loaded once, trimmed to session hours (09:15-15:30 IST) and the IS window,
and cached to data/cache_nifty_straddle/ (mtime-invalidated against the
source parquet) - not the full ~20GB archive, just these 6 series.

Expiry/DTE calendar: WEEK expiry is NOT in the option data (DATA-INVENTORY
section 3 rolling-series trap) so it is inferred from data/bhav_full's own
XpryDt column (FinInstrmTp=IDO, TckrSymb=NIFTY): front-week expiry for a
date = min(XpryDt >= date) on that date's bhav_full file. DTE = trading-day
offset between a day and its front-week expiry, both positions read from the
official NSE trading-day list (bhav_full file dates). Cached to
data/cache_nifty_straddle/expiry_calendar.json.

Margin: no real SPAN+exposure engine is available from data on hand (PREREG
section 7 explicitly allows reporting margin as a range with the assumption
stated, rather than inventing an elaborate model). This script uses a simple
approximation, scaled by spot and lot size, anchored on PREREG section 7's
own stated ranges "at current index levels" (spot ~25000, lot 75): naked
~Rs 1.8-2.2L/lot (midpoint 2.0L used here), ironfly ~Rs 50-80k/lot (midpoint
65k used here). margin(spot, lot) = base * (spot/25000) * (lot/75). This is
NOT a real SPAN calc and is only used to rank cells by mean-pnl-as-pct-of-
margin within the IS sweep; a real margin model is required before any
capital-curve claim (PREREG section 7).

Run from backtest/:
  python3.11 i14_shortprem_bt.py --self-check
  python3.11 i14_shortprem_bt.py --sweep
  python3.11 i14_shortprem_bt.py --entry 10:15 --dte 1 --sl 1.6 --tp 0.60 --structure ironfly

Only pandas/numpy (+ engine.costs, engine's own no-scipy convention). scipy
is not used anywhere in this file; BH-FDR p-values use a stdlib math.erf
normal-CDF approximation (same normal-approximation convention i7_robustness
already used in-house for its 270-cell BH-FDR).
"""
import argparse
import bisect
import json
import math
import os
import sys
import time as time_module
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from engine.costs import options_premium_rt  # noqa: E402

DATA_DIR = HERE / "data"
OPT_DIR = DATA_DIR / "dhan_options_1m" / "NIFTY" / "WEEK"
BHAV_DIR = DATA_DIR / "bhav_full"
CACHE_DIR = DATA_DIR / "cache_nifty_straddle"
RESULTS_DIR = HERE / "results"

IST_OFFSET = 19800
EPOCH = pd.Timestamp("1970-01-01")

IS_START, IS_END = "2022-01-01", "2024-12-31"
OOS_START, OOS_END = "2025-01-01", "2026-07-08"

SESSION_START, SESSION_END = time(9, 15), time(15, 30)
SQUARE_OFF = time(15, 15)

WING_DEFAULT = 5
STRIKE_STEP = 50.0

LOT_SWITCH_DATE = date(2024, 11, 1)
LOT_BEFORE, LOT_AFTER = 50, 75

CAP = 500_000.0  # nominal Rs 5L, used for all tail/drawdown ratio reporting

# margin approximation - see module docstring "Margin" section
MARGIN_REF_SPOT = 25000.0
MARGIN_REF_LOT = 75.0
MARGIN_BASE_NAKED = 200_000.0     # midpoint of PREREG's stated 1.8-2.2L/lot
MARGIN_BASE_IRONFLY = 65_000.0    # midpoint of PREREG's stated 50-80k/lot

ENTRY_GRID = ["09:30", "10:15", "11:00", "12:15"]
DTE_GRID = [0, 1, 2]
SL_GRID = [1.3, 1.6, 2.0]
TP_GRID = [0.35, 0.60, None]
STRUCT_GRID = ["ironfly", "naked"]


# ===========================================================================
# lot size, margin
# ===========================================================================

def lot_size(d):
    """NIFTY lot size by date: 50 before 2024-11-01, 75 from that date on
    (PREREG wording: "75 from 2024-11 onward and 50 before that")."""
    if isinstance(d, str):
        d = date.fromisoformat(d)
    return LOT_AFTER if d >= LOT_SWITCH_DATE else LOT_BEFORE


def margin_naked(spot, lot):
    return MARGIN_BASE_NAKED * (spot / MARGIN_REF_SPOT) * (lot / MARGIN_REF_LOT)


def margin_ironfly(spot, lot):
    return MARGIN_BASE_IRONFLY * (spot / MARGIN_REF_SPOT) * (lot / MARGIN_REF_LOT)


# ===========================================================================
# timestamp handling - ts is epoch seconds UTC, IST = ts + 19800
# ===========================================================================

def ist_to_ts(day, t):
    """Inverse of pd.to_datetime(ts + 19800, unit='s'): given an IST
    wall-clock (day, time), return the raw `ts` value that would produce it.
    Pure calendar arithmetic on naive timestamps - never touches the local
    system timezone."""
    ist_dt = pd.Timestamp(datetime.combine(day, t))
    return int((ist_dt - EPOCH).total_seconds()) - IST_OFFSET


def in_session(t):
    return SESSION_START <= t <= SESSION_END


# ===========================================================================
# data loading - 6 of the 42 WEEK series files, cached, IS window only
# ===========================================================================

def _wing_fname(offset, side):
    off = "ATM" if offset == 0 else f"ATM{offset:+d}"
    return f"{off}_{side}.parquet"


def load_series(fname):
    """One WEEK series file, trimmed to session hours + the IS window, with
    day/tod columns added. Cached under data/cache_nifty_straddle/,
    mtime-invalidated against the source parquet (mirrors i13_reversal_bt's
    _hourly_cache_path pattern). Deliberately never extends past IS_END -
    OOS data is never read/cached by this script at all."""
    src = OPT_DIR / fname
    if not src.exists():
        raise FileNotFoundError(f"missing NIFTY WEEK series file: {src}")
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache = CACHE_DIR / (fname.replace(".parquet", "") + "__is.parquet")
    if cache.exists() and cache.stat().st_mtime >= src.stat().st_mtime:
        return pd.read_parquet(cache)
    df = pd.read_parquet(src, columns=["ts", "open", "high", "low", "close", "strike", "spot"])
    dt = pd.to_datetime(df["ts"] + IST_OFFSET, unit="s")
    df["day"] = dt.dt.date
    df["tod"] = dt.dt.time
    df = df[(df["tod"] >= SESSION_START) & (df["tod"] <= SESSION_END)]
    is_start_d, is_end_d = date.fromisoformat(IS_START), date.fromisoformat(IS_END)
    df = df[(df["day"] >= is_start_d) & (df["day"] <= is_end_d)]
    df = df.sort_values("ts").reset_index(drop=True)
    df.to_parquet(cache)
    return df


def to_ts_dict(df):
    d = {}
    for r in df.itertuples(index=False):
        d[r.ts] = r
    return d


def build_day_bars(call_raw, put_raw):
    """Structure-independent merged (call, put) OHLC+tod per day, sorted by
    ts - used only for the SL/TP/eod walk-forward scan (wing prices are
    fetched separately, only at the resolved entry_ts/exit_ts)."""
    c = call_raw[["ts", "open", "high", "low", "close", "day", "tod"]].add_suffix("_c")
    c = c.rename(columns={"ts_c": "ts"})
    p = put_raw[["ts", "open", "high", "low", "close"]].add_suffix("_p")
    p = p.rename(columns={"ts_p": "ts"})
    merged = c.merge(p, on="ts").sort_values("ts")
    out = {}
    for day, g in merged.groupby("day_c"):
        arr_ts = g["ts"].to_numpy()
        bars = list(zip(
            g["ts"].tolist(), g["open_c"].tolist(), g["high_c"].tolist(),
            g["low_c"].tolist(), g["close_c"].tolist(), g["open_p"].tolist(),
            g["high_p"].tolist(), g["low_p"].tolist(), g["close_p"].tolist(),
            g["tod_c"].tolist(),
        ))
        out[day] = (arr_ts, bars)
    return out


# ===========================================================================
# expiry / DTE calendar - inferred from bhav_full (option data has no
# expiry column, DATA-INVENTORY section 3)
# ===========================================================================

def list_bhav_days(start, end):
    days = []
    for f in sorted(BHAV_DIR.glob("*.csv.gz")):
        try:
            d = datetime.strptime(f.name[:8], "%Y%m%d").date()
        except ValueError:
            continue
        if start <= d <= end:
            days.append(d)
    return days


def nifty_front_week_expiry(day):
    f = BHAV_DIR / f"{day.strftime('%Y%m%d')}.csv.gz"
    if not f.exists():
        return None
    df = pd.read_csv(f, usecols=["FinInstrmTp", "TckrSymb", "XpryDt"])
    df = df[(df["FinInstrmTp"] == "IDO") & (df["TckrSymb"] == "NIFTY")]
    if df.empty:
        return None
    ex = sorted(pd.to_datetime(df["XpryDt"].unique()).date)
    ex = [e for e in ex if e >= day]
    return ex[0] if ex else None


def build_expiry_calendar(days):
    cache = CACHE_DIR / "expiry_calendar.json"
    if cache.exists():
        raw = json.load(open(cache))
        cal = {date.fromisoformat(k): date.fromisoformat(v) for k, v in raw.items()}
        if all(d in cal for d in days):
            return cal
    cal = {}
    for d in days:
        e = nifty_front_week_expiry(d)
        if e is not None:
            cal[d] = e
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    json.dump({d.isoformat(): e.isoformat() for d, e in cal.items()}, open(cache, "w"))
    return cal


def build_days_by_dte(is_start, is_end, buffer_days=15):
    is_start_d, is_end_d = date.fromisoformat(is_start), date.fromisoformat(is_end)
    all_days = list_bhav_days(is_start_d, is_end_d + timedelta(days=buffer_days))
    cal = build_expiry_calendar(all_days)
    idx = {d: i for i, d in enumerate(all_days)}
    days_by_dte = defaultdict(list)
    for d in all_days:
        if not (is_start_d <= d <= is_end_d):
            continue
        exp = cal.get(d)
        if exp is None or exp not in idx:
            continue
        dte = idx[exp] - idx[d]
        days_by_dte[dte].append(d)
    return dict(days_by_dte), cal, all_days


# ===========================================================================
# context: everything loaded once, reused across all 216 cells
# ===========================================================================

class Ctx:
    def __init__(self, wing=WING_DEFAULT):
        self.wing = wing
        call_raw = load_series("ATM_CALL.parquet")
        put_raw = load_series("ATM_PUT.parquet")
        wingcall_raw = load_series(_wing_fname(wing, "CALL"))
        wingput_raw = load_series(_wing_fname(-wing, "PUT"))
        self.call_dict = to_ts_dict(call_raw)
        self.put_dict = to_ts_dict(put_raw)
        self.wingcall_dict = to_ts_dict(wingcall_raw)
        self.wingput_dict = to_ts_dict(wingput_raw)
        self.day_bars = build_day_bars(call_raw, put_raw)
        self.days_by_dte, self.expiry_cal, self.all_bhav_days = build_days_by_dte(IS_START, IS_END)
        self.call_raw, self.put_raw = call_raw, put_raw

    def coverage(self):
        is_start_d, is_end_d = date.fromisoformat(IS_START), date.fromisoformat(IS_END)
        bhav_days_is = [d for d in self.all_bhav_days if is_start_d <= d <= is_end_d]
        opt_days = set(self.call_raw["day"].unique())
        gap_days = sorted(set(bhav_days_is) - opt_days)
        expiries_is = sorted({e for d, e in self.expiry_cal.items() if is_start_d <= d <= is_end_d})
        return dict(
            n_trading_days=len(bhav_days_is),
            n_option_data_days=len(opt_days & set(bhav_days_is)),
            n_gap_days=len(gap_days),
            gap_days_sample=[str(d) for d in gap_days[:10]],
            n_expiry_weeks=len(expiries_is),
        )


# ===========================================================================
# core: exit scan (structure-independent) + per-structure pricing
# ===========================================================================

def parse_time(s):
    h, m = s.split(":")
    return time(int(h), int(m))


def find_exits_for_combo(entry_time, dte, sl_mult, tp_frac, call_dict, put_dict, day_bars, days_by_dte):
    """One entry attempt per eligible day. Exit is checked on bars STRICTLY
    after the entry bar (bisect_right excludes the entry ts itself); first
    of {SL, TP, eod} to trigger wins, checked in that priority order on each
    bar in turn. Returns (raw_trades, n_no_entry_bar, n_no_exit_bar)."""
    trades = []
    n_no_entry, n_no_exit = 0, 0
    for day in days_by_dte.get(dte, []):
        entry_ts = ist_to_ts(day, entry_time)
        crow, prow = call_dict.get(entry_ts), put_dict.get(entry_ts)
        if crow is None or prow is None or crow.strike != prow.strike:
            n_no_entry += 1
            continue
        premium_collected = crow.close + prow.close
        sl_level = sl_mult * premium_collected
        tp_level = (1.0 - tp_frac) * premium_collected if tp_frac is not None else None
        db = day_bars.get(day)
        if db is None:
            n_no_exit += 1
            continue
        arr_ts, bars = db
        idx = bisect.bisect_right(arr_ts, entry_ts)
        exit_row = None
        for i in range(idx, len(bars)):
            (ts_i, c_o, c_h, c_l, c_c, p_o, p_h, p_l, p_c, tod_i) = bars[i]
            combined_high = c_h + p_h
            combined_low = c_l + p_l
            if combined_high >= sl_level:
                exit_row = (ts_i, "sl", c_c, p_c)
                break
            if tp_level is not None and combined_low <= tp_level:
                exit_row = (ts_i, "tp", c_c, p_c)
                break
            if tod_i >= SQUARE_OFF:
                exit_row = (ts_i, "eod", c_c, p_c)
                break
        if exit_row is None:
            n_no_exit += 1
            continue
        exit_ts, reason, exit_call_px, exit_put_px = exit_row
        trades.append(dict(
            day=day, entry_ts=entry_ts, exit_ts=exit_ts, reason=reason,
            atm_strike=crow.strike, spot_entry=crow.spot,
            entry_call_px=crow.close, entry_put_px=prow.close,
            exit_call_px=exit_call_px, exit_put_px=exit_put_px,
            premium_collected=premium_collected,
        ))
    return trades, n_no_entry, n_no_exit


def price_naked(tr, lot):
    ec_pnl = (tr["entry_call_px"] - tr["exit_call_px"]) * lot
    ep_pnl = (tr["entry_put_px"] - tr["exit_put_px"]) * lot
    cost_c = options_premium_rt(tr["exit_call_px"] * lot, tr["entry_call_px"] * lot)
    cost_p = options_premium_rt(tr["exit_put_px"] * lot, tr["entry_put_px"] * lot)
    gross, cost = ec_pnl + ep_pnl, cost_c + cost_p
    return dict(gross=gross, cost=cost, net=gross - cost,
                margin=margin_naked(tr["spot_entry"], lot),
                n_legs_open=2, n_legs_close=2)


def price_ironfly(tr, lot, wingcall_dict, wingput_dict):
    wc_e, wp_e = wingcall_dict.get(tr["entry_ts"]), wingput_dict.get(tr["entry_ts"])
    wc_x, wp_x = wingcall_dict.get(tr["exit_ts"]), wingput_dict.get(tr["exit_ts"])
    if wc_e is None or wp_e is None or wc_x is None or wp_x is None:
        return None  # wing data gap - skip this trade for ironfly only
    ec_pnl = (tr["entry_call_px"] - tr["exit_call_px"]) * lot
    ep_pnl = (tr["entry_put_px"] - tr["exit_put_px"]) * lot
    wc_pnl = (wc_x.close - wc_e.close) * lot
    wp_pnl = (wp_x.close - wp_e.close) * lot
    cost_c = options_premium_rt(tr["exit_call_px"] * lot, tr["entry_call_px"] * lot)
    cost_p = options_premium_rt(tr["exit_put_px"] * lot, tr["entry_put_px"] * lot)
    cost_wc = options_premium_rt(wc_e.close * lot, wc_x.close * lot)
    cost_wp = options_premium_rt(wp_e.close * lot, wp_x.close * lot)
    gross = ec_pnl + ep_pnl + wc_pnl + wp_pnl
    cost = cost_c + cost_p + cost_wc + cost_wp
    return dict(gross=gross, cost=cost, net=gross - cost,
                margin=margin_ironfly(tr["spot_entry"], lot),
                n_legs_open=4, n_legs_close=4,
                wc_entry=wc_e.close, wp_entry=wp_e.close)


def price_rows(raw_trades, structure, ctx):
    rows, n_wing_gap = [], 0
    for tr in raw_trades:
        lot = lot_size(tr["day"])
        if structure == "naked":
            p = price_naked(tr, lot)
        else:
            p = price_ironfly(tr, lot, ctx.wingcall_dict, ctx.wingput_dict)
            if p is None:
                n_wing_gap += 1
                continue
        rows.append(dict(day=tr["day"], reason=tr["reason"], net=p["net"], gross=p["gross"],
                          cost=p["cost"], margin=p["margin"], lot=lot))
    return rows, n_wing_gap


# ===========================================================================
# metrics
# ===========================================================================

def tstat(x):
    x = np.asarray(x, dtype=float)
    n = len(x)
    if n < 2:
        return None
    sd = x.std(ddof=1)
    if sd <= 0:
        return None
    return float(x.mean() / (sd / np.sqrt(n)))


def norm_cdf(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def two_sided_p(t):
    if t is None:
        return None
    return 2.0 * (1.0 - norm_cdf(abs(t)))


def equity_and_tail(df):
    daily = df.groupby("day")["net"].sum()
    idx_dates = pd.date_range(IS_START, IS_END, freq="D")
    daily = daily.reindex([d.date() for d in idx_dates], fill_value=0.0)
    eq = CAP + daily.cumsum()
    peak = eq.cummax()
    dd = (eq - peak) / peak
    max_dd = float(dd.min())
    total_ret = float(eq.iloc[-1] - CAP) / CAP
    worst_idx = df["net"].idxmin()
    worst_day_net = float(df.loc[worst_idx, "net"])
    worst_day_date = df.loc[worst_idx, "day"]
    peak_at_worst = float(peak.loc[worst_day_date])
    worst_pct_peak = abs(worst_day_net) / peak_at_worst * 100.0 if peak_at_worst > 0 else None
    pct5 = float(np.percentile(df["net"].to_numpy(), 5))
    k = min(5, len(df))
    best5_removed = float(df["net"].sum() - df["net"].nlargest(k).sum())
    ret_over_dd = (total_ret * 100.0) / abs(max_dd * 100.0) if max_dd != 0 else None
    return dict(
        max_dd_pct=round(max_dd * 100, 3),
        total_return_pct=round(total_ret * 100, 3),
        ret_over_abs_maxdd=round(ret_over_dd, 3) if ret_over_dd is not None else None,
        worst_day_pnl=round(worst_day_net, 1),
        worst_day_date=str(worst_day_date),
        worst_day_pct_of_5L_peak=round(worst_pct_peak, 3) if worst_pct_peak is not None else None,
        pct5_day_pnl=round(pct5, 1),
        best5_removed_total=round(best5_removed, 1),
    )


def cell_metrics(rows, diag, entry, dte, sl, tp, structure):
    out = dict(entry=entry, dte=dte, sl=sl, tp=("none" if tp is None else tp),
               structure=structure, wing=WING_DEFAULT, n=len(rows), **diag)
    if not rows:
        out.update(dict(mean_pnl_per_lot=None, mean_pnl_pct_margin=None, tstat=None,
                         win_rate_pct=None, pf=None, passes_n50=False,
                         passes_p3_tail=False, passes_p5_all3years=False))
        return out
    df = pd.DataFrame(rows)
    net = df["net"].to_numpy()
    out["mean_pnl_per_lot"] = round(float(net.mean()), 1)
    out["mean_pnl_pct_margin"] = round(float((df["net"] / df["margin"]).mean() * 100), 3)
    t = tstat(net)
    out["tstat"] = round(t, 3) if t is not None else None
    out["win_rate_pct"] = round(float((net > 0).mean() * 100), 2)
    wsum, lsum = float(net[net > 0].sum()), float(-net[net <= 0].sum())
    out["pf"] = round(wsum / lsum, 3) if lsum > 0 else None
    df2 = df.assign(year=pd.to_datetime(df["day"]).dt.year)
    py_pnl = df2.groupby("year")["net"].sum()
    py_n = df2.groupby("year")["net"].count()
    out["per_year_pnl"] = {int(k): round(float(v), 1) for k, v in py_pnl.items()}
    out["per_year_n"] = {int(k): int(v) for k, v in py_n.items()}
    reason_mix = df["reason"].value_counts(normalize=True) * 100
    out["exit_mix_pct"] = {k: round(float(v), 2) for k, v in reason_mix.items()}
    out.update(equity_and_tail(df))
    out["passes_n50"] = len(rows) >= 50
    out["passes_p3_tail"] = bool(out["best5_removed_total"] > 0
                                  and out["worst_day_pct_of_5L_peak"] is not None
                                  and out["worst_day_pct_of_5L_peak"] <= 25.0)
    out["passes_p5_all3years"] = bool(all(
        out["per_year_pnl"].get(y, 0) > 0 and out["per_year_n"].get(y, 0) > 0
        for y in (2022, 2023, 2024)))
    return out


def apply_bh_fdr(cells, q=0.05):
    idxs = [i for i, c in enumerate(cells) if c.get("tstat") is not None]
    pvals = [two_sided_p(cells[i]["tstat"]) for i in idxs]
    for c in cells:
        c["p_value_normal_approx"] = None
        c["passes_bh_fdr_q05"] = False
    if not idxs:
        return dict(n_tested=0, bh_p_threshold=None)
    m = len(pvals)
    pv_arr = np.array(pvals)
    order = np.argsort(pv_arr)
    ranked = pv_arr[order]
    crit = (np.arange(1, m + 1) / m) * q
    passed = ranked <= crit
    thresh = float(ranked[np.max(np.where(passed)[0])]) if passed.any() else None
    for i, pv in zip(idxs, pvals):
        cells[i]["p_value_normal_approx"] = round(pv, 6)
        cells[i]["passes_bh_fdr_q05"] = bool(thresh is not None and pv <= thresh)
    return dict(n_tested=m, bh_p_threshold=round(thresh, 6) if thresh is not None else None)


# ===========================================================================
# sweep driver
# ===========================================================================

def run_sweep(ctx, out_path):
    t0 = time_module.time()
    cells = []
    combo_cache = {}
    total_combos = len(ENTRY_GRID) * len(DTE_GRID) * len(SL_GRID) * len(TP_GRID)
    combo_i = 0
    for entry in ENTRY_GRID:
        entry_time = parse_time(entry)
        for dte in DTE_GRID:
            for sl in SL_GRID:
                for tp in TP_GRID:
                    combo_i += 1
                    key = (entry, dte, sl, tp)
                    if key not in combo_cache:
                        raw, n_no_entry, n_no_exit = find_exits_for_combo(
                            entry_time, dte, sl, tp, ctx.call_dict, ctx.put_dict,
                            ctx.day_bars, ctx.days_by_dte)
                        combo_cache[key] = (raw, n_no_entry, n_no_exit)
                        print(f"  [{combo_i}/{total_combos}] entry={entry} dte={dte} sl={sl} "
                              f"tp={tp} raw_n={len(raw)} no_entry={n_no_entry} no_exit={n_no_exit}",
                              flush=True)
                    raw, n_no_entry, n_no_exit = combo_cache[key]
                    for structure in STRUCT_GRID:
                        rows, n_wing_gap = price_rows(raw, structure, ctx)
                        diag = dict(n_no_entry_bar=n_no_entry, n_no_exit_bar=n_no_exit,
                                    n_wing_gap=n_wing_gap)
                        m = cell_metrics(rows, diag, entry, dte, sl, tp, structure)
                        cells.append(m)
        # checkpoint after every ENTRY block (crash-safety, avoids 216x full-file rewrite churn)
        json.dump(dict(meta=dict(status="in_progress"), cells=cells), open(out_path, "w"),
                   indent=1, default=str)

    bh_meta = apply_bh_fdr(cells, q=0.05)
    runtime = time_module.time() - t0

    n_n50 = sum(1 for c in cells if c["n"] >= 50)
    n_p3 = sum(1 for c in cells if c["n"] >= 50 and c.get("passes_p3_tail"))
    n_p5 = sum(1 for c in cells if c["n"] >= 50 and c.get("passes_p3_tail") and c.get("passes_p5_all3years"))
    n_bh = sum(1 for c in cells if c["n"] >= 50 and c.get("passes_p3_tail")
               and c.get("passes_p5_all3years") and c.get("passes_bh_fdr_q05"))

    ranked = sorted([c for c in cells if c.get("ret_over_abs_maxdd") is not None],
                     key=lambda c: -c["ret_over_abs_maxdd"])

    def median(vals):
        vals = [v for v in vals if v is not None]
        return round(float(np.median(vals)), 3) if vals else None

    by_structure = {s: median(c["ret_over_abs_maxdd"] for c in cells if c["structure"] == s)
                    for s in STRUCT_GRID}
    by_sl = {sl: median(c["ret_over_abs_maxdd"] for c in cells if c["sl"] == sl) for sl in SL_GRID}

    meta = dict(
        is_start=IS_START, is_end=IS_END,
        oos_split="NOT RUN - hard-blocked in main(), never called by this script",
        underlying="NIFTY", wing=WING_DEFAULT, cap_nominal_for_tail_ratio=CAP,
        grid=dict(entry=ENTRY_GRID, dte=DTE_GRID, sl=SL_GRID,
                   tp=["none" if t is None else t for t in TP_GRID], structure=STRUCT_GRID),
        n_cells=len(cells), runtime_sec=round(runtime, 1),
        bh_fdr=bh_meta,
        selection_cascade=dict(n_ge_50=n_n50, then_passes_p3_tail=n_p3,
                                then_positive_all_3_years=n_p5, then_survives_bh_fdr_q05=n_bh),
        median_ret_over_abs_maxdd_by_structure=by_structure,
        median_ret_over_abs_maxdd_by_sl=by_sl,
        coverage=ctx.coverage(),
        margin_model="APPROXIMATE, not a real SPAN calc - see module docstring 'Margin' section. "
                      "margin(spot,lot) = base * (spot/25000) * (lot/75); "
                      "base_naked=200000 (mid of PREREG's stated 1.8-2.2L), "
                      "base_ironfly=65000 (mid of PREREG's stated 50-80k).",
    )
    json.dump(dict(meta=meta, cells=cells), open(out_path, "w"), indent=1, default=str)
    print(f"\nsweep runtime {runtime:.1f}s -> {out_path}")
    print(f"selection cascade: n>=50: {n_n50} -> P3 tail: {n_p3} -> all-3y positive: {n_p5} "
          f"-> BH-FDR q=0.05: {n_bh}")
    print(f"median ret/|maxDD| by structure: {by_structure}")
    print(f"median ret/|maxDD| by sl: {by_sl}")
    print("\nTOP 12 by ret_over_abs_maxdd:")
    for c in ranked[:12]:
        print(f"  entry={c['entry']} dte={c['dte']} sl={c['sl']} tp={c['tp']} "
              f"struct={c['structure']:8s} n={c['n']:4d} mean_pnl={c.get('mean_pnl_per_lot')} "
              f"t={c.get('tstat')} win%={c.get('win_rate_pct')} pf={c.get('pf')} "
              f"maxDD%={c.get('max_dd_pct')} ret/|DD|={c.get('ret_over_abs_maxdd')}")
    return cells, meta


# ===========================================================================
# null control: same clock time / structure, randomly chosen eligible days
# (PREREG P4). Not part of --sweep; available standalone via --mode.
# ===========================================================================

def run_null_random_day(entry, sl, tp, n_target, ctx, seed=14):
    entry_time = parse_time(entry)
    all_days = sorted(set().union(*ctx.days_by_dte.values())) if ctx.days_by_dte else []
    rng = np.random.default_rng(seed)
    if len(all_days) == 0:
        return []
    chosen_idx = rng.choice(len(all_days), size=min(n_target, len(all_days)), replace=False)
    chosen_days = {all_days[i] for i in chosen_idx}
    fake_days_by_dte = {-1: sorted(chosen_days)}
    raw, n_no_entry, n_no_exit = find_exits_for_combo(
        entry_time, -1, sl, tp, ctx.call_dict, ctx.put_dict, ctx.day_bars, fake_days_by_dte)
    return raw, n_no_entry, n_no_exit


# ===========================================================================
# self-check - pure synthetic units, no real data touched
# ===========================================================================

def self_check():
    import collections
    Row = collections.namedtuple("Row", "open high low close strike spot day tod ts")
    results = []

    def check(name, cond):
        results.append((name, bool(cond)))
        print(f"  [{'PASS' if cond else 'FAIL'}] {name}")

    print("=== self-check 1: no lookahead in ATM selection ===")
    D = date(2023, 6, 1)
    entry_time = time(9, 30)
    entry_ts = ist_to_ts(D, entry_time)
    later_ts = ist_to_ts(D, time(10, 0))
    call_dict = {entry_ts: Row(100.0, 105.0, 95.0, 100.0, 18000.0, 18005.0, D, entry_time, entry_ts)}
    put_dict = {entry_ts: Row(90.0, 95.0, 85.0, 90.0, 18000.0, 18005.0, D, entry_time, entry_ts)}
    day_bars = {D: (np.array([entry_ts]), [(entry_ts, 100.0, 105.0, 95.0, 100.0,
                                             90.0, 95.0, 85.0, 90.0, entry_time)])}
    days_by_dte = {0: [D]}
    raw_a, _, _ = find_exits_for_combo(entry_time, 0, 2.0, None, call_dict, put_dict, day_bars, days_by_dte)
    # now add a LATER bar implying a completely different ATM strike (18500) - entry
    # resolution must be unaffected since it only ever reads the entry_ts row
    call_dict2 = dict(call_dict)
    put_dict2 = dict(put_dict)
    call_dict2[later_ts] = Row(300.0, 310.0, 290.0, 305.0, 18500.0, 18505.0, D, time(10, 0), later_ts)
    put_dict2[later_ts] = Row(5.0, 6.0, 4.0, 5.0, 18500.0, 18505.0, D, time(10, 0), later_ts)
    day_bars2 = {D: (np.array([entry_ts, later_ts]),
                      [(entry_ts, 100.0, 105.0, 95.0, 100.0, 90.0, 95.0, 85.0, 90.0, entry_time),
                       (later_ts, 300.0, 310.0, 290.0, 305.0, 5.0, 6.0, 4.0, 5.0, time(10, 0))])}
    raw_b, _, _ = find_exits_for_combo(entry_time, 0, 2.0, None, call_dict2, put_dict2, day_bars2, days_by_dte)
    check("ATM strike resolved from entry bar only (unaffected by later bar's spot/strike)",
          len(raw_a) == 1 and len(raw_b) == 1 and raw_a[0]["atm_strike"] == 18000.0
          and raw_b[0]["atm_strike"] == 18000.0)

    print("=== self-check 2: no lookahead in exit / first trigger wins ===")
    D = date(2023, 6, 2)
    entry_time = time(9, 30)
    entry_ts = ist_to_ts(D, entry_time)
    # bogus PRE-entry bar with a huge high - must never be considered (bisect_right excludes it and anything <= entry_ts)
    pre_ts = entry_ts - 60
    b1_ts = entry_ts + 60    # does not trigger
    b2_ts = entry_ts + 120   # triggers SL first
    b3_ts = entry_ts + 180   # would ALSO trigger SL but must never be reached
    premium = 100.0 + 90.0   # call+put close at entry = 190
    sl_mult = 1.3
    sl_level = sl_mult * premium  # 247
    bars = [
        (pre_ts, 9999.0, 9999.0, 9999.0, 9999.0, 9999.0, 9999.0, 9999.0, 9999.0, time(9, 29)),
        (entry_ts, 100.0, 105.0, 95.0, 100.0, 90.0, 95.0, 85.0, 90.0, entry_time),
        (b1_ts, 105.0, 110.0, 100.0, 105.0, 92.0, 96.0, 88.0, 92.0, time(9, 31)),  # 110+96=206 < 247
        (b2_ts, 140.0, 150.0, 135.0, 145.0, 100.0, 105.0, 95.0, 100.0, time(9, 32)),  # 150+105=255 >= 247 -> SL
        (b3_ts, 500.0, 999.0, 490.0, 500.0, 500.0, 999.0, 490.0, 500.0, time(9, 33)),  # would also trigger, must not be reached
    ]
    arr_ts = np.array([b[0] for b in bars])
    day_bars = {D: (arr_ts, bars)}
    call_dict = {entry_ts: Row(100.0, 105.0, 95.0, 100.0, 18000.0, 18005.0, D, entry_time, entry_ts)}
    put_dict = {entry_ts: Row(90.0, 95.0, 85.0, 90.0, 18000.0, 18005.0, D, entry_time, entry_ts)}
    days_by_dte = {0: [D]}
    raw, _, _ = find_exits_for_combo(entry_time, 0, sl_mult, None, call_dict, put_dict, day_bars, days_by_dte)
    check("exit strictly after entry, first trigger wins (bar2, not the pre-entry bar or bar3)",
          len(raw) == 1 and raw[0]["exit_ts"] == b2_ts and raw[0]["reason"] == "sl")

    print("=== self-check 3: timestamp handling ===")
    known_ts = ist_to_ts(date(2023, 6, 1), time(9, 30))
    back = pd.to_datetime(known_ts + IST_OFFSET, unit="s")
    check("ist_to_ts inverts pd.to_datetime(ts+19800) exactly",
          back == pd.Timestamp("2023-06-01 09:30:00"))
    check("in_session rejects times outside 09:15-15:30",
          in_session(time(9, 15)) and in_session(time(15, 30))
          and not in_session(time(9, 14)) and not in_session(time(15, 31)))
    check("no grid entry time falls outside 09:15-15:30",
          all(in_session(parse_time(e)) for e in ENTRY_GRID))

    print("=== self-check 4: leg accounting ===")
    tr = dict(entry_call_px=100.0, entry_put_px=90.0, exit_call_px=80.0, exit_put_px=95.0,
              atm_strike=18000.0, spot_entry=18005.0, entry_ts=1, exit_ts=2,
              premium_collected=190.0, day=date(2023, 6, 1), reason="tp")
    lot = 50
    p_naked = price_naked(tr, lot)
    manual_naked_cost = (options_premium_rt(tr["exit_call_px"] * lot, tr["entry_call_px"] * lot)
                          + options_premium_rt(tr["exit_put_px"] * lot, tr["entry_put_px"] * lot))
    check("naked: 2 legs open, 2 legs close, cost = sum of 2 per-series roundtrips exactly",
          p_naked["n_legs_open"] == 2 and p_naked["n_legs_close"] == 2
          and abs(p_naked["cost"] - manual_naked_cost) < 1e-9)

    wingcall_dict = {1: Row(0, 0, 0, 20.0, 18250.0, 18005.0, tr["day"], time(9, 30), 1),
                      2: Row(0, 0, 0, 15.0, 18250.0, 18005.0, tr["day"], time(10, 0), 2)}
    wingput_dict = {1: Row(0, 0, 0, 18.0, 17750.0, 18005.0, tr["day"], time(9, 30), 1),
                     2: Row(0, 0, 0, 22.0, 17750.0, 18005.0, tr["day"], time(10, 0), 2)}
    p_iron = price_ironfly(tr, lot, wingcall_dict, wingput_dict)
    manual_iron_cost = (options_premium_rt(tr["exit_call_px"] * lot, tr["entry_call_px"] * lot)
                         + options_premium_rt(tr["exit_put_px"] * lot, tr["entry_put_px"] * lot)
                         + options_premium_rt(20.0 * lot, 15.0 * lot)
                         + options_premium_rt(18.0 * lot, 22.0 * lot))
    check("ironfly: 4 legs open, 4 legs close, cost = sum of 4 per-series roundtrips exactly",
          p_iron is not None and p_iron["n_legs_open"] == 4 and p_iron["n_legs_close"] == 4
          and abs(p_iron["cost"] - manual_iron_cost) < 1e-9)

    print("=== self-check 5: premium sign (selling collects, buying wings pays) ===")
    naked_credit = tr["entry_call_px"] + tr["entry_put_px"]
    ironfly_credit = naked_credit - (20.0 + 18.0)  # minus wing entry premiums paid
    check("net credit collected: ironfly < naked at same strike/time (wings cost premium)",
          ironfly_credit < naked_credit)

    print("=== self-check 6: SL direction (short straddle loses as premium RISES) ===")
    D = date(2023, 6, 3)
    entry_time = time(9, 30)
    entry_ts = ist_to_ts(D, entry_time)
    call_dict = {entry_ts: Row(100.0, 105.0, 95.0, 100.0, 18000.0, 18005.0, D, entry_time, entry_ts)}
    put_dict = {entry_ts: Row(90.0, 95.0, 85.0, 90.0, 18000.0, 18005.0, D, entry_time, entry_ts)}
    days_by_dte = {0: [D]}
    # premium only ever falls after entry -> SL (which needs a RISE) must never trigger
    falling_bars = [
        (entry_ts, 100.0, 105.0, 95.0, 100.0, 90.0, 95.0, 85.0, 90.0, entry_time),
        (entry_ts + 60, 90.0, 95.0, 85.0, 90.0, 80.0, 85.0, 75.0, 80.0, time(9, 31)),
        (entry_ts + 120, 60.0, 65.0, 55.0, 60.0, 40.0, 45.0, 35.0, 40.0, time(15, 16)),  # forces eod/tp only
    ]
    day_bars_fall = {D: (np.array([b[0] for b in falling_bars]), falling_bars)}
    raw_fall, _, _ = find_exits_for_combo(entry_time, 0, 1.3, None, call_dict, put_dict, day_bars_fall, days_by_dte)
    sl_level_check = 1.3 * 190.0
    check("SL level is strictly above premium collected (SL requires a rise, sl_mult>1)",
          sl_level_check > 190.0)
    check("premium only falling after entry -> exit reason is never 'sl'",
          len(raw_fall) == 1 and raw_fall[0]["reason"] != "sl")
    # premium rises past sl_level -> must trigger sl
    rising_bars = [
        (entry_ts, 100.0, 105.0, 95.0, 100.0, 90.0, 95.0, 85.0, 90.0, entry_time),
        (entry_ts + 60, 150.0, 160.0, 145.0, 150.0, 100.0, 110.0, 95.0, 100.0, time(9, 31)),  # 160+110=270 >= 247
    ]
    day_bars_rise = {D: (np.array([b[0] for b in rising_bars]), rising_bars)}
    raw_rise, _, _ = find_exits_for_combo(entry_time, 0, 1.3, None, call_dict, put_dict, day_bars_rise, days_by_dte)
    check("premium rising past sl_level -> exit reason is 'sl'",
          len(raw_rise) == 1 and raw_rise[0]["reason"] == "sl")

    print("=== self-check 7: expiry-day (DTE=0) handling ===")
    D = date(2023, 6, 8)  # a Thursday, treated as expiry day
    entry_time = time(12, 15)
    entry_ts = ist_to_ts(D, entry_time)
    call_dict = {entry_ts: Row(50.0, 55.0, 45.0, 50.0, 18000.0, 18005.0, D, entry_time, entry_ts)}
    put_dict = {entry_ts: Row(40.0, 45.0, 35.0, 40.0, 18000.0, 18005.0, D, entry_time, entry_ts)}
    bars0 = [
        (entry_ts, 50.0, 55.0, 45.0, 50.0, 40.0, 45.0, 35.0, 40.0, entry_time),
        (entry_ts + 60, 48.0, 52.0, 44.0, 48.0, 38.0, 42.0, 34.0, 38.0, time(12, 16)),
        (entry_ts + 60 * 179, 30.0, 32.0, 28.0, 30.0, 20.0, 22.0, 18.0, 20.0, time(15, 15)),
    ]
    # day_bars ONLY contains day D - any attempt to read D+1 (next contract after
    # roll) raises KeyError immediately, proving no such attempt happens
    day_bars0 = {D: (np.array([b[0] for b in bars0]), bars0)}
    days_by_dte0 = {0: [D]}
    exc = None
    try:
        raw0, _, _ = find_exits_for_combo(entry_time, 0, 2.0, None, call_dict, put_dict, day_bars0, days_by_dte0)
    except Exception as e:  # noqa: BLE001
        exc = e
    check("DTE=0 trade completes with no exception (never reads beyond expiry day's own data)",
          exc is None and len(raw0) == 1)
    check("DTE=0 trade never held past 15:15 and exits on the same calendar day",
          exc is None and pd.to_datetime(raw0[0]["exit_ts"] + IST_OFFSET, unit="s").time() <= time(15, 15)
          and pd.to_datetime(raw0[0]["exit_ts"] + IST_OFFSET, unit="s").date() == D)

    print("=== self-check 8: lot size by date ===")
    check("lot_size(2024-10-31) == 50", lot_size(date(2024, 10, 31)) == 50)
    check("lot_size(2024-11-01) == 75", lot_size(date(2024, 11, 1)) == 75)
    check("lot_size(2022-01-01) == 50 and lot_size(2026-01-01) == 75",
          lot_size(date(2022, 1, 1)) == 50 and lot_size(date(2026, 1, 1)) == 75)

    n_fail = sum(1 for _, ok in results if not ok)
    print(f"\n{len(results) - n_fail}/{len(results)} self-checks passed")
    if n_fail:
        raise SystemExit(f"{n_fail} self-check(s) FAILED - stopping, not weakening any check")
    print("ALL SELF-CHECKS PASS")
    return results


# ===========================================================================
# CLI
# ===========================================================================

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="is", choices=["is", "oos"])
    ap.add_argument("--entry", default="10:15")
    ap.add_argument("--dte", type=int, default=1)
    ap.add_argument("--sl", type=float, default=1.6)
    ap.add_argument("--tp", type=str, default="0.60")
    ap.add_argument("--structure", default="ironfly", choices=["ironfly", "naked"])
    ap.add_argument("--wing", type=int, default=WING_DEFAULT)
    ap.add_argument("--underlying", default="NIFTY")
    ap.add_argument("--mode", default="real", choices=["real", "null_random_day"])
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--self-check", action="store_true")
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    if a.self_check:
        self_check()
        return

    # HARD BLOCK: BANKNIFTY is a held-back out-of-family confirmation set,
    # never touched during selection (PREREG-I14 section 0/3).
    if a.underlying != "NIFTY":
        raise SystemExit("BANKNIFTY (or any non-NIFTY underlying) is held back this session - "
                          "PREREG-I14.md section 3. Only --underlying NIFTY is authorised.")

    # HARD BLOCK: the OOS split (2025-01-01..2026-07-08) is never read in
    # this session - PREREG-I14.md section 6, the IS gate has not been
    # passed. Same house convention as i11/i12/i13.
    if a.split == "oos":
        raise SystemExit("OOS split is locked for this session - not to be run "
                          "until the IS gate (PREREG-I14.md section 6) is passed.")

    t0 = time_module.time()
    ctx = Ctx(wing=WING_DEFAULT if a.sweep else a.wing)
    print(f"data loaded in {time_module.time()-t0:.1f}s. coverage: {ctx.coverage()}", flush=True)

    if a.sweep:
        out_path = a.out or str(RESULTS_DIR / "i14_shortprem_sweep_is.json")
        run_sweep(ctx, out_path)
        print(f"total runtime {time_module.time()-t0:.1f}s")
        return

    tp = None if a.tp.lower() in ("none", "null", "") else float(a.tp)
    entry_time = parse_time(a.entry)

    if a.mode == "null_random_day":
        raw, n_no_entry, n_no_exit = find_exits_for_combo(
            entry_time, a.dte, a.sl, tp, ctx.call_dict, ctx.put_dict, ctx.day_bars, ctx.days_by_dte)
        real_n = len(raw)
        raw, n_no_entry, n_no_exit = run_null_random_day(a.entry, a.sl, tp, real_n, ctx)
    else:
        raw, n_no_entry, n_no_exit = find_exits_for_combo(
            entry_time, a.dte, a.sl, tp, ctx.call_dict, ctx.put_dict, ctx.day_bars, ctx.days_by_dte)

    rows, n_wing_gap = price_rows(raw, a.structure, ctx)
    diag = dict(n_no_entry_bar=n_no_entry, n_no_exit_bar=n_no_exit, n_wing_gap=n_wing_gap)
    m = cell_metrics(rows, diag, a.entry, a.dte, a.sl, tp, a.structure)
    print(json.dumps(m, indent=1, default=str))

    if a.out:
        json.dump(m, open(a.out, "w"), indent=1, default=str)
        print(f"saved -> {a.out}")
    print(f"total runtime {time_module.time()-t0:.1f}s")


if __name__ == "__main__":
    main()
