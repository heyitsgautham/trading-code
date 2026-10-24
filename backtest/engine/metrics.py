"""Run metrics: headline, per-year, IS/OOS, t-stat, bootstrap PF CI, per-symbol.

House-rule framing: everything net of costs; per-year table is the primary
robustness view; win-rate is reported but never the headline.
"""

import numpy as np
import pandas as pd


def _pf(net):
    wins = net[net > 0].sum()
    losses = -net[net <= 0].sum()
    return float(wins / losses) if losses > 0 else None


def _block(t, notional):
    if len(t) == 0:
        return {"trades": 0}
    net = t["net"]
    bps = (
        t["net_bps"]
        if "net_bps" in t and t["net_bps"].notna().all()
        else 100 * 100 * net / notional
    )
    tstat = float(net.mean() / net.std() * np.sqrt(len(net))) if len(net) > 1 and net.std() else 0.0
    return {
        "trades": int(len(t)),
        "win_rate_pct": round(100 * float((net > 0).mean()), 1),
        "profit_factor": round(_pf(net), 3) if _pf(net) is not None else None,
        "avg_net_bps": round(float(bps.mean()), 2),
        "avg_gross_bps": round(
            float((bps + 1e4 * t["costs"] / (t["entry_px"] * t["qty"])).mean()), 2
        )
        if "entry_px" in t
        else None,
        "avg_net_per_trade": round(float(net.mean()), 1),
        "total_net": round(float(net.sum())),
        "total_gross": round(float(t["gross"].sum())),
        "total_costs": round(float(t["costs"].sum())),
        "tstat": round(tstat, 2),
    }


def summarize(trades, cfg):
    """trades: DataFrame with entry_time/exit_time (str), net, gross, costs,
    qty, entry_px, dir; optional net_bps/gross_bps."""
    notional = cfg["notional"]
    out = {"headline": _block(trades, notional)}
    if len(trades) == 0:
        return out

    t = trades.copy()
    if "net_bps" not in t:
        t["net_bps"] = 1e4 * t["net"] / (t["entry_px"] * t["qty"])

    # daily equity + max drawdown (same convention as the old scripts)
    daily = t.groupby(t["exit_time"].str[:10])["net"].sum().sort_index()
    equity = daily.cumsum()
    dd = float((equity - equity.cummax()).min())
    out["headline"]["max_drawdown"] = round(dd)
    out["headline"]["long_trades"] = int((t["dir"] == "LONG").sum())
    out["headline"]["short_trades"] = int((t["dir"] == "SHORT").sum())
    out["headline"]["turnover"] = round(float((t["entry_px"] * t["qty"]).sum() * 2))

    # per-year (exit year, matching the old summaries)
    per_year = {}
    for y, g in t.groupby(t["exit_time"].str[:4]):
        per_year[y] = _block(g, notional)
    out["per_year"] = per_year

    # IS / OOS split on entry_time (house convention: IS 2022-24, OOS 2025-26)
    oos_start = str(cfg["window"]["oos"][0])
    out["is"] = _block(t[t["entry_time"] < oos_start], notional)
    out["oos"] = _block(t[t["entry_time"] >= oos_start], notional)

    # bootstrap 95% CI on PF (seeded — reproducible)
    net = t["net"].to_numpy()
    rng = np.random.default_rng(0)
    pfs = []
    for _ in range(1000):
        s = net[rng.integers(0, len(net), len(net))]
        p = _pf(pd.Series(s))
        if p is not None:
            pfs.append(p)
    if pfs:
        out["headline"]["pf_ci95"] = [
            round(float(np.percentile(pfs, 2.5)), 3),
            round(float(np.percentile(pfs, 97.5)), 3),
        ]

    # per-symbol contribution
    by_sym = t.groupby("symbol")["net"].sum().sort_values()
    out["symbols_bottom10"] = {k: round(v) for k, v in by_sym.head(10).items()}
    out["symbols_top10"] = {k: round(v) for k, v in by_sym.tail(10).items()}

    # equity curve for the report (daily)
    out["equity"] = {"dates": list(daily.index), "cum_net": [round(x) for x in equity]}
    return out
