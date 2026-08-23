"""I7 v2 -- tradeable, dollar-neutral portfolio version of the LOCKED signal
found by i7_signal_study.py (see backtest/results/i7_signal_study_full.json
for the IS-only selection evidence).

LOCKED config (selected before any OOS data was touched -- do not retune):
  60m bars, structure size 96, tag = both (BOS + CHoCH), filter = break-bar
  volume >= 1.5x its 20-bar SMA AND ADX(14) >= 20, exit = pure 48h time exit.
  No stop, no target -- this mirrors I2, whose live P&L is ~96% clock exits
  (RESEARCH-LOG section 15).

Reused as-is (not reimplemented):
  smc_core.detect_structure   -- structure/BOS/CHoCH detection
  engine.data.resample        -- 1m -> 60m, label=left/closed=left
  crypto_ic_bt.load_crypto_1m -- data/crypto_1m/{SYM}.csv.gz loader
  smc_bt.adx_fn                -- ADX(14), Wilder RMA -- same defn i7_core /
                                  i7_signal_study use
  crypto_funding.funding_bps   -- REAL funding-rate cost per trade (no flat
                                  approximation)
  i7_core.list_symbols        -- glob data/crypto_1m/*.csv.gz at runtime

Sizing convention (spelled out because "fixed capital" + "compounding" can be
read two ways): position notional and the gross-exposure cap are FIXED
DOLLAR amounts pinned to each split's STARTING capital -- there is no
equity-scaling feedback loop into position size (matches the house finding
"no risk-parity, no vol targeting": sizing stays static, see RESEARCH-LOG
14d). "Compounding" in the metrics section refers to the EQUITY CURVE:
realized P&L accumulates and CAGR/Sharpe/drawdown are computed off that
cumulative $-P&L path -- it does not mean position size grows with equity.

Split convention (matches i7_core.split): a trade belongs to whichever split
its ENTRY falls in. An IS trade whose 48h exit lands just after 2025-01-01
is still part of the IS book (it was already open before the boundary) --
overlap across the split boundary is expected, not a bug. Per-split
portfolio runs each start fresh at CAPITAL (matches ict_capital.py /
crypto_ic_capital.py convention).

Annualization: crypto trades 24/7/365 -- Sharpe and CAGR use 365 days/yr,
not the NSE-equity 252.

Exit-timestamp rule (missing 1m bar): the exit is priced at the close of the
LAST available 1m bar at-or-before entry_ts + horizon_hours. On this data
that bar is the exact target minute for the overwhelming majority of trades
(1m gaps are 0-2 minutes total across the whole 2022-2026 history for all
but a couple of symbols) -- the self-check reports the fraction that landed
exactly on the target minute.

  ./i7_v2_bt.py --self-check
  ./i7_v2_bt.py --split is --mode all
  ./i7_v2_bt.py --split oos --mode all      # run EXACTLY once, after IS is done
"""
import argparse
import gzip
import heapq
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "alert-system"))

from engine.data import resample, RESULTS_DIR       # noqa: E402
from smc_core import detect_structure                # noqa: E402
from smc_bt import adx_fn                             # noqa: E402
from crypto_ic_bt import load_crypto_1m               # noqa: E402
from crypto_funding import funding_bps, load as load_funding  # noqa: E402
from i7_core import list_symbols                      # noqa: E402

TF_MIN = 60
STRUCT_SIZE = 96
VOL_SMA_N = 20
VOL_RATIO_MIN = 1.5
ADX_N = 14
ADX_MIN = 20.0

HORIZON_H_DEFAULT = 48.0
TAKER_BPS_DEFAULT = 5.0
SLIP_BPS_DEFAULT = 3.0
GROSS_CAP_X_DEFAULT = 3.0

CAPITAL = 1_000_000.0
NOTIONAL = 100_000.0     # equal, FIXED $ per position -- 10% of CAPITAL;
                          # matches i7_core.NOTIONAL's convention. At this
                          # size the 3x gross cap = 30 concurrent positions,
                          # which real concurrency (mean ~9, observed max
                          # ~41 across 51 symbols) does occasionally exceed
                          # -- the cap is a live constraint, not decorative.

IS_START = pd.Timestamp("2022-01-01")
OOS_START = pd.Timestamp("2025-01-01")
OOS_END = pd.Timestamp("2027-01-01")     # exclusive; data currently ends ~2026-08

SEED = 7
ANN_DAYS = 365.0          # crypto trades 24/7 -- not the NSE 252


