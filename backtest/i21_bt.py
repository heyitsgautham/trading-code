"""I21 — three UNTESTED overnight stock-futures signal families, event-backtest.

Families (fixed prereg-style grids, IS 2022-24 selection ONLY; OOS read is a
separate locked script, i21_oos_read.py, never run inside this sweep):
  A. OI x price confluence (futures-native): ret_1d >= x AND chg_oi_pct >= y
     (optional arm: OI z-score vs trailing 20d >= 1 instead of raw chg).
     Data: data/fut_oi.csv (date,symbol,fut_oi,chg_oi; OI in SHARES per
     DATA-INVENTORY s5). chg_oi_pct = chg_oi / prior-session fut_oi.
     Audit note: chg_oi != diff(fut_oi) on ~4.9% of rows, clustered on
     expiry weeks (contract roll/settlement) — we use the file's own
     chg_oi column divided by prior fut_oi, both known by D's evening.
  B. Delivery% spike: DELIV_PER >= p95 of the symbol's trailing {40d,60d}
     ROW window ending YESTERDAY (min 20 obs) AND absolute floor in
     {55,60,70}%, optional ret_1d>0 gate. NaN-delivery rows skipped.
  C. Cross-sectional momentum: formation L in {21,42,63}d skipping last 5d
     (ret = c[t-5]/c[t-L] - 1), ranked within the PIT-160 universe,
     LONG top decile / top-N in {10,16}, hold H in {10,21} trading days,
     entered on the month's first trading day OR on entering the top set.
     Newey-West overlap-adjusted t (lag = H) reported beside plain t.

Vehicle/cost convention (house): spot 1m bars for signals+exits, STOCK
FUTURES cost schedule — simulate at flat 3bp/side, then i6_costs.reprice()
(PIT-160 universe by PRIOR-year adv_cr + liquidity-tiered slip, TIERS),
then re-cost from scratch with engine.costs.futures_rt at Rs1L notional
(the exact pipeline that pins I6/I18's registered numbers). Basis is
assessed separately (I20, RESEARCH-LOG s33) and deliberately NOT here.
An explicit zero-slippage gross column (gross0_bps, raw prices) rides on
every trade.

Exits per event:
  o1   exit next trading day's first-bar open
  o3   exit third-day open (jday+3, same convention as smc_bt hor=oN)
  brkSTP TP  bracket sl ST% / tp TP% walked intrabar on 1m bars,
       stop-first-if-both (incl. ties), gap fills at open, max hold
       10 trading days after entry day, then that day's EOD close
  chl  chandelier 3xATR14d off running high (long) / low (short), using
       COMPLETED sessions only: during day jday+k the level uses extremes
       through jday+k-1 and yesterday's completed ATR, ratcheting
       monotonically; max 10 days then EOD close. Early-history NaN ATR ->
       trail inactive (falls to EOD), never lookahead.
  C: hold-to-H (exit Hth-day open) + optional bracket sl2/tp3 capped at H.
Each (signal, exit) pair is simulated as its OWN stream with independent
one-concurrent-position-per-symbol bookkeeping (busy-state ordering hazard
documented in i18_relax_bt.py).
Entries ALWAYS at the next traded session's first-bar OPEN after the signal
date (never same-bar close; opens are 2x-sensitivity traps but next-open is
the house standard). Signals use D's CLOSE/OI/delivery only — all published
by D's evening (delivery PIT-verified, see build_delivery_map).

Nulls: direction-flip (A/B: short the exact same events) and random-entry
(matched count AND matched per-date distribution: sig_dates kept exactly,
symbol drawn uniformly from that date's eligible set, seeded by crc32(key)).

Self-check asserts: daily bar counts == distinct sessions present (build +
reload); zero events before a symbol's first fut_oi.csv date; entry date
strictly after signal date; every statistic computed on IS-only rows
(entry_time < 2025-01-01).

    python3.11 backtest/i21_bt.py               # full sweep (builds cache once)
    python3.11 backtest/i21_bt.py --quick 8     # 8-symbol smoke test
    python3.11 backtest/i21_bt.py --rebuild-cache
Outputs: results/i21_is_sweep.json, results/i21_trades_all.json.gz
"""
import argparse
import gzip
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import i6_costs as ic  # noqa: E402
from engine.data import RESULTS_DIR, universe  # noqa: E402, F401  (RESULTS_DIR read as ib.RESULTS_DIR by i21c_pead_bt, i21_short_mirror)
from i21_signals import (  # noqa: F401  (moved out, re-exported for importers)
    A_OI,
    A_RET,
    A_Z,
    AB_EXITS,
    B_FLOOR,
    B_RETGATE,
    B_WIN,
    BASE_BP,
    C_ENTRY,
    C_H,
    C_L,
    C_SEL,
    CACHE,
    FUT,
    IS_YEARS,
    MAX_HOLD_BRACKET,
    MAXRANK,
    NOTIONAL,
    OOS_START,
    SESSION_END,
    SESSION_START,
    SLIP,
    SWEEP_OUT,
    TRADES_OUT,
    _wilder_atr,
    build_cache,
    build_delivery_map,
    c_exits,
    eligible_by_date,
    ex_key,
    gen_events_a,
    gen_events_b,
    gen_events_c,
    load_dailies,
    random_null_events,
)
from i21_sim import (  # noqa: F401  (moved out, re-exported for importers)
    SymData,
    _walk_bracket,
    _walk_chandelier,
    newey_west_t,
    price_trades,
    run_stream,
    stats,
)


