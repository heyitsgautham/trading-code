#!/usr/bin/env python3.11
"""I24 forex-track harness -- families A/B/C/D exactly per docs/PREREG-I24.md.

Data : backtest/data/fx_1m/{PAIR}.csv.gz (Dukascopy bid 1m bars, UTC-naive,
       DATA-INVENTORY section 19). Resampled to hourly + daily ONCE per process,
       pickled under data/fx_1m/_cache_i24/ keyed by source mtime.
Days : UTC calendar days; stub days (<8 hourly bars, Sunday evenings) are
       EXCLUDED from daily-bar families entirely (identical across cells).
Costs: fixed round-trip pips per pair (PREREG section 4), charged in bps of the
       entry price; every result also reported at x1.5 stress, which is what all
       eligibility gates use. Family A charges |delta-position| x half-RT on the
       daily turnover ledger instead (a flip = one full RT).
Splits: entries < 2025-01-01 are IS; entries >= are OOS. Sweep mode PHYSICALLY
       drops OOS rows before any statistic (--stage sweep banner). Exactly one
       deliberate OOS read happens via --stage oos --cell KEY, reserved for the
       pre-selected cell (PREREG section 6). No repainting: decisions use closed
       bars only; fills happen at the NEXT bar open or the declared bar close.

Run from backtest/:  python3.11 i24_fx_bt.py [--stage sweep|oos] [--cell KEY]
                     python3.11 i24_fx_bt.py --selftest
"""

import argparse
import math
import sys

import numpy as np
import pandas as pd

from i24_fx_carry import (  # noqa: F401  (moved out, re-exported for importers)
    _PAIR_CCY,
    _R,
    _RY,
    AMEND3_CELLS,
    AMEND3_FAM,
    AMEND4_CELLS,
    AMEND4_FAM,
    _carry_series,
    _rate,
    fam_CARRY,
    fam_X,
    fam_XS,
)
from i24_fx_core import (  # noqa: F401  (moved out, re-exported for importers)
    CACHE_DIR,
    FX_DIR,
    HERE,
    NPAIRS,
    OOS_START,
    PAIRS,
    RESULTS_DIR,
    STRESS,
    USDINR_COST_BPS,
    _agg,
    _event_trade,
    _ledger_and_segments,
    _positions_A,
    atr,
    fam_A,
    fam_B1,
    fam_B2,
    fam_C,
    fam_D,
    fam_T,
    load_pairs,
    rsi,
    rt_bps,
    sma,
    summarize_trades,
)
from i24_fx_trend import (  # noqa: F401  (moved out, re-exported for importers)
    fam_E,
    fam_G,
)
from i24_usdinr import (  # noqa: F401  (moved out, re-exported for importers)
    _u_ledger,
    load_usdinr,
    main_i24a,
    u0v,
    usdinr_cells,
)

# --------------------------------------------------------------- cells ------
CELL_FAMILY = (["A_SMA30", "A_SMA60", "A_SMA120", "A_SMA200", "A_DON20", "A_DON55"]
               + [f"B1_{p}_{d}_{o}" for p in ("p1", "p2")
                  for d in ("cont", "fade") for o in ("la", "ny")]
               + ["B2_w1", "B2_w2", "C_long", "C_short", "C_mom",
                  "D_none_d", "D_sma_d", "D_none_h", "D_sma_h"])
FAM_OF = {k: k.split("_")[0] for k in CELL_FAMILY}


def get_family(key):
    parts = key.split("_")
    fam = parts[0]
    if fam == "A":
        tok = parts[1]
        return lambda data: fam_A(data, tok[:3].lower(), int(tok[3:]))
    if fam == "B1":
        pw = (6, 7) if parts[1] == "p1" else (4, 7)
        direc = parts[2]
        o_end = 12 if parts[3] == "la" else 20
        return lambda data: fam_B1(data, pw, direc, o_end)
    if fam == "B2":
        ws, we = (0, 5) if parts[1] == "w1" else (23, 5)
        return lambda data: fam_B2(data, ws, we)
    if fam == "C":
        return lambda data: fam_C(data, parts[1])
    if fam == "D":
        tf = "1d" if parts[2] == "d" else "1h"
        return lambda data: fam_D(data, tf, parts[1] == "sma")
    raise KeyError(key)


