"""I13 crypto short-horizon reversal: candidate extraction, the K-concurrent
scheduler, funding accrual, trade costing, cell metrics and run_cell.

Moved out of i13_reversal_bt.py unchanged; i13_reversal_bt re-exports every name.
See docs/PREREG-I13.md."""

import heapq
import os
import sys
import warnings

import numpy as np
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import crypto_funding as _cf
from i13_data import (
    COST_BPS_SIDE_DEFAULT,
    FUND_FALLBACK_DIR,
    FUND_WIDE_DIR,
    IS_END,
    IS_HOURS,
    IS_START,
    K_MAX_CONCURRENT,
    LIQUID_N_DEFAULT,
    NULL_RANDOM_OVERSAMPLE,
    NULL_RANDOM_SEED,
    build_panels,
    build_universe,
    compute_vol_h,
    compute_z,
    eligibility_mask,
    load_hourly,
    union_symbols,
)

# --------------------------------------------------------------------------
# event candidate extraction + K-cap greedy scheduler
# --------------------------------------------------------------------------

def bar_index(full_idx, ts):
    return int(full_idx.searchsorted(pd.Timestamp(ts)))


def extract_candidates(z, elig, Z, side, is_start_i, is_end_i):
    """From a wide z-score DataFrame, return (entry_bar, sym_idx, abs_z)
    numpy arrays for every EVENT bar t with entry_bar = t+1 falling inside
    [is_start_i, is_end_i]. entry_bar is a POSITION into the shared hourly
    index (see build_panels() - integer offsets are exact hour counts).
    side='long' fires on z <= -Z (crash), side='short' fires on z >= +Z
    (spike). Eligibility (PIT universe) is applied here, not upstream, so
    the same z matrix is reused across every (Z, side) combination."""
    zvals = z.to_numpy()
    elig_np = elig.reindex(columns=z.columns).to_numpy()
    if side == "long":
        fire = (zvals <= -Z) & elig_np
    else:
        fire = (zvals >= Z) & elig_np
    rows, cols = np.nonzero(fire)
    entry_bar = rows + 1
    keep = (entry_bar >= is_start_i) & (entry_bar <= is_end_i)
    entry_bar = entry_bar[keep]
    cols = cols[keep]
    abs_z = np.abs(zvals[rows[keep], cols])
    return entry_bar, cols, abs_z


def schedule_trades(entry_bar, sym_idx, abs_z, H, is_end_i, K=K_MAX_CONCURRENT):
    """Greedy, time-ordered, K-concurrent-slot scheduler - the ONLY place
    the K=10 cap is enforced (self-check 8). Processes candidate events in
    entry_bar order; within a tied entry_bar, the most extreme |z| events
    take priority for any open room (a disclosed, reasonable tie-break, not
    specified by PREREG). Positions exit at entry_bar+H exactly (pure time
    exit, self-check 4); a slot frees up for reuse the instant its holder's
    exit_bar is reached (same-bar reuse allowed, exits-before-entries at any
    given bar, matching the i12_carry_bt.run() convention).

    Trades whose exit_bar would fall after is_end_i are dropped BEFORE
    scheduling (keeps the IS sweep's trade lifecycle - entry through exit -
    fully inside the IS window; no OOS-period price/funding data is ever
    touched by an IS cell).

    Returns (entry_bar, exit_bar, sym_idx) numpy arrays of ACCEPTED trades,
    sorted by entry_bar."""
    exit_bar = entry_bar + H
    keep = exit_bar <= is_end_i
    entry_bar, sym_idx, abs_z, exit_bar = (entry_bar[keep], sym_idx[keep],
                                            abs_z[keep], exit_bar[keep])
    if len(entry_bar) == 0:
        return (np.array([], dtype=np.int64), np.array([], dtype=np.int64),
                np.array([], dtype=np.int64))

    order = np.lexsort((-abs_z, entry_bar))
    entry_bar = entry_bar[order]
    sym_idx = sym_idx[order]
    exit_bar = exit_bar[order]

    acc_entry, acc_exit, acc_sym = [], [], []
    open_heap = []
    n = len(entry_bar)
    i = 0
    while i < n:
        t = entry_bar[i]
        while open_heap and open_heap[0] <= t:
            heapq.heappop(open_heap)
        room = K - len(open_heap)
        j = i
        while j < n and entry_bar[j] == t:
            j += 1
        take = min(room, j - i)
        for k in range(i, i + take):
            heapq.heappush(open_heap, exit_bar[k])
            acc_entry.append(entry_bar[k])
            acc_exit.append(exit_bar[k])
            acc_sym.append(sym_idx[k])
        i = j
    return np.array(acc_entry, dtype=np.int64), np.array(acc_exit, dtype=np.int64), \
        np.array(acc_sym, dtype=np.int64)


