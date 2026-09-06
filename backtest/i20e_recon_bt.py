#!/usr/bin/env python3
"""I20-e: NIFTY reconstitution announcement -> effective-date drift.

Events: fully-enumerated semiannual reviews + extraordinaries 2022-2026
(web-mined from official niftyindices PRs, see session digest). Trades:
  ADD-long : long futures at announce+1 open, exit effective+1 open
  DEL-short: short futures at announce+1 open, exit effective+1 open
Variants: exit at effective CLOSE instead. Costs futures_rt + 3bp/side slip,
Rs 1L notional. Symbols intersected with local 1m library (+ rename map).
Report per-event rows + pooled stats split IS (announce<=2024) / OOS.
NOTE: event-count is small; treat as descriptive event study, not t-bar proof.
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

FUTURES_RT = ROUTES["futures"]["fn"]
NOTIONAL, SLIP = 100_000, 0.0003

RENAME = {"MINDTREE": "LTIM", "ZOMATO": "ETERNAL"}

# (announce, effective, action, [symbols]) — fully-enumerated sets only
EVENTS = [
    ("2022-03-08", "2022-03-31", "ADD", ["APOLLOHOSP"]),
    ("2022-03-08", "2022-03-31", "DEL", ["IOC"]),
    ("2022-09-01", "2022-09-30", "ADD", ["ADANIENT"]),
    ("2022-09-01", "2022-09-30", "DEL", ["SHREECEM"]),
    ("2022-09-01", "2022-09-30", "ADD",
     ["ATGL", "BEL", "HAL", "IRCTC", "MPHASIS", "MOTHERSON", "SHREECEM"]),
    ("2022-09-01", "2022-09-30", "DEL",
     ["ADANIENT", "JUBLFOOD", "LUPIN", "MINDTREE", "PNB", "SAIL", "ZYDUSLIFE"]),
    ("2022-09-01", "2022-09-30", "ADD",
     ["AWL", "AETHER", "DEEPAKFERT", "GREENPANEL", "JBMA", "MAHLIFE",
      "MSUMI", "NIITLTD", "OLECTRA", "PATANJALI", "RAYMOND", "MOTHERSON",
      "SHARDACROP", "SWANENERGY", "TEJASNET", "TCI", "MANYAVAR"]),
    ("2022-09-01", "2022-09-30", "DEL",
     ["ADVENZYMES", "ERIS", "GLS", "HATHWAY", "HEMIPROP", "ICIL", "IRCON",
      "MINDTREE", "NESCO", "RAILTEL", "SEQUENT", "SOLARA", "SPICEJET",
      "STAR", "TATASTLLP", "UCOBANK", "VAKRANGEE", "VENKEYS"]),
    ("2022-09-01", "2022-09-30", "ADD",
     ["AWL", "DEVYANI", "JUBLFOOD", "KPRMILL", "LUPIN", "MSUMI",
      "PATANJALI", "POONAWALLA", "PNB", "SAIL", "MANYAVAR", "ZYDUSLIFE"]),
    ("2022-09-01", "2022-09-30", "DEL",
     ["ATGL", "APOLLOTYRE", "BEL", "EXIDEIND", "GLENMARK", "HAL", "IDBI",
      "IRCTC", "MANAPPURAM", "METROPOLIS", "MPHASIS", "NUVOCO"]),
    ("2023-02-17", "2023-03-31", "ADD", ["ABB", "AWL", "CANBK", "PAGEIND", "VBL"]),
    ("2023-02-17", "2023-03-31", "DEL",
     ["BANDHANBNK", "BIOCON", "GLAND", "MPHASIS", "PAYTM"]),
    ("2023-02-17", "2023-03-31", "ADD",
     ["AARTIIND", "ADANIPOWER", "APARINDS", "BIKAJI", "BLS", "CRAFTSMAN",
      "DATAPATTNS", "FIVESTAR", "MEDANTA", "INGERRAND", "KENNAMET",
      "RUSTOMJEE", "KFINTECH", "KSB", "MFL", "NMDC", "PEL", "TMB"]),
    ("2023-02-17", "2023-03-31", "DEL",
     ["ABSLAMC", "ALOKINDS", "ASTRAZEN", "CAPLIPOINT", "DHANI", "DBL",
      "HATSUN", "INDOCO", "MOIL", "SFL", "SIS", "SUDARSCHEM", "SYMPHONY",
      "THYROCARE", "WOCKPHARMA"]),
    ("2023-02-17", "2023-03-31", "ADD",
     ["AARTIIND", "ADANIPOWER", "APOLLOTYRE", "BANDHANBNK", "BIOCON",
      "FINEORG", "GLAND", "METROBRAND", "MPHASIS", "NMDC", "PAYTM", "PEL",
      "TIMKEN"]),
    ("2023-02-17", "2023-03-31", "DEL",
     ["ABB", "AWL", "APLLTD", "CANBK", "GSPL", "HATSUN", "INDIAMART", "IEX",
      "NATCOPHARM", "NATIONALUM", "PAGEIND", "SANOFI", "VBL"]),
    ("2023-06-27", "2023-07-13", "ADD", ["LTIM"]),
    ("2023-06-27", "2023-07-13", "DEL", ["HDFC"]),
    ("2023-08-17", "2023-09-29", "ADD",
     ["PNB", "SHRIRAMFIN", "TRENT", "TVSMOTOR", "ZYDUSLIFE"]),
    ("2023-08-17", "2023-09-29", "DEL",
     ["ACC", "NYKAA", "HDFCAMC", "INDUSTOWER", "PAGEIND"]),
    ("2023-08-17", "2023-09-29", "ADD",
     ["ALLCARGO", "ALOKINDS", "GILLETTE", "GPIL", "IRCON", "JINDALSAW",
      "KAYNES", "KIRLFER", "MINDACORP", "PGHL", "SAFARI", "SAREGAMA",
      "SFL", "SYMPHONY", "SYRMA", "UJJIVANSFB", "USHAMART"]),
    ("2023-08-17", "2023-09-29", "DEL",
     ["BASF", "GARFIBRES", "GODREJAGRO", "GREENPANEL", "HIKAL", "HGS",
      "IFBIND", "IBREALEST", "JINDWORLD", "KENNAMET", "RUSTOMJEE",
      "MAHLOG", "NOCIL", "TMB", "TCIEXP", "TCNSBRANDS", "TCI", "UFLEX"]),
    ("2023-08-17", "2023-09-29", "ADD",
     ["ACC", "MAHABANK", "BDL", "CARBORUNIV", "FACT", "NYKAA", "HDFCAMC",
      "INDUSTOWER", "JSL", "KPITTECH", "MAZDOCK", "PAGEIND", "RVNL"]),
    ("2023-08-17", "2023-09-29", "DEL",
     ["AAVAS", "AFFLE", "ALKYLAMINE", "CLEAN", "FINEORG", "HAPPSTMNDS",
      "NAM-INDIA", "PNB", "SHRIRAMFIN", "TTML", "TRENT", "TVSMOTOR",
      "ZYDUSLIFE"]),
    ("2024-02-28", "2024-03-28", "ADD", ["SHRIRAMFIN"]),
    ("2024-02-28", "2024-03-28", "DEL", ["UPL"]),
    ("2024-08-23", "2024-09-30", "ADD", ["TRENT", "BEL"]),
    ("2024-08-23", "2024-09-30", "DEL", ["DIVISLAB", "LTIM"]),
    ("2024-08-23", "2024-09-30", "ADD",
     ["BHEL", "DIVISLAB", "JSWENERGY", "LTIM", "LODHA", "NHPC", "UNIONBANK"]),
    ("2024-08-23", "2024-09-30", "DEL",
     ["BERGEPAINT", "BEL", "COLPAL", "MARICO", "SBICARD", "SRF", "TRENT"]),
    ("2024-08-23", "2024-09-30", "ADD",
     ["BHARTIHEXA", "COCHINSHIP", "EXIDEIND", "HUDCO", "IOB", "IREDA",
      "IRB", "MRPL", "MARICO", "NAM-INDIA", "NLCINDIA", "SBICARD",
      "POWERINDIA", "CENTRALBK", "MEDANTA", "SRF", "TATAINVEST",
      "BERGEPAINT", "COLPAL"]),
    ("2024-08-23", "2024-09-30", "DEL",
     ["ATUL", "BATAINDIA", "BHEL", "DEVYANI", "LALPATHLAB", "ISEC",
      "JSWENERGY", "KAJARIACER", "KANSAINER", "LAURUSLABS", "LODHA",
      "NHPC", "PEL", "SUMICHEM", "RAMCOCEM", "UNIONBANK", "MANYAVAR",
      "IDEA", "ZEEL"]),
    ("2025-02-21", "2025-03-28", "ADD", ["JIOFIN", "ETERNAL"]),
    ("2025-02-21", "2025-03-28", "DEL", ["BPCL", "BRITANNIA"]),
    ("2025-02-21", "2025-03-28", "ADD",
     ["BAJAJHFL", "BPCL", "BRITANNIA", "CGPOWER", "HYUNDAI", "INDHOTEL",
      "SWIGGY"]),
    ("2025-02-21", "2025-03-28", "DEL",
     ["ATGL", "BHEL", "IRCTC", "JIOFIN", "NHPC", "UNIONBANK", "ETERNAL"]),
    ("2025-02-21", "2025-03-28", "ADD",
     ["360ONE", "ATGL", "APARINDS", "BHEL", "BLUESTARCO", "GLENMARK",
      "IRCTC", "MOTILALOFS", "NATIONALUM", "NHPC", "PREMIERENE",
      "UNIONBANK", "WAAREEENER"]),
    ("2025-02-21", "2025-03-28", "DEL",
     ["BAYERCROP", "CARBORUNIV", "CGPOWER", "DELHIVERY", "FACT",
      "GRINDWELL", "IDBI", "INDHOTEL", "IOB", "METROBRAND", "POONAWALLA",
      "PGHH", "SKFINDIA", "SUNDRMFAST", "TATACHEM", "TIMKEN", "ZFCVINDIA"]),
    ("2025-08-22", "2025-09-30", "ADD", ["INDIGO", "MAXHEALTH"]),
    ("2025-08-22", "2025-09-30", "DEL", ["HEROMOTOCO", "INDUSINDBK"]),
    ("2025-08-22", "2025-09-30", "ADD",
     ["HINDZINC", "MAZDOCK", "SOLARINDS"]),
    ("2025-08-22", "2025-09-30", "DEL",
     ["DABUR", "ICICIPRULI", "SWIGGY", "MAXHEALTH", "INDIGO"]),
    ("2025-08-22", "2025-09-30", "ADD",
     ["DABUR", "FACT", "GODFRYPHLP", "HEROMOTOCO", "ICICIPRULI", "IDBI",
      "IOB", "INDUSINDBK", "ITCHOTELS", "PGHH", "SWIGGY", "UCOBANK"]),
    ("2025-08-22", "2025-09-30", "DEL",
     ["ABFRL", "BANDHANBNK", "EMAMILTD", "GLAND", "HINDZINC", "MRPL",
      "MAXHEALTH", "MAZDOCK", "MSUMI", "OLAELEC", "SOLARINDS",
      "STARHEALTH", "SUNTV"]),
    ("2026-02-23", "2026-03-30", "ADD",
     ["CUMMINSIND", "HDFCAMC", "MUTHOOTFIN", "TATACAP", "UNIONBANK"]),
    ("2026-02-23", "2026-03-30", "DEL",
     ["BAJAJHFL", "HAVELLS", "ICICIGI", "NAUKRI", "JSWENERGY", "LICI"]),
    ("2026-02-23", "2026-03-30", "ADD",
     ["GVT&D", "ICICIAMC", "LENSKART", "LGEINDIA", "RADICO",
      "TATAINVEST", "JSWENERGY", "HAVELLS", "ICICIGI", "NAUKRI", "LICI"]),
    ("2026-02-23", "2026-03-30", "DEL",
     ["CUMMINSIND", "DEEPAKNTR", "FACT", "GUJGASLTD", "HDFCAMC", "IDBI",
      "IRCTC", "JUBLFOOD", "MUTHOOTFIN", "PAGEIND", "PIIND", "OFSS",
      "OBEROIRLTY"]),
    ("2026-08-10", "2026-09-30", "ADD", ["BSE"]),
    ("2026-08-10", "2026-09-30", "DEL", ["WIPRO"]),
]


def sessions_for(sym):
    try:
        raw = load_1m(sym, ca_adjust=True, muhurat_filter=True, cache=True)
    except Exception:
        return None
    d = pd.Series(raw["datetime"].dt.normalize().unique()).sort_values() \
        .reset_index(drop=True)
    return raw, d


def trade(sym, ann, eff, action, exit_mode):
    """exit_mode: 'eff_open' (effective+1 open) | 'eff_close'."""
    out = sessions_for(sym)
    if out is None:
        return None
    raw, days = out
    ann_ts, eff_ts = pd.Timestamp(ann), pd.Timestamp(eff)
    day_idx = days[days >= ann_ts]
    if len(day_idx) < 2:
        return None
    j_date = day_idx.iloc[0] if days.iloc[0] > ann_ts else day_idx.iloc[1]
    # entry = first session STRICTLY AFTER announce date
    j_pos = int(np.where(days == j_date)[0][0])
    if exit_mode == "eff_open":
        later = days[days > eff_ts]
        if len(later) == 0:
            return None
        x_date = later.iloc[0]
    else:
        later_eq = days[days <= eff_ts]
        x_date = later_eq.iloc[-1] if len(later_eq) else None
        if x_date is None or x_date <= j_date:
            return None
    raw2 = raw.copy()
    raw2["date"] = raw2["datetime"].dt.normalize()
    g = raw2.groupby("date")
    opens = g["open"].first()
    closes = g["close"].last()
    try:
        e_open = float(opens.loc[j_date])
        x_px_raw = float(opens.loc[x_date]) if exit_mode == "eff_open" \
            else float(closes.loc[x_date])
    except KeyError:
        return None
    if not (e_open > 0) or not np.isfinite(x_px_raw):
        return None
    sign = 1 if action == "ADD" else -1          # ADD long, DEL short
    qty = int(NOTIONAL // e_open)
    if qty <= 0:
        return None
    e_px = e_open * (1 + sign * SLIP)
    x_px = x_px_raw * (1 - sign * SLIP)
    sv_leg, bv_leg = (qty * e_px, qty * x_px) if sign == 1 \
        else (qty * e_px, qty * x_px)
    pnl = sign * qty * (x_px_raw - e_open) - FUTURES_RT(qty * e_px,
                                                        qty * x_px) \
        - abs(qty * e_open) * SLIP - abs(qty * x_px_raw) * SLIP
    bv = qty * e_open
    return {"symbol": sym, "action": action, "announce": ann, "effective": eff,
            "entry": str(j_date.date()), "exit": str(pd.Timestamp(x_date).date()),
            "net_bps": round(1e4 * pnl / bv, 1),
            "year": int(pd.Timestamp(j_date).year),
            "window_days": int((pd.Timestamp(eff) - ann_ts).days)}


if __name__ == "__main__":
    rows = []
    seen = set()
    for ann, eff, act, syms in EVENTS:
        for s in syms:
            s2 = RENAME.get(s, s)
            key = (s2, ann, act)
            if key in seen:
                continue
            seen.add(key)
            r = trade(s2, ann, eff, act, "eff_open")
            if r:
                rows.append(r)
    df = pd.DataFrame(rows)
    df.to_json(RESULTS_DIR / "i20e_recon_trades.json.gz",
               orient="records", compression="gzip")

    def blk(g):
        bps = g["net_bps"].to_numpy()
        if len(bps) == 0:
            return "n=0"
        se = bps.std(ddof=1) / np.sqrt(len(bps)) if len(bps) > 1 else np.nan
        return (f"n={len(bps)} mean={bps.mean():.0f} "
                f"t={bps.mean()/se:.2f} wr={(bps>0).mean():.2f}"
                + ("" if len(bps) < 3 else ""))
    lines = ["# I20-e rebalance drift (announce->effective, futures net)\n"]
    for act in ("ADD", "DEL"):
        sub = df[df["action"] == act]
        is_sub = sub[sub["announce"] <= "2024-12-31"]
        oos_sub = sub[sub["announce"] >= "2025-01-01"]
        lines.append(f"## {act}-side\n- ALL: {blk(sub)}\n"
                     f"- IS(ann<=2024): {blk(is_sub)}\n"
                     f"- OOS(ann>=2025): {blk(oos_sub)}\n")
    lines.append("\n## Per-event detail\n")
    lines.append(df.sort_values(["action", "announce"])[
        ["action", "announce", "symbol", "entry", "exit", "net_bps"]
        ].to_markdown(index=False))
    md = "\n".join(lines)
    (RESULTS_DIR / "i20e_recon.md").write_text(md)
    print(md[:2600])
