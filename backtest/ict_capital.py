"""₹50L @ 2%-risk capital sizing for I4 / I5 (and the I2 baseline as a control).

Sizes each trade off its OWN stop distance (`risk_pct` from smc_bt.simulate), then
recomputes costs at the ACTUAL position size -- the futures route charges
min(20, 0.03% * value) brokerage per order, so costs are NOT linear in notional and
scaling the Rs 1L-notional net_bps would understate returns at size.

Reproducing I2's published +Rs1.43Cr / 35.7%/yr / 8.4% DD is the correctness check.

  ./ict_capital.py --check          # validate against I2's registry figure
  ./ict_capital.py                  # full I4/I5 table
"""
import argparse
import gzip
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from engine.costs import route          # noqa: E402
from engine.data import RESULTS_DIR     # noqa: E402

FUT = route("futures")["fn"]
CAPITAL = 50_00_000
RISK_PCT = 0.02
OOS_START = "2025-01-01"

SRC = {
    "liquid50": {
        "I2": ("results/ict_i2_conf_liq50_w8_trades.json.gz", "baseline"),
        "I4": ("results/ict_i2_conf_liq50_w8_trades.json.gz", "ifvg15_w8"),
        "I5": ("results/ict_3opt_trades_liquid50.json.gz", "C1dol_k5_d1.0+C2+C3"),
    },
    "all210": {
        "I2": ("results/ict_i2_conf_all210_w8_trades.json.gz", "baseline"),
        "I4": ("results/ict_i2_conf_all210_w8_trades.json.gz", "ifvg15_w8"),
        "I5": ("results/ict_3opt_trades_all210.json.gz", "C1dol_k5_d1.0+C2+C3"),
    },
}


def load(path, arm):
    df = pd.DataFrame(json.load(gzip.open(path, "rt"))[arm])
    df["ent"] = pd.to_datetime(df["entry_time"])
    df["ext"] = pd.to_datetime(df["exit_time"])
    return df.sort_values("ent").reset_index(drop=True)


def run(df, capital=CAPITAL, risk=RISK_PCT, compound=True,
        per_sym_cap=1.0, gross_cap=4.0, cost_mode="recompute"):
    """House convention (mr_rsi2_f4_portfolio_risk2.py): a trade that would breach
    the gross-exposure cap is SKIPPED ENTIRELY, not clipped. FCFS by entry time.

    cost_mode:
      "recompute" -- charge futures_rt on the ACTUAL position value. Most accurate
                     (brokerage is min(20, 0.03%*value)/order, so costs are NOT
                     linear in notional) but has no committed precedent.
      "scale"     -- notional * net_bps/1e4, the naive linear scaling used by the
                     committed I1/I3 sizing scripts. Slightly optimistic at size.
    """
    eq = float(capital)
    open_pos = []          # (exit_ts, notional, symbol)
    rows = []
    for _, t in df.iterrows():
        for p in [p for p in open_pos if p[0] <= t["ent"]]:
            open_pos.remove(p)
        base = eq if compound else float(capital)
        risk_rs = base * risk
        rp = t["risk_pct"]
        if not np.isfinite(rp) or rp <= 0:
            continue
        notional = risk_rs / rp

        gross_now = sum(p[1] for p in open_pos)
        sym_now = sum(p[1] for p in open_pos if p[2] == t["sym"])
        # per-symbol cap CLIPS the position (reproduces I2's published Rs1.43Cr);
        # gross-exposure cap SKIPS the trade (literal house code in
        # mr_rsi2_f4_portfolio_risk2.py: `skipped.append(idx); continue`).
        if per_sym_cap is not None:
            notional = min(notional, max(0.0, per_sym_cap * base - sym_now))
        if notional <= 0 or (gross_cap is not None
                             and gross_now + notional > gross_cap * base):
            rows.append(dict(ts=t["ent"], sym=t["sym"], skipped=True, net=0.0,
                             equity=eq, notional=0.0, r=0.0, pct_notional=0.0))
            continue

        qty = notional / t["entry"]
        if cost_mode == "scale":
            net = notional * t["net_bps"] / 1e4
        else:
            gross = t["dir"] * (t["exit"] - t["entry"]) * qty
            bv, sv = ((t["entry"] * qty, t["exit"] * qty) if t["dir"] > 0
                      else (t["exit"] * qty, t["entry"] * qty))
            net = gross - FUT(bv, sv)
        eq += net
        open_pos.append((t["ext"], notional, t["sym"]))
        rows.append(dict(ts=t["ent"], sym=t["sym"], skipped=False, net=net, equity=eq,
                         notional=notional, r=net / max(1e-9, risk_rs),
                         pct_notional=net / notional * 100))
    return pd.DataFrame(rows)


