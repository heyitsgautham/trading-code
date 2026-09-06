"""I21c — calendar-free post-gap drift ("PEAD-lite"), futures-routed, IS-ONLY.

Event family: a large overnight GAP on session D (|gap| >= K x ATR20%, where
ATR20 is Wilder ATR of the DAILIES through D-1) with next-day-acceptance
(close(D) in the top [long] / bottom [short] 25% of D's range) and a volume
thrust (vol(D) >= V x median(vol, 20d ending D-1)). This is the classic
post-earnings-announcement-drift posture generalised to a calendar-FREE
surprise proxy (price reaction as surprise — ORJ-legitimised; PEAD alive on
NSE per Harshita et al. 2018). Optional arm: delivery%-gate ON (deliv(D) >=
p95 of the symbol's trailing 40d ROW window ending D-1 AND >= 55% absolute;
NaN-delivery days fail the gate) — the i21 Family-B spike condition stacked
on top.

GRID (fixed): K in {1.0,1.5,2.0} x V in {2,3} x deliv_gate {off,on} x side
{L,S} = 24 event streams x 5 exits = 120 configs.
Exits per stream (house pattern):
  o5 / o10 / o15  exit the 5th/10th/15th session's first-bar open after entry
  brk2x4          bracket sl 2% / tp 4%, cap 10 sessions, walked intrabar on
                  1m bars, stop-first-if-both incl. ties, gap fills at open
  chl             chandelier 3xATR14d trail off running extreme, completed
                  sessions only, cap 10 sessions then EOD close

REUSE: i21_bt machinery verbatim — load_dailies() (cache incl. delivery%,
fut_oi, first_fut), SymData (1m arrays + daily structures), run_stream()
(next-open entries, one-position-per-symbol, tiered-slip baked raw),
price_trades() (backs out flat 3bp -> PIT-160 + TIERS slip -> futures_rt
statutory @Rs1L), stats(). Only the event generator, month-clustered t and
the random-DATE null are new here.

PIT discipline: signals use only info published by D's evening (D's own OHLCV
+ D's delivery%, verified PIT-safe in build_delivery_map); ATR/volume/deliv
baselines all END at D-1. Entry ALWAYS the NEXT traded session's first-bar
open after D. fut_oi first-listing gate + PIT-160 ranks by ENTRY year +
one-concurrent-position-per-symbol, exactly as i21.

Self-checks asserted: no event before the symbol's first fut_oi.csv date;
zero events AND zero entries on 2024-11-01 (muhurat glitch dropped by the
loader); entry day index == signal day index + 1 inside each symbol's own
session list (strictly-next-session, run_stream assert); every statistic on
IS-only rows (entry_time < 2025-01-01).

Nulls (BEST configs after IS ranking only): direction-flip (same events,
opposite side) and random-date matched (exact symbol multiset kept, each
event's date redrawn uniformly from that symbol's IS-window tradable
sessions — has-bar + post-first_fut + PIT<160 that year; crc32-seeded).
    python3.11 backtest/i21c_pead_bt.py            # full sweep
    python3.11 backtest/i21c_pead_bt.py --quick 8  # smoke test
Outputs: results/i21c_pead_is.json, results/i21c_pead_trades.json.gz
"""
import argparse, gzip, json, math, sys, time, zlib
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import i6_costs as ic                                     # noqa: E402
import i21_bt as ib                                       # noqa: E402

OUT = ib.RESULTS_DIR / "i21c_pead_is.json"
TRADES_OUT = ib.RESULTS_DIR / "i21c_pead_trades.json.gz"

# ------------------------------------------------------------------ grid ----
K_GRID = [1.0, 1.5, 2.0]
V_GRID = [2, 3]
DG_GRID = [False, True]                 # delivery gate off/on
SIDES = [("L", 1), ("S", -1)]
ACCEPT_L, ACCEPT_S = 0.75, 0.25         # close position within [low,high]
VOL_WIN = 20                            # volume median window ending D-1
DELIV_WIN, DELIV_FLOOR, DELIV_MINOBS = 40, 55.0, 20
ATR_N = 20                              # Wilder ATR period for gap normaliser
ATR_WARMUP = 20                         # min prior sessions for an event —
                                        # same floor the 20d volume-median gate
                                        # imposes anyway (min_periods=20); ewm
                                        # ramp beyond that is house/Pine norm
