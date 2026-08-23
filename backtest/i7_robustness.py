"""I7 robustness / adversarial attack on the i7_signal_study headline finding.

Target: tf=60m bars, structure size=96, tag=both, filter=vr_adx (the
"headline cell") -- H=4/12/24/48/72 forward demeaned edge after SMC
structure-break events, IS only (2022-01-01 to 2024-12-31), 51 Binance
USDS-M perps.

Reused as-is (signal generation / data plumbing, NOT reimplemented):
  i7_signal_study.load_df15, .tf_arrays, .raw_events, .event_fields,
  .build_master, .edges_for_events, .daily_sigma_bps, .IS_START, .OOS_START,
  .GRID_MIN
  i7_core.list_symbols
  crypto_ic_bt.load_crypto_1m
  engine.data.resample

Every STATISTIC below (Newey-West/HAC, cluster-robust SE, block bootstrap,
jackknife, BH-FDR) is written fresh for this attack -- none of it is
inherited from i7_signal_study.py, so a bug in the study's own aggregation
code cannot hide the problem this script is trying to find.

IS ONLY. 2022-01-01 to 2024-12-31. No 2025+ data is computed, loaded, or
reported anywhere below (the sanctioned few days of Jan-2025 price data
needed to compute a late-Dec-2024 event's forward return is inherited from
i7_signal_study's LOAD_END exactly as the study itself uses it).

  ./i7_robustness.py
"""
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "alert-system"))

from engine.data import resample, RESULTS_DIR                      # noqa: E402
from i7_signal_study import (                                       # noqa: E402
    load_df15, tf_arrays, raw_events, event_fields, build_master,
    edges_for_events, daily_sigma_bps, IS_START, OOS_START, GRID_MIN,
)
from i7_core import list_symbols                                    # noqa: E402
from crypto_ic_bt import load_crypto_1m                              # noqa: E402

TF, SIZE = 60, 96
HORIZONS = [4, 12, 24, 48, 72]
BOOT_ITERS = 2000
BOOT_SEED = 20260820          # independent of the study's SEED=7

# scratch location of the two delisted-perp downloads for the survivorship
# recheck (section 2) -- session scratchpad, NOT part of the repo's tracked
# data/crypto_1m/. If absent, that recheck is skipped and reported as such.
SCRATCH_DL = Path("/private/tmp/claude-501/-Users-gauthamkrishna-Projects-trading/"
                   "bcf0e378-984c-4743-9c22-a02420e185cc/scratchpad/binance_dl")


# ============================================================== headline events
def build_headline_events(symbols):
    """Detect events ONCE at tf=60/size=96 (reused i7_signal_study code),
    filter to the headline cell's base mask (IS window, vr_adx filter, tag
    both == no tag mask), return one record per surviving event with its
    demeaned edge at every horizon in HORIZONS."""
    df15_by_sym, sigma_by_sym = {}, {}
    for sym in symbols:
        try:
            df15 = load_df15(sym)
        except Exception as ex:
            print(f"  {sym}: SKIP (load failed: {ex})")
            continue
        if len(df15) < 500:
            continue
        df15_by_sym[sym] = df15
        sigma_by_sym[sym] = daily_sigma_bps(df15)
    symbols = sorted(df15_by_sym)

    master_ts_vals, price_master, universe_curve = build_master(df15_by_sym)

    recs = []
    for sym in symbols:
        P = tf_arrays(df15_by_sym[sym], TF)
        daily_ts_sym, sigma_sym = sigma_by_sym[sym]
        ev = raw_events(P, SIZE)
        if len(ev["i"]) == 0:
            continue
        fld = event_fields(P, ev)
        base = fld["is_mask"] & fld["vr_pass"] & fld["adx_pass"]
        if not base.any():
            continue
        raw, dem, vn = edges_for_events(
            fld["entry_ts"], fld["entry_price"], ev["dir"],
            master_ts_vals, price_master[sym], universe_curve,
            daily_ts_sym, sigma_sym, HORIZONS)
        idxs = np.where(base)[0]
        for k in idxs:
            rec = dict(sym=sym, ts=fld["entry_ts"][k], dir=int(ev["dir"][k]),
                        tag=str(ev["tag"][k]))
            for H in HORIZONS:
                rec[f"dem_{H}"] = float(dem[H][k])
            recs.append(rec)
    return recs, dict(symbols=symbols, df15_by_sym=df15_by_sym,
                       master_ts_vals=master_ts_vals, price_master=price_master,
                       universe_curve=universe_curve)


