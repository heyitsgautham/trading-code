"""I22-d (PREREG-I22 §4d): intraday option-OI x IV buildup continuation study.

Signal lives on OPTION-file features (oi, iv of the ATM0 CALL/PUT rolling
series) plus spot confirmation, so the runner's spot-only signal fns cannot
express it -- this standalone script computes the fire conditions and then
hands EVERY fill/P&L/cost decision to the engine's own machinery:
engine.options.simulate_option_intraday (imported, not reimplemented),
priced off real 1m prints with strike==K contract tracking across offset
files, costs via engine.costs.options_premium_rt.

Locked cell: MONTH, ATM offset 0, both sides, window 09:45-14:30 IST on 15m
CLOSED bars, fire = trailing-3-bar dlog(oi)>0 AND div>0 AND spot confirm vs
close[t-3] and day-open; enter next 15m open; exits prem_sl_tp (0.25, 0.75)
+ 15:15 square-off (all inside simulate_option_intraday); slip pinned 0,
-25/-50bps-of-premium haircut views post-hoc. One trade/day/symbol/side is
enforced inside the engine fn (`used` dates).

IS = entries < 2025-01-01. The ONLY OOS touch permitted is §4d's conditional
single read (top-tercile cell, entries 2025-01-01..2026-07-08) IF the IS gate
passes in full. Null: seed 7, 15% random same-side fired slots, identical exits.
"""
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent.parent          # backtest/
sys.path.insert(0, str(HERE))
from engine.options import SymbolOptions, simulate_option_intraday     # noqa: E402
from engine.costs import options_premium_rt                            # noqa: E402
from engine.data import load_1m, resample, LIQUID_UNIVERSE             # noqa: E402

OUT = HERE / "results" / "i22d_trades_is.csv.gz"
IS_END = pd.Timestamp("2025-01-01")                    # entries strictly before
OOS_START, OOS_END = pd.Timestamp("2025-01-01"), pd.Timestamp("2026-07-08")
WIN_START, WIN_END = pd.Timestamp("09:45").time(), pd.Timestamp("14:30").time()
SQ_TIME = pd.Timestamp("15:15").time()
SL, TP, SLIP = 0.25, 0.75, 0.0
NULL_FRAC, NULL_SEED, BOOT_B, BOOT_SEED = 0.15, 7, 2000, 7
HC25, HC50 = 0.0025, 0.0050


def log(m):
    print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)


def _noop(*a, **k):
    pass


# ---------------------------------------------------------------- signals --
def side_features(opts, side, bar_bins):
    """Last 1m print of the side's ATM0 series per 15m bin -> oi/iv aligned to
    the spot 15m bar-start grid (NaN where the bin has no print)."""
    df = opts.frame(0, side)
    if df is None:
        return None
    tmp = pd.DataFrame({
        "bin": df["ist"].dt.floor("15min").to_numpy(),
        "oi": df["oi"].to_numpy(float), "iv": df["iv"].to_numpy(float),
    })
    s = tmp.drop_duplicates("bin", keep="last").set_index("bin")  # ist-sorted -> LAST print
    return s.reindex(bar_bins)


def build_esig(bars15, feats, side):
    """Fire mask + intensity per §4d, computed on CLOSED 15m bars only."""
    dt = bars15["datetime"]
    t = dt.dt.time
    day = dt.dt.normalize()
    day_open = bars15.groupby(day)["open"].transform("first")
    j_in_day = day.groupby(day).cumcount()             # position within session
    ok_win = (t >= WIN_START) & (t <= WIN_END)
    oi, iv = feats["oi"].to_numpy(float), feats["iv"].to_numpy(float)
    close = bars15["close"].to_numpy(float)

    fire = np.zeros(len(bars15), bool)
    inten = np.zeros(len(bars15))
    with np.errstate(divide="ignore", invalid="ignore"):
        dlog_oi = np.log(oi / np.roll(oi, 3))
        div = iv - np.roll(iv, 3)
        c3 = close - np.roll(close, 3)
    same_day = np.roll(day.to_numpy(), 3) == day.to_numpy()
    valid = ok_win.to_numpy() & (j_in_day.to_numpy() >= 3) & same_day \
        & np.isfinite(oi) & np.isfinite(iv) & (oi > 0)
    if side == "CALL":
        dirn = (c3 > 0) & (close > day_open.to_numpy(float))
    else:
        dirn = (c3 < 0) & (close < day_open.to_numpy(float))
    fire = valid & dirn & (dlog_oi > 0) & (div > 0)
    inten[fire] = dlog_oi[fire] * div[fire]
    return fire.astype(float), inten


