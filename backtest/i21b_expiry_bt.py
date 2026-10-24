"""I21-b — expiry-week drift on NSE stock futures (near-month series).

Signal: calendar only. Enter every eligible PIT-160 name around the monthly
single-stock-futures expiry date E; exit close(E+H). No selection, no filters
beyond liquidity/listing gates — the mechanism is rollover/hedging flow
(IGIDR MFC-11 documented positive pre-expiry abnormal return on NSE SSFs).

Grid (fixed pre-registraton style, IS-only selection):
  entries : oE  = open(E);            cm1 = close(E-1)
  exits   : close(E+H), H in {0,1,2} for oE; {1,2,3} for cm1
  slices  : top-N by PIT rank N in {25,50,100,160}

Nulls: |flip (short same windows, rule-5) and |rndw (same symbols/counts,
entry moved to a random mid-month day, same hold) — isolates expiry-anchoring
from generic drift. Month-clustered t everywhere (cross-section is ~135 wide,
so per-trade t is meaningless).

Costs: identical house pipeline (i21_bt.price_trades: 3bp backed out, PIT
TIERS tiered slip, engine.costs.futures_rt). Live-execution note recorded in
PREREG-I21.md: holds crossing E are executed on the NEXT-month series (no
roll), near-month used only for windows ending at/before E-close.
"""
import gzip
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import numpy as np
import pandas as pd

import i6_costs as ic
import i21_bt as ib

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
CAL = HERE / "data" / "cache_i21b_expiry_calendar.parquet"
TRADES_OUT = RESULTS / "i21b_trades_all.json.gz"
SWEEP_OUT = RESULTS / "i21b_is_sweep.json"

ENTRIES = ("oE", "cm1")
HOLDS = {"oE": (0, 1, 2), "cm1": (1, 2, 3)}
SLICES = ("t25", "t50", "t100", "all")


def load_expiry_days(dates_index):
    ex = pd.read_parquet(CAL)["expiry"]
    ds = set(dates_index)
    return [d for d in ex if d in ds]


def build_events(df, pit):
    """{key: DataFrame[sig_date, sym]} — sig_date is the ENTRY trigger day;
    run_i21b resolves actual entry/exit days from it."""
    cal_days = sorted(set(df["date"]))
    didx = {d: i for i, d in enumerate(cal_days)}
    expiries = load_expiry_days(cal_days)
    ff = df.dropna(subset=["first_fut"]).groupby("sym")["first_fut"].min()
    yr_of = pd.Series([d.year for d in cal_days], index=cal_days)

    # eligible sets per expiry: PIT<N + listed-in-futures + full window bars
    out = {}
    for sl in SLICES:
        cap = {"t25": 25, "t50": 50, "t100": 100, "all": 160}[sl]
        rows_oE, rows_cm1 = [], []
        for E in expiries:
            iE = didx[E]
            rk = pit.get(str(yr_of.loc[E]), {})
            elig = []
            # eligibility on this date
            day_syms = df.loc[df["date"] == E, ["sym"]]
            for sym in day_syms["sym"]:
                if rk.get(sym, 9999) > cap:
                    continue
                f = ff.get(sym)
                if f is None or f > E:
                    continue
                need_r = min(iE + 4, len(cal_days) - 1)   # exit day exists
                if pd.notna(f) and iE >= 1 and need_r > iE:
                    elig.append(sym)
            rows_oE += [(E, s) for s in elig]
            rows_cm1 += [(cal_days[iE - 1], s) for s in elig]
        out[f"X_{sl}_oE"] = pd.DataFrame(rows_oE, columns=["sig_date", "sym"])
        out[f"X_{sl}_cm1"] = pd.DataFrame(rows_cm1, columns=["sig_date", "sym"])
    return out


def collect_configs(events):
    cfg = {}
    for k, ev in events.items():
        entry = k.rsplit("_", 1)[1]
        for H in HOLDS[entry]:
            cfg[f"{k}|cH{H}"] = (ev, 1, (entry, H), 3)
            cfg[f"{k}|cH{H}|flip"] = (ev, -1, (entry, H), None)
    return cfg


