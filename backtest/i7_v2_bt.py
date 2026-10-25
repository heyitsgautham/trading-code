"""I7 v2 -- tradeable, dollar-neutral portfolio version of the LOCKED signal
found by i7_signal_study.py (see backtest/results/i7_signal_study_full.json
for the IS-only selection evidence).

LOCKED config (selected before any OOS data was touched -- do not retune):
  60m bars, structure size 96, tag = both (BOS + CHoCH), filter = break-bar
  volume >= 1.5x its 20-bar SMA AND ADX(14) >= 20, exit = pure 48h time exit.
  No stop, no target -- this mirrors I2, whose live P&L is ~96% clock exits
  (RESEARCH-LOG section 15).

Reused as-is (not reimplemented):
  smc_core.detect_structure   -- structure/BOS/CHoCH detection
  engine.data.resample        -- 1m -> 60m, label=left/closed=left
  crypto_ic_bt.load_crypto_1m -- data/crypto_1m/{SYM}.csv.gz loader
  smc_bt.adx_fn                -- ADX(14), Wilder RMA -- same defn i7_core /
                                  i7_signal_study use
  crypto_funding.funding_bps   -- REAL funding-rate cost per trade (no flat
                                  approximation)
  i7_core.list_symbols        -- glob data/crypto_1m/*.csv.gz at runtime

Sizing convention (spelled out because "fixed capital" + "compounding" can be
read two ways): position notional and the gross-exposure cap are FIXED
DOLLAR amounts pinned to each split's STARTING capital -- there is no
equity-scaling feedback loop into position size (matches the house finding
"no risk-parity, no vol targeting": sizing stays static, see RESEARCH-LOG
14d). "Compounding" in the metrics section refers to the EQUITY CURVE:
realized P&L accumulates and CAGR/Sharpe/drawdown are computed off that
cumulative $-P&L path -- it does not mean position size grows with equity.

Split convention (matches i7_core.split): a trade belongs to whichever split
its ENTRY falls in. An IS trade whose 48h exit lands just after 2025-01-01
is still part of the IS book (it was already open before the boundary) --
overlap across the split boundary is expected, not a bug. Per-split
portfolio runs each start fresh at CAPITAL (matches ict_capital.py /
crypto_ic_capital.py convention).

Annualization: crypto trades 24/7/365 -- Sharpe and CAGR use 365 days/yr,
not the NSE-equity 252.

Exit-timestamp rule (missing 1m bar): the exit is priced at the close of the
LAST available 1m bar at-or-before entry_ts + horizon_hours. On this data
that bar is the exact target minute for the overwhelming majority of trades
(1m gaps are 0-2 minutes total across the whole 2022-2026 history for all
but a couple of symbols) -- the self-check reports the fraction that landed
exactly on the target minute.

  ./i7_v2_bt.py --self-check
  ./i7_v2_bt.py --split is --mode all
  ./i7_v2_bt.py --split oos --mode all      # run EXACTLY once, after IS is done
"""
import argparse
import gzip
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "alert-system"))

from crypto_funding import load as load_funding
from engine.data import RESULTS_DIR  # noqa: E402
from i7_core import list_symbols  # noqa: E402
from i7_v2_portfolio import (  # noqa: F401  (moved out, re-exported for importers)
    accept_reject,
    beta_hedge,
    build_portfolio,
    daily_pnl_from_trades,
    equity_curve,
    exposure_series,
    portfolio_metrics,
)
from i7_v2_trades import (  # noqa: F401  (moved out, re-exported for importers)
    ADX_MIN,
    ADX_N,
    ANN_DAYS,
    CAPITAL,
    GROSS_CAP_X_DEFAULT,
    HORIZON_H_DEFAULT,
    IS_START,
    NOTIONAL,
    OOS_END,
    OOS_START,
    SEED,
    SLIP_BPS_DEFAULT,
    STRUCT_SIZE,
    TAKER_BPS_DEFAULT,
    TF_MIN,
    VOL_RATIO_MIN,
    VOL_SMA_N,
    build_symbol_trades,
    filter_events,
    prep,
    price_trades,
    run_signals,
    split_trades,
    trade_stats,
)


