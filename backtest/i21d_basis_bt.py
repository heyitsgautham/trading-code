"""I21-d — cross-sectional SSF pricing-error (basis) portfolio sorts, IS-ONLY.

Academic anchor: "Information Content of Implicit Spot Prices Embedded in
Single Stock Futures" (J. Emerging Market Finance, SAGE 2017) — portfolios
sorted by SSF pricing error earn differentially on subsequent returns.
Question here: does that survive Indian costs in THIS universe/period?

PRICING ERROR (per spec), NEAR contract (rk=1) F vs cash close S:
    pe_ann = ( F / (S * exp(r*(dte/365))) - 1 ) * (365/max(dte,7)),  r = 6.5%
    dte = calendar days to xpry. pe>0 = futures RICH, pe<0 = DISCOUNT.

DATA CORRECTION (this session, load-bearing): i21_bt.load_dailies() cash
closes are CA-adjusted from ca_factors.csv, but the 1m store ALSO carries
vendor-side adjustments for events ca_factors.csv does not list (KOTAKBANK
x5 split, TRENT x1.5, HDFCBANK/PIDILITIND/HDFCAMC/ANGELONE x2 bonus, MCX/
CAMS/NUVAMA x5 — all 2025 events). bhav_full futures are RAW, so naive
F/S gives garbage for those names (RELIANCE 2023 median pe +2441%/yr
naive; 14.3% of all rows |pe|>200%). Fix: S is taken from an
authoritatively RAW panel built from NSE sec_bhavdata EQ CLOSE_PRICE
(cached data/cache_i21d_raw_close.parquet). After the fix 0.008% of rows
have |pe|>200% (<0.1% self-check bar). load_dailies() is still used for
the session calendar + first_futures gate only.

DESIGN (honest-fill version of weekly rotation):
  sort      : last session of each ISO week ("Friday rule"), on that day's
              EOD close data only.
  entry     : NEXT session's EOD close (never the signal close itself).
  exit      : entry + HOLD=5 trading sessions, at that session's EOD close.
              Entry-Mon-close -> exit-next-Mon-close coincides exactly with
              the next rebalance's entry close: clean weekly rotation.
  FILL REALISM CAVEAT: fills assumed at printed EOD closes of the chosen
  sessions with PIT-tiered slippage; no closing-auction/VWAP model, no
  intraday path, signals are ~1 session stale by design (conservative).
  Costs: engine.costs.futures_rt statutory @ Rs1L/name + ic.TIERS slip both
  sides by PIT rank (prior-year ADV, top-160 gate).

GUARDS:
  - liquidity floor on the SORT day: near-contract vol_lots>0 AND oi>=10k
    shares (robustness arm: 50k).
  - roll guard: window priced only if the SAME contract (identical xpry)
    exists on entry and exit days — windows crossing the monthly expiry are
    dropped, never rolled.
  - CA guard: skip (sym, window) if an adjustable ca_factors event falls in
    [entry-1d, exit+1d] (raw futures return would be unit-corrupt).
  - PIT-160 universe gate via i6_costs.pit_ranks() at the SORT year.
  - quintile weeks need >= MIN_ELIG eligible names.

ARMS: long each quintile L1(discount)..L5(rich); SPREAD = L5-L1 (long rich
minus long discount; expect NEGATIVE if mispricing corrects); U5S = short-L5;
threshold |pe_ann| >= {5,10,15}% annualized: SHORT-rich and LONG-discount
separately; robustness oi-floor-50k rerun of the quintile family.
STATS per arm: basket-week mean gross/net bps, month-clustered t, per-year,
every-IS-year-positive gate, drop-top-10 symbols, per-name trade counts.
NULL: shuffled-basis (permute pe_ann across symbols WITHIN each sort date,
20 draws) on the L5-L1 spread — destroys cross-sectional information while
keeping dates/eligibility/guards fixed.

IS-ONLY: every reported row has entry_time < 2025-01-01 (house convention);
exits may spill a few sessions into Jan-2025. No OOS read anywhere here.

    python3.11 backtest/i21d_basis_bt.py            # full run (~1 min)
Outputs: results/i21d_is_sweep.json, results/i21d_name_windows.parquet
"""
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import i6_costs as ic                                    # noqa: E402
import i21_bt as ib                                      # noqa: E402
from engine.costs import futures_rt                      # noqa: E402
from engine.data import RESULTS_DIR, sec_bhavdata_day, universe  # noqa: E402

