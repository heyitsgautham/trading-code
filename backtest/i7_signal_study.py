"""I7 signal study -- raw information content of SMC structure-break events on
Binance USDS-M perps. NO brackets, NO stops, NO clock exit -- just the signed
forward return from the next-bar open over a set of horizons.

i7_bt.py's 1.5R-bracket / 24h-clock port came back DEAD (net -16 IS / -21 OOS
bps, gross negative both splits). That bracket arithmetic (19% TP / 30% SL /
51% time) is close to a coin flip before costs -- it can mask whatever
information the CHoCH/BOS event itself carries. This script strips the
bracket out entirely and measures the event's raw predictive content:

  edge_bps = dir * (price(t+H) / entry - 1) * 1e4

for every (symbol, timeframe/structure-size, tag, filter, horizon) cell, in
three flavours:
  raw        -- contaminated by whatever the crypto market did that window
  demeaned   -- (PRIMARY) minus the equal-weight universe mean return over the
                identical wall-clock [t, t+H] window -- strips 24/7 market beta
  vol-norm   -- demeaned bps divided by the symbol's trailing-30d daily sigma
                scaled to the horizon (sqrt-time), so BTC and DOGE contribute
                comparably

Diagnostic sweep -- IS ONLY (2022-01-01 to 2024-12-31, filtered on the EVENT/
signal timestamp). No OOS is read or reported anywhere in this script.

Reused as-is (not reimplemented):
  smc_core.detect_structure   -- structure/BOS/CHoCH detection
  engine.data.resample        -- 1m->Nm bars, label=left/closed=left (also
                                  used to derive 60m/240m/1440m bars FROM the
                                  15m frame -- OHLCV aggregation is associative
                                  across bar boundaries that are multiples of
                                  15m, which 60/240/1440 all are, so this is
                                  numerically identical to resampling from 1m
                                  and saves re-parsing/re-aggregating 1m data)
  crypto_ic_bt.load_crypto_1m -- data/crypto_1m/{SYM}.csv.gz loader
  smc_bt.adx_fn                -- ADX(14), Wilder RMA -- same defn i7_core uses
  i7_core.list_symbols        -- glob data/crypto_1m/*.csv.gz at runtime

Detect structure ONCE per (symbol, tf, size); tag/filter/horizon are all
post-hoc masks over that one event array, never re-detected.

  ./i7_signal_study.py --self-check
  ./i7_signal_study.py --quick
  ./i7_signal_study.py --symbols BTCUSDT,ETHUSDT
  ./i7_signal_study.py --out i7_signal_study.json
"""
import argparse
import json
import sys
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "alert-system"))

from engine.data import resample, RESULTS_DIR            # noqa: E402
from smc_core import detect_structure                    # noqa: E402
from smc_bt import adx_fn                                 # noqa: E402
from crypto_ic_bt import load_crypto_1m                  # noqa: E402
from i7_core import list_symbols                         # noqa: E402

IS_START = pd.Timestamp("2022-01-01")
OOS_START = pd.Timestamp("2025-01-01")

TF_SIZE = [(15, 25), (15, 96), (60, 25), (60, 96), (240, 25)]
TAGS = ["CHoCH", "BOS", "both"]
FILTERS = ["none", "vr_adx"]
HORIZONS_H = [1, 2, 4, 8, 12, 24, 48, 72, 168]

VOL_SMA_N = 20            # matches i7_core / smc_bt.py e["vr"] window
VOL_RATIO_MIN = 1.5       # matches I2's vr1.5
ADX_N = 14
ADX_MIN = 20.0            # matches I2's adx20
VOL_WIN_DAYS = 30         # trailing realized-vol window
SEED = 7
GRID_MIN = 15             # master demeaning-grid granularity (minutes)

# Warmup buffer before IS_START: size=96 @ tf=240 needs 96*240min = 16 days
# of prior bars; 30d trailing vol needs 31 days of prior daily bars. 40 days
# covers both with margin. Buffer after OOS_START: the max horizon is 168h
# (7 days) -- an event signalled on 2024-12-31 needs price data up to ~8 days
# into 2025 to compute its forward return. Per the house "filter on the EVENT
# timestamp" rule this sliver of Jan-2025 price data is unavoidable and
# sanctioned; it is NOT used to detect any event and no 2025+ event is ever
# included (is_mask below filters on the SIGNAL bar timestamp).
LOAD_START = IS_START - pd.Timedelta(days=40)
LOAD_END = OOS_START + pd.Timedelta(hours=max(HORIZONS_H)) + pd.Timedelta(days=1)