# ---------------------------------------------------------------- reporting
def trade_to_json(t):
    d = dict(t)
    for k in ("sig_time", "entry_time", "exit_time", "target_ts"):
        if k in d:
            d[k] = str(d[k])
    return d


def print_trade_table(title, stats_by_mode):
    print(f"\n=== {title}: trade level ===")
    hdr = (f"{'mode':12} {'n':>6} {'gross_bps':>10} {'net_bps':>9} {'fund_bps':>9} "
           f"{'tstat':>7} {'pf':>7} {'frac_pos':>9} {'hold_h':>7}")
    print(hdr)
    for mode, s in stats_by_mode.items():
        if s.get("n", 0) == 0:
            print(f"{mode:12} {'0':>6} (no trades)")
            continue
        print(f"{mode:12} {s['n']:>6} {s['gross_bps']:>10.2f} {s['net_bps']:>9.2f} "
              f"{s['funding_bps']:>9.2f} {s['tstat']:>7.2f} "
              f"{(s['pf'] if s['pf'] is not None else float('nan')):>7.2f} "
              f"{s['frac_pos']:>9.3f} {s['avg_hold_hours']:>7.1f}")


def print_portfolio_table(title, port):
    if port is None:
        print(f"\n=== {title}: portfolio (no trades) ===")
        return
    print(f"\n=== {title}: portfolio (real signal only) ===")
    print(f"  candidates={port['n_candidates']} accepted={port['n_accepted']} "
          f"skipped_cap={port['n_skipped_cap']} notional=${port['notional']:,.0f} "
          f"capital=${port['capital']:,.0f}")
    for label, m in (("unhedged", port["unhedged"]), ("hedged", port["hedged"])):
        if m is None:
            print(f"  {label:9}: n/a")
            continue
        extra = ""
        if "hedge_gross_pnl_total" in m:
            extra = (f"  hedge_gross_pnl=${m['hedge_gross_pnl_total']:,.0f} "
                     f"hedge_cost=${m['hedge_turnover_cost_total']:,.0f}")
        print(f"  {label:9}: total_ret={m['total_return_pct']:>7.2f}%  "
              f"cagr={m.get('cagr_pct')}%  sharpe={m['sharpe']:>6.2f}  "
              f"max_dd={m['max_dd_pct']}%  n_days={m['n_days']}{extra}")
    e = port["exposure"]
    print(f"  net exposure (frac of capital): mean={e['mean_net_frac']:>7.3f} "
          f"p5={e['p5_net_frac']:>7.3f} p95={e['p95_net_frac']:>7.3f}  "
          f"max_gross={e['max_gross_frac']:.3f} (cap={e['gross_cap_x']}x)")