def concurrent_series(entry_bar, exit_bar, is_start_i, is_end_i):
    """Per-hour open-position COUNT over [is_start_i, is_end_i], via a
    sweep-line diff array (increment at entry_bar, decrement at exit_bar).
    Used for the 'avg concurrent positions' metric and self-check 8's
    max-never-exceeds-K assertion."""
    span = is_end_i - is_start_i + 2
    diff = np.zeros(span, dtype=np.int64)
    if len(entry_bar):
        np.add.at(diff, entry_bar - is_start_i, 1)
        np.add.at(diff, exit_bar - is_start_i, -1)
    conc = np.cumsum(diff)[:-1]
    return conc


# --------------------------------------------------------------------------
# funding grid - vectorised cumulative-sum lookup, cross-checked against
# crypto_funding.funding_bps() in self-check 6
# --------------------------------------------------------------------------

def _find_funding_source(symbol):
    for d in (FUND_WIDE_DIR, FUND_FALLBACK_DIR):
        p = os.path.join(d, f"{symbol}.csv.gz")
        if os.path.exists(p) and os.path.getsize(p) > 0:
            return d
    return None


def build_funding_grid(symbols, full_idx):
    """DataFrame, index=full_idx, columns=symbols, rate at each settlement
    hour (0.0 elsewhere). Settlements land exactly on the hour (0/8/16 UTC
    per crypto_funding._self_check's own grid assertion), and full_idx is a
    continuous hourly grid starting on the hour, so a plain reindex aligns
    settlements exactly - verified below (n_aligned must equal the source
    row count, or a symbol is reported as misaligned rather than silently
    dropped)."""
    cols = {}
    misaligned = []
    no_funding = []
    for s in symbols:
        d = _find_funding_source(s)
        if d is None:
            cols[s] = pd.Series(0.0, index=full_idx)
            no_funding.append(s)
            continue
        df = _cf.load(s, data_dir=d)
        if df.empty:
            cols[s] = pd.Series(0.0, index=full_idx)
            no_funding.append(s)
            continue
        ser = df.set_index("datetime")["rate"]
        ser = ser[~ser.index.duplicated(keep="first")]
        # only settlements inside [full_idx.min(), full_idx.max()] can ever
        # be touched by a trade in this panel - restrict the alignment check
        # to that range so funding history extending past our loaded price
        # range (e.g. MATICUSDT's funding file runs to 2026-07-31 while its
        # perp price data ends 2024-09-11, see docs/DATA-INVENTORY.md #14b)
        # does not spuriously fail the check.
        ser_in_range = ser[(ser.index >= full_idx.min()) & (ser.index <= full_idx.max())]
        aligned = ser_in_range.reindex(full_idx)
        n_matched = aligned.notna().sum()
        if n_matched != len(ser_in_range):
            misaligned.append((s, len(ser_in_range), int(n_matched)))
        cols[s] = aligned.fillna(0.0)
    grid = pd.DataFrame(cols)
    if misaligned:
        warnings.warn(f"i13: funding settlement alignment mismatch for "
                       f"{len(misaligned)} symbols (first 5: {misaligned[:5]}) - "
                       f"these symbols' funding will undercount", stacklevel=2)
    if no_funding:
        print(f"i13: no funding data for {len(no_funding)}/{len(symbols)} symbols "
              f"(funding treated as 0): {no_funding[:10]}"
              f"{'...' if len(no_funding) > 10 else ''}", flush=True)
    return grid


def funding_cumsum_grid(fund_grid):
    return fund_grid.cumsum()


def funding_frac_for_trades(fund_cumsum_np, entry_bar, exit_bar, sym_idx, side_sign):
    """Vectorised funding cost, DECIMAL fraction, signed exactly like
    crypto_funding.funding_bps()/1e4: positive = cost, negative = credit.
    fsum = settlements strictly inside (entry_ts, exit_ts] = cumsum[exit] -
    cumsum[entry] (cumsum is INCLUSIVE at each row, so this difference
    excludes the entry row's own settlement and includes the exit row's -
    exactly the (open, closed] convention crypto_funding.funding_bps() uses,
    see self-check 6)."""
    fsum = fund_cumsum_np[exit_bar, sym_idx] - fund_cumsum_np[entry_bar, sym_idx]
    return side_sign * fsum


# --------------------------------------------------------------------------
# trade assembly + metrics
# --------------------------------------------------------------------------