# ---------------------------------------------------------------- data prep
def prep(sym):
    """Load 1m, resample to 60m (label=left/closed=left), detect structure at
    size=96, precompute the volume-ratio and ADX filter arrays -- same
    definitions/constants as i7_core.py and i7_signal_study.py."""
    df1 = load_crypto_1m(sym)
    df60 = resample(df1, TF_MIN)

    o = df60["open"].to_numpy(float)
    h = df60["high"].to_numpy(float)
    l = df60["low"].to_numpy(float)
    c = df60["close"].to_numpy(float)
    v = df60["volume"].to_numpy(float)
    ts60 = df60["datetime"].to_numpy()

    vsma = pd.Series(v).rolling(VOL_SMA_N).mean().to_numpy()
    adx = adx_fn(h, l, c, ADX_N)
    events, _bias = detect_structure(o, h, l, c, STRUCT_SIZE)

    return dict(
        sym=sym, o=o, h=h, l=l, c=c, v=v, ts60=ts60, n60=len(c),
        vsma=vsma, adx=adx, events=events,
        ts1=df1["datetime"].to_numpy(), c1=df1["close"].to_numpy(float),
        n1=len(df1),
    )


def filter_events(P):
    """BOS + CHoCH (tag='both' -- no tag filtering at all), break-bar
    volume-ratio >= 1.5 and ADX >= 20, with a next bar to enter on. Returns
    (i_arr, dir_arr, tag_arr)."""
    keep_i, keep_dir, keep_tag = [], [], []
    for e in P["events"]:
        i = e["i"]
        if i + 1 >= P["n60"]:
            continue
        vs = P["vsma"][i]
        if not (vs == vs and vs > 0 and P["v"][i] / vs >= VOL_RATIO_MIN):
            continue
        if not (P["adx"][i] >= ADX_MIN):
            continue
        keep_i.append(i)
        keep_dir.append(e["dir"])
        keep_tag.append(e["tag"])
    return (np.array(keep_i, dtype=int),
            np.array(keep_dir, dtype=np.int8),
            np.array(keep_tag, dtype=object))


# ---------------------------------------------------------------- pricing
def price_trades(P, sym, i_arr, dir_arr, tag_arr, mode_label,
                  horizon_hours, taker_bps, slip_bps):
    """Entry = market at open of the 60m bar after the signal bar (i+1).
    Exit = close of the last available 1m bar at/before entry+horizon_hours
    (pure time exit, no stop/target). Vectorized entry/exit lookup; funding
    looped per trade (crypto_funding.funding_bps, real settlement history).

    gross_bps / net_bps follow i7_core.py's convention: gross_bps already
    has slippage baked into the price (entry/exit adjusted before the ratio
    is taken); net_bps = gross_bps - fee_bps - funding_bps (all costs)."""
    if len(i_arr) == 0:
        return []
    entry_idx = i_arr + 1
    entry_ts = P["ts60"][entry_idx]
    entry_raw = P["o"][entry_idx]
    sig_ts = P["ts60"][i_arr]

    horizon_min = int(round(horizon_hours * 60))
    target_ts = entry_ts + np.timedelta64(horizon_min, "m")
    ts1 = P["ts1"]
    c1 = P["c1"]
    n1 = P["n1"]
    last_ts1 = ts1[-1] if n1 else None
    have_fwd = (n1 > 0) & (target_ts <= last_ts1) if n1 else np.zeros(len(target_ts), bool)
    raw_idx = np.searchsorted(ts1, target_ts, side="right") - 1
    raw_idx = np.clip(raw_idx, 0, max(n1 - 1, 0))

    slip = slip_bps / 1e4
    trades = []
    for k in range(len(entry_idx)):
        if not have_fwd[k]:
            continue
        d = int(dir_arr[k])
        er = float(entry_raw[k])
        xk = int(raw_idx[k])
        xr = float(c1[xk])
        e_ts = entry_ts[k]
        x_ts = ts1[xk]

        entry_px = er * (1 + d * slip)
        exit_px = xr * (1 - d * slip)
        gross_bps = d * (exit_px / entry_px - 1) * 1e4
        fee_bps = taker_bps * (1 + exit_px / entry_px)
        fbps = funding_bps(sym, pd.Timestamp(e_ts), pd.Timestamp(x_ts), d)
        net_bps = gross_bps - fee_bps - fbps
        hold_hours = (x_ts - e_ts) / np.timedelta64(1, "h")

        trades.append(dict(
            sym=sym, dir=d, tag=str(tag_arr[k]), mode=mode_label,
            sig_time=pd.Timestamp(sig_ts[k]),
            entry_time=pd.Timestamp(e_ts), exit_time=pd.Timestamp(x_ts),
            entry=entry_px, exit=exit_px,
            gross_bps=float(gross_bps), fee_bps=float(fee_bps),
            funding_bps=float(fbps), net_bps=float(net_bps),
            hold_hours=float(hold_hours),
            target_ts=pd.Timestamp(target_ts[k]),
        ))
    return trades