EXITS = [("o5", ("hold", 5)), ("o10", ("hold", 10)), ("o15", ("hold", 15)),
         ("brk2x4", ("brk", 2, 4, ib.MAX_HOLD_BRACKET)), ("chl", "chl")]
TOP_NULLS = 6                           # best configs that get flip+rnd nulls
MUHURAT_GLITCH = pd.Timestamp("2024-11-01")


def ev_key(side, K, V, dg):
    return f"P_{side}_k{int(K*10)}_v{V}_dg{'on' if dg else 'off'}"


# ============================================================ signals =======
def gen_events_pead(df):
    """24 event streams {(sym, sig_date)} from daily bars. Everything on the
    CLOSED session D; baselines end D-1; delivery NaN fails the gate."""
    streams = defaultdict(list)
    for sym, g in df.groupby("sym"):
        g = g.sort_values("date").reset_index(drop=True)
        o, h, l, c = g["o"], g["h"], g["l"], g["c"]
        v, dl = g["volume"], g["deliv"]
        pc = c.shift(1)
        gap_pct = o / pc - 1.0
        atr20 = pd.Series(ib._wilder_atr(h.to_numpy(float), l.to_numpy(float),
                                         c.to_numpy(float), ATR_N), index=g.index)
        atr_pct = atr20.shift(1) / pc               # ATR through D-1
        rng_pos = (c - l) / (h - l).replace(0.0, np.nan)
        vol_med = v.shift(1).rolling(VOL_WIN, min_periods=VOL_WIN).median()
        d95 = dl.shift(1).rolling(DELIV_WIN, min_periods=DELIV_MINOBS) \
                 .quantile(0.95)
        warm = pd.Series(np.arange(len(g)), index=g.index) >= ATR_WARMUP
        base = ((g["date"] >= g["first_fut"]) & pc.notna() & gap_pct.notna()
                & atr_pct.notna() & vol_med.notna() & rng_pos.notna() & warm)
        for side, direc in SIDES:
            acc = (rng_pos >= ACCEPT_L) if direc > 0 else (rng_pos <= ACCEPT_S)
            for K in K_GRID:
                gapgate = (gap_pct >= K * atr_pct) if direc > 0 \
                    else (gap_pct <= -K * atr_pct)
                gg = base & acc & gapgate
                for V in V_GRID:
                    vg = gg & (v >= V * vol_med)
                    for dg in DG_GRID:
                        m = vg
                        if dg:
                            m = m & dl.notna() & (dl >= d95) & (dl >= DELIV_FLOOR)
                        streams[ev_key(side, K, V, dg)].append(
                            g.loc[m, ["date", "sym"]])
    return {k: pd.concat(vs, ignore_index=True)
            .rename(columns={"date": "sig_date"}).sort_values("sig_date")
            .reset_index(drop=True) for k, vs in streams.items()}


# ============================================================== stats =======
def month_cluster_t(rows):
    """t-stat of entry-MONTH mean nets (calendar clustering, ~36 months)."""
    by_m = defaultdict(list)
    for r in rows:
        by_m[r["entry_time"][:7]].append(r["net_bps"])
    x = np.array([float(np.mean(v)) for _, v in sorted(by_m.items())])
    if len(x) < 6 or x.std(ddof=1) == 0:
        return None
    return round(float(x.mean() / (x.std(ddof=1) / math.sqrt(len(x)))), 2)


def full_stats(rows):
    st = ib.stats(rows)                     # n/net/t/pf/wr/gross0/per-year/
                                            # drop_top10/exit_mix/score/gates
    st["mclust_t"] = month_cluster_t(rows)
    return st


