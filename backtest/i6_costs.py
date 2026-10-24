"""Point-in-time universe + evidence-based, liquidity-tiered slippage.

Two corrections to how this repo has been costing wide-universe backtests:

1. UNIVERSE LOOKAHEAD. `results/liquid_universe.json` is a FULL-PERIOD
   liquidity ranking. Using it to decide what was tradeable in 2022 leaks the
   future: recent IPOs (SWIGGY, HYUNDAI, VMM, WAAREEENER) get credited with
   liquidity they only earned later, and top-50/100 membership differs from a
   point-in-time screen by 15-25% every year. Default here is PIT: a symbol is
   in the year's universe only by its PRIOR calendar year's traded value.

2. FLAT SLIPPAGE. The engine takes one --slip-bp for a whole run. Measured
   participation rates (order value / median 1-minute traded value in the
   10:00-14:30 entry window, Rs20L order) say a rank-120 name is ~4x harder to
   fill than a rank-10 name. TIERS below is that measurement, floored at half
   the Rs0.05 NSE tick (the IDEA problem, RESEARCH-LOG s10).

Prices in a dump already carry the run's slippage (smc_bt.simulate:
entry = raw*(1+dir*slip), exit = raw*(1-dir*slip)), so it is backed out and
re-applied. Costs are recomputed downstream at real size by i6_alloc.

    python i6_costs.py --src results/i6_events_all210_slip3.json.gz \
        --max-rank 150 --out results/i6_pit150_trades.json.gz
"""
import argparse
import gzip
import json
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
NOTIONAL = 100_000
TICK = 0.05
MIN_DAYS = 40          # 2021 is H2-only (max 60 sessions), so the floor must clear that
# Rank upper bound -> per-side slippage bps, FUTURES route.
# Derived in two steps:
#   1. Cash-market estimate from measured participation (order value / median 1m
#      traded value in the 10:00-14:30 entry window, Rs20L order), cross-checked
#      against a square-root impact law on daily turnover. Gives 5/8/9/12/16/20.
#   2. Corrected for the fact that the strategy trades stock FUTURES, whose
#      measured turnover is 1.44-1.93x cash (and the ratio RISES with rank --
#      see results/fut_turnover_oos_cr.json, from NSE bhavcopy x lot size).
#      Under sqrt-impact that divides the estimate by sqrt(fut/cash).
# TIERS_CASH is kept so the pessimistic case stays one flag away.
TIERS = [(25, 4.0), (50, 6.0), (75, 7.0), (100, 9.0), (150, 11.0), (10**9, 14.0)]
TIERS_CASH = [(25, 5.0), (50, 8.0), (75, 9.0), (100, 12.0), (150, 16.0), (10**9, 20.0)]


def static_ranks():
    syms = json.loads((RESULTS / "liquid_universe.json").read_text())
    return {"*": {s: i for i, s in enumerate(syms)}}


def pit_ranks(min_days=MIN_DAYS):
    """{year: {sym: rank}} ranked by the PRIOR year's median daily traded value."""
    liq = json.loads((RESULTS / "liquidity_by_year.json").read_text())
    out = {}
    for prev in sorted({y for v in liq.values() for y in v}):
        elig = [(v[prev]["adv_cr"], s) for s, v in liq.items()
                if prev in v and v[prev]["ndays"] >= min_days]
        out[str(int(prev) + 1)] = {s: i for i, (_, s)
                                   in enumerate(sorted(elig, reverse=True))}
    return out


def _month_add(ym, delta):
    """'YYYY-MM' shifted by `delta` months (may be negative)."""
    y, m = int(ym[:4]), int(ym[5:7])
    idx = y * 12 + (m - 1) + delta
    return f"{idx // 12:04d}-{idx % 12 + 1:02d}"


def rolling_ranks(window_months=12, min_days=100, lag_months=1):
    """{"YYYY-MM": {sym: rank}} ranked by median adv_cr over the
    `window_months` months ending `lag_months` before that month.

    A trade entering 2023-04 with lag 1 / window 12 ranks on 2022-04..2023-03
    -- i.e. the window never includes the target month itself, so there is
    no same-month lookahead. Requires >= min_days total sessions summed over
    whichever window months actually have data (months with no data simply
    don't contribute, same convention as liquidity_by_month.json).
    """
    liq = json.loads((RESULTS / "liquidity_by_month.json").read_text())
    all_months = sorted({m for v in liq.values() for m in v})
    out = {}
    for target in all_months:
        end = _month_add(target, -lag_months)
        win = [_month_add(end, -(window_months - 1) + i) for i in range(window_months)]
        elig = []
        for s, v in liq.items():
            days = sum(v[m]["ndays"] for m in win if m in v)
            if days < min_days:
                continue
            advs = [v[m]["adv_cr"] for m in win if m in v]
            elig.append((statistics.median(advs), s))
        out[target] = {s: i for i, (_, s) in enumerate(sorted(elig, reverse=True))}
    return out


def slip_bps(rank, price, tiers=TIERS):
    """Per-side slippage: liquidity tier, floored at a half-tick."""
    tier = next(bps for hi, bps in tiers if rank < hi)
    return max(tier, (TICK / 2) / price * 1e4)