def run_cell(key, data):
    out = get_family(key)(data)
    if isinstance(out, tuple):                       # A/T: (segs, port, port_x15)
        segs, port, portx = out
    else:                                            # event families
        segs, port, portx = out, None, None
    return segs, port, portx


# Amendment #1 grid (docs/PREREG-I24-amend1.md) -- locked 2026-08-24.
AMEND_CELLS = {
    "T1": lambda d: fam_T(d, [63], "M", 0.10),
    "T2": lambda d: fam_T(d, [126], "M", 0.10),
    "T3": lambda d: fam_T(d, [252], "M", 0.10),
    "T4": lambda d: fam_T(d, [63, 126, 252], "M", 0.10),
    "T5": lambda d: fam_T(d, [63, 126, 252], "W", 0.10),
    "T6": lambda d: fam_T(d, [63, 126, 252], "M", 0.15),
    "R1": lambda d: fam_D(d, "1d", True, atr_gate=True),
    "R3": lambda d: fam_D(d, "1d", True, side="short"),
    "M1": lambda d: fam_C(d, "short", gate20=True),
}
AMEND_FAM = {"T1": "T", "T2": "T", "T3": "T", "T4": "T", "T5": "T", "T6": "T",
             "R1": "D", "R3": "D", "M1": "C"}

# Amendment #2 grid (docs/PREREG-I24-amend2.md) -- locked 2026-08-24.
AMEND2_CELLS = {
    "E1": lambda d: fam_E(d, chan=160),
    "E2": lambda d: fam_E(d, chan=320),
    "F1": lambda d: fam_D(d, "1d", True, friday_exit=True),
    "G1": lambda d: fam_G(d, False),
    "G2": lambda d: fam_G(d, True),
}
AMEND2_FAM = {"E1": "E", "E2": "E", "F1": "D", "G1": "G", "G2": "G"}
















STAGES = {"amend1": (AMEND_CELLS, AMEND_FAM, "_am1"),
          "amend2": (AMEND2_CELLS, AMEND2_FAM, "_am2"),
          "amend3": (AMEND3_CELLS, AMEND3_FAM, "_am3"),
          "amend4": (AMEND4_CELLS, AMEND4_FAM, "_am4")}

# Amendment #5 grid (docs/PREREG-I24-amend5.md): original specs, LONG sample.
# IS extends back to 2018 (data backfilled to 2015 for indicator warm-up);
# gates, judges, costs, OOS unchanged. Zero new parameters.
AMEND5_CELLS = {
    "CARRY1": lambda d: fam_CARRY(d, "rank"),
    "CARRY2": lambda d: fam_CARRY(d, "sign"),
    "K3": lambda d: fam_CARRY(d, "sign", vol_gate=True),
    "K4": lambda d: fam_CARRY(d, "rank", vol_scale=True),
    "D_sma_d": lambda d: fam_D(d, "1d", True),
    "R1": lambda d: fam_D(d, "1d", True, atr_gate=True),
    "G1": lambda d: fam_G(d, False),
}
AMEND5_FAM = {"CARRY1": "K", "CARRY2": "K", "K3": "K", "K4": "K",
              "D_sma_d": "D", "R1": "D", "G1": "G"}
STAGES["amend5"] = (AMEND5_CELLS, AMEND5_FAM, "_am5")

# Amendment #6 grid (docs/PREREG-I24-amend6.md, FINAL) -- locked 2026-08-24.
AMEND6_CELLS = {
    "XS1": lambda d: fam_XS(d, 63),
    "XS2": lambda d: fam_XS(d, 252),
}
AMEND6_FAM = {"XS1": "XS", "XS2": "XS"}
STAGES["amend6"] = (AMEND6_CELLS, AMEND6_FAM, "_am6")


def run_amend(key, data):
    for cells in STAGES.values():
        if key in cells[0]:
            out = cells[0][key](data)
            if isinstance(out, tuple):
                return out
            return out, None, None
    raise KeyError(key)