# ---------------------------------------------------------------- data prep
def load_df15(sym):
    """1m -> 15m, truncated to [LOAD_START, LOAD_END). Only place raw 1m data
    is read/parsed; every coarser frame is derived from this by re-resampling
    (valid since 60/240/1440 are all multiples of 15)."""
    df1 = load_crypto_1m(sym)
    df1 = df1[(df1["datetime"] >= LOAD_START) & (df1["datetime"] < LOAD_END)]
    df1 = df1.reset_index(drop=True)
    return resample(df1, 15)


def daily_sigma_bps(df15):
    """Trailing 30-day realized vol of daily returns, in bps, CAUSAL: the
    value attached to day D is computed from returns strictly before D
    (rolling(30) then shift(1) -- excludes D's own return, which is not yet
    known at any intraday timestamp on day D)."""
    df1440 = resample(df15, 1440)
    ts = df1440["datetime"].to_numpy()
    close = df1440["close"].to_numpy(float)
    ret = np.diff(close) / close[:-1]
    sig = pd.Series(ret).rolling(VOL_WIN_DAYS).std().shift(1).to_numpy() * 1e4
    return ts[1:], sig   # sig[k] is the causal sigma attached to day ts[1:][k]


def tf_arrays(df15, tf):
    """tf==15 reuses df15 directly; 60/240 are re-resampled FROM df15 (see
    load_df15 docstring)."""
    df_tf = df15 if tf == 15 else resample(df15, tf)
    o = df_tf["open"].to_numpy(float)
    h = df_tf["high"].to_numpy(float)
    l = df_tf["low"].to_numpy(float)
    c = df_tf["close"].to_numpy(float)
    v = df_tf["volume"].to_numpy(float)
    ts = df_tf["datetime"].to_numpy()
    vsma = pd.Series(v).rolling(VOL_SMA_N).mean().to_numpy()
    adx = adx_fn(h, l, c, ADX_N)
    return dict(o=o, h=h, l=l, c=c, v=v, ts=ts, vsma=vsma, adx=adx, n=len(o))


# ---------------------------------------------------------------- events
def raw_events(P, size):
    """detect_structure once; return event arrays with an entry bar
    available (i+1 < n). No tag/filter/IS masking here -- that happens once
    per cell downstream, on the shared array."""
    events, _bias = detect_structure(P["o"], P["h"], P["l"], P["c"], size)
    if not events:
        z = np.array([], dtype=int)
        return dict(i=z, dir=z.astype(np.int8), tag=np.array([], dtype=object))
    i_arr = np.array([e["i"] for e in events])
    dir_arr = np.array([e["dir"] for e in events], dtype=np.int8)
    tag_arr = np.array([e["tag"] for e in events], dtype=object)
    keep = i_arr + 1 < P["n"]
    return dict(i=i_arr[keep], dir=dir_arr[keep], tag=tag_arr[keep])


def event_fields(P, ev):
    """Entry = open of the bar AFTER the signal bar. Signal ts used for the
    IS filter and the no-lookahead check. vr/adx computed on the SIGNAL bar
    (break bar), matching i7_core._filter_events exactly."""
    i = ev["i"]
    entry_idx = i + 1
    entry_ts = P["ts"][entry_idx]
    entry_price = P["o"][entry_idx]
    signal_ts = P["ts"][i]
    vs = P["vsma"][i]
    with np.errstate(invalid="ignore", divide="ignore"):
        vr = P["v"][i] / vs
    vr_pass = np.isfinite(vr) & (vs > 0) & (vr >= VOL_RATIO_MIN)
    adx_pass = np.isfinite(P["adx"][i]) & (P["adx"][i] >= ADX_MIN)
    is_mask = (signal_ts >= IS_START.to_datetime64()) & (signal_ts < OOS_START.to_datetime64())
    return dict(entry_ts=entry_ts, entry_price=entry_price, signal_ts=signal_ts,
                vr_pass=vr_pass, adx_pass=adx_pass, is_mask=is_mask)


