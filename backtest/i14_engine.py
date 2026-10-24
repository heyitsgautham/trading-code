"""I14 NIFTY weekly short-premium: run context, SL/TP exit search, naked and
iron-fly pricing, and the cell statistics with BH-FDR.

Moved out of i14_shortprem_bt.py unchanged; i14_shortprem_bt re-exports every name.
See docs/PREREG-I14.md."""

import bisect
import math
import sys
from datetime import date, time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from engine.costs import options_premium_rt  # noqa: E402
from i14_data import (
    CAP,
    IS_END,
    IS_START,
    SQUARE_OFF,
    WING_DEFAULT,
    _wing_fname,
    build_day_bars,
    build_days_by_dte,
    ist_to_ts,
    load_series,
    lot_size,
    margin_ironfly,
    margin_naked,
    to_ts_dict,
)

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