def run_symbol(sym, want_slots=None):
    """Engine-run one symbol. want_slots=None -> every fired slot; else a set
    of (side, sig_ts) to keep (null arm). Returns (trades, fired_registry)."""
    bars15 = resample(load_1m(sym), 15, session_filter=True)
    if bars15.empty:
        return [], []
    bins = pd.DatetimeIndex(bars15["datetime"])
    opts = SymbolOptions(sym, "MONTH")
    trades, reg = [], []
    for side in ("CALL", "PUT"):
        feats = side_features(opts, side, bins)
        if feats is None:
            continue
        fire, inten = build_esig(bars15, feats, side)
        sig_ts = bins[fire == 1]
        for ts in sig_ts:
            reg.append(dict(sym=sym, side=side, sig_ts=str(ts),
                            intensity=float(inten[bins.get_loc(ts)])))
        if want_slots is not None:
            keep = np.array([f"{ts:%Y-%m-%d %H:%M:%S}" in want_slots
                             for ts in sig_ts]) if len(sig_ts) else np.zeros(0, bool)
            fire = np.zeros(len(bars15))
            fire[bins.get_indexer(sig_ts[keep])] = 1.0
        if not fire.any():
            continue
        dfsig = bars15[["datetime", "close"]].copy()
        dfsig["esig"] = fire
        tr = simulate_option_intraday(sym, dfsig, dict(
            side=side, exit_type="prem_sl_tp", sl=SL, tp=TP, slip=SLIP,
            sq_time=SQ_TIME, opts=opts, rt_costs=options_premium_rt, log=_noop))
        # signal-bar -> NEXT frame bar (engine's actual entry slot; on gapped
        # sessions that is NOT entry-15min, e.g. TATAPOWER 2024-05-18)
        imap = {str(bins[p + 1]): float(inten[p])
                for p in np.where(fire == 1)[0] if p + 1 < len(bins)}
        for row in tr:
            row["sym"], row["side"] = sym, side
            row["intensity"] = imap.get(str(row["entry_time"]), np.nan)
        trades += tr
    return trades, reg


def add_view(tr, hc):
    return tr["net"] - hc * tr["entry_px"] * tr["qty"]


def day_boot(tr, seed=BOOT_SEED, B=BOOT_B):
    """Trading-day cluster resample -> CI of mean net + day-clustered SE."""
    days = pd.to_datetime(tr["entry_time"]).dt.normalize().to_numpy()
    net = tr["net"].to_numpy(float)
    agg = pd.DataFrame({"net": net}).groupby(days).agg(sum=("net", "sum"), n=("net", "size"))
    sums, cnts = agg["sum"].to_numpy(), agg["n"].to_numpy(float)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(sums), size=(B, len(sums)))
    means = sums[idx].sum(1) / cnts[idx].sum(1)        # trade-weighted clustered mean
    lo, hi = np.percentile(means, [2.5, 97.5])
    return float(lo), float(hi), float(means.std(ddof=1))


def stats(tr, years):
    if tr.empty:
        return dict(n=0)
    net = tr["net"].to_numpy(float)
    n = len(net)
    mean = net.mean()
    sd = net.std(ddof=1)
    t = mean / (sd / np.sqrt(n)) if sd > 0 else np.nan
    lo, hi, se_day = day_boot(tr)
    w, l = net[net > 0].sum(), -net[net <= 0].sum()
    yr = pd.to_datetime(tr["entry_time"]).dt.year
    ymeans = {int(y): round(float(net[(yr == y).to_numpy()].mean()), 1)
              for y in years if (yr == y).any()}
    mix = tr["exit_reason"].value_counts(normalize=True)
    return dict(
        n=n, net_rs=round(mean, 1), net_bps=round(float(tr["net_bps"].mean()), 2),
        t=round(t, 2), ci=f"[{lo:.1f},{hi:.1f}]", se_day=round(se_day, 1),
        pf=round(w / l, 3) if l > 0 else np.inf,
        wr=round(100 * (net > 0).mean(), 1),
        mix="/".join(f"{k}:{100 * mix.get(k, 0):.0f}%" for k in ("stop", "target", "squareoff")),
        yrs=ymeans,
        m25=round(float(add_view(tr, HC25).mean()), 1),
        m50=round(float(add_view(tr, HC50).mean()), 1),
        tot=round(net.sum()))


