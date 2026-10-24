"""Engine feature tests (2026-08-24): premium slippage hook, options overnight
exit (next_open), OOS lockout, and the p3 golden regression.

Regression baseline: strategies/p3_ce_momentum_real_eod.yaml re-executed
in-memory BEFORE the changes (slippage_bp: 0 pinned), headline frozen below.
Note: the committed results/runs/p3_ce_momentum_real_eod_7d5ece4f/report.json
matches gross-side exactly but predates the Budget-2026 STT update in
costs.py, so net-side numbers here come from the pre-change re-run.

The golden run needs the real 1m and options archives and is marked
`needs_data`. Everything else runs on synthetic prints.

Run from the repo root: `uv run pytest backtest/tests/test_i22_engine.py`
"""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from engine import metrics
from engine import options as opt_mod
from engine.data import oos_lockout
from engine.options import simulate_option_intraday
from engine.runner import config_hash, execute, load_config

BT = Path(__file__).resolve().parents[1]

GOLDEN_HASH = "7d5ece4fb23082d8de80896d41c1c5e9c2a111815bd88b9c5d15442851606fd3"
GOLDEN_HEADLINE = {
    "trades": 2141,
    "win_rate_pct": 41.8,
    "profit_factor": 0.981,
    "avg_net_bps": -30.33,
    "avg_gross_bps": 5.23,
    "avg_net_per_trade": -103.0,
    "total_net": -220620,
    "total_gross": 171046,
    "total_costs": 391666,
    "tstat": -0.28,
    "max_drawdown": -877226,
    "long_trades": 2141,
    "short_trades": 0,
    "turnover": 267559380,
    "pf_ci95": [0.86, 1.114],
}
D1, D2, D3 = "2023-06-05", "2023-06-06", "2023-06-07"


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
        m = self.df[(self.df["strike"] == strike) & (self.df["ist"] >= t0) & (self.df["ist"] <= t1)]
        return m.sort_values("ist").reset_index(drop=True)


def rt_cost_recorder(bv, sv):  # records slipped values it receives
    FakeOpts.last_rt = (bv, sv)
    return 0.02 * (bv + sv)


def make_spot(days, sig_day=None, sig_bar="10:00"):
    rows = []
    for d in days:
        for hm in (
            "09:15",
            "09:30",
            "09:45",
            "10:00",
            "10:15",
            "11:00",
            "14:45",
            "15:00",
            "15:15",
            "15:30",
        ):
            rows.append(
                {
                    "datetime": pd.Timestamp(f"{d} {hm}:00"),
                    "open": 100.0,
                    "high": 101.0,
                    "low": 99.0,
                    "close": 100.0,
                    "volume": 1.0,
                }
            )
    df = pd.DataFrame(rows)
    df["signal"] = np.zeros(len(df), dtype=int)
    df["esig"] = np.zeros(len(df), dtype=int)
    if sig_day:
        i = df.index[df["datetime"] == pd.Timestamp(f"{sig_day} {sig_bar}:00")][0]
        df.loc[i, "esig"] = 1  # closed-bar signal -> entry at next bar's open
    return df


def run_sim(df, opts, **over):
    p = {
        "side": "CALL",
        "exit_type": "eod",
        "sl": 0.4,
        "tp": 1.0,
        "min_premium": 0.5,
        "sq_time": pd.Timestamp("15:15").time(),
        "rt_costs": rt_cost_recorder,
        "log": lambda *a: None,
        "slip": 0.0,
        "opts": opts,
    }
    p.update(over)
    return simulate_option_intraday("TEST", df, p)


def day_prints(d, times=("09:16", "10:15", "11:00", "15:00"), px=55.0):
    return [
        {
            "ist": f"{d} {hm}:00",
            "open": px,
            "high": px + 1,
            "low": px - 1,
            "close": px,
            "strike": 100.0,
            "spot": 100.0,
        }
        for hm in times
    ]


def flat_prints():
    prints = []
    for d in (D1, D2):
        for hm in ("10:15", "11:00", "14:45", "15:00"):
            prints.append(
                {
                    "ist": f"{d} {hm}:00",
                    "open": 50.0,
                    "high": 51.0,
                    "low": 49.0,
                    "close": 50.0,
                    "strike": 100.0,
                    "spot": 100.0,
                }
            )
    return prints


# ---------------- golden regression (real archive) ---------------------------
def test_p3_config_hash_unchanged():
    cfg = load_config(str(BT / "strategies" / "p3_ce_momentum_real_eod.yaml"))
    assert config_hash(cfg) == GOLDEN_HASH