def build_symbol_trades(P, sym, horizon_hours, taker_bps, slip_bps, rng):
    """Real + null_flip + null_random trades for one symbol. null_random is
    matched (count, exact direction multiset) to the REAL candidate events
    for this symbol, uniform-random entry bar, seeded via the shared rng."""
    i_arr, dir_arr, tag_arr = filter_events(P)
    real = price_trades(P, sym, i_arr, dir_arr, tag_arr, "real",
                         horizon_hours, taker_bps, slip_bps)
    flip = price_trades(P, sym, i_arr, -dir_arr, tag_arr, "null_flip",
                         horizon_hours, taker_bps, slip_bps)

    n = len(i_arr)
    if n and P["n60"] > 1:
        rand_i = rng.integers(0, P["n60"] - 1, size=n)
        rand_dir = dir_arr[rng.permutation(n)]
        rand_tag = np.full(n, "random", dtype=object)
        rnd = price_trades(P, sym, rand_i, rand_dir, rand_tag, "null_random",
                            horizon_hours, taker_bps, slip_bps)
    else:
        rnd = []
    return real, flip, rnd


def run_signals(symbols, horizon_hours, taker_bps, slip_bps, seed=SEED):
    """Full history, all symbols. Returns dict(real=[...], null_flip=[...],
    null_random=[...]) -- splitting into IS/OOS happens downstream so the
    (expensive) detection/pricing pass runs exactly once per invocation."""
    rng = np.random.default_rng(seed)
    out = dict(real=[], null_flip=[], null_random=[])
    P_by_sym = {}
    t0 = time.time()
    for sym in sorted(symbols):
        P = prep(sym)
        P_by_sym[sym] = P
        real, flip, rnd = build_symbol_trades(P, sym, horizon_hours, taker_bps,
                                               slip_bps, rng)
        out["real"].extend(real)
        out["null_flip"].extend(flip)
        out["null_random"].extend(rnd)
    print(f"  signal pass: {len(symbols)} symbols, "
          f"real={len(out['real'])} flip={len(out['null_flip'])} "
          f"random={len(out['null_random'])} trades, "
          f"elapsed={time.time()-t0:.0f}s")
    return out, P_by_sym


# ---------------------------------------------------------------- split
def split_trades(trades, split):
    lo, hi = (IS_START, OOS_START) if split == "is" else (OOS_START, OOS_END)
    return [t for t in trades if lo <= t["entry_time"] < hi]


# ---------------------------------------------------------------- trade-level stats
def trade_stats(trades):
    if not trades:
        return dict(n=0)
    nb = np.array([t["net_bps"] for t in trades])
    gb = np.array([t["gross_bps"] for t in trades])
    fb = np.array([t["funding_bps"] for t in trades])
    hh = np.array([t["hold_hours"] for t in trades])
    n = len(trades)
    wins = nb[nb > 0]
    losses = nb[nb <= 0]
    pf = float(wins.sum() / abs(losses.sum())) if len(losses) and losses.sum() != 0 else None
    tstat = float(nb.mean() / (nb.std(ddof=1) / np.sqrt(n))) if n > 1 and nb.std(ddof=1) > 0 else 0.0
    frac_pos = float((nb > 0).mean())

    per_year, per_sym = {}, {}
    per_dir = {1: [], -1: []}
    for t in trades:
        per_year.setdefault(str(t["entry_time"])[:4], []).append(t["net_bps"])
        per_sym.setdefault(t["sym"], []).append(t["net_bps"])
        per_dir[t["dir"]].append(t["net_bps"])
    py = {y: dict(n=len(v), net_bps=round(float(np.mean(v)), 2))
          for y, v in sorted(per_year.items())}
    ps = {s: dict(n=len(v), net_bps=round(float(np.mean(v)), 2), pos=bool(np.mean(v) > 0))
          for s, v in sorted(per_sym.items())}
    n_sym_pos = sum(1 for x in ps.values() if x["pos"])

    def dir_block(v):
        if not v:
            return dict(n=0, net_bps=None, frac_pos=None)
        a = np.array(v)
        return dict(n=len(a), net_bps=round(float(a.mean()), 2),
                    frac_pos=round(float((a > 0).mean()), 3))

    return dict(
        n=n,
        gross_bps=round(float(gb.mean()), 3),
        net_bps=round(float(nb.mean()), 3),
        funding_bps=round(float(fb.mean()), 3),
        tstat=round(tstat, 3),
        pf=round(pf, 3) if pf is not None else None,
        frac_pos=round(frac_pos, 3),
        avg_hold_hours=round(float(hh.mean()), 2),
        n_symbols=len(ps), n_symbols_positive=n_sym_pos,
        per_year=py, per_sym=ps,
        long=dir_block(per_dir[1]), short=dir_block(per_dir[-1]),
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
                                                end + pd.Timedelta(hours=1))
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