def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=["sweep", "amend1", "amend2", "amend3",
                                        "amend4", "amend5", "amend6", "usdinra",
                                        "oos"], default="sweep")
    ap.add_argument("--cell", default="")
    ap.add_argument("--is-start", default="2018-01-01",
                    help="IS scoring window start (warm-up data may be earlier)")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()

    if a.selftest:
        return selftest()
    RESULTS_DIR.mkdir(exist_ok=True)
    is_start = pd.Timestamp(a.is_start)
    data = load_pairs()

    if a.stage == "usdinra":
        return main_i24a(a.is_start)
    if a.stage == "usdinra":
        return main_i24a(a.is_start)
    if a.stage in STAGES or a.stage == "sweep":
        if a.stage == "sweep":
            cells, runner, famof, tag = CELL_FAMILY, run_cell, FAM_OF, ""
        else:
            acells, afam, tag = STAGES[a.stage]
            cells, runner, famof = list(acells), run_amend, afam
        print(f"\n*** {a.stage.upper()} MODE: OOS (entries >= 2025-01-01) "
              "PHYSICALLY LOCKED OUT ***\n")
        rows = []
        for key in cells:
            tr, port, portx = runner(key, data)
            fam = famof[key]
            base = {"cell": key}
            if fam in ("A", "T", "K", "XS"):
                sel = (port.index >= is_start) & (port.index < OOS_START)
                selx = (portx.index >= is_start) & (portx.index < OOS_START)
                port_is, portx_is = port[sel], portx[selx]
                shp = port_is.mean() / port_is.std() * math.sqrt(252)
                shp_x = portx_is.mean() / portx_is.std() * math.sqrt(252)
                yr = portx_is.groupby(portx_is.index.year).sum() * 1e4
                tr_is = tr[(tr.entry_ts < OOS_START) & (tr.entry_ts >= is_start)]
                t = (tr_is.net_bps.mean() / tr_is.net_bps.std() * len(tr_is) ** 0.5
                     if len(tr_is) > 1 and tr_is.net_bps.std() > 0 else 0.0)
                base.update(judge=round(shp, 2), metric="sharpe",
                            judge_x15=round(shp_x, 2), n_IS=len(tr_is),
                            net_x15_tr=round(tr_is.net_stress.mean(), 2)
                            if len(tr_is) else 0,
                            t_IS=round(t, 2),
                            yr_bps=str({int(k): round(v) for k, v in yr.items()}),
                            exits="signal-flip")
            else:
                tr_is = tr[(tr.entry_ts < OOS_START)
                           & (tr.entry_ts >= is_start)]
                if tr_is.empty:
                    base.update(judge=0.0, metric="t", n_IS=0)
                    rows.append(base)
                    continue
                t = tr_is.net_bps.mean() / tr_is.net_bps.std() * len(tr_is) ** 0.5
                ysum = tr_is.groupby("year").net_stress.sum() / NPAIRS
                yr = tr_is.groupby("year").net_stress.sum()
                mix = tr_is.reason.value_counts(normalize=True)
                pf = (tr_is[tr_is.net_stress > 0].net_stress.sum()
                      / max(1e-9, -tr_is[tr_is.net_stress <= 0].net_stress.sum()))
                base.update(
                    judge=round(t, 2), metric="t", n_IS=len(tr_is),
                    net_x15_tr=round(tr_is.net_stress.mean(), 2),
                    win=int((tr_is.net_bps > 0).mean() * 100), PF_x15=round(pf, 2),
                    yr_bps_slot=str({int(k): round(v / NPAIRS) for k, v in ysum.items()}),
                    exits="+".join(f"{r}{mix[r]*100:.0f}"
                                   for r in mix.index.sort_values()))
            rows.append(base)
            if not tr_is.empty:
                tr_is.to_csv(RESULTS_DIR / f"i24_fx_tr_{key}{tag}_IS.csv.gz",
                             index=False, compression="gzip")
        out = pd.DataFrame(rows)
        pd.set_option("display.width", 240)
        print(out.sort_values(["metric", "judge"], ascending=[True, False]).to_string(index=False))
        out.to_csv(RESULTS_DIR / f"i24_fx_{a.stage}.csv", index=False)
        print(f"\n-> results/i24_fx_{a.stage}.csv (+ per-cell IS trades csv.gz)")
        return

    assert a.cell, "--cell required for the oos read"
    print(f"\n### I24 SINGLE OOS READ (PREREG section 6): {a.cell} ###\n")
    is_amend = any(a.cell in c[0] for c in STAGES.values())
    if is_amend:
        tr, port, portx = run_amend(a.cell, data)
        fam = next(c[1][a.cell] for c in STAGES.values() if a.cell in c[1])
        suffix = next(c[2] for c in STAGES.values() if a.cell in c[0])
    else:
        tr, port, portx = run_cell(a.cell, data)
        fam, suffix = FAM_OF[a.cell], ""
    if fam in ("A", "T", "K", "XS"):
        for split, sel, selx in (("IS ", port[port.index < OOS_START],
                                  portx[portx.index < OOS_START]),
                                 ("OOS", port[port.index >= OOS_START],
                                  portx[portx.index >= OOS_START])):
            shp = sel.mean() / sel.std() * math.sqrt(252)
            shpx = selx.mean() / selx.std() * math.sqrt(252)
            eq = (1 + sel).cumprod()
            dd = (eq / eq.cummax() - 1).min() * 100
            yrs = sel.groupby(sel.index.year).sum() * 1e4
            print(f"{split}: Sharpe {shp:+.2f} (x15 {shpx:+.2f})  "
                  f"annRet {sel.mean()*25200:+.1f}%  maxDD {dd:.1f}%  "
                  f"yr-bps(x15) {dict(int(v) for v in yrs)}")
        for name, g in (("IS-segments ", tr[tr.entry_ts < OOS_START]),
                        ("OOS-segments", tr[tr.entry_ts >= OOS_START])):
            if len(g):
                print(f"{name}: n={len(g)} net_bps/trade={g.net_bps.mean():+.2f} "
                      f"x15={g.net_stress.mean():+.2f} "
                      f"win={(g.net_bps > 0).mean()*100:.0f}% "
                      f"L/S n={int((g.side==1).sum())}/{int((g.side==-1).sum())}")
        return

    rep = summarize_trades(tr)
    pd.set_option("display.width", 240)
    print(rep.to_string(index=False))
    tr.to_csv(RESULTS_DIR / f"i24_fx_tr_{a.cell}{suffix}.csv.gz",
              index=False, compression="gzip")
    print(f"\n-> results/i24_fx_tr_{a.cell}{suffix}.csv.gz")














