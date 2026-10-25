"""I12 crypto cash-and-carry: pair P&L, the carry book simulation, metrics and
the P1 threshold-bucket study.

Moved out of i12_carry_bt.py unchanged; i12_carry_bt re-exports every name.
See docs/PREREG-I12.md."""

import os
import sys
import warnings

import numpy as np
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "scripts"))
from i12_data import (
    COST_PER_LEG_DEFAULT,
    LEGS_ROUND_TRIP,
    T_EXIT,
)

# --------------------------------------------------------------------------
# pair simulation - ported from i9_basis_bt.run() / pair_pnl(), extended
# with entry_sig_bps / n_settlements / exit_reason for the P1 mechanism study
# and self-checks 1, 3, 4, 7, 8.
# --------------------------------------------------------------------------

def pair_pnl(sp0, sp1, pp0, pp1, fsum):
    """Return of one equal-notional (1.0 unit each leg) long-spot/short-perp
    pair, in decimal, per unit of GROSS (2 units: one long, one short).

    Long spot leg  : +(sp1/sp0 - 1)   [notional 1.0]
    Short perp leg : -(pp1/pp0 - 1)   [notional 1.0]  -> delta neutrality:
    the two leg notionals are identically 1.0, to floating point, by
    construction (self-check 3).
    Funding        : short perp RECEIVES the settlement sum when rates are
    positive (fsum is already signed for the short side by the caller, see
    run() - identical sign convention to crypto_funding.funding_bps(side=-1)).
    """
    spot_ret = sp1 / sp0 - 1.0
    perp_ret = pp1 / pp0 - 1.0
    basis = (spot_ret - perp_ret) / 2.0
    funding = fsum / 2.0
    return basis + funding, basis, funding


def run(spot, perp, fund, lookback, thresh_bps, max_hold_h, n_pairs,
        start, end, universe_by_year, mode="real", seed=7,
        cost_per_leg=COST_PER_LEG_DEFAULT, t_exit_bps=T_EXIT):
    """Hourly sweep, evaluated every 8h (the funding cadence), exactly as
    i9_basis_bt.run() does. Open pairs when the carry signal fires
    (trailing mean funding over `lookback` settlements STRICTLY BEFORE the
    decision point >= thresh_bps), ranked richest-first, capped at
    n_pairs concurrent. Close on trailing mean < t_exit_bps or hold >=
    max_hold_h, whichever first (exit precedence documented below and
    covered by self-check 7)."""
    rng = np.random.default_rng(seed)
    idx = spot.index[(spot.index >= pd.Timestamp(start)) & (spot.index <= pd.Timestamp(end))]
    syms = list(spot.columns)
    f_idx = fund.index.values
    f_col = {c: i for i, c in enumerate(fund.columns)}
    f_val = fund.values
    thresh = thresh_bps / 1e4
    t_exit = t_exit_bps / 1e4
    cost_frac = LEGS_ROUND_TRIP * cost_per_leg / 1e4 / 2.0  # per unit of gross

    open_pos = {}
    trades = []
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="Mean of empty slice")
        for t in idx[::8]:
            hi = np.searchsorted(f_idx, np.datetime64(t), side="left")
            lo = hi - lookback
            if lo < 0 or hi - lo < lookback:
                continue
            sig = np.nanmean(f_val[lo:hi, :], axis=0)  # strictly before t - no lookahead
            sig = pd.Series(sig, index=fund.columns)

            sp_now, pp_now = spot.loc[t], perp.loc[t]
            elig_year = universe_by_year.get(int(t.year), [])
            elig_set = set(elig_year)

            # ---- exits first, so a closing slot frees up for a new entry
            for s in list(open_pos):
                p = open_pos[s]
                held_h = (t - p["t0"]) / pd.Timedelta(1, unit="h")
                sig_s = sig.get(s, np.nan)
                expired = held_h >= max_hold_h
                turned = (not np.isnan(sig_s)) and sig_s < t_exit
                if not (expired or turned):
                    continue
                if np.isnan(sp_now.get(s, np.nan)) or np.isnan(pp_now.get(s, np.nan)):
                    continue
                # funding accrues from settlements strictly AFTER entry up to
                # and including the exit decision point (self-check 1)
                fa = np.searchsorted(f_idx, np.datetime64(p["t0"]), side="right")
                fb = np.searchsorted(f_idx, np.datetime64(t), side="right")
                col = f_col.get(s)
                if col is not None:
                    window = f_val[fa:fb, col]
                    valid = ~np.isnan(window)
                    fsum = float(np.nansum(window))
                    n_settle = int(valid.sum())
                else:
                    fsum, n_settle = 0.0, 0
                gross, basis, funding = pair_pnl(p["sp0"], sp_now[s], p["pp0"], pp_now[s], fsum)
                cost = cost_frac
                # exit-precedence label (self-check 7): both conditions can
                # legitimately be true on the same settlement; only ONE exit
                # transaction ever happens (this loop body runs once per
                # open position per evaluation step) - the label documents
                # which rule(s) fired, MAXH-cap named first when both do.
                if expired and turned:
                    exit_reason = "both_maxh_priority"
                elif expired:
                    exit_reason = "maxh"
                else:
                    exit_reason = "threshold"
                trades.append(dict(
                    sym=s, t0=p["t0"], t1=t, hold_h=held_h,
                    gross=gross, funding=funding, basis=basis, cost=cost,
                    net=gross - cost, entry_sig_bps=p["entry_sig_bps"],
                    n_settlements=n_settle, exit_reason=exit_reason,
                ))
                del open_pos[s]

            # ---- entries
            room = n_pairs - len(open_pos)
            if room <= 0:
                continue
            elig = [s for s in syms
                    if s not in open_pos and s in elig_set
                    and not np.isnan(sig.get(s, np.nan))
                    and not np.isnan(sp_now.get(s, np.nan))
                    and not np.isnan(pp_now.get(s, np.nan))]
            if mode == "null_random":
                cand = list(rng.permutation(elig))[:room]
            elif mode == "null_flip":
                cand = sorted([s for s in elig if sig[s] <= -thresh],
                               key=lambda s: sig[s])[:room]
            else:
                cand = sorted([s for s in elig if sig[s] >= thresh],
                               key=lambda s: -sig[s])[:room]
            for s in cand:
                # delta neutrality (self-check 3): both legs open at
                # notional 1.0, identically - see pair_pnl() docstring.
                open_pos[s] = dict(t0=t, sp0=sp_now[s], pp0=pp_now[s],
                                    entry_sig_bps=float(sig[s]) * 1e4)

    return pd.DataFrame(trades)


