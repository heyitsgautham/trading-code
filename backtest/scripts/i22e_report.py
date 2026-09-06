#!/usr/bin/env python3.11
"""I22-e IS aggregation (PREREG-I22.md §4e gates, locked 2026-08-24).

Single locked cell: stock-options expiry-day CE momentum thr=0.03 rv=2.0
sl=0.25/tp=0.75 sqoff 15:15, universe = ALL dhan_options_1m/MONTH symbols.
Rows: cell | liquid50 diagnostic (non-gating) | seed-7 null.

Every inference number is DAY-CLUSTERED: trading-day block bootstrap,
seed 7, B=2000 — resample entry-DAYS with replacement, pooled per-trade
mean of net_bps; SE = sd(boot means); t = mean/SE; CI95 = percentiles.
Haircut views subtract a flat bps-of-premium RT from every trade
(net mean in Rs/lot + clustered t reported per view).
Gates (§4e, all must hold): n>=100; day-clustered t>=3.0; PF>=1.10;
>=2/3 IS years positive; beats seed-7 null by >= null's clustered SE;
bootstrap 95% CI low > 0; net mean > 0 at -100bps (BINDING).
"""
import glob
import json
import os

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
RUNS = os.path.join(HERE, "..", "results", "runs")
IS_YEARS = [2022, 2023, 2024]
B, SEED = 2000, 7
HAIRCUTS = [25.0, 50.0, 100.0, 150.0]


def load(name):
    ds = sorted(glob.glob(os.path.join(RUNS, f"{name}_*")))
    if not ds:
        return pd.DataFrame()
    tf = os.path.join(ds[-1], "trades.csv.gz")
    return pd.read_csv(tf, parse_dates=["entry_time"]) if os.path.exists(tf) \
        else pd.DataFrame()


def cluster_boot(tr, stat="bps"):
    """Trading-day block bootstrap (seed 7, B=2000): pooled per-trade mean."""
    x = tr["net_bps"].to_numpy() if stat == "bps" else tr["net"].to_numpy()
    days = tr["entry_time"].dt.normalize().to_numpy()
    ud, inv = np.unique(days, return_inverse=True)
    sums = np.bincount(inv, weights=x)
    cnts = np.bincount(inv).astype(float)
    rng = np.random.default_rng(SEED)
    idx = rng.integers(0, len(ud), size=(B, len(ud)))
    bs = sums[idx].sum(axis=1)
    bc = cnts[idx].sum(axis=1)
    ok = bc > 0
    return bs[ok] / bc[ok]


def stats(tr):
    if tr.empty:
        return None
    bps = tr["net_bps"].to_numpy()
    mu = float(bps.mean())
    boot = cluster_boot(tr)
    se = float(boot.std(ddof=1))
    yr = tr.assign(y=tr.entry_time.dt.year).groupby("y")["net"].mean()
    mix = tr.exit_reason.value_counts(normalize=True)
    out = dict(
        n=len(bps),
        rs=float(tr["net"].mean()),
        mu=mu, t_cl=mu / se if se > 0 else np.nan,
        ci=(float(np.percentile(boot, 2.5)), float(np.percentile(boot, 97.5))),
        pf=float(tr.loc[tr.net > 0, "net"].sum()
                 / max(1e-9, -tr.loc[tr.net <= 0, "net"].sum())),
        wr=100 * float((tr.net > 0).mean()),
        yrs="".join("+" if yr.get(y, 0) > 0 else ("-" if yr.get(y, 0) < 0 else "0")
                    for y in IS_YEARS),
        mix="/".join(f"{mix.get(k, 0)*100:.0f}" for k in ("stop", "target", "squareoff")),
        se_cl=se,
    )
    for bp in HAIRCUTS:
        h = tr.copy()
        h["net_bps"] = bps - bp
        h["net"] = tr["net"] - bp / 1e4 * tr.entry_px * tr.qty
        hb = cluster_boot(h)
        hm = float(h["net_bps"].mean())
        out[f"h{int(bp)}"] = dict(rs=float(h["net"].mean()), mu=hm,
                                  t=hm / hb.std(ddof=1) if hb.std(ddof=1) > 0 else np.nan)
    return out


def fmt(s):
    if s is None:
        return f"{'0':>5} {'-':>8} {'-':>6} {'-':>5} {'-':>5} {'-':>9} {'-':>9} {'-':>13}"
    return (f"{s['n']:>5} {s['rs']:>8.0f} {s['t_cl']:>6.2f} {s['pf']:>5.2f} "
            f"{s['wr']:>5.1f} {s['mix']:>9} {s['yrs']:>9} "
            f"[{s['ci'][0]:>6.0f},{s['ci'][1]:>6.0f}]")


def gates(cell, null):
    if cell is None:
        return ["NO TRADES"], False
    checks = [
        ("n>=100", cell["n"] >= 100),
        ("day-clustered t>=3.0", cell["t_cl"] >= 3.0),
        ("PF>=1.10", cell["pf"] >= 1.10),
        (">=2/3 IS yrs+", cell["yrs"].count("+") >= 2),
    ]
    if null is None or null["n"] == 0:
        checks.append(("null-delta", False))
    else:
        checks.append((f"beats null by >= null clustered SE "
                       f"(d={cell['mu'] - null['mu']:+.0f} vs SE={null['se_cl']:.0f})",
                       (cell["mu"] - null["mu"]) >= null["se_cl"]))
    checks.append((f"CI95 low>0 ({cell['ci'][0]:.0f})", cell["ci"][0] > 0))
    checks.append((f"net mean>0 @-100bp ({cell['h100']['mu']:+.0f}bps/"
                   f"{cell['h100']['rs']:+.0f}Rs)", cell["h100"]["mu"] > 0))
    passed = all(ok for _, ok in checks)
    return checks, passed


def main():
    cell = stats(load("i22e_allexp_ce"))
    liq = stats(load("i22e_liq50_ce"))
    null = stats(load("i22e_null"))

    print(f"{'row':<14} {'n':>5} {'netRs':>8} {'tCl':>6} {'PF':>5} {'WR%':>5} "
          f"{'S/T/EOD%':>9} {'22/23/24':>9} {'CI95':>14}")
    print("-" * 92)
    print(f"{'CELL':<14} {fmt(cell)}")
    print(f"{'liq50-diag':<14} {fmt(liq)}")
    print(f"{'NULL':<14} {fmt(null)}")
    print("-" * 92)
    for lbl, s in (("CELL", cell), ("liq50", liq), ("NULL", null)):
        if s is None:
            continue
        hs = "  ".join(f"-{int(bp):>3}:{s[f'h{int(bp)}']['mu']:>+7.0f}b/"
                       f"t{s[f'h{int(bp)}']['t']:>5.2f}/{s[f'h{int(bp)}']['rs']:>+7.0f}r"
                       for bp in HAIRCUTS)
        print(f"{lbl:<5} haircuts(RT bps -> net mean/t-cl/Rs-lot): {hs}")
    if null:
        print(f"\nnull clustered SE = {null['se_cl']:.1f} bps  "
              f"(null mu={null['mu']:+.0f} bps, Rs/lot {null['rs']:+.0f}, n={null['n']})")
    checks, passed = gates(cell, null)
    print("\nGATE CHECKLIST (PREREG-I22 §4e):")
    for lbl, ok in checks:
        print(f"  [{'PASS' if ok else 'FAIL'}] {lbl}")
    print("\nVERDICT:", "ALL GATES PASS -> single OOS read earned"
          if passed else "GATE(S) FAILED -> NO READ EARNED")


if __name__ == "__main__":
    main()