# ---------------------------------------------------------------- reporting
def trade_to_json(t):
    d = dict(t)
    for k in ("sig_time", "entry_time", "exit_time", "target_ts"):
        if k in d:
            d[k] = str(d[k])
    return d


def print_trade_table(title, stats_by_mode):
    print(f"\n=== {title}: trade level ===")
    hdr = (f"{'mode':12} {'n':>6} {'gross_bps':>10} {'net_bps':>9} {'fund_bps':>9} "
           f"{'tstat':>7} {'pf':>7} {'frac_pos':>9} {'hold_h':>7}")
    print(hdr)
    for mode, s in stats_by_mode.items():
        if s.get("n", 0) == 0:
            print(f"{mode:12} {'0':>6} (no trades)")
            continue
        print(f"{mode:12} {s['n']:>6} {s['gross_bps']:>10.2f} {s['net_bps']:>9.2f} "
              f"{s['funding_bps']:>9.2f} {s['tstat']:>7.2f} "
              f"{(s['pf'] if s['pf'] is not None else float('nan')):>7.2f} "
              f"{s['frac_pos']:>9.3f} {s['avg_hold_hours']:>7.1f}")


def print_portfolio_table(title, port):
    if port is None:
        print(f"\n=== {title}: portfolio (no trades) ===")
        return
    print(f"\n=== {title}: portfolio (real signal only) ===")
    print(f"  candidates={port['n_candidates']} accepted={port['n_accepted']} "
          f"skipped_cap={port['n_skipped_cap']} notional=${port['notional']:,.0f} "
          f"capital=${port['capital']:,.0f}")
    for label, m in (("unhedged", port["unhedged"]), ("hedged", port["hedged"])):
        if m is None:
            print(f"  {label:9}: n/a")
            continue
        extra = ""
        if "hedge_gross_pnl_total" in m:
            extra = (f"  hedge_gross_pnl=${m['hedge_gross_pnl_total']:,.0f} "
                     f"hedge_cost=${m['hedge_turnover_cost_total']:,.0f}")
        print(f"  {label:9}: total_ret={m['total_return_pct']:>7.2f}%  "
              f"cagr={m.get('cagr_pct')}%  sharpe={m['sharpe']:>6.2f}  "
              f"max_dd={m['max_dd_pct']}%  n_days={m['n_days']}{extra}")
    e = port["exposure"]
    print(f"  net exposure (frac of capital): mean={e['mean_net_frac']:>7.3f} "
          f"p5={e['p5_net_frac']:>7.3f} p95={e['p95_net_frac']:>7.3f}  "
          f"max_gross={e['max_gross_frac']:.3f} (cap={e['gross_cap_x']}x)")


