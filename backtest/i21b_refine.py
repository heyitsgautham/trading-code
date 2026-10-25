"""I21-b refinement: next-series contract pricing, per-config IS stats +
random-window null. Writes results/i21b_next_trades.parquet and prints the
locked-candidate table."""
import collections
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import numpy as np
import pandas as pd

import i6_costs as ic
import i21_bt as ib
import i21b_expiry_bt as xb

HERE = Path(__file__).resolve().parent
TIERS = ic.TIERS


def slip_bp(rank):
    for lim, v in TIERS:
        if rank <= lim:
            return v
    return TIERS[-1][1]


def mc_t(sub):
    by_m = sub.groupby(sub["entry_time"].str[:7])["net_bps"].mean().values
    return float(np.mean(by_m) / (np.std(by_m, ddof=1) / np.sqrt(len(by_m)))) \
        if len(by_m) > 2 and np.std(by_m, ddof=1) > 0 else 0.0


def main():
    t0 = time.time()
    fut = pd.read_parquet(HERE / "data" / "cache_i21b_near_fut.parquet")
    fut["date"] = pd.to_datetime(fut["date"])
    ca = pd.read_csv(HERE / "data" / "ca_factors.csv", parse_dates=["date"])
    ca_days = ca.groupby("symbol")["date"].apply(lambda s: set(s)).to_dict()
    df = ib.load_dailies()
    pit = ic.pit_ranks()
    events = xb.build_events(df, pit)
    idx2 = fut[fut["rk"] == 2].set_index(["sym", "date"])
    cal_days = sorted(set(df["date"]))
    didx = {d: i for i, d in enumerate(cal_days)}
    mon_days = collections.defaultdict(list)
    for d in cal_days:
        mon_days[(d.year, d.month)].append(d)

    SL = {"t25": 25, "t50": 50, "t100": 100, "all": 160}
    rows = []
    rng = np.random.default_rng(7)
    for key, ev in events.items():
        sl = key.split("_")[1]
        cap = SL[sl]
        ek = key.rsplit("_", 1)[1]
        holds = (1, 2, 3) if ek == "cm1" else (1, 2)
        for r in ev.itertuples(index=False):
            sym, sd_ = r.sym, pd.Timestamp(r.sig_date)
            if ek == "cm1":
                iE = didx[sd_] + 1
                if iE >= len(cal_days):
                    continue
                E = cal_days[iE]
            else:
                E = sd_
                iE = didx[E]
            yr = str(E.year)
            rank = pit.get(yr, {}).get(sym, 9999)
            if rank > cap:
                continue
            d_in = cal_days[iE - 1] if ek == "cm1" else E
            # ---- real trade ----
            for H in holds:
                if iE + H >= len(cal_days):
                    continue
                xday = cal_days[iE + H]
                bad = False
                for dd in ca_days.get(sym, ()):
                    if d_in - pd.Timedelta(4, unit="D") <= dd <= xday + pd.Timedelta(1, unit="D"):
                        bad = True
                        break
                if bad:
                    continue
                try:
                    pe = float(idx2.loc[(sym, d_in), "fut_close"])
                    px = float(idx2.loc[(sym, xday), "fut_close"])
                    v = float(idx2.loc[(sym, d_in), "vol_lots"])
                except KeyError:
                    continue
                if pe <= 0 or px <= 0 or pd.isna(pe) or pd.isna(px) or v <= 0:
                    continue
                stat = ib.FUT(pe * ib.NOTIONAL / pe,
                              px * ib.NOTIONAL / pe) / ib.NOTIONAL * 1e4
                net = (px - pe) / pe * 1e4 - 2 * slip_bp(rank) - stat
                rows.append(dict(kind="real", sym=sym, ek=ek, sl=sl, H=H,
                                 entry_time=str(d_in.date()),
                                 net_bps=round(net, 2)))
            # ---- random-window null (same sym/H count, non-expiry window) ----
            mdays = [d for d in mon_days[(E.year, E.month)]]
            for H in holds:
                if len(mdays) <= H + 1 or iE + H >= len(cal_days):
                    continue
                for _ in range(4):                     # attempts
                    j = int(rng.integers(1, len(mdays) - H))
                    nd, nx = mdays[j], mdays[j + H]
                    if abs(didx[nd] - iE) <= 2 or abs(didx[nx] - iE) <= 2:
                        continue                       # keep clear of expiry
                    try:
                        pe = float(idx2.loc[(sym, nd), "fut_close"])
                        px = float(idx2.loc[(sym, nx), "fut_close"])
                        v = float(idx2.loc[(sym, nd), "vol_lots"])
                    except KeyError:
                        break
                    if pe <= 0 or px <= 0 or pd.isna(pe) or pd.isna(px) or v <= 0:
                        break
                    stat = ib.FUT(pe * ib.NOTIONAL / pe,
                                  px * ib.NOTIONAL / pe) / ib.NOTIONAL * 1e4
                    net = (px - pe) / pe * 1e4 - 2 * slip_bp(rank) - stat
                    rows.append(dict(kind="rndw", sym=sym, ek=ek, sl=sl, H=H,
                                     entry_time=str(nd.date()),
                                     net_bps=round(net, 2)))
                    break

    tdf = pd.DataFrame(rows)
    tdf.to_parquet(HERE / "results" / "i21b_next_trades.parquet", index=False)
    print(f"rows={len(tdf)} ({time.time()-t0:.0f}s)")
    isdf = tdf[tdf["entry_time"] < ib.OOS_START]
    print("\n== NEXT series, IS-only, net of statutory+tiers ==")
    print(f"{'config':22} {'n':>6} {'net':>7} {'mcT':>6}  years")
    for (ek, sl, H), g in isdf[isdf["kind"] == "real"].groupby(
            ["ek", "sl", "H"]):
        yrs = g.groupby(g["entry_time"].str[:4])["net_bps"].mean()
        print(f"{ek}|{sl}|cH{H:<12} {len(g):>6} {g['net_bps'].mean():>+7.1f} "
              f"{mc_t(g):>6.2f}  "
              f"{ {y: round(float(v),1) for y,v in yrs.items()} }")
    print("\n== matched random-window null ==")
    for (ek, sl, H), g in isdf[isdf["kind"] == "rndw"].groupby(
            ["ek", "sl", "H"]):
        print(f"{ek}|{sl}|cH{H:<12} n={len(g):>5} net={g['net_bps'].mean():+.1f}")


if __name__ == "__main__":
    main()