R_CARRY = 0.065                 # annualized carry assumption (documented)
HOLD = 5                        # trading sessions after entry close
OI_FLOOR = 10_000               # shares (base)
OI_FLOOR_ROBUST = 50_000        # shares (robustness arm)
MAXRANK = 160
MIN_ELIG_QUINTILES = 60         # eligible names needed to form quintiles
MIN_BASKET_THR = 5              # minimum names for a threshold-arm basket
THRESHOLDS = (0.05, 0.10, 0.15)
N_NULL = 20
NULL_SEED = 20260824
NOTIONAL = ib.NOTIONAL          # Rs1L per name, house convention
OOS_START = ib.OOS_START
RAW_CACHE = HERE / "data" / "cache_i21d_raw_close.parquet"
SWEEP_OUT = RESULTS_DIR / "i21d_is_sweep.json"
WINDOWS_OUT = RESULTS_DIR / "i21d_name_windows.parquet"


# ------------------------------------------------------------ raw closes ----
def build_raw_close(dates):
    """Raw NSE cash CLOSE_PRICE (EQ series) for the universe, per date.
    Authoritative raw levels: NOT CA-adjusted, NOT vendor-adjusted."""
    syms = set(universe("all210"))
    frames = []
    for d in dates:
        df = sec_bhavdata_day(pd.Timestamp(d).strftime("%Y-%m-%d"))
        if df is None:
            continue
        eq = df[(df["SERIES"].str.strip() == "EQ") & (df["SYMBOL"].isin(syms))]
        frames.append(pd.DataFrame({
            "sym": eq["SYMBOL"].str.strip().to_numpy(),
            "date": pd.Timestamp(d),
            "raw_close": pd.to_numeric(eq["CLOSE_PRICE"]).to_numpy()}))
    out = pd.concat(frames, ignore_index=True)
    assert not out.duplicated(["sym", "date"]).any(), "raw panel dupes"
    return out


def load_raw_close(dates):
    if RAW_CACHE.exists():
        rc = pd.read_parquet(RAW_CACHE)
        n_dates_cache = pd.to_datetime(rc["date"]).nunique()
        if n_dates_cache >= len(set(dates)) - 2:    # calendar drifted? rebuild
            return rc
    rc = build_raw_close(dates)
    rc.to_parquet(RAW_CACHE)
    return rc