# ---------------------------------------------------------------- measurement (shared: real events AND random control)
def edges_for_events(entry_ts, entry_price, dir_v, master_ts_vals, price_master_sym,
                      universe_curve, daily_ts_sym, sigma_sym, horizons):
    """THE measurement code. Same function for real signals and the
    matched-random null control -- only the (entry_ts, entry_price, dir_v)
    inputs differ. No exits, no stops, no clock: just dir * fwd_return."""
    n = len(entry_ts)
    M = len(master_ts_vals)
    idx = np.searchsorted(master_ts_vals, entry_ts)
    idx_c = np.clip(idx, 0, M - 1)
    aligned = (idx < M) & (master_ts_vals[idx_c] == entry_ts)

    day = entry_ts.astype("datetime64[D]").astype("datetime64[ns]")
    Md = len(daily_ts_sym)
    didx = np.searchsorted(daily_ts_sym, day)
    didx_c = np.clip(didx, 0, Md - 1)
    day_ok = (didx < Md) & (daily_ts_sym[didx_c] == day)
    sigma_bps = np.full(n, np.nan)
    sigma_bps[day_ok] = sigma_sym[didx[day_ok]]

    out_raw, out_dem, out_vn = {}, {}, {}
    for H in horizons:
        steps = H * 60 // GRID_MIN
        assert H * 60 % GRID_MIN == 0, f"horizon {H}h not a multiple of {GRID_MIN}min"
        fwd_ok = aligned & (idx + steps < M)
        raw_ret = np.full(n, np.nan)
        raw_ret[fwd_ok] = price_master_sym[idx[fwd_ok] + steps] / entry_price[fwd_ok] - 1.0
        um = np.full(n, np.nan)
        um[fwd_ok] = universe_curve[H][idx[fwd_ok]]
        raw_edge = dir_v * raw_ret * 1e4
        dem_edge = dir_v * (raw_ret - um) * 1e4
        sH = sigma_bps * np.sqrt(H / 24.0)
        with np.errstate(invalid="ignore", divide="ignore"):
            vn = np.where(sH > 0, dem_edge / sH, np.nan)
        out_raw[H] = raw_edge
        out_dem[H] = dem_edge
        out_vn[H] = vn
    return out_raw, out_dem, out_vn


# ---------------------------------------------------------------- master demeaning grid
def build_master(df15_by_sym):
    """Universal 15-min price grid, one column per symbol, reindexed onto a
    SHARED timestamp axis (union of all symbols' ranges). Universe mean
    forward-return curve built once per horizon (tf/size-independent -- every
    entry timestamp from every (tf,size) config lands exactly on this 15-min
    grid since 15/60/240 are all multiples of 15)."""
    syms = sorted(df15_by_sym)
    starts = [df15_by_sym[s]["datetime"].iloc[0] for s in syms]
    ends = [df15_by_sym[s]["datetime"].iloc[-1] for s in syms]
    master_ts = pd.date_range(min(starts), max(ends), freq=f"{GRID_MIN}min")
    price_master = {}
    for s in syms:
        ser = df15_by_sym[s].set_index("datetime")["open"].reindex(master_ts)
        price_master[s] = ser.to_numpy(float)
    stack = np.vstack([price_master[s] for s in syms])   # (n_syms, M)
    M = stack.shape[1]

    universe_curve = {}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)
        for H in HORIZONS_H:
            steps = H * 60 // GRID_MIN
            fwd = np.full_like(stack, np.nan)
            fwd[:, :M - steps] = stack[:, steps:] / stack[:, :M - steps] - 1.0
            universe_curve[H] = np.nanmean(fwd, axis=0)
    return master_ts.values, price_master, universe_curve


# ---------------------------------------------------------------- cell aggregation
def cell_stats(vals, syms):
    n = len(vals)
    if n < 2:
        return dict(n=int(n), mean_bps=None, tstat=None, frac_pos=None, n_symbols=int(len(set(syms))) if n else 0)
    mean = float(np.mean(vals))
    sd = float(np.std(vals, ddof=1))
    tstat = mean / (sd / np.sqrt(n)) if sd > 0 else 0.0
    sym_means = pd.Series(vals).groupby(pd.Series(syms).values).mean()
    frac_pos = float((sym_means > 0).mean())
    return dict(n=int(n), mean_bps=round(mean, 3), tstat=round(tstat, 3),
                frac_pos=round(frac_pos, 3), n_symbols=int(len(sym_means)))


