"""I21-b contract-level check: expiry-week trade priced on REAL futures closes.

For each (sym, expiry E, H) event from the i21b grid, price the round trip on:
  - near series  (rk=1, the expiring contract; entry before/at E-1 close,
    exit after E -> NOT executable without a roll; reported as mechanism truth)
  - next series  (rk=2, the contract you would actually hold; NO roll needed)
and compare against the cash-proxy sweep already committed.

Guards: skip windows where a corporate action falls in [E-3, E+2]
(ca_factors.csv); require entry-day volume > 0 lots on the priced series;
require both entry and exit dates present for that series.
Costs: engine.costs.futures_rt statutory + PIT-tiered slip (house tiers).
IS-only: rows filtered to entry_time < OOS_START before any stat.
"""
import json, sys, time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import numpy as np
import pandas as pd

import i6_costs as ic
import i21_bt as ib
import i21b_expiry_bt as xb

HERE = Path(__file__).resolve().parent
OUT = HERE / "results" / "i21b_contract_is.json"

ENTRIES = ("oE", "cm1")
HOLDS = {"oE": (0, 1, 2), "cm1": (1, 2, 3)}
SLICES = {"t25": 25, "t50": 50, "t100": 100, "all": 160}


def main():
    t0 = time.time()
    fut = pd.read_parquet(HERE / "data" / "cache_i21b_near_fut.parquet")
    fut["date"] = pd.to_datetime(fut["date"])
    ca = pd.read_csv(HERE / "data" / "ca_factors.csv", parse_dates=["date"])
    ca_days = ca.groupby("symbol")["date"].apply(lambda s: set(s)).to_dict()

    df = ib.load_dailies()
    pit = ic.pit_ranks()
    events = xb.build_events(df, pit)          # sig_date per entry kind

    # per-sym date->row lookups for both series
    idx = {rk: g.set_index(["sym", "date"]) for rk, g in fut.groupby("rk")}

    out_rows = []
    n_skip_ca = n_skip_vol = n_skip_px = 0
    # --- config-by-config with day arithmetic on the daily calendar ---
    cal_days = sorted(set(df["date"]))
    didx = {d: i for i, d in enumerate(cal_days)}
    yr_of = lambda d: str(d.year)

    for key, ev in events.items():
        sl = key.split("_")[1]
        cap = SLICES[sl]
        entry_kind = key.rsplit("_", 1)[1]
        for H in HOLDS[entry_kind]:
            for r in ev.itertuples(index=False):
                sym, sd_ = r.sym, pd.Timestamp(r.sig_date)
                if entry_kind == "cm1":
                    iE = didx[sd_] + 1                     # sd_ = E-1
                    if iE >= len(cal_days):
                        continue
                    E = cal_days[iE]
                else:
                    E = sd_
                    iE = didx[E]
                if didx[E] + H >= len(cal_days):
                    continue
                xday = cal_days[didx[E] + H]
                d_in = sd_ if entry_kind == "cm1" else E   # actual entry day
                yr = yr_of(E)
                if pit.get(yr, {}).get(sym, 9999) > cap:
                    continue
                bad_ca = False
                for dd in ca_days.get(sym, ()):            # CA guard window
                    if d_in - pd.Timedelta(days=4) <= dd <= xday + pd.Timedelta(days=1):
                        bad_ca = True
                        break
                if bad_ca:
                    n_skip_ca += 1
                    continue
                rec = {"sym": sym, "entry_time": str(d_in.date()),
                       "exit_time": str(xday.date()), "H": H}
                ok = True
                for tag, rk in (("near", 1), ("next", 2)):
                    try:
                        pe = idx[rk].loc[(sym, d_in), "fut_close"]
                        vx = idx[rk].loc[(sym, d_in), "vol_lots"]
                        px = idx[rk].loc[(sym, xday), "fut_close"]
                    except KeyError:
                        ok = False
                        break
                    if pd.isna(pe) or pd.isna(px) or pe <= 0 or px <= 0:
                        ok = False
                        break
                    if tag == "next" and (pd.isna(vx) or vx <= 0):
                        n_skip_vol += 1
                        ok = False
                        break
                    rec[f"e_{tag}"], rec[f"x_{tag}"] = float(pe), float(px)
                if not ok:
                    n_skip_px += 1
                    continue
                out_rows.append(rec)

    trades = pd.DataFrame(out_rows)
    print(f"[i21b-c] events={len(trades)} skipped: ca={n_skip_ca} "
          f"vol={n_skip_vol} px={n_skip_px} ({time.time()-t0:.0f}s)")

    pit_r = ic.pit_ranks()
    result = {}
    for tag in ("near", "next"):
        rows = []
        for r in trades.itertuples(index=False):
            e, x = getattr(r, f"e_{tag}"), getattr(r, f"x_{tag}")
            qty = ib.NOTIONAL / e
            gross0 = (x - e) / e * 1e4
            bv, sv = e * qty, x * qty
            net = ((x - e) * qty - ib.FUT(bv, sv)) / ib.NOTIONAL * 1e4
            yr = r.entry_time[:4]
            rank = pit_r.get(yr, {}).get(r.sym, 9999)
            slip = dict(ic.TIERS)
            bp = next(v for lim, v in ic.TIERS if rank <= lim)
            rows.append(dict(sym=r.sym, entry_time=r.entry_time, H=r.H,
                             gross0_bps=round(gross0, 2),
                             net_bps=round(net - 2 * bp, 2)))
        tdf = pd.DataFrame(rows)
        isdf = tdf[tdf["entry_time"] < ib.OOS_START]
        blk = {}
        for H, gH in isdf.groupby("H"):
            by_m = gH.groupby(gH["entry_time"].str[:7])["net_bps"]
            m = by_m.mean().values
            mc_t = float(m.mean() / (m.std(ddof=1) / np.sqrt(len(m)))) \
                if len(m) > 2 and m.std(ddof=1) > 0 else 0.0
            yrs = gH.groupby(gH["entry_time"].str[:4])["net_bps"].mean()
            blk[int(H)] = dict(
                n=len(gH), net=round(float(gH['net_bps'].mean()), 2),
                gross0=round(float(gH['gross0_bps'].mean()), 2),
                month_cluster_t=round(mc_t, 2), n_months=len(m),
                years={y: round(float(v), 1) for y, v in yrs.items()})
        result[tag] = blk
        print(f"\n== {tag} series (IS only, net of statutory+tiers) ==")
        for H, b in sorted(blk.items()):
            print(f"  H={H}: n={b['n']} net={b['net']:+.1f} gross0={b['gross0']:+.1f}"
                  f" mcT={b['month_cluster_t']:+.2f} years={b['years']}")

    with open(OUT, "w") as f:
        json.dump(result, f, indent=1)
    print(f"\nwrote {OUT}")


if __name__ == "__main__":
    main()
