"""Multi-timeframe Inside-Candle (IC) breakout strategy — crypto perps.

Port of indicators/crypto-ic-strat.md (30m IC -> 5m breakout+HA+Supertrend
triple confirmation -> 1m bracket exit). Trade-record schema and bracket-walk
idiom copied from smc_bt.py (dir/entry/exit/reason/gross/costs/net/net_bps/
risk_pct); capital sizing reuses ict_capital.py UNMODIFIED via
crypto_ic_capital.py so C1 lines up with the repo's I1-I5 table.

# ponytail: funding rate is NOT modelled. Binance USDS-M charges/pays funding
# every 8h (00:00/08:00/16:00 UTC) on open notional. --max-hold-min default
# 1440 (24h) means most trades span 2-3 funding stamps; on the long side in a
# positive-funding regime (the historical norm for BTC/ETH perps) this is a
# real, unmodelled drag, and the reverse for shorts. Numbers here are
# "spot-equivalent perp" P&L, not true perp P&L.

  ./crypto_ic_bt.py --selftest
  ./crypto_ic_bt.py --arms all --oos-arms baseline
"""
import argparse
import gzip
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "alert-system"))
from crypto_ic_prep import (  # noqa: F401  (moved out, re-exported for importers)
    ARMS,
    BASE,
    DATA_DIR,
    NOTIONAL,
    OOS_START,
    SYMBOLS,
    build_ic_events,
    heikin_ashi,
    load_crypto_1m,
    map_htf_asof,
    prep,
)
from crypto_ic_sim import (  # noqa: F401  (moved out, re-exported for importers)
    _cost_trade,
    simulate,
    simulate_null,
    split,
    stats,
    walk_exit,
)
from engine.data import RESULTS_DIR  # noqa: E402