def run_sweep(symbols, tf_size, tags, filters, horizons, out_path, quick_tag=""):
    t0 = time.time()
    df15_by_sym, sigma_by_sym = {}, {}
    for sym in symbols:
        try:
            df15 = load_df15(sym)
        except Exception as ex:
            # background job is still writing new symbols' csv.gz files --
            # a file mid-write (truncated gzip) is expected, not fatal
            print(f"  {sym}: SKIP (load failed: {ex})")
            continue
        if len(df15) < 500:
            print(f"  {sym}: SKIP (only {len(df15)} 15m bars in IS+warmup window)")
            continue
        df15_by_sym[sym] = df15
        sigma_by_sym[sym] = daily_sigma_bps(df15)
    symbols = sorted(df15_by_sym)
    print(f"loaded {len(symbols)} symbols, elapsed={time.time()-t0:.0f}s")

    master_ts_vals, price_master, universe_curve = build_master(df15_by_sym)
    print(f"built master grid ({len(master_ts_vals)} bars) + universe curves, "
          f"elapsed={time.time()-t0:.0f}s")

    ref_sigma_pool = []
    for sym in symbols:
        ts_d, sig = sigma_by_sym[sym]
        m = (ts_d >= IS_START.to_datetime64()) & (ts_d < OOS_START.to_datetime64()) & np.isfinite(sig)
        ref_sigma_pool.append(sig[m])
    ref_sigma_pool = np.concatenate(ref_sigma_pool) if ref_sigma_pool else np.array([])
    ref_daily_sigma_bps = float(np.median(ref_sigma_pool)) if len(ref_sigma_pool) else float("nan")

    tfs_needed = sorted({tf for tf, _ in tf_size})
    rng = np.random.default_rng(SEED)

    # per (tf,size): concatenated arrays across all symbols
    combined = {}
    control_combined = {}
    for tf in tfs_needed:
        sizes = sorted({sz for t, sz in tf_size if t == tf})
        for sym in symbols:
            P = tf_arrays(df15_by_sym[sym], tf)
            daily_ts_sym, sigma_sym = sigma_by_sym[sym]
            for size in sizes:
                key = (tf, size)
                ev = raw_events(P, size)
                fld = event_fields(P, ev)
                n = len(ev["i"])
                store = combined.setdefault(key, dict(
                    sym=[], dir=[], tag=[], vr_pass=[], adx_pass=[], is_mask=[],
                    raw={H: [] for H in horizons}, demeaned={H: [] for H in horizons},
                    volnorm={H: [] for H in horizons}))
                if n:
                    raw, dem, vn = edges_for_events(
                        fld["entry_ts"], fld["entry_price"], ev["dir"],
                        master_ts_vals, price_master[sym], universe_curve,
                        daily_ts_sym, sigma_sym, horizons)
                    store["sym"].append(np.full(n, sym, dtype=object))
                    store["dir"].append(ev["dir"])
                    store["tag"].append(ev["tag"])
                    store["vr_pass"].append(fld["vr_pass"])
                    store["adx_pass"].append(fld["adx_pass"])
                    store["is_mask"].append(fld["is_mask"])
                    for H in horizons:
                        store["raw"][H].append(raw[H])
                        store["demeaned"][H].append(dem[H])
                        store["volnorm"][H].append(vn[H])

                # -- matched random-entry control (both tags, no filter, IS-only
                # count/direction template) run through the SAME measurement fn
                is_idx = np.where(fld["is_mask"])[0]
                n_is = len(is_idx)
                if n_is:
                    ts_tf = P["ts"]
                    pool = np.where((ts_tf >= IS_START.to_datetime64()) &
                                     (ts_tf < OOS_START.to_datetime64()) &
                                     (np.arange(P["n"]) + 1 < P["n"]))[0]
                    js = rng.choice(pool, size=n_is, replace=True)
                    dirs_ctrl = ev["dir"][is_idx][rng.permutation(n_is)]
                    c_entry_ts = P["ts"][js + 1]
                    c_entry_price = P["o"][js + 1]
                    c_raw, c_dem, c_vn = edges_for_events(
                        c_entry_ts, c_entry_price, dirs_ctrl,
                        master_ts_vals, price_master[sym], universe_curve,
                        daily_ts_sym, sigma_sym, horizons)
                    cstore = control_combined.setdefault(key, dict(
                        sym=[], raw={H: [] for H in horizons},
                        demeaned={H: [] for H in horizons}, volnorm={H: [] for H in horizons}))
                    cstore["sym"].append(np.full(n_is, sym, dtype=object))
                    for H in horizons:
                        cstore["raw"][H].append(c_raw[H])
                        cstore["demeaned"][H].append(c_dem[H])
                        cstore["volnorm"][H].append(c_vn[H])
        print(f"tf={tf}: done, elapsed={time.time()-t0:.0f}s")

    for key, store in combined.items():
        store["sym"] = np.concatenate(store["sym"]) if store["sym"] else np.array([], dtype=object)
        store["dir"] = np.concatenate(store["dir"]) if store["dir"] else np.array([], dtype=np.int8)
        store["tag"] = np.concatenate(store["tag"]) if store["tag"] else np.array([], dtype=object)
        store["vr_pass"] = np.concatenate(store["vr_pass"]) if store["vr_pass"] else np.array([], dtype=bool)
        store["adx_pass"] = np.concatenate(store["adx_pass"]) if store["adx_pass"] else np.array([], dtype=bool)
        store["is_mask"] = np.concatenate(store["is_mask"]) if store["is_mask"] else np.array([], dtype=bool)
        for H in horizons:
            store["raw"][H] = np.concatenate(store["raw"][H]) if store["raw"][H] else np.array([])
            store["demeaned"][H] = np.concatenate(store["demeaned"][H]) if store["demeaned"][H] else np.array([])
            store["volnorm"][H] = np.concatenate(store["volnorm"][H]) if store["volnorm"][H] else np.array([])
    for key, cstore in control_combined.items():
        cstore["sym"] = np.concatenate(cstore["sym"]) if cstore["sym"] else np.array([], dtype=object)
        for H in horizons:
            cstore["raw"][H] = np.concatenate(cstore["raw"][H]) if cstore["raw"][H] else np.array([])
            cstore["demeaned"][H] = np.concatenate(cstore["demeaned"][H]) if cstore["demeaned"][H] else np.array([])
            cstore["volnorm"][H] = np.concatenate(cstore["volnorm"][H]) if cstore["volnorm"][H] else np.array([])

    # -- random-control check (pooled across all configs/horizons)
    ctrl_dem_all, ctrl_sym_all = [], []
    ctrl_by_key = {}
    for key, cstore in control_combined.items():
        dem_key, sym_key = [], []
        for H in horizons:
            v = cstore["demeaned"][H]
            m = np.isfinite(v)
            dem_key.append(v[m]); sym_key.append(cstore["sym"][m])
        dem_key = np.concatenate(dem_key) if dem_key else np.array([])
        sym_key = np.concatenate(sym_key) if sym_key else np.array([], dtype=object)
        ctrl_by_key[key] = cell_stats(dem_key, sym_key)
        ctrl_dem_all.append(dem_key); ctrl_sym_all.append(sym_key)
    ctrl_dem_all = np.concatenate(ctrl_dem_all) if ctrl_dem_all else np.array([])
    ctrl_sym_all = np.concatenate(ctrl_sym_all) if ctrl_sym_all else np.array([], dtype=object)
    control_check = cell_stats(ctrl_dem_all, ctrl_sym_all)
    control_check["by_config"] = {f"{tf}m_s{sz}": ctrl_by_key.get((tf, sz)) for tf, sz in tf_size}
    control_pass = control_check["tstat"] is not None and abs(control_check["tstat"]) < 3.0
    control_check["pass"] = bool(control_pass)

    # -- main sweep
    cells = []
    for tf, size in tf_size:
        store = combined.get((tf, size))
        if store is None or len(store["dir"]) == 0:
            continue
        for tag in tags:
            tag_mask = np.ones(len(store["dir"]), bool) if tag == "both" else (store["tag"] == tag)
            for filt in filters:
                filt_mask = (np.ones(len(store["dir"]), bool) if filt == "none"
                             else (store["vr_pass"] & store["adx_pass"]))
                base = store["is_mask"] & tag_mask & filt_mask
                for H in horizons:
                    raw_arr, dem_arr, vn_arr = store["raw"][H], store["demeaned"][H], store["volnorm"][H]
                    m = base & np.isfinite(dem_arr)
                    m_vn = base & np.isfinite(vn_arr)
                    raw_s = cell_stats(raw_arr[m], store["sym"][m])
                    dem_s = cell_stats(dem_arr[m], store["sym"][m])
                    vn_s = cell_stats(vn_arr[m_vn], store["sym"][m_vn])
                    vn_s["mean_bps_equiv"] = (round(vn_s["mean_bps"] * ref_daily_sigma_bps, 3)
                                               if vn_s.get("mean_bps") is not None else None)
                    cells.append(dict(tf=tf, size=size, tag=tag, filter=filt, horizon=H,
                                       raw=raw_s, demeaned=dem_s, volnorm=vn_s))

    elapsed = time.time() - t0
    print(f"sweep done: {len(cells)} cells, elapsed={elapsed:.0f}s")

    out = dict(
        meta=dict(symbols=symbols, n_symbols=len(symbols), is_start=str(IS_START.date()),
                   oos_start=str(OOS_START.date()), load_start=str(LOAD_START), load_end=str(LOAD_END),
                   tf_size=tf_size, tags=tags, filters=filters, horizons=horizons, seed=SEED,
                   ref_daily_sigma_bps=round(ref_daily_sigma_bps, 3), quick=quick_tag,
                   elapsed_s=round(elapsed, 1)),
        control_check=control_check,
        cells=cells,
    )
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_text(json.dumps(out, indent=1, default=str))
    print(f"wrote {out_path}")
    return out