def h_arrays(recs, H):
    key = f"dem_{H}"
    sym = np.array([r["sym"] for r in recs], dtype=object)
    ts = np.array([r["ts"] for r in recs])
    dem = np.array([r[key] for r in recs], dtype=float)
    m = np.isfinite(dem)
    order = np.argsort(ts[m])
    return sym[m][order], ts[m][order], dem[m][order]


# ============================================================== own stats code
def naive_stats(dem):
    n = len(dem)
    mean = float(dem.mean())
    sd = float(dem.std(ddof=1))
    se = sd / np.sqrt(n)
    t = mean / se if se > 0 else float("nan")
    return dict(n=int(n), mean_bps=round(mean, 3), se=round(se, 4), tstat=round(t, 3))


def newey_west_t(dem_sorted, L):
    """Bartlett-kernel HAC (Newey-West 1987) variance of a sample mean, on a
    series already sorted in time. L = truncation lag."""
    n = len(dem_sorted)
    mean = float(dem_sorted.mean())
    e = dem_sorted - mean
    gamma0 = float(np.dot(e, e)) / n
    lrv = gamma0
    for j in range(1, min(L, n - 1) + 1):
        w = 1.0 - j / (L + 1)
        gamma_j = float(np.dot(e[j:], e[:-j])) / n
        lrv += 2 * w * gamma_j
    var_mean = lrv / n
    if not (var_mean > 0):
        return dict(se=float("nan"), tstat=float("nan"), lag=L)
    se = float(np.sqrt(var_mean))
    t = mean / se
    return dict(se=round(se, 4), tstat=round(t, 3), lag=L)


def cluster_se_t(dem, groups):
    """CR1 cluster-robust SE/t for a constant-only (mean) regression."""
    n = len(dem)
    mean = float(dem.mean())
    e = dem - mean
    df = pd.DataFrame({"e": e, "g": groups})
    sums = df.groupby("g")["e"].sum().to_numpy()
    G = len(sums)
    meat = float(np.sum(sums ** 2))
    c = (G / (G - 1)) * ((n - 1) / (n - 1)) if G > 1 else float("nan")   # k=1
    var = c * meat / n ** 2 if G > 1 else float("nan")
    if not (var > 0):
        return dict(se=float("nan"), tstat=float("nan"), n_clusters=int(G))
    se = float(np.sqrt(var))
    t = mean / se
    return dict(se=round(se, 4), tstat=round(t, 3), n_clusters=int(G))


def block_bootstrap(ts, dem, H, n_iter=BOOT_ITERS, seed=BOOT_SEED):
    block_hours = 2 * H          # instructed minimum: block length >= 2x horizon
    rng = np.random.default_rng(seed)
    t0 = IS_START.to_datetime64()
    t1 = OOS_START.to_datetime64()
    edges = np.arange(t0, t1, np.timedelta64(block_hours, "h"))
    if edges[-1] != t1:
        edges = np.append(edges, t1)
    n_blocks = len(edges) - 1
    bid = np.clip(np.searchsorted(edges, ts, side="right") - 1, 0, n_blocks - 1)
    block_vals = [dem[bid == b] for b in range(n_blocks)]
    boot_means = np.full(n_iter, np.nan)
    for it in range(n_iter):
        picks = rng.integers(0, n_blocks, size=n_blocks)
        parts = [block_vals[p] for p in picks if len(block_vals[p])]
        if parts:
            vals = np.concatenate(parts)
            boot_means[it] = vals.mean()
    bm = boot_means[np.isfinite(boot_means)]
    obs_mean = float(dem.mean())
    boot_mean = float(bm.mean())
    boot_se = float(bm.std(ddof=1))
    t_boot = obs_mean / boot_se if boot_se > 0 else float("nan")
    p_low = float(np.mean(bm <= 0))
    p_high = float(np.mean(bm >= 0))
    p_val = min(2 * min(p_low, p_high), 1.0)
    return dict(block_hours=block_hours, n_blocks=int(n_blocks),
                boot_mean=round(boot_mean, 3), boot_se=round(boot_se, 4),
                tstat_implied=round(t_boot, 3), p_value=round(p_val, 4),
                n_iter=n_iter)