def reprice(trades, ranks, base_bp=3.0, max_rank=None, tiers=TIERS):
    out, dropped = [], 0
    for t in trades:
        et = t["entry_time"]
        # accepts a year key (pit), a "YYYY-MM" key (rolling), or "*" (static)
        rk = ranks.get(et[:7], ranks.get(et[:4], ranks.get("*", {})))
        r = rk.get(t["sym"])
        if r is None or (max_rank is not None and r >= max_rank):
            dropped += 1
            continue
        d, b = t["dir"], base_bp * 1e-4
        raw_in, raw_out = t["entry"] / (1 + d * b), t["exit"] / (1 - d * b)
        bps = slip_bps(r, raw_in, tiers)
        s = bps * 1e-4
        t = dict(t, entry=raw_in * (1 + d * s), exit=raw_out * (1 - d * s))
        qty = NOTIONAL / t["entry"]
        t["gross"] = d * (t["exit"] - t["entry"]) * qty
        t["net"] = t["gross"] - t["costs"]
        t["net_bps"] = t["net"] / NOTIONAL * 1e4
        t["rank"], t["slip_bp"] = r, round(bps, 2)
        out.append(t)
    return out, dropped


def _demo():
    ranks = {"*": {"A": 0, "B": 120}}
    base = dict(dir=1, costs=10.0, entry=1000 * 1.0003, exit=1010 / 1.0003,
                entry_time="2025-01-02 10:00:00")
    a, _ = reprice([dict(base, sym="A")], ranks)
    b, _ = reprice([dict(base, sym="B")], ranks)
    a, b = a[0], b[0]
    assert b["entry"] > a["entry"] and b["exit"] < a["exit"]     # thinner name, worse fills
    gap = 2 * (slip_bps(120, 1000.0) - slip_bps(0, 1000.0))   # both legs, both trades
    assert abs((a["net_bps"] - b["net_bps"]) - gap) < 0.5, (a["net_bps"], b["net_bps"], gap)
    assert abs(slip_bps(0, 8.0) - 31.25) < 1e-9                  # penny tick floor bites
    assert slip_bps(0, 1000.0) == 4.0 and slip_bps(120, 1000.0) == 11.0
    assert slip_bps(120, 1000.0, TIERS_CASH) == 16.0
    kept, drop = reprice([dict(base, sym="B")], ranks, max_rank=100)
    assert kept == [] and drop == 1
    # PIT ranking must key off the PRIOR year, and must exclude a thin prior year
    liq = {"X": {"2024": {"adv_cr": 9.0, "ndays": 240}},
           "Y": {"2024": {"adv_cr": 5.0, "ndays": 240}},
           "Z": {"2024": {"adv_cr": 99.0, "ndays": 5}}}
    import unittest.mock as m
    with m.patch.object(Path, "read_text", lambda self: json.dumps(liq)):
        r = pit_ranks()
    assert r["2025"] == {"X": 0, "Y": 1}, r["2025"]              # Z excluded: too few days

    # reprice() must also accept a "YYYY-MM" (rolling) key, without breaking
    # the year-keyed (pit) or "*"-keyed (static) paths exercised above
    ranks_month = {"2025-06": {"A": 0, "B": 120}}
    base_m = dict(base, entry_time="2025-06-15 10:00:00")
    am, _ = reprice([dict(base_m, sym="A")], ranks_month)
    bm, _ = reprice([dict(base_m, sym="B")], ranks_month)
    assert am[0]["rank"] == 0 and bm[0]["rank"] == 120

    # rolling_ranks must NEVER use month M's own data: a symbol that is
    # illiquid across the whole trailing window but suddenly huge in M itself
    # must rank BELOW a symbol that is merely steadily liquid in the window.
    liq_m = {
        "FAT":  {"2024-11": {"adv_cr": 50.0, "ndays": 20}, "2024-12": {"adv_cr": 0.01, "ndays": 20}},
        "THIN": {"2024-11": {"adv_cr": 0.5, "ndays": 20}, "2024-12": {"adv_cr": 99999.0, "ndays": 20}},
    }
    with m.patch.object(Path, "read_text", lambda self: json.dumps(liq_m)):
        rr = rolling_ranks(window_months=1, min_days=1, lag_months=1)
    assert rr["2024-12"] == {"FAT": 0, "THIN": 1}, rr["2024-12"]  # THIN's 99999 in M is unused
    print("i6_costs self-check OK")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--src"); p.add_argument("--arm", default="baseline")
    p.add_argument("--base-bp", type=float, default=3.0)
    p.add_argument("--max-rank", type=int, default=150)
    p.add_argument("--universe-mode", default="pit", choices=["pit", "static", "rolling"])
    p.add_argument("--window-months", type=int, default=12,
                   help="rolling mode: trailing window width, in months")
    p.add_argument("--roll-min-days", type=int, default=100,
                   help="rolling mode: minimum sessions summed over the window")
    p.add_argument("--lag-months", type=int, default=1,
                   help="rolling mode: months of lag between window end and target month")
    p.add_argument("--tiers", default="",
                   help="rank:bps,... or 'cash' for the pessimistic cash-derived schedule")
    p.add_argument("--out"); p.add_argument("--demo", action="store_true")
    a = p.parse_args()
    if a.demo or not a.src:
        _demo(); raise SystemExit
    tiers = TIERS if not a.tiers else TIERS_CASH if a.tiers == "cash" else [
        (10**9 if k == "inf" else int(k), float(v))
        for k, v in (x.split(":") for x in a.tiers.split(","))]
    ranks = (pit_ranks() if a.universe_mode == "pit" else
             static_ranks() if a.universe_mode == "static" else
             rolling_ranks(a.window_months, a.roll_min_days, a.lag_months))
    src = Path(a.src) if Path(a.src).is_absolute() else ROOT / a.src
    tr, drop = reprice(json.load(gzip.open(src, "rt"))[a.arm], ranks,
                       a.base_bp, a.max_rank, tiers)
    out = Path(a.out) if Path(a.out).is_absolute() else ROOT / a.out
    with gzip.open(out, "wt") as f:
        json.dump({"baseline": tr}, f)
    print(f"{len(tr)} kept, {drop} dropped ({a.universe_mode} top-{a.max_rank}) -> {out}")
