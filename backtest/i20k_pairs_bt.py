#!/usr/bin/env python3
"""I20-k: market-neutral pairs reversion on structurally-linked NSE majors.

Motivation: every directional family this session reduced to universe beta.
Pairs books are dollar-neutral by construction -> beta-null-immune.

PRE-COMMITTED structural pairs (hand-written sector map, no data snooping):
bank priv/pub, IT, PSU banks, autos, energy, steel, metals, cement,
pharma, two-wheelers, FMCG-ish, defence/engg. All pairs within a cluster
traded symmetrically when |z|>=Z_IN; exit |z|<=Z_OUT or TIME_STOP sessions.

Signal on daily CLOSES (CA-adjusted): log(spread) z-score vs rolling 60d
(mean/std, min_periods 40). Entry NEXT session OPEN both legs (futures),
Rs 50k notional/leg. Costs futures_rt per leg + 3bp/side slip.
Grid: Z_IN {1.75, 2.0, 2.25} x TIME_STOP {10, 15}. Exit threshold 0.5*z.
IS LOCKOUT: entries >= 2025-01-01 skipped.
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from engine.costs import ROUTES
from engine.data import RESULTS_DIR, load_1m
from i20g2_inference import block_boot

FUTURES_RT = ROUTES["futures"]["fn"]
LEG_NOTIONAL = 50_000
SLIP = 0.0003
OOS_START = pd.Timestamp("2025-01-01")
ROLL = 60
Z_OUT = 0.5
GRID = [(1.75, 10), (1.75, 15), (2.0, 10), (2.0, 15), (2.25, 10), (2.25, 15)]

CLUSTERS = [
    ["HDFCBANK", "ICICIBANK", "KOTAKBANK", "AXISBANK", "INDUSINDBK"],
    ["TCS", "INFY", "HCLTECH", "WIPRO", "TECHM", "LTIM", "PERSISTENT"],
    ["SBIN", "PNB", "BANKBARODA", "CANBK", "UNIONBANK"],
    ["MARUTI", "TATAMOTORS", "M&M"],
    ["RELIANCE", "ONGC", "BPCL", "IOC", "GAIL"],
    ["TATASTEEL", "JINDALSTEL", "SAIL"],
    ["HINDALCO", "VEDL", "NATIONALUM", "HINDZINC"],
    ["ULTRACEMCO", "AMBUJACEM", "SHREECEM", "ACC", "DLF"],
    ["SUNPHARMA", "DRREDDY", "CIPLA", "DIVISLAB", "LUPIN", "AUROPHARMA"],
    ["BAJAJ-AUTO", "HEROMOTOCO", "TVSMOTOR", "EICHERMOT"],
    ["HINDUNILVR", "ITC", "DABUR", "GODREJCP", "MARICO"],
    ["BEL", "HAL", "MAZDOCK", "COCHINSHIP", "BDL"],
    ["TITAN", "KALYANKJIL", "PCJEWELLER"],
    ["ADANIENT", "ADANIPORTS", "ADANIPOWER", "ADANIENSOL"],
]


def daily_close(sym):
    try:
        raw = load_1m(sym, ca_adjust=True, muhurat_filter=True, cache=True)
    except Exception:
        return None
    d = raw.groupby(raw["datetime"].dt.normalize()) \
        .agg(open=("open", "first"), close=("close", "last"))
    return d if len(d) > ROLL + 40 else None


def main():
    # load calendars/closes
    px = {}
    for cl in CLUSTERS:
        for s in cl:
            if s not in px:
                d = daily_close(s)
                if d is not None:
                    px[s] = d
    trades = []
    seen_pairs = set()
    for cl in CLUSTERS:
        names = [s for s in cl if s in px]
        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                a, b = names[i], names[j]
                key = tuple(sorted((a, b)))
                if key in seen_pairs:
                    continue
                seen_pairs.add(key)
                da, db = px[a], px[b]
                idx = da.index.intersection(db.index)
                la, lb = np.log(da.loc[idx, "close"]), np.log(db.loc[idx,
                                                                     "close"])
                sprd = (la - lb).reset_index(drop=True)
                dates = pd.Series(idx).reset_index(drop=True)
                opens_a = da.loc[idx, "open"].reset_index(drop=True)
                opens_b = db.loc[idx, "open"].reset_index(drop=True)
                mu = sprd.rolling(ROLL, min_periods=40).mean()
                sd = sprd.rolling(ROLL, min_periods=40).std()
                z = (sprd - mu) / sd
                busy_until = -1
                for k in range(len(idx) - 1):
                    if k <= busy_until or not np.isfinite(z.iloc[k]):
                        continue
                    zk = z.iloc[k]
                    if abs(zk) < min(GRID)[0]:
                        continue
                    e_k = k + 1                      # enter next session open
                    if e_k >= len(idx):
                        continue
                    e_dt = dates.iloc[e_k]
                    if e_dt >= OOS_START:
                        continue
                    for Z_IN, TS in GRID:
                        if abs(zk) < Z_IN:
                            continue
                        # direction: spread too high (a rich) -> short a long b
                        sgn = -np.sign(zk)
                        x_k = None
                        why = None
                        for m_ in range(e_k, min(e_k + TS, len(idx))):
                            if abs(z.iloc[m_]) <= Z_OUT:
                                x_k, why = m_, "zexit"
                                break
                        if x_k is None:
                            m_ = min(e_k + TS, len(idx)) - 1
                            x_k, why = m_, "time"
                        if x_k <= e_k:
                            continue
                        def leg_fill(o_in, o_out):
                            q = int(LEG_NOTIONAL // o_in)
                            if q <= 0:
                                return None
                            return q
                        qa = leg_fill(opens_a.iloc[e_k], opens_a.iloc[x_k])
                        qb = leg_fill(opens_b.iloc[e_k], opens_b.iloc[x_k])
                        if not qa or not qb:
                            continue
                        ea = opens_a.iloc[e_k] * (1 + SLIP)
                        xa = opens_a.iloc[x_k] * (1 - SLIP)
                        eb = opens_b.iloc[e_k] * (1 + SLIP)
                        xb = opens_b.iloc[x_k] * (1 - SLIP)
                        # long leg = sgn on a, -sgn on b
                        pnl_a = sgn * qa * (xa - ea)
                        pnl_b = -sgn * qb * (xb - eb)
                        bv = qa * ea + qb * eb
                        sv = sgn * qa * xa + (-sgn) * qb * xb
                        cost = FUTURES_RT(qa * ea, qa * xa) + \
                            FUTURES_RT(qb * xb, qb * eb)
                        gross = pnl_a + pnl_b
                        net = gross - cost
                        trades.append({
                            "arm": f"z{Z_IN}_ts{TS}", "pair": f"{a}/{b}",
                            "symbol": a, "entry_date": str(e_dt.date()),
                            "year": int(pd.Timestamp(e_dt).year),
                            "net_bps": round(float(1e4 * net / bv), 2),
                            "why": why})
                        busy_until = max(busy_until, x_k)
    tr = pd.DataFrame(trades)
    tr.to_json(RESULTS_DIR / "i20k_pairs_is_trades.json.gz",
               orient="records", compression="gzip")

    def boot_ci(x, n=2000, seed=13):
        rng = np.random.default_rng(seed)
        m = rng.choice(x, size=(n, len(x)), replace=True).mean(axis=1)
        return (round(float(np.percentile(m, 2.5)), 1),
                round(float(np.percentile(m, 97.5)), 1))

    rows, blocks = [], {}
    for arm, gdf in tr.groupby("arm"):
        bps = gdf["net_bps"].to_numpy()
        se = bps.std(ddof=1) / np.sqrt(len(bps))
        losses = bps[bps <= 0].sum()
        pf = bps[bps > 0].sum() / abs(losses) if losses else float("inf")
        vbd = gdf.groupby(gdf["entry_date"])["net_bps"].mean()
        day_t = float(vbd.mean() / vbd.std(ddof=1) * np.sqrt(len(vbd)))
        by = {int(y): round(float(v["net_bps"].mean()), 1)
              for y, v in gdf.groupby("year")}
        blocks[arm] = {"n": int(len(bps)),
                       "mean": round(float(bps.mean()), 1),
                       "t": round(float(bps.mean() / se), 2),
                       "day_t": round(day_t, 2),
                       "wr": round(float((bps > 0).mean()), 3),
                       "pf": round(float(pf), 2),
                       "by_year": by,
                       "day_blk_ci": list(block_boot(vbd.to_dict())),
                       "why_share": {k: round(float(v), 3) for k, v in
                                     gdf["why"].value_counts(normalize=True)
                                     .items()}}
        m_ = blocks[arm]
        rows.append(f"| {arm} | {m_['n']} | {m_['mean']} | {m_['t']} | "
                    f"{m_['day_t']} | {m_['wr']} | {m_['pf']} | "
                    f"{by.get(2022,'-')} | {by.get(2023,'-')} | "
                    f"{by.get(2024,'-')} | {m_['day_blk_ci'][0]},"
                    f"{m_['day_blk_ci'][1]} | {m_['why_share']} |")
    md = ("# I20-k pairs-reversion IS sweep (market-neutral)\n\n"
          "| arm | n | mean | t | dayT | WR | PF | 2022 | 2023 | 2024 | "
          "blkCI | exits |\n|---|---|---|---|---|---|---|---|---|---|---|---|\n"
          + "\n".join(rows))
    (RESULTS_DIR / "i20k_pairs_is.md").write_text(md)
    (RESULTS_DIR / "i20k_pairs_is.json").write_text(json.dumps(blocks,
                                                                indent=1))
    print(md[:3000])


if __name__ == "__main__":
    main()