def build_trades(entry_bar, exit_bar, sym_idx, columns, open_wide_np, full_idx,
                  side, fund_cumsum_np, cost_bps_side):
    side_sign = 1.0 if side == "long" else -1.0
    entry_open = open_wide_np[entry_bar, sym_idx]
    exit_open = open_wide_np[exit_bar, sym_idx]
    valid = np.isfinite(entry_open) & np.isfinite(exit_open) & (entry_open > 0)
    n_invalid = int((~valid).sum())
    entry_bar, exit_bar, sym_idx = entry_bar[valid], exit_bar[valid], sym_idx[valid]
    entry_open, exit_open = entry_open[valid], exit_open[valid]

    gross = side_sign * (exit_open / entry_open - 1.0)
    cost_frac = 2.0 * cost_bps_side / 1e4
    cost = np.full(len(gross), cost_frac)
    funding = funding_frac_for_trades(fund_cumsum_np, entry_bar, exit_bar, sym_idx, side_sign)
    net = gross - cost - funding

    syms = np.array(columns)[sym_idx]
    entry_ts = full_idx[entry_bar]
    exit_ts = full_idx[exit_bar]

    tr = pd.DataFrame(dict(
        sym=syms, entry_bar=entry_bar, exit_bar=exit_bar,
        t0=entry_ts, t1=exit_ts, hold_h=(exit_bar - entry_bar),
        gross=gross, cost=cost, funding=funding, net=net, side=side,
    ))
    return tr, n_invalid


def _tstat(x):
    x = np.asarray(x, dtype=float)
    n = len(x)
    if n < 2:
        return None
    sd = x.std(ddof=1)
    if sd <= 0:
        return None
    return float(x.mean() / (sd / np.sqrt(n)))


def overlap_adjusted_t(t, n, H):
    if t is None or n <= 0:
        return None
    eff_n = IS_HOURS / H
    return float(t * np.sqrt(min(eff_n, n) / n))


def cell_metrics(tr, W, Z, H, side, is_start_i, is_end_i):
    if tr.empty:
        return dict(n=0, W=W, Z=Z, H=H, side=side, eff_n=round(IS_HOURS / H, 2))
    net = tr["net"].to_numpy()
    n = len(net)
    t = _tstat(net)
    adj_t = overlap_adjusted_t(t, n, H)
    conc = concurrent_series(tr["entry_bar"].to_numpy(), tr["exit_bar"].to_numpy(),
                              is_start_i, is_end_i)
    per_year = tr.assign(y=tr["t1"].dt.year).groupby("y")["net"]
    per_year_bps = {int(k): round(float(v.mean() * 1e4), 3) for k, v in per_year}
    per_year_n = {int(k): int(len(v)) for k, v in per_year}
    out = dict(
        n=int(n), W=W, Z=Z, H=H, side=side,
        net_bps_per_trade=round(float(net.mean() * 1e4), 3),
        gross_bps_per_trade=round(float(tr["gross"].mean() * 1e4), 3),
        cost_bps_per_trade=round(float(tr["cost"].mean() * 1e4), 3),
        funding_bps_per_trade=round(float(tr["funding"].mean() * 1e4), 4),
        tstat=round(t, 3) if t is not None else None,
        adj_tstat=round(adj_t, 3) if adj_t is not None else None,
        eff_n=round(IS_HOURS / H, 2),
        avg_concurrent=round(float(conc.mean()), 3),
        max_concurrent=int(conc.max()) if len(conc) else 0,
        pf=(round(float(net[net > 0].sum() / -net[net < 0].sum()), 3)
            if (net < 0).any() else None),
        frac_pos=round(float((net > 0).mean()), 4),
        worst_trade_bps=round(float(net.min() * 1e4), 3),
        pct5_trade_bps=round(float(np.percentile(net, 5) * 1e4), 3),
        per_year_bps=per_year_bps,
        per_year_n=per_year_n,
    )
    return out


# --------------------------------------------------------------------------
# high-level per-cell driver (shared by sweep, single-cell CLI, mechanism study)
# --------------------------------------------------------------------------