def run_stream(sd, sig_rows, spec, direc):
    """spec=(entry,H): oE -> enter open(expiry day), cm1 -> close(sig day).
    Exit close(sig_day + H_offset). Returns raw tuples like i21_bt."""
    entry_kind, H = spec
    trades = []
    busy_until = -1
    for sig_row in sig_rows:
        if entry_kind == "oE":
            jday = sig_row                      # sig IS the expiry day
        else:
            jday = sig_row + 1                  # entered at close of sig day
        xday = jday + H
        if jday >= sd.n_days or xday >= sd.n_days or jday <= busy_until:
            continue
        raw_e = sd.o[sd.day_first[jday]] if entry_kind == "oE" \
            else sd.c[sd.day_last[jday - 1]]
        raw_x = sd.c[sd.day_last[xday]]
        entry = raw_e * (1 + ib.SLIP)
        exit_px = raw_x * (1 - ib.SLIP)
        qty = ib.NOTIONAL / entry
        gross0 = round(direc * (raw_x - raw_e) / raw_e * 1e4, 3)
        costs = ib.FUT(entry * qty, exit_px * qty)
        gross = direc * (exit_px - entry) * qty
        trades.append((sd.sym, direc, str(sd.ts[sd.day_first[jday]]),
                       str(sd.ts[sd.day_last[xday]]), entry, exit_px,
                       f"cH{H}", gross0, xday - jday + 1, gross, costs))
        busy_until = xday
    return trades


def month_cluster_t(rows):
    by_m = defaultdict(list)
    for r in rows:
        by_m[r["entry_time"][:7]].append(r["net_bps"])
    m = np.array([np.mean(v) for v in by_m.values()])
    return (float(m.mean() / (m.std(ddof=1) / np.sqrt(len(m))))
            if len(m) > 2 and m.std(ddof=1) > 0 else 0.0), len(m)


def stats_i21b(rows):
    if not rows:
        return dict(n=0)
    nb = np.array([r["net_bps"] for r in rows])
    wins, losses = nb[nb > 0], nb[nb <= 0]
    pf = float(wins.sum() / abs(losses.sum())) if len(losses) and losses.sum() else 999.0
    mc_t, n_m = month_cluster_t(rows)
    by_year = defaultdict(list)
    for r in rows:
        by_year[r["entry_time"][:4]].append(r["net_bps"])
    py = {y: dict(n=len(v), net=round(float(np.mean(v)), 2),
                  pos=bool(np.mean(v) > 0)) for y, v in sorted(by_year.items())}
    contrib = defaultdict(float)
    for r in rows:
        contrib[r["sym"]] += r["net_bps"]
    top = set(sorted(contrib, key=lambda s: -contrib[s])[:10])
    rem = [r["net_bps"] for r in rows if r["sym"] not in top]
    return dict(
        n=int(len(nb)), net_bps=round(float(nb.mean()), 2),
        t_per_trade=round(float(nb.mean() / nb.std(ddof=1) * np.sqrt(len(nb))), 2),
        month_cluster_t=round(mc_t, 2), n_months=n_m,
        pf=round(pf, 2), wr=round(100 * len(wins) / len(nb), 1),
        gross0_bps=round(float(np.mean([r["gross0_bps"] for r in rows])), 2),
        drop_top10_net=round(float(np.mean(rem)), 2) if rem else None,
        per_year=py)


def main():
    t0 = time.time()
    df = ib.load_dailies()
    pit = ic.pit_ranks()
    events = build_events(df, pit)
    configs = collect_configs(events)

    ev_by_sym = defaultdict(lambda: defaultdict(list))
    for key, (ev, d, ex, lag) in configs.items():
        for sdt, ss in zip(ev["sig_date"], ev["sym"]):
            ev_by_sym[ss][key].append(sdt)

    raw_trades = defaultdict(list)
    nsim = 0
    for si, sym in enumerate(sorted(ev_by_sym)):
        sd = ib.SymData(sym, df[df["sym"] == sym])
        date_to_row = {d: i for i, d in enumerate(sd.dates)}
        for key, sig_dates in ev_by_sym[sym].items():
            ev, d, spec, _ = configs[key]
            rows = sorted({date_to_row[x] for x in sig_dates
                           if x in date_to_row})
            if not rows:
                continue
            got = run_stream(sd, rows, spec, d)
            if got:
                raw_trades[key].extend(got)
            nsim += 1
        if (si + 1) % 50 == 0:
            print(f"[i21b] {si+1}/{len(ev_by_sym)} syms "
                  f"({time.time()-t0:.0f}s)", flush=True)

    sweep, priced_all = {}, {}
    for key in sorted(configs):
        priced, dropped = ib.price_trades(raw_trades.get(key, []))
        is_rows = [r for r in priced if r["entry_time"] < ib.OOS_START]
        sweep[key] = stats_i21b(is_rows)
        sweep[key]["n_raw_full_period"] = len(raw_trades.get(key, []))
        priced_all[key] = priced

    with gzip.open(TRADES_OUT, "wt") as f:
        json.dump(priced_all, f)
    with open(SWEEP_OUT, "w") as f:
        json.dump(dict(mode="IS_ONLY_SELECTION", oos_start=ib.OOS_START,
                       cells=sweep), f, indent=1)
    print(f"[i21b] done ({time.time()-t0:.0f}s) -> {SWEEP_OUT}")


if __name__ == "__main__":
    main()