def metrics(res, capital=CAPITAL):
    if res.empty:
        return {}
    taken = res[~res.skipped]
    eq = pd.Series([capital] + list(res["equity"]), dtype=float)
    peak = eq.cummax()
    dd = (eq - peak) / peak
    daily = res.set_index("ts")["equity"].resample("D").last().ffill()
    yrs = max(1e-9, (res.ts.iloc[-1] - res.ts.iloc[0]).days / 365.25)
    final = float(res["equity"].iloc[-1])
    pnl = final - capital
    return dict(
        trades=int(len(taken)), skipped=int(res.skipped.sum()),
        pnl=round(pnl), ret_pct=round(pnl / capital * 100, 1),
        cagr_pct=round(((final / capital) ** (1 / yrs) - 1) * 100, 1),
        max_dd_pct=round(float(dd.min()) * 100, 1),
        worst_trade_pct=round(float((taken.net / taken["equity"].shift(1).fillna(capital))
                                    .min()) * 100, 2) if len(taken) else 0.0,
        best_trade_pct=round(float((taken.net / taken["equity"].shift(1).fillna(capital))
                                   .max()) * 100, 2) if len(taken) else 0.0,
        avg_R=round(float(taken.r.mean()), 3) if len(taken) else 0.0,
        worst_pct_notional=round(float(taken.pct_notional.min()), 2) if len(taken) else 0.0,
        max_notional_x=round(float(taken.notional.max() / capital), 2) if len(taken) else 0.0,
        years=round(yrs, 2), final=round(final),
        _daily=daily,
    )


def report(name, df, split, **kw):
    d = df if split == "full" else (df[df.entry_time < OOS_START] if split == "IS"
                                    else df[df.entry_time >= OOS_START])
    if d.empty:
        return None
    m = metrics(run(d.reset_index(drop=True), **kw),
                kw.get("capital", CAPITAL))
    m.pop("_daily", None)
    m["strat"], m["split"] = name, split
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="validate vs I2 registry figure")
    ap.add_argument("--universe", default="liquid50", choices=["liquid50", "all210"])
    ap.add_argument("--gross-cap", type=float, default=4.0)
    ap.add_argument("--per-sym-cap", type=float, default=1.0)
    ap.add_argument("--cost-mode", default="recompute", choices=["recompute", "scale"])
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    src = SRC[a.universe]
    cols = ["strat", "split", "mode", "trades", "skipped", "pnl", "ret_pct",
            "cagr_pct", "max_dd_pct", "worst_trade_pct", "worst_pct_notional", "max_notional_x", "avg_R"]
    out = []
    for name, (path, arm) in src.items():
        if not os.path.exists(path):
            print(f"  [skip] {name}: {path} missing")
            continue
        df = load(path, arm)
        for compound in (True, False):
            for split in ("full", "IS", "OOS"):
                m = report(name, df, split, compound=compound, cost_mode=a.cost_mode,
                           gross_cap=a.gross_cap, per_sym_cap=a.per_sym_cap)
                if m:
                    m["mode"] = "compound" if compound else "fixed"
                    out.append(m)
    t = pd.DataFrame(out)[cols]
    pd.set_option("display.width", 200)
    print(f"\n=== {a.universe} | Rs{CAPITAL/1e5:.0f}L @ {RISK_PCT*100:.0f}% risk/trade "
          f"| caps: {a.per_sym_cap}x/symbol, {a.gross_cap}x gross ===")
    print(t.to_string(index=False))
    if a.check:
        i2 = t[(t.strat == "I2") & (t.split == "full") & (t["mode"] == "compound")]
        print("\n[check] I2 registry says: +Rs1.43Cr, 285%, 35.7%/yr, maxDD 8.4%, "
              "worst trade -2.7%")
        print("[check] reproduced   :", i2.to_dict("records"))
    p = a.out or f"{RESULTS_DIR}/ict_capital_{a.universe}.json"
    t.to_json(p, orient="records", indent=1)
    print(f"\n-> {p}")


if __name__ == "__main__":
    main()
