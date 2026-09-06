"""Engine feature tests (2026-08-24): idx spot adapter, premium slippage hook,
options overnight exit (next_open), OOS lockout.

Regression baseline: strategies/p3_ce_momentum_real_eod.yaml re-executed
in-memory BEFORE the changes (slippage_bp: 0 pinned) — headline frozen below.
Note: the committed results/runs/p3_ce_momentum_real_eod_7d5ece4f/report.json
matches gross-side exactly but predates the Budget-2026 STT update in
costs.py, so net-side numbers here come from the pre-change re-run.

Run from backtest/:  python3.11 tests/test_i22_engine.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

BT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BT))
from engine import options as opt_mod  # noqa: E402
from engine.data import IST_OFFSET, load_1m, oos_lockout, resample  # noqa: E402
from engine.options import simulate_option_intraday  # noqa: E402
from engine.runner import config_hash, execute, load_config  # noqa: E402

GOLDEN_HASH = "7d5ece4fb23082d8de80896d41c1c5e9c2a111815bd88b9c5d15442851606fd3"
GOLDEN_HEADLINE = {
    "trades": 2141, "win_rate_pct": 41.8, "profit_factor": 0.981,
    "avg_net_bps": -30.33, "avg_gross_bps": 5.23, "avg_net_per_trade": -103.0,
    "total_net": -220620, "total_gross": 171046, "total_costs": 391666,
    "tstat": -0.28, "max_drawdown": -877226, "long_trades": 2141,
    "short_trades": 0, "turnover": 267559380, "pf_ci95": [0.86, 1.114],
}

fails = []


def check(name, cond, detail=""):
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}{(' — ' + detail) if detail else ''}")
    if not cond:
        fails.append(name)


# ---------------- synthetic option-series fixture ---------------------------
class FakeOpts:
    """Duck-typed SymbolOptions over an explicit list of prints."""

    def __init__(self, prints):
        self.df = pd.DataFrame(prints)
        self.df["ist"] = pd.to_datetime(self.df["ist"])
        self.rt_calls = []

    def row_at(self, ts, offset, side):
        rows = self.df[self.df["ist"] == ts]
        return rows.iloc[0] if len(rows) else None

    def contract_rows(self, strike, side, t0, t1):
        m = self.df[(self.df["strike"] == strike)
                    & (self.df["ist"] >= t0) & (self.df["ist"] <= t1)]
        return m.sort_values("ist").reset_index(drop=True)


def rt_cost_recorder(bv, sv):            # records slipped values it receives
    FakeOpts.last_rt = (bv, sv)
    return 0.02 * (bv + sv)


def make_spot(days, sig_day=None, sig_bar="10:00"):
    rows = []
    for d in days:
        for hm in ("09:15", "09:30", "09:45", "10:00", "10:15", "11:00",
                   "14:45", "15:00", "15:15", "15:30"):
            rows.append({"datetime": pd.Timestamp(f"{d} {hm}:00"),
                         "open": 100.0, "high": 101.0, "low": 99.0,
                         "close": 100.0, "volume": 1.0})
    df = pd.DataFrame(rows)
    df["signal"] = np.zeros(len(df), dtype=int)
    df["esig"] = np.zeros(len(df), dtype=int)
    if sig_day:
        i = df.index[df["datetime"] == pd.Timestamp(f"{sig_day} {sig_bar}:00")][0]
        df.loc[i, "esig"] = 1          # closed-bar signal -> entry at next bar's open
    return df


def run_sim(df, opts, **over):
    p = {"side": "CALL", "exit_type": "eod", "sl": 0.4, "tp": 1.0,
         "min_premium": 0.5, "sq_time": pd.Timestamp("15:15").time(),
         "rt_costs": rt_cost_recorder, "log": lambda *a: None,
         "slip": 0.0, "opts": opts}
    p.update(over)
    return simulate_option_intraday("TEST", df, p)


def main():
    # --- 1. idx adapter: load + normalization --------------------------------
    print("idx adapter:")
    idx = load_1m("NIFTY", ca_adjust=False, muhurat_filter=False, cache=False)
    check("columns match stock frame",
          list(idx.columns) == ["datetime", "open", "high", "low", "close", "volume"],
          str(list(idx.columns)))
    check("datetime is tz-naive IST (epoch+19800)",
          idx["datetime"].dt.tz is None
          and idx["datetime"].iloc[0] == pd.Timestamp("2021-07-08 09:15:00"),
          f"tz={idx['datetime'].dt.tz} first={idx['datetime'].iloc[0]}")
    check("sorted ascending", idx["datetime"].is_monotonic_increasing)
    raw_ts = pd.read_parquet(BT / "data" / "idx_1m" / "NIFTY.parquet")["timestamp"].iloc[0]
    check("epoch->IST conversion identical to options loader convention",
          idx["datetime"].iloc[0] == pd.to_datetime(raw_ts + IST_OFFSET, unit="s"))

    r_idx = resample(load_1m("NIFTY", ca_adjust=True, muhurat_filter=True), 15)
    r_stk = resample(load_1m("RELIANCE", ca_adjust=True, muhurat_filter=True), 15)
    t_idx, t_stk = set(r_idx["datetime"].dt.time), set(r_stk["datetime"].dt.time)
    m = pd.merge(r_idx[["datetime"]], r_stk[["datetime"]], on="datetime")
    sess = m[(m["datetime"].dt.time >= pd.Timestamp("09:15").time())
             & (m["datetime"].dt.time <= pd.Timestamp("15:25").time())]
    grid_ok = bool(len(sess)) and all(
        (t.hour * 60 + t.minute - (9 * 60 + 15)) % 15 == 0 for t in sess["datetime"].dt.time)
    check("aligned to the same normalized 15m frame as stocks",
          len(m) > 500 and not (t_stk - t_idx) and grid_ok,
          f"{len(m):,} common 15m bars, {len(sess):,} in session; idx-only "
          f"off-session labels {len(t_idx - t_stk)} (post-market prints)")

    # missing everywhere still raises FileNotFoundError (runner skips cleanly)
    try:
        load_1m("NOSUCHSYM", cache=False)
        check("unknown symbol raises FileNotFoundError", False)
    except FileNotFoundError:
        check("unknown symbol raises FileNotFoundError", True)

    # --- 2. slip=0 regression equality vs golden run --------------------------
    print("slip=0 regression vs golden (p3_ce_momentum_real_eod, ~70s):")
    cfg = load_config(str(BT / "strategies" / "p3_ce_momentum_real_eod.yaml"))
    check("config_hash unchanged for old config", config_hash(cfg) == GOLDEN_HASH)
    trades, _ = execute(cfg, str(BT / "strategies"), log=lambda *a: None)
    from engine import metrics
    head = metrics.summarize(trades, cfg)["headline"]
    for k, want in GOLDEN_HEADLINE.items():
        check(f"golden {k}", head.get(k) == want, f"got {head.get(k)} want {want}")

    # --- 3. premium slippage hook (synthetic) ---------------------------------
    print("premium slip hook:")
    D1, D2 = "2023-06-05", "2023-06-06"
    prints = []
    for d in (D1, D2):
        for hm in ("10:15", "11:00", "14:45", "15:00"):
            prints.append({"ist": f"{d} {hm}:00", "open": 50.0, "high": 51.0,
                           "low": 49.0, "close": 50.0, "strike": 100.0,
                           "spot": 100.0})
    opts = FakeOpts(prints)
    df = make_spot([D1], sig_day=D1)
    base = run_sim(df, opts, slip=0.0)[0]
    slipped = run_sim(df, opts, slip=0.02)[0]
    check("slip=0 fills are raw premiums", base["entry_px"] == 50.0)
    check("buy pays (1+slip)", abs(slipped["entry_px"] - 51.0) < 1e-12,
          str(slipped["entry_px"]))
    check("sell receives (1-slip)", abs(slipped["exit_px"] - 49.0) < 1e-12,
          str(slipped["exit_px"]))
    bv_exp, sv_exp = 51.0 * slipped["qty"], 49.0 * slipped["qty"]
    check("costs computed on slipped values", FakeOpts.last_rt == (bv_exp, sv_exp),
          str(FakeOpts.last_rt))
    check("slipped trade strictly worse than raw",
          slipped["net"] < base["net"]
          and abs((base["net"] - slipped["net"]) - 0.04 * 50.0 * slipped["qty"]) < 1e-9)

    # --- 4. options next_open: happy / late / stuck / expiry / no-pyramid -----
    print("options next_open:")
    def day_prints(d, times=("09:16", "10:15", "11:00", "15:00"), px=55.0):
        return [{"ist": f"{d} {hm}:00", "open": px, "high": px + 1,
                 "low": px - 1, "close": px, "strike": 100.0, "spot": 100.0}
                for hm in times]

    # happy path: next session's first print >= 09:16 fills at its open
    opts_h = FakeOpts(day_prints(D1) + day_prints(D2))
    tr = run_sim(make_spot([D1], sig_day=D1), opts_h, exit_type="next_open")
    check("happy path: one overnight trade", len(tr) == 1)
    t = tr[0]
    check("exits at first print >= 09:16 of next session at its OPEN",
          t["exit_time"] == f"{D2} 09:16:00" and t["exit_px"] == 55.0
          and t["exit_reason"] == "next_open", t["exit_time"])
    check("hold_days == 1 and no flags",
          t.get("hold_days") == 1 and not t["late_exit"] and not t["stuck"])

    # late exit: next session prints only after 15:15 -> that day's last print
    opts_l = FakeOpts(day_prints(D1) + day_prints(D2, times=("18:00",)))
    t = run_sim(make_spot([D1], sig_day=D1), opts_l, exit_type="next_open")[0]
    check("late_exit: flagged, filled at that day's last close",
          t["late_exit"] is True and t["stuck"] is False
          and t["exit_time"] == f"{D2} 18:00:00"
          and abs(t["exit_px"] - 55.0) < 1e-12, str(t["exit_px"]))

    # stuck: contract has no prints at all after entry day
    opts_s = FakeOpts(day_prints(D1))
    t = run_sim(make_spot([D1], sig_day=D1), opts_s, exit_type="next_open")[0]
    entry_last = 55.0                       # entry-day last print close in day_prints
    check("stuck: flagged, falls back to entry-day last print",
          t["stuck"] is True and t["late_exit"] is False
          and t["exit_time"].startswith(D1)
          and abs(t["exit_px"] - entry_last) < 1e-12
          and t["hold_days"] == 0, f"{t['exit_time']} px={t['exit_px']}")

    # expiry bound: successor-series prints beyond front expiry must NOT fill
    orig_front = opt_mod.front_expiry
    opt_mod.front_expiry = lambda sym, date: pd.Timestamp(D1)   # expires entry day
    try:
        t = run_sim(make_spot([D1], sig_day=D1), opts_h, exit_type="next_open")[0]
    finally:
        opt_mod.front_expiry = orig_front
    check("expiry passed while held -> stuck fallback (no successor fills)",
          t["stuck"] is True and t["exit_time"].startswith(D1))

    # one trade/day, no pyramiding across the overnight hold
    prints3 = day_prints(D1) + day_prints(D2) + day_prints("2023-06-07")
    opts_p = FakeOpts(prints3)
    df_multi = make_spot([D1, D2, "2023-06-07"], sig_day=D1)
    j = df_multi.index[df_multi["datetime"] == pd.Timestamp(f"{D2} 10:00:00")][0]
    df_multi.loc[j, "esig"] = 1             # signal on D2 while position held
    k = df_multi.index[df_multi["datetime"] == pd.Timestamp("2023-06-07 10:00:00")][0]
    df_multi.loc[k, "esig"] = 1             # signal on D3, position closed on D2
    tr = run_sim(df_multi, opts_p, exit_type="next_open")
    check("no pyramiding: D2 signal blocked by held position, D3 allowed",
          len(tr) == 2 and tr[0]["entry_time"].startswith(D1)
          and tr[1]["entry_time"].startswith("2023-06-07"),
          str([x["entry_time"][:10] for x in tr]))

    # prem_sl_tp path untouched by the new keys (no hold columns, same math)
    tr_old = run_sim(make_spot([D1], sig_day=D1), FakeOpts(prints),
                     exit_type="prem_sl_tp", sl=0.9, tp=9.0)
    check("prem_sl_tp path: no hold_days/flags, squareoff reason intact",
          len(tr_old) == 1 and "hold_days" not in tr_old[0]
          and tr_old[0]["exit_reason"] == "squareoff")

    # --- 5. OOS lockout still raises for purpose=tune -------------------------
    print("OOS lockout:")
    tune_cfg = {"purpose": "tune", "date_to": "2025-06-01",
                "window": {"oos": ["2025-01-01", "2026-12-31"]}}
    try:
        oos_lockout(tune_cfg)
        check("purpose=tune reaching into OOS raises", False)
    except ValueError:
        check("purpose=tune reaching into OOS raises", True)
    dfrom, dto = oos_lockout({"purpose": "tune", "date_from": "2023-01-01",
                              "window": {"oos": ["2025-01-01", "2026-12-31"]}})
    check("purpose=tune inside IS is clamped, not raised",
          (dfrom, dto) == ("2023-01-01", "2025-01-01"))
    dfrom, dto = oos_lockout({"purpose": "research", "date_to": "2026-01-01",
                              "window": {"oos": ["2025-01-01", "2026-12-31"]}})
    check("research purpose may read OOS", dto == "2026-01-01")

    print("\n" + ("FAIL:\n - " + "\n - ".join(fails) if fails
                  else "ALL ENGINE FEATURE TESTS PASS"))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
