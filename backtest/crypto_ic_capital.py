"""Rs50L @ 2%-risk capital sizing for the crypto Inside-Candle strategy (C1),
lined up against the repo's I1-I5 table (ict_capital.py).

Reuses ict_capital.run / metrics / report UNMODIFIED (per the build spec) --
only cost_mode differs. cost_mode="scale" (notional * net_bps/1e4) is EXACT
here, not an approximation: Binance taker fees are a flat bps of notional on
both legs with no floor, so unlike Indian stock futures (min Rs20/order --
the reason ict_capital's default "recompute" mode exists) there is no
nonlinearity that scaling misses at any position size.

P&L is quoted in INR on a Rs50L book. USDT is treated as a pure numeraire
scalar (1 USDT trade-notional-unit -> 1 INR-equivalent-unit) purely to reuse
the house sizer's rupee-denominated CAPITAL/RISK_PCT machinery -- USD/INR FX
is NOT modelled, so treat these as "quantity of risk capital", not literal
Rs50L of real fiat.

  ./crypto_ic_capital.py
"""
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ict_capital import run, metrics, CAPITAL, RISK_PCT, OOS_START  # noqa: E402
from engine.data import RESULTS_DIR                                 # noqa: E402
import gzip
import pandas as pd

# baseline (C1, the build spec's registered arm) + the single IS-ablation
# variant chosen and OOS-read per protocol (breakout_full: least-bad IS arm,
# t=-2.48 vs baseline's t=-3.62 -- still net-negative, kept for comparability
# per the report spec, NOT a promotion).
SRC = {
    "C1": ("results/crypto_ic_trades.json.gz", "baseline"),
    "C1v": ("results/crypto_ic_trades.json.gz", "breakout_full"),
}


def load(path, arm):
    df = pd.DataFrame(json.load(gzip.open(path, "rt"))[arm])
    df["ent"] = pd.to_datetime(df["entry_time"])
    df["ext"] = pd.to_datetime(df["exit_time"])
    return df.sort_values("ent").reset_index(drop=True)


def safe_report(name, df, split, **kw):
    """Thin wrapper around ict_capital.run/metrics, called exactly as the
    spec requires. metrics() has one unguarded line -- (final/capital)**
    (1/yrs) -- that raises on negative `final`. That only fires here because
    this strategy is net-negative over 9,000+ trades: in FIXED (non-
    compounding) mode ict_capital sizes every trade off the ORIGINAL capital
    (not shrinking as equity depletes), so a sustained negative edge drives
    `final` through zero and out the other side -- a real finding, not a
    plumbing bug. run()/metrics() are not modified; this local fallback only
    reproduces metrics()'s own (working) field formulas to report the same
    stats when its CAGR line would crash, with cagr_pct=None as the honest
    answer ("undefined, capital wiped out")."""
    d = df if split == "full" else (df[df.entry_time < OOS_START] if split == "IS"
                                     else df[df.entry_time >= OOS_START])
    if d.empty:
        return None
    capital = kw.pop("capital", CAPITAL)
    res = run(d.reset_index(drop=True), capital=capital, **kw)
    if res.empty:
        return None
    try:
        m = metrics(res, capital)
        m.pop("_daily", None)
    except TypeError:
        taken = res[~res.skipped]
        eq = pd.Series([capital] + list(res["equity"]), dtype=float)
        peak = eq.cummax()
        dd = (eq - peak) / peak.where(peak > 0, np.nan)
        yrs = max(1e-9, (res.ts.iloc[-1] - res.ts.iloc[0]).days / 365.25)
        final = float(res["equity"].iloc[-1])
        pnl = final - capital
        m = dict(
            trades=int(len(taken)), skipped=int(res.skipped.sum()),
            pnl=round(pnl), ret_pct=round(pnl / capital * 100, 1),
            cagr_pct=None,
            max_dd_pct=round(float(dd.min()) * 100, 1) if dd.notna().any() else -100.0,
            worst_trade_pct=round(float((taken.net / taken["equity"].shift(1).fillna(capital))
                                        .min()) * 100, 2) if len(taken) else 0.0,
            best_trade_pct=round(float((taken.net / taken["equity"].shift(1).fillna(capital))
                                       .max()) * 100, 2) if len(taken) else 0.0,
            avg_R=round(float(taken.r.mean()), 3) if len(taken) else 0.0,
            worst_pct_notional=round(float(taken.pct_notional.min()), 2) if len(taken) else 0.0,
            max_notional_x=round(float(taken.notional.max() / capital), 2) if len(taken) else 0.0,
            years=round(yrs, 2), final=round(final),
        )
    m["strat"], m["split"] = name, split
    return m


def main():
    out = []
    for name, (path, arm) in SRC.items():
        if not os.path.exists(path):
            print(f"  [skip] {name}: {path} missing")
            continue
        df = load(path, arm)
        for compound in (True, False):
            for split in ("full", "IS", "OOS"):
                m = safe_report(name, df, split, compound=compound, cost_mode="scale",
                                 gross_cap=4.0, per_sym_cap=1.0)
                if m:
                    m["mode"] = "compound" if compound else "fixed"
                    out.append(m)

    cols = ["strat", "split", "mode", "trades", "skipped", "pnl", "ret_pct",
            "cagr_pct", "max_dd_pct", "worst_trade_pct", "best_trade_pct",
            "avg_R", "worst_pct_notional", "max_notional_x", "years", "final"]
    t = pd.DataFrame(out)[cols]
    pd.set_option("display.width", 200)
    print(f"\n=== crypto IC | Rs{CAPITAL/1e5:.0f}L @ {RISK_PCT*100:.0f}% risk/trade "
          f"| cost_mode=scale (exact for crypto perp) | caps: 1.0x/symbol, 4.0x gross ===")
    print(t.to_string(index=False))

    p = f"{RESULTS_DIR}/crypto_ic_capital.json"
    t.to_json(p, orient="records", indent=1)
    print(f"\n-> {p}")


if __name__ == "__main__":
    main()