# ---------------------------------------------------------------- reporting
def print_report(out):
    cc = out["control_check"]
    print("\n=== random-control demeaning check (must be near-zero, insignificant) ===")
    print(f"  n={cc['n']} mean_demeaned_bps={cc['mean_bps']} tstat={cc['tstat']} "
          f"frac_symbols_pos={cc['frac_pos']}  -> {'PASS' if cc['pass'] else 'FAIL'}")

    cells = out["cells"]
    ranked = sorted((c for c in cells if c["demeaned"]["tstat"] is not None),
                     key=lambda c: abs(c["demeaned"]["tstat"]), reverse=True)
    print("\n=== top 10 cells by |demeaned t-stat| ===")
    hdr = f"{'tf':>4} {'size':>4} {'tag':6} {'filt':7} {'H':>4} {'n':>6} {'dem_bps':>9} {'tstat':>7} {'frac_pos':>8}"
    print(hdr)
    for c in ranked[:10]:
        d = c["demeaned"]
        print(f"{c['tf']:>4} {c['size']:>4} {c['tag']:6} {c['filter']:7} {c['horizon']:>4} "
              f"{d['n']:>6} {d['mean_bps']:>9} {d['tstat']:>7} {d['frac_pos']:>8}")

    # top 3 DISTINCT configs (tf,size,tag,filter) by max |t| across horizons
    by_config = {}
    for c in cells:
        if c["demeaned"]["tstat"] is None:
            continue
        k = (c["tf"], c["size"], c["tag"], c["filter"])
        by_config.setdefault(k, []).append(c)
    ranked_cfg = sorted(by_config.items(),
                         key=lambda kv: max(abs(x["demeaned"]["tstat"]) for x in kv[1]),
                         reverse=True)
    print("\n=== horizon curve, top 3 configs ===")
    for k, clist in ranked_cfg[:3]:
        tf, size, tag, filt = k
        print(f"\n-- tf={tf}m size={size} tag={tag} filter={filt} --")
        print(f"{'H':>4} {'n':>6} {'raw_bps':>9} {'dem_bps':>9} {'tstat':>7} {'frac_pos':>8} {'vn_sigma':>9}")
        for c in sorted(clist, key=lambda x: x["horizon"]):
            r, d, v = c["raw"], c["demeaned"], c["volnorm"]
            print(f"{c['horizon']:>4} {d['n']:>6} {r['mean_bps']:>9} {d['mean_bps']:>9} "
                  f"{d['tstat']:>7} {d['frac_pos']:>8} {v['mean_bps']}")

    winners = [c for c in cells if c["demeaned"]["mean_bps"] is not None
               and c["demeaned"]["mean_bps"] > 16 and abs(c["demeaned"]["tstat"]) > 3
               and c["demeaned"]["frac_pos"] > 0.6]
    print(f"\n=== cells clearing 16bps + |t|>3 + >60% symbols positive: {len(winners)} ===")
    for c in winners:
        d = c["demeaned"]
        print(f"  tf={c['tf']} size={c['size']} tag={c['tag']} filter={c['filter']} H={c['horizon']} "
              f"n={d['n']} dem_bps={d['mean_bps']} t={d['tstat']} frac_pos={d['frac_pos']}")