def thin_nonoverlapping(sym, ts, dem, H):
    """Per symbol, sorted by time, keep an event only if its entry is >= H
    hours after the previously KEPT event on that same symbol."""
    keep = []
    last_ts = {}
    gap = np.timedelta64(H, "h")
    for idx in range(len(ts)):     # already time-sorted globally
        s = sym[idx]
        t = ts[idx]
        lt = last_ts.get(s)
        if lt is None or (t - lt) >= gap:
            keep.append(idx)
            last_ts[s] = t
    keep = np.array(keep, dtype=int)
    return sym[keep], ts[keep], dem[keep]


# ============================================================== section 1
def section1_overlap(recs):
    out = {}
    for H in HORIZONS:
        sym, ts, dem = h_arrays(recs, H)
        naive = naive_stats(dem)

        L = H                      # tf=60m bars -> H hours == H bars, "lag = horizon's bar span"
        hac = newey_west_t(dem, L)

        boot = block_bootstrap(ts, dem, H)

        t_sym, t_ts, t_dem = thin_nonoverlapping(sym, ts, dem, H)
        thin = naive_stats(t_dem)

        day_groups = ts.astype("datetime64[D]")
        cl_day = cluster_se_t(dem, day_groups)
        cl_sym = cluster_se_t(dem, sym)

        survives_3 = all(abs(x) > 3 for x in
                          [hac["tstat"], boot["tstat_implied"], thin["tstat"],
                           cl_day["tstat"], cl_sym["tstat"]] if np.isfinite(x))
        survives_2 = all(abs(x) > 2 for x in
                          [hac["tstat"], boot["tstat_implied"], thin["tstat"],
                           cl_day["tstat"], cl_sym["tstat"]] if np.isfinite(x))

        out[H] = dict(naive=naive, hac_newey_west=hac, block_bootstrap=boot,
                       thinned_nonoverlap=thin, cluster_by_day=cl_day,
                       cluster_by_symbol=cl_sym,
                       survives_abs_t_gt_3=bool(survives_3),
                       survives_abs_t_gt_2=bool(survives_2))
        print(f"H={H:>3}h  naive t={naive['tstat']:>7}  HAC(L={L}) t={hac['tstat']:>7}  "
              f"boot t={boot['tstat_implied']:>7} p={boot['p_value']:>6}  "
              f"thinned n={thin['n']:>5} t={thin['tstat']:>7}  "
              f"clDay t={cl_day['tstat']:>7} (G={cl_day['n_clusters']})  "
              f"clSym t={cl_sym['tstat']:>7} (G={cl_sym['n_clusters']})")
    return out