# --------------------------------------------------------------- panel ------
def build_name_windows():
    """One guarded forward-window row per (sort_date, sym): the atom every
    arm is built from. Guards depend only on the WINDOW, not the arm."""
    t0 = time.time()
    dl = ib.load_dailies()
    cal = sorted(set(dl["date"]))
    didx = {d: i for i, d in enumerate(cal)}
    ff = dl.dropna(subset=["first_fut"]).groupby("sym")["first_fut"].min()

    fut = pd.read_parquet(HERE / "data" / "cache_i21b_near_fut.parquet")
    fut = fut[fut["rk"] == 1].copy()
    fut["date"] = pd.to_datetime(fut["date"])

    rc = load_raw_close(cal)
    rc["date"] = pd.to_datetime(rc["date"])

    m = fut.merge(rc, on=["sym", "date"], how="inner")
    assert not m.duplicated(["sym", "date"]).any(), "merged panel dupes"
    m["dte"] = (m["xpry"] - m["date"]).dt.days

    # ---- pricing error + self-check ------------------------------------
    ok = ((m["dte"] > 0) & (m["vol_lots"] > 0)
          & (m["oi"] >= OI_FLOOR) & m["raw_close"].notna())
    sig = m[ok].copy()
    denom = sig["raw_close"] * np.exp(R_CARRY * sig["dte"] / 365.0)
    sig["pe_ann"] = (sig["fut_close"] / denom - 1.0) \
        * (365.0 / sig["dte"].clip(lower=7))
    frac_bad = float((sig["pe_ann"].abs() > 2.0).mean())
    print(f"[i21d] panel rows={len(sig)} med pe={sig['pe_ann'].median():+.4%} "
          f"p5={sig['pe_ann'].quantile(.05):+.3%} "
          f"p95={sig['pe_ann'].quantile(.95):+.3%} |pe|>200%={frac_bad:.5%}")
    assert frac_bad < 0.001, f"units bug: {frac_bad:.3%} rows beyond +/-200% ann"

    # ---- CA guard sets --------------------------------------------------
    ca = pd.read_csv(HERE / "data" / "ca_factors.csv", parse_dates=["date"])
    ca = ca[(ca["status"] != "market_event") & (ca["factor"] != 1.0)]
    ca_days = {s: set(g["date"]) for s, g in ca.groupby("symbol")}

    pit = ic.pit_ranks()

    # ---- sort dates: last session of each ISO week, IS entries only -----
    sd = pd.Series(cal)
    iso = sd.dt.isocalendar()
    wk_key = list(zip(sd.dt.year.astype(int), iso.week.astype(int)))
    last_of_week = {}
    for i, k in enumerate(wk_key):
        last_of_week[k] = i                     # cal ascending -> last wins
    sort_idx = sorted(last_of_week.values())
    sort_idx = [i for i in sort_idx if i + 1 < len(cal)
                and cal[i + 1] < pd.Timestamp(OOS_START)]   # IS-only entries

    # ---- per-name window resolution --------------------------------------
    sig_i = sig.set_index(["sym", "date"], drop=False)
    px_cols = ["fut_close", "xpry", "pe_ann", "oi", "vol_lots"]
    rows = []
    n_norow = n_roll = n_ca = n_exitmiss = 0
    for i_s in sort_idx:
        d_sort = cal[i_s]
        yr = str(d_sort.year)
        rk_yr = pit.get(yr, {})
        day_syms = sig_i[sig_i.index.get_level_values(1) == d_sort]
        for sym, rec in day_syms.iterrows():
            sym = sym[0]
            rank = rk_yr.get(sym, MAXRANK + 1)
            if rank >= MAXRANK:
                continue
            f = ff.get(sym)
            if pd.isna(f) or f > d_sort:
                continue
            i_e, i_x = i_s + 1, i_s + 1 + HOLD
            if i_x >= len(cal):
                n_exitmiss += 1
                continue
            d_e, d_x = cal[i_e], cal[i_x]
            try:
                e = sig_i.loc[(sym, d_e)]
                x = sig_i.loc[(sym, d_x)]
            except KeyError:
                n_norow += 1
                continue
            if e["xpry"] != x["xpry"]:          # roll guard: same contract
                n_roll += 1
                continue
            bad = any(d_e - pd.Timedelta(days=1) <= dd <= d_x + pd.Timedelta(days=1)
                      for dd in ca_days.get(sym, ()))
            if bad:
                n_ca += 1
                continue
            P_e, P_x = float(e["fut_close"]), float(x["fut_close"])
            if not (P_e > 0 and P_x > 0):
                n_norow += 1
                continue
            s_bp = ic.slip_bps(rank, P_e)       # tier bps, both sides
            s = s_bp * 1e-4
            for dirn in (+1, -1):
                ep, xp = P_e * (1 + dirn * s), P_x * (1 - dirn * s)
                qty = NOTIONAL / ep
                gross = dirn * (xp - ep) * qty
                costs = futures_rt(ep * qty, xp * qty)
                net = (gross - costs) / NOTIONAL * 1e4
                if dirn > 0:
                    net_long = net
                    gross0 = dirn * (P_x / P_e - 1) * 1e4
                    stat_bps = futures_rt(NOTIONAL, NOTIONAL) / NOTIONAL * 1e4
                else:
                    net_short = net
            rows.append(dict(
                sort_date=d_sort, sym=sym, rank=int(rank),
                pe_ann=float(e["pe_ann"]), dte=int(e["dte"]),
                oi=float(e["oi"]),
                entry_time=str(d_e.date()), exit_time=str(d_x.date()),
                year=str(d_e.year), month=str(d_e)[:7],
                gross0_bps=gross0, net_long_bps=net_long,
                net_short_bps=net_short, stat_bps=stat_bps,
                slip_rt_bps=2 * s_bp))
    wdf = pd.DataFrame(rows)
    print(f"[i21d] windows={len(wdf)} ({time.time()-t0:.0f}s) skipped: "
          f"norow={n_norow} roll={n_roll} ca={n_ca} exitmiss={n_exitmiss}")
    assert (wdf["entry_time"] < OOS_START).all(), "IS-only violated"
    return wdf