# --------------------------------------------------------------------------
# metrics - ported unchanged from i9_basis_bt.metrics() (field names kept
# identical for direct comparability, PREREG section 4/P5)
# --------------------------------------------------------------------------

def metrics(tr, n_pairs, start, end):
    if tr.empty:
        return dict(n=0)
    yrs = (pd.Timestamp(end) - pd.Timestamp(start)) / pd.Timedelta(365.25, unit="D")
    net = tr["net"].values
    sd = net.std(ddof=1)
    tot = net.sum() / n_pairs
    out = dict(
        n=int(len(tr)),
        years=round(float(yrs), 2),
        net_bps_per_trade=round(float(net.mean() * 1e4), 2),
        gross_bps_per_trade=round(float(tr["gross"].mean() * 1e4), 2),
        funding_bps_per_trade=round(float(tr["funding"].mean() * 1e4), 2),
        basis_bps_per_trade=round(float(tr["basis"].mean() * 1e4), 2),
        cost_bps_per_trade=round(float(tr["cost"].mean() * 1e4), 2),
        tstat=round(float(net.mean() / (sd / np.sqrt(len(net)))), 2) if sd > 0 else None,
        frac_pos=round(float((net > 0).mean()), 3),
        avg_hold_h=round(float(tr["hold_h"].mean()), 1),
        simple_return_pct=round(float(tot * 100), 2),
        simple_cagr_pct=round(float(tot / yrs * 100), 2) if yrs > 0 else None,
        pf=round(float(net[net > 0].sum() / -net[net < 0].sum()), 3)
        if (net < 0).any() else None,
        n_symbols_pos=int(sum(1 for _, g in tr.groupby("sym") if g["net"].mean() > 0)),
        n_symbols=int(tr["sym"].nunique()),
    )
    yr = tr.assign(y=tr["t1"].dt.year).groupby("y")["net"]
    out["per_year_bps"] = {int(k): round(float(v.mean() * 1e4), 2) for k, v in yr}
    out["per_year_n"] = {int(k): int(len(v)) for k, v in yr}
    return out


def p1_bucket(tr, thresh_bps):
    """PREREG section 5, P1 - the mechanism test. For one threshold's
    trades: n, mean realised funding bps/trade, mean realised funding
    bps/settlement held, mean trailing funding at entry (bps)."""
    if tr.empty:
        return dict(threshold_bps=thresh_bps, n=0)
    fund_bps = tr["funding"] * 1e4
    with_settle = tr[tr["n_settlements"] > 0]
    per_settle = (with_settle["funding"] * 1e4) / with_settle["n_settlements"]
    return dict(
        threshold_bps=thresh_bps,
        n=int(len(tr)),
        mean_funding_bps_per_trade=round(float(fund_bps.mean()), 3),
        mean_funding_bps_per_settlement=round(float(per_settle.mean()), 4) if len(per_settle) else None,
        n_trades_with_settlements=int(len(with_settle)),
        mean_trailing_funding_at_entry_bps=round(float(tr["entry_sig_bps"].mean()), 3),
        mean_hold_h=round(float(tr["hold_h"].mean()), 1),
    )