# ============================================================== section 3 concentration
def section3_concentration(recs):
    out = {}
    for H in HORIZONS:
        sym, ts, dem = h_arrays(recs, H)
        S = float(dem.sum())
        n = len(dem)

        # jackknife by symbol
        df = pd.DataFrame({"sym": sym, "dem": dem})
        by_sym = df.groupby("sym")["dem"].agg(["sum", "count"])
        loo_means = []
        contrib = []
        for s, row in by_sym.iterrows():
            s_i, n_i = row["sum"], row["count"]
            rem_n = n - n_i
            loo_mean = (S - s_i) / rem_n if rem_n > 0 else float("nan")
            loo_means.append(loo_mean)
            contrib.append(s_i / S if S != 0 else float("nan"))
        loo_means = np.array(loo_means)
        contrib = np.array(contrib)
        top_contrib_idx = np.argsort(-np.abs(contrib))[:5]
        top_syms = [(by_sym.index[i], round(float(contrib[i]), 3)) for i in top_contrib_idx]

        # jackknife by quarter
        q = pd.PeriodIndex(pd.DatetimeIndex(ts), freq="Q")
        dfq = pd.DataFrame({"q": q.astype(str), "dem": dem})
        by_q = dfq.groupby("q")["dem"].agg(["sum", "count"])
        loo_q_means = []
        for qk, row in by_q.iterrows():
            s_i, n_i = row["sum"], row["count"]
            rem_n = n - n_i
            loo_q_means.append((qk, (S - s_i) / rem_n if rem_n > 0 else float("nan")))

        overall_mean = S / n
        drop_2022_mask = pd.DatetimeIndex(ts).year != 2022
        mean_ex_2022 = float(dem[drop_2022_mask].mean()) if drop_2022_mask.any() else float("nan")
        n_ex_2022 = int(drop_2022_mask.sum())

        q4_2022_mask = ~((pd.DatetimeIndex(ts).year == 2022) &
                          (pd.DatetimeIndex(ts).month >= 10))
        mean_ex_q4_2022 = float(dem[q4_2022_mask].mean()) if q4_2022_mask.any() else float("nan")
        n_ex_q4_2022 = int(q4_2022_mask.sum())

        # tail-event contribution: top 5% by |dem|
        k = max(1, int(round(0.05 * n)))
        order_abs = np.argsort(-np.abs(dem))
        top5pct_sum = float(dem[order_abs[:k]].sum())
        top5pct_share = top5pct_sum / S if S != 0 else float("nan")

        out[H] = dict(
            n=n, total_edge_sum_bps=round(S, 1), overall_mean_bps=round(overall_mean, 3),
            jackknife_by_symbol_range=[round(float(loo_means.min()), 3),
                                        round(float(loo_means.max()), 3)],
            max_symbol_share_of_edge=round(float(np.max(np.abs(contrib))), 3),
            top5_symbols_by_share=top_syms,
            jackknife_by_quarter=[(qk, round(v, 3)) for qk, v in loo_q_means],
            mean_bps_excl_2022=round(mean_ex_2022, 3), n_excl_2022=n_ex_2022,
            mean_bps_excl_q4_2022=round(mean_ex_q4_2022, 3), n_excl_q4_2022=n_ex_q4_2022,
            top5pct_event_count=k, top5pct_share_of_total_edge=round(top5pct_share, 3),
        )
        print(f"H={H:>3}h  n={n} mean={overall_mean:.2f}  "
              f"jk_sym_range=[{out[H]['jackknife_by_symbol_range'][0]},{out[H]['jackknife_by_symbol_range'][1]}]  "
              f"max_sym_share={out[H]['max_symbol_share_of_edge']}  "
              f"ex2022={out[H]['mean_bps_excl_2022']} (n={n_ex_2022})  "
              f"exQ4'22={out[H]['mean_bps_excl_q4_2022']} (n={n_ex_q4_2022})  "
              f"top5%share={out[H]['top5pct_share_of_total_edge']}")
    return out