# ---------------------------------------------------------------- stats -----
def month_cluster_t(basket_df, col="net"):
    by_m = basket_df.groupby(basket_df["entry_time"].str[:7])[col]
    mm = by_m.mean().to_numpy()
    if len(mm) < 3 or mm.std(ddof=1) == 0:
        return 0.0, int(len(mm))
    t = mm.mean() / (mm.std(ddof=1) / np.sqrt(len(mm)))
    return round(float(t), 2), int(len(mm))


def spearman(xs, ys):
    def ranks(v):
        order = np.argsort(np.asarray(v))
        r = np.empty(len(v), float)
        r[order] = np.arange(len(v), dtype=float)
        return r
    a, b = ranks(xs), ranks(ys)
    if a.std() == 0 or b.std() == 0:
        return None
    return round(float(np.corrcoef(a, b)[0, 1]), 3)


def drop_top10_stats(rows, col):
    """Mean name-level net after removing the 10 biggest contributors."""
    if len(rows) == 0:
        return None, []
    tot = rows.groupby("sym")[col].sum().sort_values(ascending=False)
    top = list(tot.index[:10])
    rem = rows[~rows["sym"].isin(top)]
    return (round(float(rem[col].mean()), 2) if len(rem) else None), top


# ------------------------------------------------------------------ arms ----
def quintile_membership(wdf, pe_col="pe_ann"):
    """{sort_date: {quintile_label: [syms]}} via equal-count qcut."""
    out = {}
    for d, g in wdf.groupby("sort_date"):
        if len(g) < MIN_ELIG_QUINTILES:
            continue
        try:
            q = pd.qcut(g[pe_col], 5, labels=["L1", "L2", "L3", "L4", "L5"])
        except ValueError:
            continue
        out[d] = {lab: list(g.loc[q == lab, "sym"]) for lab in
                  ("L1", "L2", "L3", "L4", "L5")}
    return out


def build_arm_series(wdf, pick, dirmap):
    """pick: {sort_date: {arm_label: [syms]}}; dirmap: {arm_label: +1/-1}.
    Returns (basket_df, name_rows) over all arms."""
    pairs = []
    for d, arms in pick.items():
        for arm, syms in arms.items():
            pairs += [(d, s, arm) for s in syms]
    if not pairs:
        return pd.DataFrame(), pd.DataFrame()
    sel = pd.DataFrame(pairs, columns=["sort_date", "sym", "arm"])
    mrg = wdf.merge(sel, on=["sort_date", "sym"], how="inner")
    dir_s = mrg["arm"].map(dirmap)
    mrg["net_bps"] = np.where(dir_s > 0, mrg["net_long_bps"],
                              mrg["net_short_bps"])
    # direction-corrected gross (raw gross0_bps is stored long-side)
    mrg["gross_d"] = np.where(dir_s > 0, mrg["gross0_bps"],
                              -mrg["gross0_bps"])
    g = mrg.groupby(["arm", "sort_date"], sort=False)
    baskets = g.apply(lambda x: pd.Series(dict(
        entry_time=str(pd.Timestamp(x["entry_time"].iloc[0]).date()),
        gross=float(x["gross_d"].mean()),
        netstat=float((x["gross_d"] - x["stat_bps"]).mean()),
        net=float(x["net_bps"].mean()), n_names=len(x))),
        include_groups=False).reset_index()
    names = mrg[["sym", "entry_time", "year", "arm",
                 "gross_d", "stat_bps", "net_bps"]]
    return baskets, names