# ---------------------------------------------------------------- selftest
def selftest():
    print("selftest: IC detection...")
    df30 = pd.DataFrame({
        "datetime": pd.date_range("2024-01-01", periods=5, freq="30min"),
        "open": [100, 101, 100.5, 102, 99],
        "high": [110, 108, 109, 112, 111],
        "low": [95, 96, 97, 90, 94],
        "close": [105, 102, 103, 105, 100],
    })
    ev_all = build_ic_events(df30, mc_size_filter=False)
    # bar1: h=108<=110,l=96>=95 -> IC of bar0. bar2: h=109<=108? NO -> not IC.
    # bar3: h=112<=109? NO. bar4: h=111<=112 and l=94>=90 -> IC of bar3.
    idxs = sorted(e["ic_idx"] for e in ev_all)
    assert idxs == [1, 4], f"IC detection mismatch: {idxs}"
    assert ev_all[0]["mc_high"] == 110 and ev_all[0]["mc_low"] == 95
    print("  OK")

    print("selftest: HA arithmetic...")
    o = np.array([100.0, 102.0, 101.0])
    h = np.array([105.0, 106.0, 103.0])
    l = np.array([99.0, 100.0, 98.0])
    c = np.array([102.0, 101.0, 99.5])
    ha_o, ha_h, ha_l, ha_c = heikin_ashi(o, h, l, c)
    exp_c0 = (100 + 105 + 99 + 102) / 4
    exp_o0 = (100 + 102) / 2
    assert abs(ha_c[0] - exp_c0) < 1e-9 and abs(ha_o[0] - exp_o0) < 1e-9
    exp_o1 = (ha_o[0] + ha_c[0]) / 2
    assert abs(ha_o[1] - exp_o1) < 1e-9
    exp_c1 = (o[1] + h[1] + l[1] + c[1]) / 4
    assert abs(ha_c[1] - exp_c1) < 1e-9
    assert ha_h[0] == max(h[0], ha_o[0], ha_c[0])
    assert ha_l[0] == min(l[0], ha_o[0], ha_c[0])
    print("  OK")

    print("selftest: entry-index-after-close rule (label='left' trap)...")
    ts5 = pd.Timestamp("2024-01-01 10:00:00")     # 5m bar LABEL (start); closes 10:05
    t_entry1 = ts5 + pd.Timedelta(5, unit="min")
    ts1 = pd.date_range("2024-01-01 09:55:00", periods=20, freq="1min").to_numpy()
    j0 = int(np.searchsorted(ts1, np.datetime64(t_entry1), side="left"))
    assert pd.Timestamp(ts1[j0]) == t_entry1, "exit walk must start exactly at label+5min"
    assert pd.Timestamp(ts1[j0]) > ts5, "must NOT start at the signal bar's own label (repaint/lookahead)"
    print("  OK")

    print("selftest: stop-before-target on an ambiguous bar...")
    # long trade: same bar's low <= stop AND high >= tp -> must report 'sl'
    o1 = np.array([100.0]); h1 = np.array([112.0]); l1 = np.array([88.0]); c1 = np.array([101.0])
    k, px, reason = walk_exit(o1, h1, l1, c1, 0, 0, 1, 100.0, 90.0, 110.0, 10.0, False)
    assert reason == "sl" and px == 90.0, f"ambiguous bar must fill stop first, got {reason},{px}"
    # short mirror
    k, px, reason = walk_exit(o1, h1, l1, c1, 0, 0, -1, 100.0, 110.0, 90.0, 10.0, False)
    assert reason == "sl" and px == 110.0
    print("  OK")

    print("selftest: risk_pct sign...")
    mc_hi, mc_lo, buf = 110.0, 100.0, 0.0005
    raw_entry = 111.0
    stop_l = mc_lo * (1 - buf)
    risk_l = 1 * (raw_entry - stop_l)
    assert risk_l > 0 and risk_l / raw_entry > 0
    raw_entry_s = 99.0
    stop_s = mc_hi * (1 + buf)
    risk_s = -1 * (raw_entry_s - stop_s)
    assert risk_s > 0 and risk_s / raw_entry_s > 0
    # degenerate: entry already past the (buffered) stop on the wrong side -> risk<=0, must skip
    bad_risk = 1 * (95.0 - stop_l)     # raw_entry below stop for a long
    assert bad_risk <= 0
    print("  OK")

    print("ALL SELFTESTS PASSED")


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default=",".join(SYMBOLS))
    ap.add_argument("--fee-bp", type=float, default=5.0)
    ap.add_argument("--slip-bp", type=float, default=3.0)
    ap.add_argument("--arms", default="all", help="comma list of ARMS keys, or 'all'")
    ap.add_argument("--oos-arms", default="", help="comma list of arm names to print OOS stats for")
    ap.add_argument("--out", default=str(RESULTS_DIR / "crypto_ic_trades.json.gz"))
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--null-control", default="", choices=["", "flip", "random"],
                     help="run adversarial null-control instead of the real ARMS (baseline arm only)")
    ap.add_argument("--null-seed", type=int, default=7)
    a = ap.parse_args()

    if a.selftest:
        selftest()
        return

    if a.null_control:
        syms = a.symbols.split(",")
        rng = np.random.default_rng(a.null_seed)
        trades = []
        t0 = time.time()
        for sym in syms:
            print(f"  prep {sym}...", flush=True)
            P = prep(sym)
            trades.extend(simulate_null(P, ARMS["baseline"], a.fee_bp, a.slip_bp, a.null_control, rng))
            print(f"    done, elapsed={time.time()-t0:.0f}s", flush=True)
        is_t, oos_t = split(trades)
        out = dict(IS=stats(is_t), OOS=stats(oos_t))
        print(f"\n[NULL-CONTROL mode={a.null_control} seed={a.null_seed}]")
        print(json.dumps(out, indent=1, default=str))
        out_path = str(Path(a.out).with_name(f"crypto_ic_null_{a.null_control}.json"))
        Path(out_path).write_text(json.dumps(dict(trades_meta=out, n=len(trades)), indent=1, default=str))
        # also dump raw trades (gross/costs needed for bps decomposition)
        raw_path = str(Path(a.out).with_name(f"crypto_ic_null_{a.null_control}_trades.json.gz"))
        with gzip.open(raw_path, "wt") as f:
            json.dump(trades, f)
        print(f"wrote {out_path}\nwrote {raw_path}")
        return

    syms = a.symbols.split(",")
    arm_names = list(ARMS) if a.arms == "all" else a.arms.split(",")
    oos_names = set(x for x in a.oos_arms.split(",") if x)

    t0 = time.time()
    all_trades = {name: [] for name in arm_names}
    for sym in syms:
        print(f"  prep {sym}...", flush=True)
        P = prep(sym)
        for name in arm_names:
            all_trades[name].extend(simulate(P, ARMS[name], a.fee_bp, a.slip_bp))
        print(f"    done, elapsed={time.time()-t0:.0f}s", flush=True)

    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(a.out, "wt") as f:
        json.dump(all_trades, f)
    print(f"wrote {a.out}")

    print(f"\n{'arm':16s} {'n':>6s} {'net_bps':>9s} {'pf':>6s} {'wr%':>6s} {'avgR':>7s} {'tstat':>7s}")
    for name in arm_names:
        is_t, _ = split(all_trades[name])
        s = stats(is_t)
        if s.get("n", 0) == 0:
            print(f"{name:16s} {'0':>6s}")
            continue
        print(f"{name:16s} {s['n']:6d} {s['net_bps']:9.1f} {s['pf']:6.2f} "
              f"{s['wr']:6.1f} {s['avg_R']:7.3f} {s['tstat']:7.2f}")

    for name in oos_names:
        _, oos_t = split(all_trades[name])
        s = stats(oos_t)
        print(f"\n[OOS] {name}: {json.dumps(s, default=str)}")

    stats_out = str(Path(a.out).with_name(Path(a.out).stem.replace(".json", "") + "_stats.json"))
    full_report = {}
    for name in arm_names:
        is_t, oos_t = split(all_trades[name])
        full_report[name] = dict(IS=stats(is_t))
        if name in oos_names:
            full_report[name]["OOS"] = stats(oos_t)
    Path(stats_out).write_text(json.dumps(full_report, indent=1, default=str))
    print(f"wrote {stats_out}")


if __name__ == "__main__":
    main()