def random_date_null(ev, tradable_by_sym, key):
    """Exact symbol multiset kept; each event's DATE redrawn uniformly from
    that symbol's IS-window tradable sessions (crc32 seed). Tests whether the
    EVENT TIMING (post-gap days) carries the edge vs the same names on random
    days."""
    rng = np.random.default_rng(zlib.crc32(key.encode()) % (2**32))
    rows = []
    for sym, dates in ev.groupby("sym")["sig_date"]:
        pool = tradable_by_sym.get(sym)
        if not pool:
            continue
        idx = rng.integers(0, len(pool), size=len(dates))
        rows += [(pool[int(i)], sym) for i in idx]
    return pd.DataFrame(rows, columns=["sig_date", "sym"])


def tradable_dates_by_sym(df, pit):
    yr = df["date"].dt.year.astype(str)
    rank_ok = pd.Series([pit.get(y, {}).get(s, ib.MAXRANK) < ib.MAXRANK
                         for y, s in zip(yr, df["sym"])], index=df.index)
    ok = df[rank_ok & df["first_fut"].notna()
            & (df["date"] >= df["first_fut"])
            & (df["date"] < pd.Timestamp(ib.OOS_START))]
    return {s: [d.strftime("%Y-%m-%d") for d in g["date"].sort_values()]
            for s, g in ok.groupby("sym")}


# ================================================================= main =====
def simulate(configs, df):
    """i21 loop verbatim: per-symbol SymData, run_stream per config."""
    ev_by_sym = defaultdict(lambda: defaultdict(list))
    for key, (ev, d, ex) in configs.items():
        if len(ev) == 0:
            continue
        for sdt, ss in zip(ev["sig_date"], ev["sym"]):
            ev_by_sym[ss][key].append(pd.Timestamp(sdt))
    raw_trades = defaultdict(list)
    nsim = 0
    t0 = time.time()
    for si, sym in enumerate(sorted(ev_by_sym)):
        sd = ib.SymData(sym, df[df["sym"] == sym])
        date_to_row = {d: i for i, d in enumerate(sd.dates)}
        for key, sig_dates in ev_by_sym[sym].items():
            ev, d, ex = configs[key]
            rows = sorted({date_to_row[x] for x in sig_dates
                           if x in date_to_row})
            if not rows:
                continue
            got = ib.run_stream(sd, rows, ex, d)
            if got:
                raw_trades[key].extend(got)
            nsim += 1
        if (si + 1) % 50 == 0:
            print(f"[i21c-sim] {si+1}/{len(ev_by_sym)} syms, {nsim} passes "
                  f"({time.time()-t0:.0f}s)", flush=True)
    print(f"[i21c-sim] done: {nsim} passes ({time.time()-t0:.0f}s)", flush=True)
    return raw_trades