class Context:
    """Bag of pre-computed, cell-independent state: panels, eligibility,
    funding cumsum, bar bookkeeping. Built once per (liquid_n, cost) run and
    reused across every (W, Z, H, side) cell so the expensive vectorised
    steps (rolling vol, funding grid) happen exactly once."""

    def __init__(self, liquid_n=LIQUID_N_DEFAULT):
        self.liquid_n = liquid_n
        years = sorted(set(pd.date_range(IS_START, IS_END, freq="D").year))
        self.universe_by_year = build_universe(years, liquid_n)
        for y in years:
            print(f"  universe {y}: {len(self.universe_by_year.get(y, []))} symbols", flush=True)
        syms = union_symbols(self.universe_by_year)
        hourly, n_skipped = load_hourly(symbols=syms)
        self.n_skipped = n_skipped
        self.n_requested = len(syms)
        self.n_loaded = len(hourly)
        self.open_wide, self.close_wide, self.full_idx = build_panels(hourly)
        self.open_np = self.open_wide.to_numpy()
        self.columns = list(self.open_wide.columns)
        self.elig = eligibility_mask(self.full_idx, self.columns, self.universe_by_year)
        self.vol_h = compute_vol_h(self.close_wide)
        self.fund_grid = build_funding_grid(self.columns, self.full_idx)
        self.fund_cumsum_np = funding_cumsum_grid(self.fund_grid).to_numpy()
        self.is_start_i = bar_index(self.full_idx, IS_START)
        self.is_end_i = bar_index(self.full_idx, IS_END + " 23:00:00")
        self._z_cache = {}

    def z_for(self, W):
        if W not in self._z_cache:
            self._z_cache[W] = compute_z(self.close_wide, self.vol_h, W)
        return self._z_cache[W]


def run_cell(ctx, W, Z, H, side, mode="real", cost_bps_side=COST_BPS_SIDE_DEFAULT,
             seed=NULL_RANDOM_SEED, n_target=None):
    """Return a trades DataFrame for one (W, Z, H, side) cell, one of
    mode in {real, null_flip, null_random}.

    null_flip reuses the REAL cell's own trade set (same symbol/entry/exit)
    with side flipped - see module docstring.
    null_random draws n_target (or the real cell's own n, if n_target is
    None) random (symbol, entry_bar) pairs from the same PIT-eligible,
    vol-populated pool, then runs the SAME K-cap scheduler - see module
    docstring."""
    z = ctx.z_for(W)
    entry_bar, sym_idx, abs_z = extract_candidates(z, ctx.elig, Z, side,
                                                     ctx.is_start_i, ctx.is_end_i)

    if mode in ("real", "null_flip"):
        acc_entry, acc_exit, acc_sym = schedule_trades(entry_bar, sym_idx, abs_z, H,
                                                         ctx.is_end_i)
        real_side = side if mode == "real" else ("short" if side == "long" else "long")
        tr, n_invalid = build_trades(acc_entry, acc_exit, acc_sym, ctx.columns,
                                      ctx.open_np, ctx.full_idx, real_side,
                                      ctx.fund_cumsum_np, cost_bps_side)
        return tr, n_invalid

    if mode == "null_random":
        if n_target is None:
            real_entry, real_exit, real_sym = schedule_trades(entry_bar, sym_idx, abs_z, H,
                                                                ctx.is_end_i)
            n_target = len(real_entry)
        if n_target == 0:
            return pd.DataFrame(), 0
        rng = np.random.default_rng(seed)
        valid_mask = (ctx.elig.to_numpy()) & np.isfinite(ctx.vol_h.reindex(
            columns=ctx.columns).to_numpy())
        pool_rows, pool_cols = np.nonzero(valid_mask)
        pool_entry_bar = pool_rows + 1
        keep = (pool_entry_bar >= ctx.is_start_i) & (pool_entry_bar <= ctx.is_end_i - H)
        pool_entry_bar, pool_cols = pool_entry_bar[keep], pool_cols[keep]
        if len(pool_entry_bar) == 0:
            return pd.DataFrame(), 0
        n_draw = min(len(pool_entry_bar), int(max(n_target * NULL_RANDOM_OVERSAMPLE, 200)))
        draw_idx = rng.choice(len(pool_entry_bar), size=n_draw, replace=False)
        rnd_entry_bar = pool_entry_bar[draw_idx]
        rnd_cols = pool_cols[draw_idx]
        rnd_abs_z = rng.random(n_draw)  # arbitrary, unbiased tie-break for the scheduler
        acc_entry, acc_exit, acc_sym = schedule_trades(rnd_entry_bar, rnd_cols, rnd_abs_z, H,
                                                         ctx.is_end_i)
        if len(acc_entry) > n_target:
            acc_entry, acc_exit, acc_sym = acc_entry[:n_target], acc_exit[:n_target], acc_sym[:n_target]
        elif len(acc_entry) < n_target:
            print(f"i13: null_random shortfall - wanted {n_target} trades, "
                  f"pool/K-cap only produced {len(acc_entry)} (W={W} Z={Z} H={H} "
                  f"side={side})", flush=True)
        tr, n_invalid = build_trades(acc_entry, acc_exit, acc_sym, ctx.columns,
                                      ctx.open_np, ctx.full_idx, side,
                                      ctx.fund_cumsum_np, cost_bps_side)
        return tr, n_invalid

    raise ValueError(f"unknown mode {mode}")