# ============================================================ configs =======
def collect_configs(events_real, elig, include_nulls=True):
    """{full_key: (event_df, dir, exit_spec, nw_lag)}. Every (signal, exit)
    pair is an independent stream; flips/rnd are separate keys."""
    cfg = {}
    for k, ev in events_real.items():
        fam = k.split("_")[0]
        if fam in ("A", "B"):
            specs = AB_EXITS
        else:
            H = int(k.split("_H")[1].split("_")[0])
            specs = c_exits(H)
        lag = H if fam == "C" else None
        for ex in specs:
            base = f"{k}|{ex_key(ex)}"
            cfg[base] = (ev, 1, ex, lag)
            if include_nulls:
                cfg[base + "|flip"] = (ev, -1, ex, None) if fam in ("A", "B") \
                    else None
                cfg[base + "|rnd"] = ("__random__", 1, ex, lag)
    if include_nulls:
        for k in list(cfg):
            if cfg[k] is None:
                del cfg[k]
            elif isinstance(cfg[k][0], str) and cfg[k][0] == "__random__":
                src_key = k[:-4]
                cfg[k] = (random_null_events(cfg[src_key][0], elig, k),
                          1, cfg[src_key][2], cfg[src_key][3])
    return cfg


# ================================================================= main =====
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", type=int, default=0, help="N-symbol smoke test")
    ap.add_argument("--rebuild-cache", action="store_true")
    ap.add_argument("--skip-nulls", action="store_true")
    ap.add_argument("--out", default=None)
    ap.add_argument("--oos-read", metavar="LOCKED_JSON",
                    help="locked-config OOS read (prints OOS metrics from the "
                         "trades dump; NEVER part of IS selection)")
    args = ap.parse_args()

    if args.oos_read:
        oos_read(args.oos_read)
        return

    t0 = time.time()
    df = load_dailies(rebuild=args.rebuild_cache)
    syms = universe("all210")
    tag = ""
    if args.quick:
        syms = syms[:args.quick]
        df = df[df["sym"].isin(set(syms))].reset_index(drop=True)
        tag = f"_q{args.quick}"
    pit = ic.pit_ranks()
    print(f"[i21] {df['sym'].nunique()} syms x {df['date'].nunique()} sessions "
          f"in scope ({time.time()-t0:.0f}s)", flush=True)

    events = {}
    events.update(gen_events_a(df))
    events.update(gen_events_b(df))
    events.update(gen_events_c(df, pit))

    # SELF-CHECK (b): zero events before the symbol's first fut_oi.csv date
    ff = df.dropna(subset=["first_fut"]).groupby("sym")["first_fut"].min()
    for k, ev in events.items():
        if len(ev) == 0:
            continue
        joined = ev.join(ff.rename("ff"), on="sym")
        bad = joined[joined["sig_date"] < joined["ff"]]
        assert len(bad) == 0, f"{k}: {len(bad)} pre-first-listing events"

    elig = {} if args.skip_nulls else eligible_by_date(df, pit)
    configs = collect_configs(events, elig, include_nulls=not args.skip_nulls)
    n_ev = {k: len(v[0]) for k, v in configs.items()}
    print(f"[i21] {len(configs)} config-streams; event-count quartiles "
          f"{np.percentile([n for n in n_ev.values()], [0,25,50,75,100]).astype(int).tolist()}",
          flush=True)

    ev_by_sym = defaultdict(lambda: defaultdict(list))
    for key, (ev, d, ex, lag) in configs.items():
        if len(ev) == 0:
            continue
        for sdt, ss in zip(ev["sig_date"], ev["sym"]):
            ev_by_sym[ss][key].append(sdt)

    raw_trades = defaultdict(list)      # key -> list of raw tuples
    nsim = 0
    for si, sym in enumerate(sorted(ev_by_sym)):
        sd = SymData(sym, df[df["sym"] == sym])
        date_to_row = {d: i for i, d in enumerate(sd.dates)}
        for key, sig_dates in ev_by_sym[sym].items():
            ev, d, ex, lag = configs[key]
            rows = sorted({date_to_row[x] for x in sig_dates
                           if x in date_to_row})
            if not rows:
                continue
            got = run_stream(sd, rows, ex, d)
            if got:
                raw_trades[key].extend(got)
            nsim += 1
        if (si + 1) % 25 == 0:
            print(f"[i21-sim] {si+1}/{len(ev_by_sym)} syms, {nsim} passes "
                  f"({time.time()-t0:.0f}s)", flush=True)
    print(f"[i21-sim] done: {nsim} passes ({time.time()-t0:.0f}s)", flush=True)

    sweep, priced_all = {}, {}
    for key in sorted(configs):
        raw = raw_trades.get(key, [])
        priced, dropped = price_trades(raw)
        # ABSOLUTE RULE: IS-only statistics. split() HERE, once, before stats.
        is_rows = [r for r in priced if r["entry_time"] < OOS_START]
        assert all(r["entry_time"] < OOS_START for r in is_rows)
        lag = configs[key][3]
        sweep[key] = stats(is_rows, nw_lag=lag)
        sweep[key]["n_raw_full_period"] = len(raw)
        sweep[key]["dropped_not_pit160"] = dropped
        priced_all[key] = priced           # FULL period kept for the OOS read

    with gzip.open(TRADES_OUT.with_name(TRADES_OUT.name.replace(".json.gz", f"{tag}.json.gz")), "wt") as f:
        json.dump(priced_all, f, default=str)
    out = Path(args.out) if args.out else SWEEP_OUT.with_name(
        SWEEP_OUT.name.replace(".json", f"{tag}.json"))
    out.write_text(json.dumps(dict(meta=dict(
        families=dict(A="OI x price confluence (long)", B="delivery% spike (long)",
                      C="cross-sectional momentum (long)"),
        oos_start=OOS_START, mode="IS_ONLY_SELECTION — OOS never touched",
        notional=NOTIONAL, max_rank=MAXRANK, base_slip_bp=BASE_BP,
        tiers="i6_costs.TIERS", statutory="engine.costs.futures_rt @Rs1L",
        session_window=f"{SESSION_START}..{SESSION_END}",
        score_def="score = net_bps * n_positive_IS_years — operationalisation "
                  "of 'ranked by net-bps x min(year-sign-count)': multiplier "
                  "in {0,1,2,3}, zeroing any config negative in ANY IS year",
        gates="gate_pass = every-IS-year-positive AND drop-top-10-positive",
        nulls="|flip = same events shorted (A/B); |rnd = dates fixed, symbols "
              "redrawn uniformly from the date's eligible set (crc32 seed)",
        n_configs=len(configs), elapsed_s=round(time.time() - t0, 1)),
        cells=sweep), indent=1, default=str))
    print(f"[i21] wrote {out}", flush=True)
    print("[i21] wrote trades dump (full period, priced)", flush=True)

    for fam in ("A", "B", "C"):
        cells = [(k, v) for k, v in sweep.items()
                 if k.startswith(fam + "_") and v.get("n", 0) > 0
                 and not k.endswith("|flip") and not k.endswith("|rnd")]
        cells.sort(key=lambda kv: -(kv[1].get("score") or -9e9))
        print(f"\n=== FAMILY {fam}: top-10 IS by score ===")
        def _f(x, w=8, p=2):
            return f"{x:+{w}.{p}f}" if x is not None else " " * (w - 4) + "None"
        for k, v in cells[:10]:
            yrs = " ".join(f"{y[2:]}:{(v['per_year'].get(y) or {}).get('net')}"
                           for y in IS_YEARS)
            print(f"  {k:26s} n={v['n']:6d} net={_f(v['net_bps'])} "
                  f"t={_f(v['tstat'], 6)} pf={v['pf']} wr={v['wr']:4.1f} "
                  f"g0={_f(v['gross0_bps'], 7, 1)} d10={_f(v['drop_top10_net'], 7)} "
                  f"sc={_f(v['score'])} | {yrs}")
        gated = [k for k, v in cells if v.get("gate_pass")]
        print(f"  gates-pass (every-year-pos AND drop10-pos): "
              f"{gated if gated else 'NONE'}")


def oos_read(locked_json_path):
    """--oos-read LOCKED_JSON — locked configs only, prints OOS metrics from
    results/i21_trades_all.json.gz. NOT part of IS selection. NEVER run it
    until IS selection is frozen and written down."""
    locked = json.loads(Path(locked_json_path).read_text())
    keys = locked["keys"] if isinstance(locked, dict) and "keys" in locked \
        else locked
    data = json.load(gzip.open(TRADES_OUT, "rt"))
    for k in keys:
        rows = [r for r in data[k] if r["entry_time"] >= OOS_START]
        st = stats(rows, years=("2025", "2026"), gates=False)
        print(f"[i21-oos-read] {k}\n  {json.dumps(st, default=str)}")


if __name__ == "__main__":
    main()