# ------------------------------------------------------------- selftest -----
def selftest():
    idx = pd.date_range("2024-01-01", periods=12, freq="D")
    px = pd.Series([100, 101, 102, 103, 104, 105, 104, 103, 102, 101, 100, 99],
                   index=idx)
    d = pd.DataFrame({"open": px.values, "high": px.values + 1,
                      "low": px.values - 1, "close": px.values}, index=idx)
    pos = _positions_A(d, "sma", 3)
    assert pos.iloc[:2].eq(0).all() and pos.iloc[2:5].eq(1).all()
    assert pos.iloc[-1] == -1
    seg, port, portx = fam_A({"EURUSD": {"d": d}}, "sma", 3)
    assert set(seg.side) == {1, -1} and not port.isna().any() \
        and not portx.isna().any()
    assert abs(rt_bps("EURUSD", 1.10) - 1.2e-4 / 1.10 * 1e4) < 1e-9
    assert abs(rt_bps("USDJPY", 150.0) - 1.2e-2 / 150 * 1e4) < 1e-9
    ev = _event_trade("EURUSD", 1, pd.Timestamp("2024-01-02"), 1.0, 1.01, "time")
    assert abs(ev["gross_bps"] - 100) < 1e-9 and ev["net_bps"] < ev["gross_bps"]
    up = pd.Series(np.linspace(1, 2, 30))
    assert rsi(up).iloc[-1] > 99 and rsi(up.iloc[::-1]).iloc[-1] < 1
    dd = pd.DataFrame({
        "open": [10, 10, 10, 11, 12], "high": [10.5, 10.5, 10.5, 11.5, 12.5],
        "low": [9.5, 9.5, 9.5, 10.9, 11.9],
        "close": [10, 10, 10.6, 11.2, 12.2]},
        index=pd.date_range("2024-01-01", periods=5))
    p2 = _positions_A(dd, "don", 2)
    assert p2.iloc[1] == 0 and p2.iloc[2] == 1 and p2.iloc[4] == 1, p2
    assert CELL_FAMILY.__len__() == 23, len(CELL_FAMILY)
    print(f"selftest: OK ({len(CELL_FAMILY)} cells registered)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