# ============================================================== section 4 demeaning verification
def section4_demeaning_check(recs, ctx, H=24):
    """Independent recomputation of the H=24 demeaned edge from raw per-symbol
    15m 'open' series via plain pandas ops (outer-joined wide frame + shift),
    NOT i7_signal_study.build_master/edges_for_events. Cross-checked against
    the study's own edges_for_events output for the identical events."""
    symbols = ctx["symbols"]
    df15_by_sym = ctx["df15_by_sym"]
    steps = H * 60 // GRID_MIN

    opens = {s: df15_by_sym[s].set_index("datetime")["open"] for s in symbols}
    wide = pd.concat(opens, axis=1)
    wide = wide.sort_index()
    fwd_ret = wide.shift(-steps) / wide - 1.0
    universe_mean_ts = fwd_ret.mean(axis=1, skipna=True)

    # data-coverage diagnostics
    coverage = {s: (wide[s].first_valid_index(), wide[s].last_valid_index())
                for s in symbols}
    is_start_np = IS_START
    late_start = {s: str(v[0]) for s, v in coverage.items() if v[0] is not None and v[0] > is_start_np}
    n_syms_over_time = wide.notna().sum(axis=1)
    is_window = (wide.index >= IS_START) & (wide.index < OOS_START)
    n_syms_is = n_syms_over_time[is_window]

    diffs = []
    my_recs = []
    for r in recs:
        H_key = f"dem_{H}"
        if H_key not in r:
            continue
        sym, ts, direc = r["sym"], r["ts"], r["dir"]
        ts_p = pd.Timestamp(ts)
        if ts_p not in wide.index:
            continue
        entry_price = wide.at[ts_p, sym]
        um = universe_mean_ts.at[ts_p] if ts_p in universe_mean_ts.index else np.nan
        raw_ret = fwd_ret.at[ts_p, sym] if ts_p in fwd_ret.index else np.nan
        if not (np.isfinite(raw_ret) and np.isfinite(um)):
            continue
        my_dem = direc * (raw_ret - um) * 1e4
        my_recs.append(my_dem)
        diffs.append(my_dem - r[H_key])

    diffs = np.array(diffs)
    my_recs = np.array(my_recs)
    result = dict(
        n_compared=int(len(diffs)),
        max_abs_diff_bps=round(float(np.max(np.abs(diffs))), 6) if len(diffs) else None,
        mean_abs_diff_bps=round(float(np.mean(np.abs(diffs))), 6) if len(diffs) else None,
        my_recomputed_mean_bps=round(float(my_recs.mean()), 3) if len(my_recs) else None,
        study_mean_bps_same_events=round(float(np.mean([r[f"dem_{H}"] for r in recs
                                                          if f"dem_{H}" in r])), 3),
        n_symbols_late_start=len(late_start),
        symbols_late_start=late_start,
        n_symbols_covering_is_window=dict(min=int(n_syms_is.min()), max=int(n_syms_is.max()),
                                            median=float(n_syms_is.median())),
    )
    print(f"demeaning check H={H}: n_compared={result['n_compared']} "
          f"max_abs_diff={result['max_abs_diff_bps']} mean_abs_diff={result['mean_abs_diff_bps']}")
    print(f"  my_recomputed_mean={result['my_recomputed_mean_bps']}  "
          f"study_mean(same events)={result['study_mean_bps_same_events']}")
    print(f"  symbols starting after IS_START: {len(late_start)} -> {list(late_start.keys())}")
    print(f"  symbols covering IS window at any 15m bar: min={result['n_symbols_covering_is_window']['min']} "
          f"max={result['n_symbols_covering_is_window']['max']} "
          f"median={result['n_symbols_covering_is_window']['median']}")
    return result