def fmt(label, s):
    ys = ",".join(f"{y}:{v:+.0f}" for y, v in s.get("yrs", {}).items())
    return (f"{label:>12} | n={s['n']:>5} | {s.get('net_rs', 0):>+8}/lot "
            f"{s.get('net_bps', 0):>+7.1f}bps | t={s.get('t', float('nan')):>5.2f} "
            f"CI{s.get('ci', '[,]')} | PF={s.get('pf', 0):>5.3f} WR={s.get('wr', 0):>4.1f}% "
            f"| {s.get('mix', '')} | {ys} | -50bp:{s.get('m50', 0):+.1f}")


def main():
    uni = [s for s in json.load(open(LIQUID_UNIVERSE))[:50]]
    have = [s for s in uni if (HERE / "data" / "dhan_options_1m" / s / "MONTH"
                               / "ATM_CALL.parquet").exists()]
    log(f"I22-d flow study: {len(have)}/{len(uni)} liquid50 syms with MONTH ATM files")

    trades, registry, artifacts = [], [], {}
    for k, sym in enumerate(have, 1):
        try:
            tr, reg = run_symbol(sym)
            trades += tr
            registry += reg
        except Exception as e:
            log(f"  {sym}: FAILED {type(e).__name__}: {e}")
        if k % 10 == 0:
            log(f"  {k}/{len(have)} syms | {len(trades)} trades | {len(registry)} fires")
    tr = pd.DataFrame(trades)
    tr["et"] = pd.to_datetime(tr["entry_time"])
    is_mask = tr["et"] < IS_END
    is_tr = tr[is_mask].reset_index(drop=True)
    log(f"fired slots: {len(registry)} | executed trades: {len(tr)} (IS {len(is_tr)})")

    # IS-wide terciles on fire intensity (pooled sides)
    bad = int(is_tr["intensity"].isna().sum())
    if bad:
        log(f"WARN {bad} IS trades without mapped signal-bar intensity - dropped")
        is_tr = is_tr[is_tr["intensity"].notna()].reset_index(drop=True)
    q1, q2 = np.quantile(is_tr["intensity"], [1 / 3, 2 / 3])
    def tert(x):
        return "T1" if x <= q1 else ("T2" if x <= q2 else "T3")
    is_tr["tercile"] = is_tr["intensity"].map(tert)
    cols = ["side", "sym", "entry_time", "entry_px", "exit_px", "strike", "qty",
            "gross", "costs", "net", "net_bps", "exit_reason", "intensity", "tercile"]
    is_tr[cols].to_csv(OUT, index=False, compression="gzip")
    log(f"wrote {OUT.name} ({len(is_tr)} IS trades; tercile edges {q1:.4f}/{q2:.4f})")

    # ---- null arm: seed-7, 15% of same-side IS fired slots, identical exits --
    reg = pd.DataFrame([r for r in registry if pd.Timestamp(r["sig_ts"]) < IS_END])
    rng = np.random.default_rng(NULL_SEED)
    keep = set()
    for side in ("CALL", "PUT"):
        pool = reg[reg.side == side]
        m = rng.random(len(pool)) < NULL_FRAC
        keep |= {f"{r.sig_ts}" for r in pool[m].itertuples()}
        log(f"  null[{side}]: {m.sum()}/{len(pool)} slots drawn")
    null_trades = []
    for sym in sorted(set(r["sym"] for r in
                          [r for r in registry
                           if f"{pd.Timestamp(r['sig_ts']):%Y-%m-%d %H:%M:%S}" in keep])):
        try:
            nt, _ = run_symbol(sym, want_slots=keep)
            null_trades += nt
        except Exception as e:
            log(f"  null {sym}: FAILED {e}")
    null_tr = pd.DataFrame(null_trades)
    log(f"null executed: {len(null_tr)}")

    # ---- report -------------------------------------------------------------
    pools = [("CE", is_tr[is_tr.side == "CALL"]),
             ("PE", is_tr[is_tr.side == "PUT"]),
             ("ALL", is_tr)]
    print("\n=== I22-d IS (2022-01-01..2024-12-31, net of options_premium_rt, slip 0) ===")
    means = {}
    for lbl, df in pools:
        for tt in ("T1", "T2", "T3"):
            s = stats(df[df.tercile == tt], (2022, 2023, 2024))
            means[(lbl, tt)] = s.get("net_rs", np.nan)
            print(fmt(f"{lbl}-{tt}", s))
    ns = stats(null_tr, (2022, 2023, 2024))
    print(fmt("NULL(15%)", ns))

    top = pools[2][1]
    top = top[top.tercile == "T3"]
    st_top = stats(top, (2022, 2023, 2024))
    mono_all = means[("ALL", "T1")] < means[("ALL", "T2")] < means[("ALL", "T3")]
    mono_ce = means[("CE", "T1")] < means[("CE", "T2")] < means[("CE", "T3")]
    mono_pe = means[("PE", "T1")] < means[("PE", "T2")] < means[("PE", "T3")]
    diff_null = st_top.get("net_rs", 0) - ns.get("net_rs", 0)
    gates = {
        "monotone(T1<T2<T3)": bool(mono_all),
        "n>=100": st_top.get("n", 0) >= 100,
        "t>=3": st_top.get("t", 0) >= 3.0,
        "PF>=1.10": st_top.get("pf", 0) >= 1.10,
        ">=2/3 IS yrs+": sum(v > 0 for v in st_top.get("yrs", {}).values()) >= 2,
        f"beat null ({diff_null:.1f} >= se_day {st_top.get('se_day', 9e9)})":
            diff_null >= st_top.get("se_day", 9e9),
        "-50bp>0": st_top.get("m50", -1) > 0,
        "CI_low>0": float(st_top.get("ci", "[1,0]").strip("[]").split(",")[0]) > 0,
    }
    print("\nmonotonicity verdicts: "
          f"ALL={'PASS' if mono_all else 'FAIL'} CE={'PASS' if mono_ce else 'FAIL'} "
          f"PE={'PASS' if mono_pe else 'FAIL'}")
    print("TOP-TERCILE (ALL) eligibility:")
    for k, v in gates.items():
        print(f"  {'x' if v else ' '} {k}")
    eligible = all(gates.values())
    print(f"\nELIGIBILITY VERDICT: {'ELIGIBLE -> one OOS read earned' if eligible else 'NOT ELIGIBLE -> NO READ EARNED'}")

    if eligible:
        oos = tr[(tr.et >= OOS_START) & (tr.et <= OOS_END + pd.Timedelta(days=1))].copy()
        oos = oos[oos["intensity"].map(tert) == "T3"]
        so = stats(oos, (2025, 2026))
        ci_lo_oos = float(so.get("ci", "[1,0]").strip("[]").split(",")[0])
        g_t = so.get("t", 0) >= 3.0
        need_ci = so.get("n", 0) < 1000
        g_ci = (not need_ci) or ci_lo_oos > 0
        g_pf = so.get("pf", 0) >= 1.10
        g_yr = sum(v > 0 for v in so.get("yrs", {}).values()) >= 2
        g_hc = so.get("m50", -1) > 0
        oos_gates = {
            f"t>=3 ({so.get('t', 0):.2f})": g_t,
            f"CI-excl-0 (lo={ci_lo_oos:.1f}, needed={need_ci})": g_ci,
            f"PF>=1.10 ({so.get('pf', 0)})": g_pf,
            "majority OOS yrs+": g_yr,
            f"-50bp>0 ({so.get('m50', 0):+.1f})": g_hc,
        }
        passed = g_t and g_ci and g_pf and g_yr and g_hc
        print("\n=== THE ONE OOS READ (top tercile, 2025-01-01..2026-07-08) ===")
        print(fmt("OOS-T3-ALL", so))
        print(fmt("OOS-T3-CE", stats(oos[oos.side == "CALL"], (2025, 2026))))
        print(fmt("OOS-T3-PE", stats(oos[oos.side == "PUT"], (2025, 2026))))
        for k, v in oos_gates.items():
            print(f"  {'x' if v else ' '} {k}")
        print(f"\nOOS VERDICT: {'PASS' if passed else 'FAIL'}")


if __name__ == "__main__":
    main()