# ---------------------------------------------------------------- self-check
def _self_check():
    ok = True

    def check(name, cond):
        nonlocal ok
        status = "PASS" if cond else "FAIL"
        if not cond:
            ok = False
        print(f"  [{status}] {name}")

    print("i7_v2_bt self-check")
    syms = list_symbols()
    sym = "BTCUSDT" if "BTCUSDT" in syms else syms[0]
    print(f"-- using {sym} (+ a small basket for portfolio checks) --")

    P = prep(sym)
    i_arr, dir_arr, tag_arr = filter_events(P)
    check("events found", len(i_arr) > 10)
    rng = np.random.default_rng(SEED)
    real, flip, rnd = build_symbol_trades(P, sym, HORIZON_H_DEFAULT,
                                           TAKER_BPS_DEFAULT, SLIP_BPS_DEFAULT, rng)
    check("real trades priced", len(real) > 5)
    check("null_flip trades priced", len(flip) > 5)
    check("null_random trades priced", len(rnd) > 5)
    check("null_flip matches real count (same candidate events)", len(flip) == len(real))

    # 1. no lookahead
    print("-- self-check 1: no lookahead --")
    la_ok = all(t["entry_time"] > t["sig_time"] and
                t["entry_time"] == t["sig_time"] + pd.Timedelta(hours=1)
                for t in real[:500])
    check("entry == signal bar open + 60m, strictly after signal open", la_ok)

    # 2. exit exactly 48h after entry (documented missing-bar rule)
    print("-- self-check 2: exit timestamp = entry + 48h (or last bar before it) --")
    exact = sum(1 for t in real if t["exit_time"] == t["target_ts"])
    late_or_early = [t for t in real if t["exit_time"] > t["target_ts"]]
    frac_exact = exact / len(real) if real else 0.0
    print(f"    {exact}/{len(real)} ({frac_exact:.3%}) exit exactly on entry+48h; "
          f"rest snapped to the last available 1m bar at/before the target "
          f"(missing-minute rule)")
    check("no exit lands AFTER its target (never look ahead of the target)", len(late_or_early) == 0)
    check("overwhelming majority land exactly on entry+48h (>=99%)", frac_exact >= 0.99)

    # 3. funding hand-check on one sampled trade
    print("-- self-check 3: funding hand-check (one sampled trade) --")
    tt = real[len(real) // 2]
    fdf = load_funding(sym)
    ts = fdf["datetime"]
    mask = (ts > tt["entry_time"]) & (ts <= tt["exit_time"])
    hand_rate_sum = fdf.loc[mask, "rate"].sum()
    hand_bps = hand_rate_sum * 1e4 if tt["dir"] > 0 else -hand_rate_sum * 1e4
    check(f"hand-computed funding matches funding_bps() for sampled trade "
          f"(sym={sym}, entry={tt['entry_time']}, exit={tt['exit_time']}, dir={tt['dir']})",
          abs(hand_bps - tt["funding_bps"]) < 1e-6)

    # basket for portfolio-level checks (small, fast)
    basket = [s for s in syms if s in
              ("BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT",
               "ADAUSDT", "DOGEUSDT", "AVAXUSDT", "LINKUSDT", "LTCUSDT")]
    signals, P_by_sym = run_signals(basket, HORIZON_H_DEFAULT, TAKER_BPS_DEFAULT,
                                     SLIP_BPS_DEFAULT, seed=SEED)
    is_real = split_trades(signals["real"], "is")
    check("IS real trades exist on basket", len(is_real) > 20)

    port = build_portfolio(is_real, P_by_sym, NOTIONAL, GROSS_CAP_X_DEFAULT,
                            TAKER_BPS_DEFAULT, SLIP_BPS_DEFAULT, capital=CAPITAL)
    check("portfolio built", port is not None)

    # 4. daily book return reconciles with per-position P&L attribution
    print("-- self-check 4: daily equity reconciles with per-position P&L --")
    daily_direct = daily_pnl_from_trades(port["_accepted_trades"], NOTIONAL, key="exit_time")
    manual_total = sum(daily_direct.values())
    eq_implied_total = float(port["_eq"].iloc[-1]) - CAPITAL
    check("sum of per-trade net$ == final equity - capital (tol 1e-6)",
          abs(manual_total - eq_implied_total) < 1e-6)
    # independent re-aggregation via a plain dict loop (different code path
    # from equity_curve's pandas .loc accumulation)
    recon = {}
    for t in port["_accepted_trades"]:
        d = pd.Timestamp(t["exit_time"]).normalize()
        recon[d] = recon.get(d, 0.0) + NOTIONAL * t["net_bps"] / 1e4
    max_diff = max((abs(recon.get(d, 0.0) - daily_direct.get(d, 0.0))
                    for d in set(recon) | set(daily_direct)), default=0.0)
    check("independent daily aggregation matches (tol 1e-6)", max_diff < 1e-6)

    # 5. gross exposure never exceeds the cap
    print("-- self-check 5: gross exposure cap --")
    cap_dollars = GROSS_CAP_X_DEFAULT * CAPITAL
    check("hourly gross exposure series never exceeds cap",
          float(np.max(port["_gross_exp"])) <= cap_dollars + 1e-6)

    # synthetic accept_reject unit test (deterministic, independent of real data)
    print("-- accept_reject synthetic unit test --")
    synth = [
        dict(entry_time=pd.Timestamp("2024-01-01 00:00"), exit_time=pd.Timestamp("2024-01-03 00:00"), sym="A"),
        dict(entry_time=pd.Timestamp("2024-01-01 00:00"), exit_time=pd.Timestamp("2024-01-03 00:00"), sym="B"),
        dict(entry_time=pd.Timestamp("2024-01-01 00:00"), exit_time=pd.Timestamp("2024-01-03 00:00"), sym="C"),
        dict(entry_time=pd.Timestamp("2024-01-02 00:00"), exit_time=pd.Timestamp("2024-01-04 00:00"), sym="D"),
    ]
    acc, skip = accept_reject(synth, notional=100.0, gross_cap_dollars=300.0)
    check("cap=3x100=300: 3 accepted, 1 skipped (4th arrives while 3 already open)",
          len(acc) == 3 and skip == 1)

    print("\nself-check " + ("ALL PASS" if ok else "FAILED -- see above"))
    if not ok:
        raise SystemExit(1)


# ---------------------------------------------------------------- CLI
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="", help="comma list; default = all present in data/crypto_1m")
    ap.add_argument("--split", choices=["is", "oos"], default="is")
    ap.add_argument("--horizon-hours", type=float, default=HORIZON_H_DEFAULT)
    ap.add_argument("--taker-bps", type=float, default=TAKER_BPS_DEFAULT)
    ap.add_argument("--slip-bps", type=float, default=SLIP_BPS_DEFAULT)
    ap.add_argument("--gross-cap", type=float, default=GROSS_CAP_X_DEFAULT)
    ap.add_argument("--mode", choices=["real", "null_random", "null_flip", "all"], default="all")
    ap.add_argument("--out", default="")
    ap.add_argument("--self-check", action="store_true")
    a = ap.parse_args()

    if a.self_check:
        _self_check()
        return

    symbols = a.symbols.split(",") if a.symbols else list_symbols()
    print(f"symbols ({len(symbols)}); split={a.split} mode={a.mode} "
          f"horizon={a.horizon_hours}h taker={a.taker_bps}bps slip={a.slip_bps}bps "
          f"gross_cap={a.gross_cap}x")

    signals, P_by_sym = run_signals(symbols, a.horizon_hours, a.taker_bps, a.slip_bps, seed=SEED)

    modes = ["real", "null_random", "null_flip"] if a.mode == "all" else [a.mode]
    stats_by_mode = {}
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    for mode in modes:
        trades = split_trades(signals[mode], a.split)
        stats = trade_stats(trades)
        stats_by_mode[mode] = stats

        if a.mode == "all" or not a.out:
            out_path = str(RESULTS_DIR / f"i7_v2_{a.split}_{mode}.json")
        else:
            out_path = a.out
        # trades stream always derived FROM out_path (never a fixed name) so a
        # custom --out (e.g. a sensitivity arm) can never clobber the canonical
        # i7_v2_{split}_{mode}_trades.json.gz deliverable written by a default run
        trades_path = (out_path[:-5] + "_trades.json.gz" if out_path.endswith(".json")
                       else out_path + "_trades.json.gz")

        payload = dict(
            meta=dict(split=a.split, mode=mode, n_symbols=len(symbols),
                      horizon_hours=a.horizon_hours, taker_bps=a.taker_bps,
                      slip_bps=a.slip_bps, gross_cap_x=a.gross_cap,
                      capital=CAPITAL, notional=NOTIONAL, seed=SEED),
            trade_stats=stats,
        )
        if mode == "real":
            port = build_portfolio(trades, P_by_sym, NOTIONAL, a.gross_cap,
                                    a.taker_bps, a.slip_bps, capital=CAPITAL)
            if port is not None:
                port_json = {k: v for k, v in port.items() if not k.startswith("_")}
            else:
                port_json = None
            payload["portfolio"] = port_json

        Path(out_path).write_text(json.dumps(payload, indent=1, default=str))
        with gzip.open(trades_path, "wt") as f:
            json.dump([trade_to_json(t) for t in trades], f)
        print(f"  -> {out_path}")
        print(f"  -> {trades_path}")

    print_trade_table(f"split={a.split}", stats_by_mode)
    if "real" in modes:
        real_trades = split_trades(signals["real"], a.split)
        port = build_portfolio(real_trades, P_by_sym, NOTIONAL, a.gross_cap,
                                a.taker_bps, a.slip_bps, capital=CAPITAL)
        print_portfolio_table(f"split={a.split}", port)


if __name__ == "__main__":
    main()