# ============================================================== section 5 multiple testing
def section5_multiple_testing(full_json_cells, headline_key):
    """BH-FDR over the 270-cell sweep's NAIVE demeaned t-stats (the numbers
    that would actually be quoted), plus a correlation-aware expected false
    positive count."""
    cells = [c for c in full_json_cells if c["demeaned"]["tstat"] is not None]
    n_cells = len(cells)
    from scipy import stats as sstats
    pvals = []
    for c in cells:
        t = c["demeaned"]["tstat"]
        p = 2 * (1 - sstats.norm.cdf(abs(t)))
        pvals.append(p)
    pvals = np.array(pvals)

    # naive expected false positives under full independence
    p_thresh_3 = 2 * (1 - sstats.norm.cdf(3.0))
    exp_fp_independent = n_cells * p_thresh_3
    n_exceed_3 = int(np.sum(np.array([abs(c["demeaned"]["tstat"]) for c in cells]) > 3))

    # crude effective-N: distinct (tf,size) x distinct tag-groups x distinct
    # filter x roughly-independent horizon clusters. tags/filters/horizons are
    # heavily nested/correlated (share events); treat as ~1 draw each beyond
    # the tf/size axis, times ~2 independent horizon regimes (short vs long).
    n_tf_size = len(set((c["tf"], c["size"]) for c in cells))
    eff_n = n_tf_size * 2   # 5 tf/size configs x ~2 independent horizon regimes
    exp_fp_correlated = eff_n * p_thresh_3

    # BH-FDR
    order = np.argsort(pvals)
    ranked_p = pvals[order]
    m = n_cells
    bh_crit = (np.arange(1, m + 1) / m) * 0.05
    passed = ranked_p <= bh_crit
    largest_pass = np.max(np.where(passed)[0]) if passed.any() else -1
    q_thresh_p = ranked_p[largest_pass] if largest_pass >= 0 else None

    headline_idx = None
    for i, c in enumerate(cells):
        if (c["tf"], c["size"], c["tag"], c["filter"], c["horizon"]) == headline_key:
            headline_idx = i
            break
    headline_p = pvals[headline_idx] if headline_idx is not None else None
    headline_rank = int(np.where(order == headline_idx)[0][0]) + 1 if headline_idx is not None else None
    headline_bh_crit = (headline_rank / m) * 0.05 if headline_rank else None
    headline_survives_bh = bool(headline_p is not None and headline_bh_crit is not None
                                  and headline_p <= headline_bh_crit)

    result = dict(
        n_cells=n_cells, n_exceeding_abs_t_3=n_exceed_3,
        expected_fp_if_independent=round(exp_fp_independent, 3),
        effective_n_correlated_estimate=eff_n,
        expected_fp_correlated_estimate=round(exp_fp_correlated, 3),
        bh_fdr_q05_p_threshold=round(q_thresh_p, 6) if q_thresh_p is not None else None,
        headline_p_value=headline_p, headline_rank_of_270=headline_rank,
        headline_bh_crit_at_rank=headline_bh_crit,
        headline_survives_bh_fdr_q05=headline_survives_bh,
    )
    print(f"cells={n_cells}  #|t|>3 observed={n_exceed_3}  "
          f"expected under independence={exp_fp_independent:.2f}  "
          f"expected under ~{eff_n} effective tests={exp_fp_correlated:.2f}")
    print(f"headline: rank {headline_rank}/{n_cells}, p={headline_p:.2e}, "
          f"BH q=0.05 crit at that rank={headline_bh_crit:.2e} -> "
          f"{'SURVIVES' if headline_survives_bh else 'FAILS'} BH-FDR")
    return result