# ------------------------------------------------------------------ main ----
def main():
    t0 = time.time()
    wdf = build_name_windows()
    wdf.to_parquet(WINDOWS_OUT, index=False)

    sweep = {"meta": dict(
        r_carry=R_CARRY, hold_days=HOLD, oi_floor=OI_FLOOR,
        max_rank=MAXRANK, min_elig_quintiles=MIN_ELIG_QUINTILES,
        thresholds=list(THRESHOLDS), n_null=N_NULL, null_seed=NULL_SEED,
        is_only=True, oos_start=OOS_START, notional=NOTIONAL,
        n_windows=len(wdf),
        n_syms=int(wdf["sym"].nunique()),
        n_sort_dates=int(wdf["sort_date"].nunique()),
        first_entry=wdf["entry_time"].min(),
        last_entry=wdf["entry_time"].max())}

    # ================= primary panel (oi>=10k) ==========================
    qmap = quintile_membership(wdf)      # {sort_date: {L1..L5: [syms]}}
    b_q, n_q = build_arm_series(
        wdf, qmap, {l: +1 for l in ("L1", "L2", "L3", "L4", "L5")})
    # U5 short arm: short the rich quintile
    pick_short_q5 = {d: {"U5S": a["L5"]} for d, a in qmap.items()}
    b_u5, n_u5 = build_arm_series(wdf, pick_short_q5, {"U5S": -1})

    # SPREAD L5-L1 per rebalance (needs BOTH legs present)
    piv = b_q.pivot(index="entry_time", columns="arm", values="net")
    pg = b_q.pivot(index="entry_time", columns="arm", values="gross")
    ps = b_q.pivot(index="entry_time", columns="arm", values="netstat")
    both = piv.dropna(subset=["L1", "L5"]).index
    spr = pd.DataFrame(dict(
        entry_time=[str(pd.Timestamp(x).date()) for x in both],
        gross=(pg.loc[both, "L5"] - pg.loc[both, "L1"]).to_numpy(),
        netstat=(ps.loc[both, "L5"] - ps.loc[both, "L1"]).to_numpy(),
        net=(piv.loc[both, "L5"] - piv.loc[both, "L1"]).to_numpy()))
    spr["arm"] = "SPREAD_L5_L1"
    n_spr = n_q[n_q["arm"].isin(["L1", "L5"])].copy()
    n_spr["arm"] = "SPREAD_L5_L1"

    # threshold arms
    picks_thr_long, picks_thr_short = {}, {}
    for thr in THRESHOLDS:
        tag = f"{int(thr*100)}pct"
        picks_thr_long[f"DSC_{tag}"] = {}
        picks_thr_short[f"RCH_{tag}"] = {}
    thr_rows = defaultdict(list)
    for d, g in wdf.groupby("sort_date"):
        for thr in THRESHOLDS:
            tag = f"{int(thr*100)}pct"
            disc = g[g["pe_ann"] <= -thr]["sym"].tolist()
            rich = g[g["pe_ann"] >= thr]["sym"].tolist()
            if len(disc) >= MIN_BASKET_THR:
                picks_thr_long[f"DSC_{tag}"][d] = disc
            if len(rich) >= MIN_BASKET_THR:
                picks_thr_short[f"RCH_{tag}"][d] = rich
    b_t, n_t = [], []
    for tag, pk in picks_thr_long.items():
        bb, nn = build_arm_series(wdf, {d: {tag: v} for d, v in pk.items()},
                                  {tag: +1})
        b_t.append(bb); n_t.append(nn)
    for tag, pk in picks_thr_short.items():
        bb, nn = build_arm_series(wdf, {d: {tag: v} for d, v in pk.items()},
                                  {tag: -1})
        b_t.append(bb); n_t.append(nn)
    b_thr = pd.concat([b for b in b_t if len(b)], ignore_index=True)
    n_thr = pd.concat([n for n in n_t if len(n)], ignore_index=True)

    # ---------------- assemble stats -------------------------------------
    def report_block(baskets, names, prefix):
        out = {}
        for arm, bg in baskets.groupby("arm"):
            nr = names[names["arm"] == arm]
            st = basket_stats_core(bg, nr, f"{prefix}{arm}")
            dt10, topsyms = drop_top10_stats(nr, "net_bps")
            st["drop_top10_net_bps"] = dt10
            st["drop_top10_syms"] = topsyms
            out[f"{prefix}{arm}"] = st
        return out

    res = {}
    res.update(report_block(b_q, n_q, ""))
    res.update(report_block(b_u5, n_u5, ""))
    res.update(report_block(spr, n_spr, ""))
    res.update(report_block(b_thr, n_thr, ""))

    # per-year monotonicity of quintiles (net)
    mono = {}
    for yr, yg in b_q.groupby(b_q["entry_time"].str[:4]):
        means = {a: float(g["net"].mean()) for a, g in yg.groupby("arm")}
        if len(means) == 5:
            rho = spearman([1, 2, 3, 4, 5], [means[f"L{i}"] for i in range(1, 6)])
            dec = all(means[f"L{i}"] >= means[f"L{i+1}"]
                      for i in range(1, 5))
            mono[yr] = dict(means={k: round(v, 2) for k, v in means.items()},
                            spearman_pe_vs_net=rho,
                            monotone_decreasing=bool(dec))
    res["quintile_monotonicity_per_year"] = mono

    # ================= robustness: oi>=50k ===============================
    wr = wdf[wdf["oi"] >= OI_FLOOR_ROBUST]
    qr = quintile_membership(wr)
    br, nr_ = build_arm_series(
        wr, qr, {l: +1 for l in ("L1", "L2", "L3", "L4", "L5")})
    pivr_n = br.pivot(index="entry_time", columns="arm", values="net") \
        .dropna(subset=["L1", "L5"])
    pivr_g = br.pivot(index="entry_time", columns="arm", values="gross") \
        .dropna(subset=["L1", "L5"])
    pivr_s = br.pivot(index="entry_time", columns="arm", values="netstat") \
        .dropna(subset=["L1", "L5"])
    keep = pivr_n.index
    sprr = pd.DataFrame(dict(
        entry_time=[str(x) for x in keep],
        gross=(pivr_g.loc[keep, "L5"] - pivr_g.loc[keep, "L1"]).to_numpy(),
        netstat=(pivr_s.loc[keep, "L5"] - pivr_s.loc[keep, "L1"]).to_numpy(),
        net=(pivr_n.loc[keep, "L5"] - pivr_n.loc[keep, "L1"]).to_numpy(),
        arm="SPREAD_L5_L1"))
    n_rspr = nr_[nr_["arm"].isin(["L1", "L5"])].copy()
    n_rspr["arm"] = "SPREAD_L5_L1"
    res.update(report_block(br, nr_, "ROBUST50K_"))
    res.update(report_block(sprr, n_rspr, "ROBUST50K_"))

    # ================= shuffled-basis null (spread) ======================
    rng = np.random.default_rng(NULL_SEED)
    realized_mean = float(res["SPREAD_L5_L1"]["net_bps"])
    null_means, null_ts = [], []
    for k in range(N_NULL):
        w2 = wdf.copy()
        pe_shuffled = (w2.groupby("sort_date")["pe_ann"]
                       .transform(lambda s: rng.permutation(s.to_numpy())))
        w2["pe_ann"] = pe_shuffled
        qn = quintile_membership(w2)
        bn, nn2 = build_arm_series(
            w2, qn,
            {l: +1 for l in ("L1", "L2", "L3", "L4", "L5")})
        pv = bn.pivot(index="entry_time", columns="arm", values="net") \
            .dropna(subset=["L1", "L5"])
        ns = (pv["L5"] - pv["L1"])
        nd = pd.DataFrame(dict(entry_time=[str(x) for x in pv.index], net=ns))
        null_means.append(float(ns.mean()))
        t, _ = month_cluster_t(nd)
        null_ts.append(t)
    nm, nt = np.array(null_means), np.array(null_ts)
    res["null_shuffled_basis_SPREAD"] = dict(
        draws=N_NULL, realized_spread_net_bps=round(realized_mean, 2),
        null_mean=round(float(nm.mean()), 2), null_sd=round(float(nm.std(ddof=1)), 2),
        null_min=round(float(nm.min()), 2), null_max=round(float(nm.max()), 2),
        p_one_sided_frac_null_le_realized=round(float((nm <= realized_mean).mean()), 3),
        null_month_cluster_t_mean=round(float(nt.mean()), 2),
        null_month_cluster_t_sd=round(float(nt.std(ddof=1)), 2))

    sweep["arms"] = res
    SWEEP_OUT.parent.mkdir(exist_ok=True)
    with open(SWEEP_OUT, "w") as f:
        json.dump(sweep, f, indent=1, default=str)
    print(f"[i21d] wrote {SWEEP_OUT} + {WINDOWS_OUT} ({time.time()-t0:.0f}s)")

    # ---------------- printed summary -------------------------------------
    print(f"\n{'arm':22} {'nreb':>5} {'n/nam':>6} {'gross':>7} {'net':>7} "
          f"{'mcT':>6}  years(net)")
    order = ([f"L{i}" for i in range(1, 6)] + ["SPREAD_L5_L1", "U5S"]
             + [t for thr in THRESHOLDS
                for t in (f"DSC_{int(thr*100)}pct", f"RCH_{int(thr*100)}pct")]
             + [f"ROBUST50K_L{i}" for i in range(1, 6)]
             + ["ROBUST50K_SPREAD_L5_L1"])
    for arm in order:
        st = res.get(arm)
        if not st or st["n_rebal"] == 0:
            continue
        yrs = " ".join(f"{y}:{v:+.0f}" for y, v in st["per_year_net"].items())
        print(f"{arm:22} {st['n_rebal']:>5} {st['avg_names_per_basket']:>6.1f} "
              f"{st['gross_bps']:>+7.1f} {st['net_bps']:>+7.1f} "
              f"{st['month_cluster_t']:>6.2f}  {yrs}")
    nl = res["null_shuffled_basis_SPREAD"]
    print(f"\nNULL shuffled-basis spread: realized {nl['realized_spread_net_bps']:+.1f}"
          f" vs null {nl['null_mean']:+.1f}±{nl['null_sd']:.1f} "
          f"[{nl['null_min']:+.1f},{nl['null_max']:+.1f}] "
          f"P(null<=realized)={nl['p_one_sided_frac_null_le_realized']:.2f}")
    return sweep


def basket_stats_core(bg, nr, label):
    """bg: basket rows for ONE arm; nr: its name-level rows."""
    bs = bg.sort_values("entry_time").reset_index(drop=True)
    mc_t, n_m = month_cluster_t(bs)
    mc_t_gross, _ = month_cluster_t(bs, col="gross")
    by_year = {y: round(float(g["net"].mean()), 2)
               for y, g in bs.groupby(bs["entry_time"].str[:4])}
    pos_years = sum(1 for v in by_year.values() if v > 0)
    return dict(
        label=label, n_rebal=int(len(bs)),
        n_names_total=int(len(nr)),
        avg_names_per_basket=round(float(len(nr) / max(len(bs), 1)), 1),
        gross_bps=round(float(bs["gross"].mean()), 2),
        netstat_bps=round(float(bs["netstat"].mean()), 2),
        net_bps=round(float(bs["net"].mean()), 2),
        month_cluster_t=mc_t, n_months=n_m,
        month_cluster_t_gross=mc_t_gross,
        per_year_net=by_year, n_pos_is_years=pos_years,
        gate_every_is_year_pos=bool(pos_years == len(by_year)))


if __name__ == "__main__":
    main()
