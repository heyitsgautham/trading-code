"""I7 v2 crypto structure-break study: gross-cap acceptance, exposure, daily
equity, portfolio metrics and the BTC beta hedge.

Moved out of i7_v2_bt.py unchanged; i7_v2_bt re-exports every name."""

import heapq
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "alert-system"))
from i7_v2_trades import (
    ANN_DAYS,
    CAPITAL,
)


# ---------------------------------------------------------------- cap / accept-reject
def accept_reject(trades_sorted, notional, gross_cap_dollars):
    """FCFS by entry time (ties broken by sym, already baked into the sort
    key upstream): fixed notional per position, fixed gross-exposure cap. A
    trade that would breach the cap is SKIPPED entirely, never clipped."""
    heap = []           # exit_ts of currently-open accepted positions
    gross_open = 0.0
    accepted = []
    n_skipped = 0
    for t in trades_sorted:
        e_ts = np.datetime64(t["entry_time"])
        while heap and heap[0] <= e_ts:
            heapq.heappop(heap)
            gross_open -= notional
        if gross_open + notional > gross_cap_dollars + 1e-6:
            n_skipped += 1
            continue
        heapq.heappush(heap, np.datetime64(t["exit_time"]))
        gross_open += notional
        accepted.append(t)
    return accepted, n_skipped


# ---------------------------------------------------------------- exposure (hourly sweep line)
def exposure_series(accepted, notional, start, end):
    """Hourly net/gross exposure ($) from a sweep line over accepted trades'
    HALF-OPEN [entry_time, exit_time) intervals -- grid point k counts a
    position iff entry_time <= grid[k] < exit_time. This must match
    accept_reject's own exact-instant semantics EXACTLY (a position with
    exit_ts == some other trade's entry_ts is already freed, not still
    open) -- side='left' on BOTH ends is what makes that hold when entry/
    exit land exactly on a grid point (the overwhelmingly common case,
    since entries are 60m-bar-aligned and exit = entry+48h)."""
    grid = pd.date_range(start, end, freq="1h")
    n = len(grid)
    grid_vals = grid.values
    delta_net = np.zeros(n + 1)
    delta_gross = np.zeros(n + 1)
    for t in accepted:
        s = int(np.searchsorted(grid_vals, np.datetime64(t["entry_time"]), side="left"))
        e = int(np.searchsorted(grid_vals, np.datetime64(t["exit_time"]), side="left"))
        s = max(s, 0)
        e = min(max(e, s), n)
        if e <= s:
            continue
        signed = t["dir"] * notional
        delta_net[s] += signed
        delta_net[e] -= signed
        delta_gross[s] += notional
        delta_gross[e] -= notional
    net = np.cumsum(delta_net)[:n]
    gross = np.cumsum(delta_gross)[:n]
    return grid, net, gross


# ---------------------------------------------------------------- daily pnl / equity
def daily_pnl_from_trades(accepted, notional, key="exit_time"):
    """net $ pnl per accepted trade, attributed to the calendar date of
    `key` (exit_time -- realized-at-close convention). Returns a plain
    dict(date -> $pnl) for easy independent cross-checking."""
    out = {}
    for t in accepted:
        d = pd.Timestamp(t[key]).normalize()
        out[d] = out.get(d, 0.0) + notional * t["net_bps"] / 1e4
    return out


def equity_curve(daily_pnl_dict, start, end, capital):
    idx = pd.date_range(pd.Timestamp(start).normalize(), pd.Timestamp(end).normalize(), freq="D")
    daily = pd.Series(0.0, index=idx)
    for d, v in daily_pnl_dict.items():
        if d in daily.index:
            daily.loc[d] += v
        elif d < idx[0]:
            daily.iloc[0] += v   # shouldn't happen given how start/end are chosen
        else:
            daily.iloc[-1] += v
    eq = capital + daily.cumsum()
    return daily, eq


def portfolio_metrics(daily, eq, capital):
    if len(eq) < 2:
        return dict(n_days=len(eq))
    rets = eq.pct_change().dropna()
    rets = rets.replace([np.inf, -np.inf], np.nan).dropna()
    sharpe = (float(rets.mean() / rets.std(ddof=1) * np.sqrt(ANN_DAYS))
              if len(rets) > 1 and rets.std(ddof=1) > 0 else 0.0)
    peak = eq.cummax()
    dd = (eq - peak) / peak.where(peak > 0, np.nan)
    years = max(1e-9, (eq.index[-1] - eq.index[0]).days / 365.25)
    final = float(eq.iloc[-1])
    total_return = final / capital - 1
    cagr = ((final / capital) ** (1 / years) - 1) if final > 0 else None
    return dict(
        n_days=len(eq), final_equity=round(final, 2),
        total_return_pct=round(total_return * 100, 2),
        cagr_pct=round(cagr * 100, 2) if cagr is not None else None,
        sharpe=round(sharpe, 3),
        max_dd_pct=round(float(dd.min()) * 100, 2) if dd.notna().any() else None,
        years=round(years, 2),
    )