# ============================================================== section 2 survivorship recheck
def section2_survivorship_recheck(base_symbols):
    """Optional: if the two delisted-perp downloads (LUNAUSDT, ANCUSDT --
    collapsed Terra ecosystem tokens, Binance USDS-M archive still serves
    their historical 1m klines even though the live contracts are gone) are
    staged in the session scratchpad, rebuild the master grid + headline
    events with them ADDED to the universe (53 symbols) and report the delta
    vs the original 51-symbol headline cell."""
    luna_p = SCRATCH_DL / "LUNAUSDT.csv.gz"
    anc_p = SCRATCH_DL / "ANCUSDT.csv.gz"
    if not (luna_p.exists() and anc_p.exists()):
        print("survivorship recheck: SKIPPED (scratch downloads not present)")
        return dict(skipped=True)

    from i7_signal_study import LOAD_START, LOAD_END

    def load_extra(path):
        df1 = pd.read_csv(path, parse_dates=["datetime"]).sort_values("datetime").reset_index(drop=True)
        df1 = df1[(df1["datetime"] >= LOAD_START) & (df1["datetime"] < LOAD_END)].reset_index(drop=True)
        return resample(df1, 15)

    df15_luna = load_extra(luna_p)
    df15_anc = load_extra(anc_p)
    print(f"LUNAUSDT: {len(df15_luna)} 15m bars, {df15_luna['datetime'].iloc[0]} .. {df15_luna['datetime'].iloc[-1]}")
    print(f"ANCUSDT: {len(df15_anc)} 15m bars, {df15_anc['datetime'].iloc[0]} .. {df15_anc['datetime'].iloc[-1]}")

    extra_symbols = ["LUNAUSDT", "ANCUSDT"]
    df15_by_sym = {}
    for sym in base_symbols:
        df15_by_sym[sym] = load_df15(sym)
    df15_by_sym["LUNAUSDT"] = df15_luna
    df15_by_sym["ANCUSDT"] = df15_anc
    sigma_by_sym = {s: daily_sigma_bps(df15_by_sym[s]) for s in df15_by_sym}

    all_syms = sorted(df15_by_sym)
    master_ts_vals, price_master, universe_curve = build_master(df15_by_sym)

    def events_for(sym):
        P = tf_arrays(df15_by_sym[sym], TF)
        daily_ts_sym, sigma_sym = sigma_by_sym[sym]
        ev = raw_events(P, SIZE)
        if len(ev["i"]) == 0:
            return None
        fld = event_fields(P, ev)
        base = fld["is_mask"] & fld["vr_pass"] & fld["adx_pass"]
        if not base.any():
            return None
        raw, dem, vn = edges_for_events(fld["entry_ts"], fld["entry_price"], ev["dir"],
                                          master_ts_vals, price_master[sym], universe_curve,
                                          daily_ts_sym, sigma_sym, HORIZONS)
        idxs = np.where(base)[0]
        return [dict(sym=sym, ts=fld["entry_ts"][k], **{f"dem_{H}": float(dem[H][k]) for H in HORIZONS})
                for k in idxs]

    recs53 = []
    n_extra_events = {s: 0 for s in extra_symbols}
    for sym in all_syms:
        r = events_for(sym)
        if r:
            recs53.extend(r)
            if sym in extra_symbols:
                n_extra_events[sym] = len(r)

    out = {}
    for H in HORIZONS:
        _, _, dem53 = h_arrays(recs53, H)
        s53 = naive_stats(dem53)
        # events belonging only to LUNA/ANC themselves
        extra_only = [r for r in recs53 if r["sym"] in extra_symbols and np.isfinite(r.get(f"dem_{H}", np.nan))]
        extra_dem = np.array([r[f"dem_{H}"] for r in extra_only])
        out[H] = dict(n_53symbols=s53["n"], mean_bps_53symbols=s53["mean_bps"], tstat_53symbols=s53["tstat"],
                       n_extra_own_events=len(extra_dem),
                       extra_own_events_mean_bps=round(float(extra_dem.mean()), 2) if len(extra_dem) else None)
        print(f"H={H:>3}h  53-symbol mean={s53['mean_bps']} t={s53['tstat']} (n={s53['n']})  "
              f"[vs 51-symbol original]  LUNA+ANC own events: n={len(extra_dem)} "
              f"mean={out[H]['extra_own_events_mean_bps']}")

    return dict(skipped=False, n_extra_events=n_extra_events, by_horizon=out)


# ============================================================== main
def main():
    t0 = time.time()
    symbols = list_symbols()
    print(f"symbols ({len(symbols)}): {','.join(symbols)}")

    print("\n=== building headline events (tf=60 size=96 tag=both filter=vr_adx) ===")
    recs, ctx = build_headline_events(symbols)
    print(f"headline events collected: {len(recs)}, elapsed={time.time()-t0:.0f}s")

    print("\n=== SECTION 1: overlapping-window t-stat inflation ===")
    sec1 = section1_overlap(recs)

    print("\n=== SECTION 2: survivorship ===")
    sec2 = section2_survivorship_recheck(symbols)

    print("\n=== SECTION 3: concentration (jackknife) ===")
    sec3 = section3_concentration(recs)

    print("\n=== SECTION 4: demeaning verification ===")
    sec4 = section4_demeaning_check(recs, ctx, H=24)

    print("\n=== SECTION 5: multiple testing ===")
    import json as _json
    full = _json.loads(Path(RESULTS_DIR / "i7_signal_study_full.json").read_text())
    headline_key = (60, 96, "both", "vr_adx", 24)
    sec5 = section5_multiple_testing(full["cells"], headline_key)

    out = dict(
        meta=dict(n_symbols=len(symbols), horizons=HORIZONS, tf=TF, size=SIZE,
                   tag="both", filter="vr_adx", boot_iters=BOOT_ITERS,
                   elapsed_s=round(time.time() - t0, 1)),
        section1_overlap=sec1,
        section2_survivorship=sec2,
        section3_concentration=sec3,
        section4_demeaning=sec4,
        section5_multiple_testing=sec5,
    )
    out_path = RESULTS_DIR / "i7_robustness.json"
    out_path.write_text(_json.dumps(out, indent=1, default=str))
    print(f"\nwrote {out_path}, total elapsed={time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