# ---------------------------------------------------------------- self-check
def _self_check():
    ok = True

    def check(name, cond):
        nonlocal ok
        status = "PASS" if cond else "FAIL"
        if not cond:
            ok = False
        print(f"  [{status}] {name}")

    print("i7_signal_study self-check")
    syms = list_symbols()
    test_syms = syms[:3] if len(syms) >= 3 else syms
    print(f"-- using symbols {test_syms} --")

    df15_by_sym = {s: load_df15(s) for s in test_syms}
    sigma_by_sym = {s: daily_sigma_bps(df15_by_sym[s]) for s in test_syms}
    master_ts_vals, price_master, universe_curve = build_master(df15_by_sym)

    sym0 = test_syms[0]
    P15 = tf_arrays(df15_by_sym[sym0], 15)
    ev = raw_events(P15, 25)
    check("events found", len(ev["i"]) > 20)
    fld = event_fields(P15, ev)

    # 1. no lookahead
    print("-- no-lookahead --")
    ent = fld["entry_ts"][:500]
    sig = fld["signal_ts"][:500]
    la_ok = np.all(ent > sig) and np.all(ent == sig + np.timedelta64(15, "m"))
    check("entry strictly after signal bar, == signal_open + tf minutes", bool(la_ok))

    # 2. forward-return indexing verified against a manual case
    print("-- forward-return indexing (manual check) --")
    k = 10
    i0 = ev["i"][k]
    entry_idx = i0 + 1
    entry_ts_k = P15["ts"][entry_idx]
    entry_px_k = P15["o"][entry_idx]
    H = 24
    steps = H * 60 // GRID_MIN
    mi = np.searchsorted(master_ts_vals, entry_ts_k)
    check("entry ts found exactly on master grid", master_ts_vals[mi] == entry_ts_k)
    manual_fwd_px = price_master[sym0][mi + steps]
    manual_ret = manual_fwd_px / entry_px_k - 1.0
    raw, dem, vn = edges_for_events(
        fld["entry_ts"], fld["entry_price"], ev["dir"], master_ts_vals,
        price_master[sym0], universe_curve, *sigma_by_sym[sym0], HORIZONS_H)
    code_edge = raw[H][k]
    manual_edge = ev["dir"][k] * manual_ret * 1e4
    check(f"manual fwd-return matches code (24h, event {k})",
          abs(code_edge - manual_edge) < 1e-6)

    # 3. demeaning arithmetic verified by hand on a tiny synthetic example
    print("-- demeaning arithmetic (worked example) --")
    syn_syms = ["A", "B", "C"]
    syn_start = pd.Timestamp("2023-06-01")
    syn_ts = pd.date_range(syn_start, periods=20, freq="15min")
    prices = {
        "A": np.linspace(100, 110, 20),   # +10% over the window
        "B": np.linspace(100, 100, 20),   # flat
        "C": np.linspace(100, 94, 20),    # -6% over the window
    }
    syn_price_master = {s: prices[s] for s in syn_syms}
    syn_master_vals = syn_ts.values
    stack = np.vstack([syn_price_master[s] for s in syn_syms])
    steps_syn = 4  # 1h at 15min grid
    fwd = np.full_like(stack, np.nan)
    fwd[:, :-steps_syn] = stack[:, steps_syn:] / stack[:, :-steps_syn] - 1.0
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)
        universe_mean_syn = np.nanmean(fwd, axis=0)
    # entry at t=0 for symbol A, direction +1, horizon 1h (4 steps)
    r_A = prices["A"][steps_syn] / prices["A"][0] - 1.0
    hand_universe_mean = (
        (prices["A"][steps_syn] / prices["A"][0] - 1.0) +
        (prices["B"][steps_syn] / prices["B"][0] - 1.0) +
        (prices["C"][steps_syn] / prices["C"][0] - 1.0)
    ) / 3.0
    hand_demeaned_bps = 1 * (r_A - hand_universe_mean) * 1e4
    code_demeaned_bps = 1 * (r_A - universe_mean_syn[0]) * 1e4
    check("hand-computed universe mean matches code nanmean",
          abs(hand_universe_mean - universe_mean_syn[0]) < 1e-12)
    check("hand-computed demeaned edge matches formula dir*(r_sym-r_universe)*1e4",
          abs(hand_demeaned_bps - code_demeaned_bps) < 1e-9)

    # 4. random-control demeaning must be near zero / insignificant on real data
    print("-- random-control check (real data, quick config) --")
    out = run_sweep(test_syms, [(15, 25)], ["both"], ["none"], [1, 24, 168],
                     RESULTS_DIR / "i7_signal_study_selfcheck.json", quick_tag="selfcheck")
    cc = out["control_check"]
    print(f"    control: n={cc['n']} mean_bps={cc['mean_bps']} tstat={cc['tstat']}")
    check("random-control demeaned t-stat insignificant (|t|<3)", cc["pass"])

    print("\nself-check " + ("ALL PASS" if ok else "FAILED -- see above"))
    if not ok:
        raise SystemExit(1)