# ---------------------------------------------------------------- self-check
def _self_check():
    ok = True

    def check(name, cond):
        nonlocal ok
        status = "PASS" if cond else "FAIL"
        if not cond:
            ok = False
        print(f"  [{status}] {name}")

    print("i7_v2_bt self-check")
    syms = list_symbols()
    sym = "BTCUSDT" if "BTCUSDT" in syms else syms[0]
    print(f"-- using {sym} (+ a small basket for portfolio checks) --")

    P = prep(sym)
    i_arr, dir_arr, tag_arr = filter_events(P)
    check("events found", len(i_arr) > 10)
    rng = np.random.default_rng(SEED)
    real, flip, rnd = build_symbol_trades(P, sym, HORIZON_H_DEFAULT,
                                           TAKER_BPS_DEFAULT, SLIP_BPS_DEFAULT, rng)
    check("real trades priced", len(real) > 5)
    check("null_flip trades priced", len(flip) > 5)
    check("null_random trades priced", len(rnd) > 5)
    check("null_flip matches real count (same candidate events)", len(flip) == len(real))

    # 1. no lookahead
    print("-- self-check 1: no lookahead --")
    la_ok = all(t["entry_time"] > t["sig_time"] and
                t["entry_time"] == t["sig_time"] + pd.Timedelta(1, unit="h")
                for t in real[:500])
    check("entry == signal bar open + 60m, strictly after signal open", la_ok)

    # 2. exit exactly 48h after entry (documented missing-bar rule)
    print("-- self-check 2: exit timestamp = entry + 48h (or last bar before it) --")
    exact = sum(1 for t in real if t["exit_time"] == t["target_ts"])
    late_or_early = [t for t in real if t["exit_time"] > t["target_ts"]]
    frac_exact = exact / len(real) if real else 0.0
    print(f"    {exact}/{len(real)} ({frac_exact:.3%}) exit exactly on entry+48h; "
          f"rest snapped to the last available 1m bar at/before the target "
          f"(missing-minute rule)")
    check("no exit lands AFTER its target (never look ahead of the target)", len(late_or_early) == 0)
    check("overwhelming majority land exactly on entry+48h (>=99%)", frac_exact >= 0.99)

    # 3. funding hand-check on one sampled trade
    print("-- self-check 3: funding hand-check (one sampled trade) --")
    tt = real[len(real) // 2]
    fdf = load_funding(sym)
    ts = fdf["datetime"]
    mask = (ts > tt["entry_time"]) & (ts <= tt["exit_time"])
    hand_rate_sum = fdf.loc[mask, "rate"].sum()
    hand_bps = hand_rate_sum * 1e4 if tt["dir"] > 0 else -hand_rate_sum * 1e4
    check(f"hand-computed funding matches funding_bps() for sampled trade "
          f"(sym={sym}, entry={tt['entry_time']}, exit={tt['exit_time']}, dir={tt['dir']})",
          abs(hand_bps - tt["funding_bps"]) < 1e-6)

    # basket for portfolio-level checks (small, fast)
    basket = [s for s in syms if s in
              ("BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT",
               "ADAUSDT", "DOGEUSDT", "AVAXUSDT", "LINKUSDT", "LTCUSDT")]
    signals, P_by_sym = run_signals(basket, HORIZON_H_DEFAULT, TAKER_BPS_DEFAULT,
                                     SLIP_BPS_DEFAULT, seed=SEED)
    is_real = split_trades(signals["real"], "is")
    check("IS real trades exist on basket", len(is_real) > 20)

    port = build_portfolio(is_real, P_by_sym, NOTIONAL, GROSS_CAP_X_DEFAULT,
                            TAKER_BPS_DEFAULT, SLIP_BPS_DEFAULT, capital=CAPITAL)
    check("portfolio built", port is not None)

    # 4. daily book return reconciles with per-position P&L attribution
    print("-- self-check 4: daily equity reconciles with per-position P&L --")
    daily_direct = daily_pnl_from_trades(port["_accepted_trades"], NOTIONAL, key="exit_time")
    manual_total = sum(daily_direct.values())
    eq_implied_total = float(port["_eq"].iloc[-1]) - CAPITAL
    check("sum of per-trade net$ == final equity - capital (tol 1e-6)",
          abs(manual_total - eq_implied_total) < 1e-6)
    # independent re-aggregation via a plain dict loop (different code path
    # from equity_curve's pandas .loc accumulation)
    recon = {}
    for t in port["_accepted_trades"]:
        d = pd.Timestamp(t["exit_time"]).normalize()
        recon[d] = recon.get(d, 0.0) + NOTIONAL * t["net_bps"] / 1e4
    max_diff = max((abs(recon.get(d, 0.0) - daily_direct.get(d, 0.0))
                    for d in set(recon) | set(daily_direct)), default=0.0)
    check("independent daily aggregation matches (tol 1e-6)", max_diff < 1e-6)

    # 5. gross exposure never exceeds the cap
    print("-- self-check 5: gross exposure cap --")
    cap_dollars = GROSS_CAP_X_DEFAULT * CAPITAL
    check("hourly gross exposure series never exceeds cap",
          float(np.max(port["_gross_exp"])) <= cap_dollars + 1e-6)

    # synthetic accept_reject unit test (deterministic, independent of real data)
    print("-- accept_reject synthetic unit test --")
    synth = [
        dict(entry_time=pd.Timestamp("2024-01-01 00:00"), exit_time=pd.Timestamp("2024-01-03 00:00"), sym="A"),
        dict(entry_time=pd.Timestamp("2024-01-01 00:00"), exit_time=pd.Timestamp("2024-01-03 00:00"), sym="B"),
        dict(entry_time=pd.Timestamp("2024-01-01 00:00"), exit_time=pd.Timestamp("2024-01-03 00:00"), sym="C"),
        dict(entry_time=pd.Timestamp("2024-01-02 00:00"), exit_time=pd.Timestamp("2024-01-04 00:00"), sym="D"),
    ]
    acc, skip = accept_reject(synth, notional=100.0, gross_cap_dollars=300.0)
    check("cap=3x100=300: 3 accepted, 1 skipped (4th arrives while 3 already open)",
          len(acc) == 3 and skip == 1)

    print("\nself-check " + ("ALL PASS" if ok else "FAILED -- see above"))
    if not ok:
        raise SystemExit(1)


# ---------------------------------------------------------------- CLI
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="", help="comma list; default = all present in data/crypto_1m")
    ap.add_argument("--split", choices=["is", "oos"], default="is")
    ap.add_argument("--horizon-hours", type=float, default=HORIZON_H_DEFAULT)
    ap.add_argument("--taker-bps", type=float, default=TAKER_BPS_DEFAULT)
    ap.add_argument("--slip-bps", type=float, default=SLIP_BPS_DEFAULT)
    ap.add_argument("--gross-cap", type=float, default=GROSS_CAP_X_DEFAULT)
    ap.add_argument("--mode", choices=["real", "null_random", "null_flip", "all"], default="all")
    ap.add_argument("--out", default="")
    ap.add_argument("--self-check", action="store_true")
    a = ap.parse_args()

    if a.self_check:
        _self_check()
        return

    symbols = a.symbols.split(",") if a.symbols else list_symbols()
    print(f"symbols ({len(symbols)}); split={a.split} mode={a.mode} "
          f"horizon={a.horizon_hours}h taker={a.taker_bps}bps slip={a.slip_bps}bps "
          f"gross_cap={a.gross_cap}x")

    signals, P_by_sym = run_signals(symbols, a.horizon_hours, a.taker_bps, a.slip_bps, seed=SEED)

    modes = ["real", "null_random", "null_flip"] if a.mode == "all" else [a.mode]
    stats_by_mode = {}
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    for mode in modes:
        trades = split_trades(signals[mode], a.split)
        stats = trade_stats(trades)
        stats_by_mode[mode] = stats

        if a.mode == "all" or not a.out:
            out_path = str(RESULTS_DIR / f"i7_v2_{a.split}_{mode}.json")
        else:
            out_path = a.out
        # trades stream always derived FROM out_path (never a fixed name) so a
        # custom --out (e.g. a sensitivity arm) can never clobber the canonical
        # i7_v2_{split}_{mode}_trades.json.gz deliverable written by a default run
        trades_path = (out_path[:-5] + "_trades.json.gz" if out_path.endswith(".json")
                       else out_path + "_trades.json.gz")

        payload = dict(
            meta=dict(split=a.split, mode=mode, n_symbols=len(symbols),
                      horizon_hours=a.horizon_hours, taker_bps=a.taker_bps,
                      slip_bps=a.slip_bps, gross_cap_x=a.gross_cap,
                      capital=CAPITAL, notional=NOTIONAL, seed=SEED),
            trade_stats=stats,
        )
        if mode == "real":
            port = build_portfolio(trades, P_by_sym, NOTIONAL, a.gross_cap,
                                    a.taker_bps, a.slip_bps, capital=CAPITAL)
            if port is not None:
                port_json = {k: v for k, v in port.items() if not k.startswith("_")}
            else:
                port_json = None
            payload["portfolio"] = port_json

        Path(out_path).write_text(json.dumps(payload, indent=1, default=str))
        with gzip.open(trades_path, "wt") as f:
            json.dump([trade_to_json(t) for t in trades], f)
        print(f"  -> {out_path}")
        print(f"  -> {trades_path}")

    print_trade_table(f"split={a.split}", stats_by_mode)
    if "real" in modes:
        real_trades = split_trades(signals["real"], a.split)
        port = build_portfolio(real_trades, P_by_sym, NOTIONAL, a.gross_cap,
                                a.taker_bps, a.slip_bps, capital=CAPITAL)
        print_portfolio_table(f"split={a.split}", port)


if __name__ == "__main__":
    main()