@pytest.mark.needs_data
def test_p3_golden_headline():
    cfg = load_config(str(BT / "strategies" / "p3_ce_momentum_real_eod.yaml"))
    trades, _ = execute(cfg, str(BT / "strategies"), log=lambda *a: None)
    head = metrics.summarize(trades, cfg)["headline"]
    for k, want in GOLDEN_HEADLINE.items():
        assert head.get(k) == want, k


# ---------------- premium slippage hook --------------------------------------
def test_premium_slippage_hook():
    opts = FakeOpts(flat_prints())
    df = make_spot([D1], sig_day=D1)
    base = run_sim(df, opts, slip=0.0)[0]
    slipped = run_sim(df, opts, slip=0.02)[0]
    assert base["entry_px"] == 50.0  # slip=0 fills raw
    assert abs(slipped["entry_px"] - 51.0) < 1e-12  # buy pays (1+slip)
    assert abs(slipped["exit_px"] - 49.0) < 1e-12  # sell receives (1-slip)
    bv_exp, sv_exp = 51.0 * slipped["qty"], 49.0 * slipped["qty"]
    assert FakeOpts.last_rt == (bv_exp, sv_exp)  # costs on slipped values
    assert slipped["net"] < base["net"]
    assert abs((base["net"] - slipped["net"]) - 0.04 * 50.0 * slipped["qty"]) < 1e-9


# ---------------- options next_open ------------------------------------------
def test_next_open_happy_path_fills_first_print_of_next_session():
    opts = FakeOpts(day_prints(D1) + day_prints(D2))
    tr = run_sim(make_spot([D1], sig_day=D1), opts, exit_type="next_open")
    assert len(tr) == 1
    t = tr[0]
    assert t["exit_time"] == f"{D2} 09:16:00"
    assert t["exit_px"] == 55.0 and t["exit_reason"] == "next_open"
    assert t.get("hold_days") == 1 and not t["late_exit"] and not t["stuck"]


def test_next_open_late_exit_uses_that_days_last_print():
    opts = FakeOpts(day_prints(D1) + day_prints(D2, times=("18:00",)))
    t = run_sim(make_spot([D1], sig_day=D1), opts, exit_type="next_open")[0]
    assert t["late_exit"] is True and t["stuck"] is False
    assert t["exit_time"] == f"{D2} 18:00:00"
    assert abs(t["exit_px"] - 55.0) < 1e-12


def test_next_open_stuck_falls_back_to_entry_day_last_print():
    opts = FakeOpts(day_prints(D1))
    t = run_sim(make_spot([D1], sig_day=D1), opts, exit_type="next_open")[0]
    assert t["stuck"] is True and t["late_exit"] is False
    assert t["exit_time"].startswith(D1)
    assert abs(t["exit_px"] - 55.0) < 1e-12
    assert t["hold_days"] == 0


def test_next_open_never_fills_past_front_expiry(monkeypatch):
    opts = FakeOpts(day_prints(D1) + day_prints(D2))
    monkeypatch.setattr(opt_mod, "front_expiry", lambda sym, date: pd.Timestamp(D1))
    t = run_sim(make_spot([D1], sig_day=D1), opts, exit_type="next_open")[0]
    assert t["stuck"] is True and t["exit_time"].startswith(D1)


def test_next_open_does_not_pyramid_while_held():
    opts = FakeOpts(day_prints(D1) + day_prints(D2) + day_prints(D3))
    df = make_spot([D1, D2, D3], sig_day=D1)
    for d in (D2, D3):
        j = df.index[df["datetime"] == pd.Timestamp(f"{d} 10:00:00")][0]
        df.loc[j, "esig"] = 1
    tr = run_sim(df, opts, exit_type="next_open")
    assert [x["entry_time"][:10] for x in tr] == [D1, D3]


def test_prem_sl_tp_path_untouched_by_overnight_keys():
    tr = run_sim(
        make_spot([D1], sig_day=D1), FakeOpts(flat_prints()), exit_type="prem_sl_tp", sl=0.9, tp=9.0
    )
    assert len(tr) == 1
    assert "hold_days" not in tr[0]
    assert tr[0]["exit_reason"] == "squareoff"


# ---------------- OOS lockout ------------------------------------------------
def test_oos_lockout_blocks_tune_runs_from_the_holdout():
    window = {"oos": ["2025-01-01", "2026-12-31"]}
    with pytest.raises(ValueError):
        oos_lockout({"purpose": "tune", "date_to": "2025-06-01", "window": window})
    assert oos_lockout({"purpose": "tune", "date_from": "2023-01-01", "window": window}) == (
        "2023-01-01",
        "2025-01-01",
    )
    _, dto = oos_lockout({"purpose": "research", "date_to": "2026-01-01", "window": window})
    assert dto == "2026-01-01"