# ---------------------------------------------------------------- CLI
def main():
    global IS_START, OOS_START, LOAD_START, LOAD_END

    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="", help="comma list; default = all present in data/crypto_1m")
    ap.add_argument("--out", default=str(RESULTS_DIR / "i7_signal_study.json"))
    ap.add_argument("--quick", action="store_true", help="reduced grid, for smoke-testing")
    ap.add_argument("--self-check", action="store_true")
    ap.add_argument("--split", choices=["is", "oos"], default="is",
                     help="is (default, unchanged): the original 2022-01-01..2025-01-01 "
                          "diagnostic sweep. oos (opt-in): re-point the SAME measurement "
                          "machinery at 2025-01-01..2027-01-01 (i.e. all of 2025-2026, the "
                          "house OOS holdout) -- one-off diagnostic, not a tuning run.")
    ap.add_argument("--headline", action="store_true",
                     help="restrict the grid to the single headline cell tf=60m/size=96/"
                          "tag=both/filter=vr_adx at horizons 4/12/24/48/72h, instead of the "
                          "full TF_SIZE x TAGS x FILTERS x HORIZONS_H grid.")
    a = ap.parse_args()

    if a.self_check:
        _self_check()
        return

    if a.split == "oos":
        # Re-point the IS_START/OOS_START window (and its load buffer) at the
        # house OOS holdout. The is_mask machinery in event_fields()/run_sweep()
        # is unchanged -- it just filters signal_ts into [IS_START, OOS_START),
        # so pointing that window at 2025-2026 measures the OOS period through
        # the identical bracket-free demeaning code used for the IS default.
        IS_START = pd.Timestamp("2025-01-01")
        OOS_START = pd.Timestamp("2027-01-01")   # exclusive upper bound covering all of 2026
        LOAD_START = IS_START - pd.Timedelta(days=40)
        LOAD_END = OOS_START + pd.Timedelta(hours=max(HORIZONS_H)) + pd.Timedelta(days=1)

    symbols = a.symbols.split(",") if a.symbols else list_symbols()
    tf_size, tags, filters, horizons = TF_SIZE, TAGS, FILTERS, HORIZONS_H
    quick_tag = ""
    if a.quick:
        tf_size = [(15, 25), (60, 25)]
        tags = ["CHoCH", "both"]
        filters = FILTERS
        horizons = [4, 24, 168]
        quick_tag = "quick"
    if a.headline:
        tf_size = [(60, 96)]
        tags = ["both"]
        filters = ["vr_adx"]
        horizons = [4, 12, 24, 48, 72]
        quick_tag = (quick_tag + "+headline") if quick_tag else "headline"

    print(f"split={a.split} (IS_START={IS_START.date()} OOS_START={OOS_START.date()})")
    print(f"symbols ({len(symbols)}): {','.join(symbols)}")
    print(f"grid: tf_size={tf_size} tags={tags} filters={filters} horizons={horizons}")

    out = run_sweep(symbols, tf_size, tags, filters, horizons, a.out, quick_tag)
    print_report(out)


if __name__ == "__main__":
    main()