# ---------------------------------------------------------------- beta hedge
def beta_hedge(net_exposure_grid, net_exposure, P_btc, taker_bps, slip_bps):
    """Running hedge leg in BTCUSDT: target hedge notional each hour = minus
    the book's net exposure that hour (fully neutralize), rebalanced hourly.
    Cost = round-trip bps on the hedge TURNOVER only (|delta notional|), not
    on the notional held. Uses BTCUSDT 60m opens aligned to the same grid:
    hour k's hedge P&L = hedge_notional[k] * (open[k+1]/open[k] - 1) --
    "hold what you set at this hour's open, mark to the next hour's open."
    Returns (hedge_pnl_net_of_cost array, aligned to grid, one shorter at
    the tail since the last hour has no forward return)."""
    btc_ts = pd.Series(P_btc["o"], index=pd.DatetimeIndex(P_btc["ts60"]))
    btc_open = btc_ts.reindex(net_exposure_grid, method="ffill").to_numpy(float)

    n = len(net_exposure_grid)
    rt_bps = (taker_bps + slip_bps) * 2.0
    hedge_target = -net_exposure
    hedge_pnl = np.zeros(n)
    turnover_cost = np.zeros(n)
    prev = 0.0
    for k in range(n):
        delta = hedge_target[k] - prev
        turnover_cost[k] = abs(delta) * rt_bps / 1e4
        if k < n - 1 and btc_open[k] > 0 and np.isfinite(btc_open[k + 1]):
            ret = btc_open[k + 1] / btc_open[k] - 1.0
            hedge_pnl[k] = hedge_target[k] * ret
        prev = hedge_target[k]
    return hedge_pnl - turnover_cost, turnover_cost, hedge_pnl


# ---------------------------------------------------------------- full portfolio build for one split
def build_portfolio(real_trades_split, P_by_sym, notional, gross_cap_x,
                     taker_bps, slip_bps, capital=CAPITAL):
    if not real_trades_split:
        return None
    trades_sorted = sorted(real_trades_split, key=lambda t: (t["entry_time"], t["sym"]))
    gross_cap_dollars = gross_cap_x * capital
    accepted, n_skipped = accept_reject(trades_sorted, notional, gross_cap_dollars)

    start = trades_sorted[0]["entry_time"].normalize()
    end = max(t["exit_time"] for t in accepted).normalize() if accepted else start

    daily_dict = daily_pnl_from_trades(accepted, notional, key="exit_time")
    daily, eq = equity_curve(daily_dict, start, end, capital)
    unhedged_metrics = portfolio_metrics(daily, eq, capital)

    grid, net_exp, gross_exp = exposure_series(accepted, notional, start,
                                                end + pd.Timedelta(1, unit="h"))
    net_frac = net_exp / capital
    gross_frac = gross_exp / capital
    exposure_stats = dict(
        mean_net_frac=round(float(np.mean(net_frac)), 4),
        p5_net_frac=round(float(np.percentile(net_frac, 5)), 4),
        p95_net_frac=round(float(np.percentile(net_frac, 95)), 4),
        max_gross_frac=round(float(np.max(gross_frac)), 4),
        gross_cap_x=gross_cap_x,
    )

    P_btc = P_by_sym.get("BTCUSDT")
    hedged_metrics = None
    if P_btc is not None and len(grid) > 1:
        hedge_pnl_net, turnover_cost, hedge_pnl_gross = beta_hedge(
            grid, net_exp, P_btc, taker_bps, slip_bps)
        hedge_daily = {}
        for k, ts in enumerate(grid):
            d = pd.Timestamp(ts).normalize()
            hedge_daily[d] = hedge_daily.get(d, 0.0) + float(hedge_pnl_net[k])
        combined = dict(daily_dict)
        for d, v in hedge_daily.items():
            combined[d] = combined.get(d, 0.0) + v
        daily_h, eq_h = equity_curve(combined, start, end, capital)
        hedged_metrics = portfolio_metrics(daily_h, eq_h, capital)
        hedged_metrics["hedge_gross_pnl_total"] = round(float(hedge_pnl_gross.sum()), 2)
        hedged_metrics["hedge_turnover_cost_total"] = round(float(turnover_cost.sum()), 2)

    return dict(
        n_accepted=len(accepted), n_skipped_cap=n_skipped,
        n_candidates=len(trades_sorted),
        notional=notional, capital=capital,
        unhedged=unhedged_metrics, hedged=hedged_metrics,
        exposure=exposure_stats,
        _accepted_trades=accepted,     # internal use (self-check); stripped before JSON dump
        _daily=daily, _eq=eq,
        _grid=grid, _net_exp=net_exp, _gross_exp=gross_exp,
    )