def price_and_stats(raw_trades, configs):
    sweep, priced_all = {}, {}
    for key in sorted(configs):
        raw = raw_trades.get(key, [])
        priced, dropped = ib.price_trades(raw)
        # ABSOLUTE RULE: IS-only statistics
        is_rows = [r for r in priced if r["entry_time"] < ib.OOS_START]
        assert all(r["entry_time"] < ib.OOS_START for r in is_rows)
        assert not any(r["entry_time"][:10] == "2024-11-01" for r in priced)
        st = full_stats(is_rows)
        st["n_raw_full_period"] = len(raw)
        st["dropped_not_pit160"] = dropped
        sweep[key] = st
        priced_all[key] = priced            # FULL period kept for a locked OOS read
    return sweep, priced_all


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", type=int, default=0, help="N-symbol smoke test")
    ap.add_argument("--skip-nulls", action="store_true")
    args = ap.parse_args()

    t0 = time.time()
    df = ib.load_dailies()
    tag = ""
    if args.quick:
        from engine.data import universe
        keep = set(universe("all210")[:args.quick])
        df = df[df["sym"].isin(keep)].reset_index(drop=True)
        tag = f"_q{args.quick}"
    pit = ic.pit_ranks()
    print(f"[i21c] {df['sym'].nunique()} syms x {df['date'].nunique()} sessions "
          f"({time.time()-t0:.0f}s)", flush=True)

    events = gen_events_pead(df)
    counts = {k: len(v) for k, v in events.items()}
    print(f"[i21c] event counts per stream:\n" + "\n".join(
        f"  {k}: {counts[k]}" for k in sorted(counts)), flush=True)

    # SELF-CHECK: no event before the symbol's first fut_oi.csv listing
    ff = df.dropna(subset=["first_fut"]).groupby("sym")["first_fut"].min()
    for k, ev in events.items():
        if len(ev) == 0:
            continue
        joined = ev.join(ff.rename("ff"), on="sym")
        bad = joined[joined["sig_date"] < joined["ff"]]
        assert len(bad) == 0, f"{k}: {len(bad)} pre-first-listing events"
        # SELF-CHECK: zero events on the muhurat-glitch date
        assert not (ev["sig_date"] == MUHURAT_GLITCH).any(), k

    configs = {}
    for k, ev in events.items():
        direc = 1 if k.split("_")[1] == "L" else -1
        for exn, ex in EXITS:
            configs[f"{k}|{exn}"] = (ev, direc, ex)
    print(f"[i21c] {len(configs)} configs "
          f"(total events across streams: {sum(counts.values())})", flush=True)

    raw_trades = simulate(configs, df)
    sweep, priced_all = price_and_stats(raw_trades, configs)

    # ---------------- nulls for the BEST few configs after IS ranking -------
    real_keys = [k for k in sweep if not args.skip_nulls]
    ranked = sorted(real_keys,
                    key=lambda k: (-(sweep[k].get("score") or -9e9),
                                   -(sweep[k].get("net_bps") or -9e9)))
    ranked = [k for k in ranked if sweep[k].get("n", 0) >= 30][:TOP_NULLS]
    if ranked and not args.skip_nulls:
        tradable = tradable_dates_by_sym(df, pit)
        null_configs = {}
        for base in ranked:
            ev, d, ex = configs[base]
            null_configs[base + "|flip"] = (ev, -d, ex)
            rnd_ev = random_date_null(ev, tradable, base + "|rnd")
            null_configs[base + "|rnd"] = (rnd_ev, d, ex)
        print(f"[i21c] simulating {len(null_configs)} null streams for top-{len(ranked)}",
              flush=True)
        null_raw = simulate(null_configs, df)
        null_sweep, null_priced = price_and_stats(null_raw, null_configs)
        sweep.update(null_sweep)
        priced_all.update(null_priced)

    out_name = OUT.with_name(OUT.name.replace(".json", f"{tag}.json"))
    trades_name = TRADES_OUT.with_name(
        TRADES_OUT.name.replace(".json.gz", f"{tag}.json.gz"))
    with gzip.open(trades_name, "wt") as f:
        json.dump(priced_all, f, default=str)
    out_name.write_text(json.dumps(dict(meta=dict(
        family='PEAD-lite: |gap_D| >= K*atr_pct (Wilder ATR20 through D-1), '
               'close(D) acceptance in outer 25% of range, vol(D) >= V*median'
               '(vol,20d ending D-1); optional deliv gate = deliv(D) >= p95'
               '(trailing 40d ending D-1) AND >= 55% (NaN fails)',
        grid=dict(K=K_GRID, V=V_GRID, deliv_gate=DG_GRID, sides=["L", "S"],
                  exits=[e[0] for e in EXITS]),
        atr_warmup_sessions=ATR_WARMUP,
        oos_start=ib.OOS_START, mode="IS_ONLY_SELECTION — OOS never touched",
        notional=ib.NOTIONAL, max_rank=ib.MAXRANK, base_slip_bp=ib.BASE_BP,
        tiers="i6_costs.TIERS", statutory="engine.costs.futures_rt @Rs1L",
        reuse="i21_bt load_dailies/SymData/run_stream/price_trades/stats verbatim",
        score_def="score = net_bps * n_positive_IS_years (multiplier {0,1,2,3}; "
                  "any negative IS year zeroes it) — composite ranking key",
        gates="gate_pass = every-IS-year-positive AND drop-top-10-positive",
        nulls="|flip = same events opposite side; |rnd = symbol multiset fixed, "
              "dates redrawn uniformly from IS tradable sessions (crc32 seed)",
        n_configs=len(configs), n_streams=len(events),
        event_counts=counts, elapsed_s=round(time.time() - t0, 1)),
        cells=sweep), indent=1, default=str))
    print(f"[i21c] wrote {out_name}\n[i21c] wrote {trades_name}", flush=True)

    # ------------------------------------------------------------ report ----
    def fmt(x, w=8, p=2):
        return f"{x:+{w}.{p}f}" if x is not None else " " * (w - 4) + "None"

    def ynet(v, y):
        x = (v["per_year"].get(y) or {}).get("net")
        return f"{x:+6.1f}" if x is not None else "   n/a"

    real = [(k, v) for k, v in sweep.items() if "|" in k
            and not k.endswith("|flip") and not k.endswith("|rnd")
            and v.get("n", 0) > 0]
    real.sort(key=lambda kv: (-(kv[1].get("score") or -9e9),
                              -(kv[1].get("net_bps") or -9e9)))
    print(f"\n=== TOP-15 by composite (net_bps x n_pos_IS_years) ===")
    print(f"{'config':26s} {'n':>6} {'net':>8} {'t':>7} {'pf':>5} {'wr':>5} "
          f"{'g0':>7} {'d10':>7} {'mcT':>6} {'hold':>5} | 22 23 24")
    for k, v in real[:15]:
        yrs = " ".join(ynet(v, y) for y in ib.IS_YEARS)
        print(f"{k:26s} {v['n']:6d} {fmt(v['net_bps'])} "
              f"{fmt(v['tstat'], 7)} {v['pf']:5.2f} {v['wr']:5.1f} "
              f"{fmt(v['gross0_bps'], 7, 1)} {fmt(v['drop_top10_net'], 7)} "
              f"{fmt(v['mclust_t'], 6, 1)} {v['median_hold']:5.1f} | {yrs}")
    gated = [k for k, v in real if v.get("gate_pass")]
    mc = [k for k, v in real if v.get("gate_pass")
          and v.get("mclust_t") is not None and v["mclust_t"] >= 2.5]
    print(f"\ngate_pass (every-IS-year-pos AND drop10-pos): {gated or 'NONE'}")
    print(f"...AND mclust_t>=2.5: {mc or 'NONE'}")

    for side in ("L", "S"):
        pairs = [(k, v) for k, v in real if f"P_{side}_" in k]
        if not pairs:
            continue
        nets = [v["net_bps"] for _, v in pairs]
        pos = sum(1 for x in nets if x > 0)
        best = max(pairs, key=lambda kv: kv[1].get("score") or -9e9)
        print(f"side {side}: {len(pairs)} cfgs, mean net {np.mean(nets):+.2f} bps, "
              f"{pos}/{len(pairs)} positive, best={best[0]} "
              f"(net {best[1]['net_bps']:+.2f}, score {best[1]['score']})")

    print("\ndelivery-gate effect (dgoff -> dgon, matched K/V/side):")
    for k, v in real:
        if "_dgoff|" not in k:
            continue
        k_on = k.replace("_dgoff", "_dgon")
        v_on = sweep.get(k_on)
        on_net = v_on.get("net_bps") if v_on else None
        on_n = v_on.get("n", 0) if v_on else 0
        print(f"  {k.split('|')[0]:22s} net {v['net_bps']:+7.2f} -> "
              f"{fmt(on_net)}  n {v['n']:5d} -> {on_n:5d}")

    if ranked:
        print("\nnulls for top configs:")
        for base in ranked:
            fl, rd = sweep.get(base + "|flip"), sweep.get(base + "|rnd")
            print(f"  {base:26s} real net {sweep[base]['net_bps']:+7.2f} "
                  f"(t {sweep[base]['tstat']:+6.2f}) | flip "
                  f"{(fl or {}).get('net_bps', float('nan')):+7.2f} | rnd-date "
                  f"{(rd or {}).get('net_bps', float('nan')):+7.2f}")


if __name__ == "__main__":
    main()
