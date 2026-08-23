"""I7 CLI driver -- CHoCH (I2 port) on Binance USDS-M perps vs null controls.

  ./i7_bt.py --self-check
  ./i7_bt.py --mode all
  ./i7_bt.py --mode real --symbols BTCUSDT,ETHUSDT --horizon-hours 24
"""
import argparse
import gzip
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import i7_core as core

MODES = ["real", "null_random", "null_flip"]


def _split3(trades):
    """combined / long / short."""
    return dict(combined=trades,
                long=[t for t in trades if t["dir"] == 1],
                short=[t for t in trades if t["dir"] == -1])


def build_report(trades):
    is_t, oos_t = core.split(trades)
    out = {}
    for split_name, split_trades in (("IS", is_t), ("OOS", oos_t)):
        by_dir = _split3(split_trades)
        out[split_name] = {k: core.stats(v) for k, v in by_dir.items()}
    n_over, n_tot = core.count_overlaps(trades)
    out["meta"] = dict(n_total=len(trades), n_overlapping=n_over)
    return out


def print_table(tag, report):
    print(f"\n=== {tag} ===")
    hdr = (f"{'split':5s} {'dir':8s} {'n':>6s} {'gross_bps':>10s} {'net_bps':>9s} "
           f"{'pf':>6s} {'tstat':>7s} {'avgR':>7s} {'stop_bps':>9s} {'hold_h':>7s} "
           f"{'tp%':>5s} {'sl%':>5s} {'time%':>6s}")
    print(hdr)
    for split_name in ("IS", "OOS"):
        for dname in ("combined", "long", "short"):
            s = report[split_name][dname]
            if s.get("n", 0) == 0:
                print(f"{split_name:5s} {dname:8s} {'0':>6s}")
                continue
            em = s["exit_mix"]
            pf = s["pf"] if s["pf"] is not None else float("inf")
            print(f"{split_name:5s} {dname:8s} {s['n']:6d} {s['gross_bps']:10.2f} "
                  f"{s['net_bps']:9.2f} {pf:6.2f} {s['tstat']:7.2f} {s['avg_R']:7.4f} "
                  f"{s['stop_bps_median']:9.1f} {s['avg_hold_hours']:7.2f} "
                  f"{em['tp']:5.1f} {em['sl']:5.1f} {em['time']:6.1f}")
    print(f"overlaps: {report['meta']['n_overlapping']}/{report['meta']['n_total']} "
          f"trades opened while a same-symbol trade was still open")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="", help="comma list; default = all present in data/crypto_1m")
    ap.add_argument("--mode", default="all", choices=["real", "null_random", "null_flip", "all"])
    ap.add_argument("--horizon-hours", type=float, default=24.0)
    ap.add_argument("--taker-bps", type=float, default=5.0)
    ap.add_argument("--slip-bps", type=float, default=3.0)
    ap.add_argument("--funding-bps-per-8h", type=float, default=1.0)
    ap.add_argument("--out", default=None, help="output tag; default = mode name")
    ap.add_argument("--self-check", action="store_true")
    ap.add_argument("--seed", type=int, default=core.SEED)
    a = ap.parse_args()

    if a.self_check:
        core._self_check()
        return

    syms = a.symbols.split(",") if a.symbols else core.list_symbols()
    modes = MODES if a.mode == "all" else [a.mode]
    print(f"symbols ({len(syms)}): {','.join(syms)}")
    print(f"modes: {modes}  horizon={a.horizon_hours}h taker={a.taker_bps}bps "
          f"slip={a.slip_bps}bps funding={a.funding_bps_per_8h}bps/8h")

    t0 = time.time()
    preps = {}
    for sym in syms:
        try:
            preps[sym] = core.prep(sym)
        except Exception as ex:
            print(f"  {sym}: SKIP (load failed: {ex})")
    print(f"prepped {len(preps)}/{len(syms)} symbols, elapsed={time.time()-t0:.0f}s")

    for mode in modes:
        rng = np.random.default_rng(a.seed) if mode == "null_random" else None
        trades = []
        for sym in sorted(preps):
            trades.extend(core.run_mode(preps[sym], mode, a.horizon_hours,
                                         a.taker_bps, a.slip_bps,
                                         a.funding_bps_per_8h, rng))
        print(f"  {mode}: {len(trades)} trades, elapsed={time.time()-t0:.0f}s")

        report = build_report(trades)
        report["meta"]["params"] = dict(
            symbols=sorted(preps), mode=mode, horizon_hours=a.horizon_hours,
            taker_bps=a.taker_bps, slip_bps=a.slip_bps,
            funding_bps_per_8h=a.funding_bps_per_8h, seed=a.seed,
        )
        tag = a.out if (a.out and len(modes) == 1) else mode
        out_path = core.RESULTS_DIR / f"i7_{tag}.json"
        trades_path = core.RESULTS_DIR / f"i7_{tag}_trades.json.gz"
        core.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=1, default=str))
        with gzip.open(trades_path, "wt") as f:
            json.dump(trades, f)
        print(f"  wrote {out_path}\n  wrote {trades_path}")

        print_table(mode, report)


if __name__ == "__main__":
    main()
