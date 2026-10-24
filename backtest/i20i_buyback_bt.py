#!/usr/bin/env python3
"""I20-i: tender-offer BUYBACK announcement -> record-date DRIFT (LONG futures).

Hypothesis: tender-offer buybacks drift UP from announcement toward the
record/tender date (offer premium + promoter participation pull price toward
the offer). Vehicle: long stock futures, Rs 1L notional.

Event (announcements dump): text has buy.?back AND one of
  (tender offer | offer for purchase | buyback of | proposal to buy);
notice rows (record date / entitlement / letter of offer / final outcome /
results of / closure of) EXCLUDED unless they also propose/recommend/approve/
announce. Offer price parsed from attchmntText (NaN if unparsed).
Dedup: earliest line per symbol within a rolling 45d window (re-filings of
the same proposal would otherwise double-count one event).

Record date: corp_actions_full.csv subject~buy ?back; earliest recDate
STRICTLY after announcement ts and within 120 days.

Trade: LONG qty=int(1e5/open) at FIRST session whose open-ts > an_ts; exit at
CLOSE of the session BEFORE recDate, else TIME-STOP exit at open of
entry+25 sessions. Arms by announcement premium
(offer_price/close_prev_to_entry - 1): all | >=3% | >=5%.

Costs: ROUTES["futures"] RT + SLIP=3bp/side adverse both legs.
Universe: local 1m library (all210); NO PIT filter (small event count) —
median traded-value rank reported as liquidity diagnostic instead.

IS LOCKOUT (house rule): entries >= 2025-01-01 skipped & NOT scored;
OOS-window event counts reported separately (sample-size preview only).
"""
import gzip
import json
import os
import re
import sys
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from engine.costs import ROUTES
from engine.data import RESULTS_DIR, ca_events, load_1m, universe

FUTURES_RT = ROUTES["futures"]["fn"]
NOTIONAL, SLIP = 100_000, 0.0003
ANN_DIR = HERE / "data" / "announcements"
CA_CSV = HERE / "data" / "corp_actions" / "corp_actions_full.csv"
DPER_CACHE = HERE / "data" / "cache_1m" / "i20a_dper_panel.parquet"
OOS_START = pd.Timestamp("2025-01-01")
DEDUP_DAYS = 45
REC_MAX_DAYS = 120
TIME_STOP = 25

RX_BB = re.compile(r"buy.?back", re.I)
RX_KIND = re.compile(r"(tender offer|offer for purchase|buyback of|proposal to buy)", re.I)
RX_NOTICE = re.compile(r"(record date|entitlement|letter of offer|final outcome|results of|closure of)", re.I)
RX_DECLARE = re.compile(r"(proposes|recommended|approved|announced)", re.I)
RX_PX1 = re.compile(
    r"(?:price|rate)\s*(?:of|:)?\s*(?:rs\.?|\u20b9|inr)?\s*(\d{2,7}(?:\.\d+)?)\s*(?:per|-|/-)", re.I)
RX_PX2 = re.compile(r"(\d{2,7}(?:\.\d+)?)\s*(?:per share|/-per share)", re.I)


def parse_offer_price(text):
    m = RX_PX1.search(text) or RX_PX2.search(text)
    return float(m.group(1)) if m else np.nan


def build_events():
    """Scan announcements dump -> (raw events df, n_lines, n_matched_lines)."""
    rows, n_lines, n_matched = [], 0, 0
    for fp in sorted(ANN_DIR.glob("*.jsonl.gz")):
        with gzip.open(fp, "rt") as f:
            for line in f:
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                text = f"{d.get('desc', '')} {d.get('attchmntText') or ''}"
                n_lines += 1
                if not (RX_BB.search(text) and RX_KIND.search(text)):
                    continue
                if RX_NOTICE.search(text) and not RX_DECLARE.search(text):
                    continue
                n_matched += 1
                sym = str(d.get("symbol", "")).strip().upper()
                try:
                    ts = pd.to_datetime(d["an_dt"], format="%d-%b-%Y %H:%M:%S")
                except Exception:
                    continue
                att = str(d.get("attchmntText") or "").replace("\n", " ")
                rows.append({"symbol": sym, "an_ts": ts,
                             "offer_price": parse_offer_price(att), "att": att})
    return pd.DataFrame(rows), n_lines, n_matched


def dedup_events(ev):
    """Keep earliest line per symbol; drop re-filings within DEDUP_DAYS."""
    ev = ev.sort_values("an_ts").reset_index(drop=True)
    keep, last_ts = [], {}
    for r in ev.itertuples():
        t0 = last_ts.get(r.symbol)
        if t0 is None or (r.an_ts - t0).days >= DEDUP_DAYS:
            keep.append(r.Index)
            last_ts[r.symbol] = r.an_ts
    return ev.loc[keep].reset_index(drop=True)


def load_recmap():
    """symbol -> sorted np.datetime64 array of buyback record dates."""
    ca = pd.read_csv(CA_CSV, dtype={"symbol": str})
    ca["symbol"] = ca["symbol"].str.strip().str.upper()
    bb = ca[ca["subject"].astype(str).str.contains(r"buy ?back", case=False,
                                                   na=False, regex=True)].copy()
    bb["rec"] = pd.to_datetime(bb["recDate"].astype(str).str.strip(),
                               format="%d-%b-%Y", errors="coerce")
    out = {}
    for s, g in bb.dropna(subset=["rec"]).groupby("symbol"):
        out[s] = g["rec"].drop_duplicates().sort_values().to_numpy()
    return out


def _daily(df):
    g = df.groupby(df["datetime"].dt.normalize(), sort=True)
    return pd.DataFrame({"open": g["open"].first(),
                         "close": g["close"].last(),
                         "ts": g["datetime"].min()})


def run_symbol(payload):
    sym, ev_rows, recs = payload
    cnt = Counter()
    try:
        # unadjusted frame: nominal closes for the premium reference (offer
        # prices are nominal; CA-adjusted closes would fake huge premiums
        # across later bonuses/splits). Trades stay on the ADJUSTED series.
        raw = load_1m(sym, ca_adjust=False, muhurat_filter=True, cache=True)
    except Exception:
        return [], [], Counter({"data_load_fail": len(ev_rows)})
    raw = raw.copy()
    adj = raw.copy()
    events = ca_events(sym)
    if events:
        div = pd.Series(1.0, index=adj.index)
        for d_, f_ in events:
            div[adj["datetime"] < d_] *= f_
        for c_ in ("open", "high", "low", "close"):
            adj[c_] = adj[c_] / div
        adj["volume"] = adj["volume"] * div
    daily = _daily(adj).reset_index().rename(columns={"datetime": "date"})
    nom_close = _daily(raw)["close"]
    daily = daily.merge(nom_close.rename("close_nom"), left_on="date",
                        right_index=True, how="left")
    opens = daily["open"].to_numpy()
    closes = daily["close"].to_numpy()
    dates = pd.DatetimeIndex(daily["date"])
    open_ts = daily["ts"].to_numpy()
    ndays = len(daily)

    trades, oos = [], []
    for r in ev_rows:
        an_ts = pd.Timestamp(r["an_ts"])
        j = int(np.searchsorted(open_ts, np.datetime64(an_ts), side="right"))
        if j >= ndays:
            if an_ts >= OOS_START:
                oos.append({"symbol": sym, "an_date": str(an_ts.date()),
                            "entry_date": None})
            else:
                cnt["is_no_entry_session"] += 1
            continue
        e_open = float(opens[j])
        if not np.isfinite(e_open) or e_open <= 0:
            cnt["bad_open"] += 1
            continue
        e_date = dates[j]

        # record-date exit vs time-stop
        rec_after = recs[recs > np.datetime64(an_ts)]
        rd = pd.Timestamp(rec_after[0]) if len(rec_after) else pd.NaT
        use_rec = pd.notna(rd) and (rd - an_ts).days <= REC_MAX_DAYS
        style = None
        if use_rec:
            x = int(dates.searchsorted(rd.normalize(), side="left")) - 1
            if x < j:
                cnt["rec_exit_before_entry"] += 1
                continue
            if x >= ndays:
                cnt["rec_exit_beyond_data"] += 1
                continue
            x_px, x_date, style = float(closes[x]), dates[x], "rec_close"
        else:
            x = j + TIME_STOP
            if x >= ndays:
                cnt["no_forward_data"] += 1
                continue
            x_px, x_date, style = float(opens[x]), dates[x], "tstop25"

        prev_nom = float(daily["close_nom"].iloc[j - 1]) if j >= 1 else np.nan
        prem = (r["offer_price"] / prev_nom - 1.0) \
            if np.isfinite(prev_nom) and prev_nom > 0 and np.isfinite(r["offer_price"]) \
            else np.nan

        if e_date >= OOS_START:                      # OOS: count, never score
            oos.append({"symbol": sym, "an_date": str(an_ts.date()),
                        "entry_date": str(e_date.date()), "style": style,
                        "has_offer_px": bool(np.isfinite(r["offer_price"]))})
            continue

        e = e_open * (1 + SLIP)
        xx = x_px * (1 - SLIP)
        qty = int(NOTIONAL // e_open)
        if qty <= 0 or not (e > 0):
            cnt["qty_zero"] += 1
            continue
        bv, sv = qty * e, qty * xx
        cost = FUTURES_RT(bv, sv)
        trades.append({
            "symbol": sym, "an_date": str(an_ts.date()),
            "entry_date": str(e_date.date()), "exit_date": str(x_date.date()),
            "year": int(e_date.year), "style": style,
            "offer_price": round(float(r["offer_price"]), 2)
                           if np.isfinite(r["offer_price"]) else None,
            "premium": round(float(prem), 4) if np.isfinite(prem) else None,
            "open_unslipped": round(e_open, 2), "qty": qty,
            "net_bps": round(float(1e4 * (qty * (xx - e) - cost)
                                   / (qty * e_open)), 2)})
    return trades, oos, cnt


def boot_ci(x, n=2000, seed=11):
    rng = np.random.default_rng(seed)
    m = rng.choice(x, size=(n, len(x)), replace=True).mean(axis=1)
    return round(float(np.percentile(m, 2.5)), 1), \
           round(float(np.percentile(m, 97.5)), 1)


def metrics_block(df):
    bps = df["net_bps"].to_numpy(dtype=float)
    se = bps.std(ddof=1) / np.sqrt(len(bps)) if len(bps) > 1 else np.nan
    losses = bps[bps <= 0].sum()
    pf = bps[bps > 0].sum() / abs(losses) if losses else float("inf")
    top5 = df.groupby("symbol")["net_bps"].sum().nlargest(5).index
    excl = df[~df["symbol"].isin(top5)]["net_bps"]
    lo, hi = (boot_ci(bps) if len(bps) > 1 else (None, None))
    return {"n": int(len(bps)),
            "mean": round(float(bps.mean()), 1),
            "t": round(float(bps.mean() / se), 2) if se and se > 0 else None,
            "wr": round(float((bps > 0).mean()), 3),
            "pf": round(float(pf), 2),
            "by_year": {int(y): round(float(v["net_bps"].mean()), 1)
                        for y, v in df.groupby("year")},
            "excl_top5_mean": round(float(excl.mean()), 1),
            "boot_ci": [lo, hi]}


def tv_rank_lookup():
    if not DPER_CACHE.exists():
        return {}
    p = pd.read_parquet(DPER_CACHE)
    p["year"] = p["date"].dt.year
    med = p.groupby(["year", "SYMBOL"])["TTL_TRD_QNTY"].median().reset_index()
    med["rank"] = med.groupby("year")["TTL_TRD_QNTY"].rank(ascending=False,
                                                           method="min")
    return {(r.SYMBOL, int(r.year)): float(r.rank) for r in med.itertuples()}


if __name__ == "__main__":
    ev_raw, n_lines, n_matched = build_events()
    ev = dedup_events(ev_raw)
    syms = set(universe("all210"))
    ev_in = ev[ev["symbol"].isin(syms)].reset_index(drop=True)

    recmap = load_recmap()
    print(f"lines={n_lines} matched_lines={n_matched} "
          f"raw_events={len(ev_raw)} deduped={len(ev)} "
          f"in_universe={len(ev_in)} ca_buyback_syms={len(recmap)}", flush=True)

    payloads = [(s, g.to_dict("records"),
                 recmap.get(s, np.array([], dtype="datetime64[ns]")))
                for s, g in ev_in.groupby("symbol")]
    trades, oos_ev, tot_cnt = [], [], Counter()
    with Pool(min(8, os.cpu_count())) as pool:
        for t_, o_, c_ in pool.imap_unordered(run_symbol, payloads, chunksize=1):
            trades.extend(t_)
            oos_ev.extend(o_)
            tot_cnt.update(c_)
    tr = pd.DataFrame(trades)
    if tr.empty:
        sys.exit("no IS trades formed — aborting before outputs")

    assert pd.to_datetime(tr["entry_date"]).max() < OOS_START

    ranks = tv_rank_lookup()
    tr["tv_rank"] = [ranks.get((r.symbol, r.year)) for r in tr.itertuples()]
    tr.to_json(RESULTS_DIR / "i20i_buyback_is_trades.json.gz",
               orient="records", compression="gzip")

    arms = {"all": np.ones(len(tr), bool),
            "prem>=3%": tr["premium"].fillna(-9).ge(0.03).to_numpy(),
            "prem>=5%": tr["premium"].fillna(-9).ge(0.05).to_numpy()}
    blocks = {name: metrics_block(tr[mask]) for name, mask in arms.items()}

    # ---------------- diagnostics -------------------------------------------
    prem_finite = tr.loc[tr["premium"].notna(), "premium"].to_numpy()
    dec = (np.percentile(prem_finite, [10, 20, 30, 40, 50, 60, 70, 80, 90])
           if len(prem_finite) else [])
    oos_df = pd.DataFrame(oos_ev)
    oos_by_year = (oos_df.dropna(subset=["entry_date"])
                   .assign(y=lambda d: pd.to_datetime(d["entry_date"]).dt.year)
                   ["y"].value_counts().sort_index().to_dict()) \
        if not oos_df.empty and oos_df["entry_date"].notna().any() else {}
    ev_yr = ev_in["an_ts"].dt.year.value_counts().sort_index()

    rng = np.random.default_rng(5)
    sample_idx = rng.choice(len(ev_in), size=min(10, len(ev_in)), replace=False)
    samples = [f"{ev_in.iloc[i]['symbol']} {ev_in.iloc[i]['an_ts'].date()} "
               f"px={ev_in.iloc[i]['offer_price']}: "
               f"{ev_in.iloc[i]['att'][:170]}"
               for i in sample_idx]

    diag = {
        "announcement_files_lines_scanned": n_lines,
        "matched_lines": n_matched,
        "raw_events": int(len(ev_raw)),
        "deduped_events_45d": int(len(ev)),
        "deduped_events_in_all210": int(len(ev_in)),
        "events_per_an_year": {int(k): int(v) for k, v in ev_yr.items()},
        "offer_px_parse_rate_in_universe":
            round(float(ev_in["offer_price"].notna().mean()), 3),
        "premium_available_rate_is_trades":
            round(float(tr["premium"].notna().mean()), 3),
        "premium_deciles_p10..p90":
            [round(float(v), 4) for v in dec],
        "exit_style_split": tr["style"].value_counts().to_dict(),
        "skip_counters": dict(tot_cnt),
        "median_tv_rank_is_trades":
            round(float(tr["tv_rank"].median()), 1)
            if tr["tv_rank"].notna().any() else None,
        "tv_rank_q25_q75":
            [round(float(tr["tv_rank"].quantile(q)), 1)
             for q in (0.25, 0.75)] if tr["tv_rank"].notna().any() else None,
        "oos_window_events_not_scored_total":
            int(sum(v for k, v in oos_by_year.items())),
        "oos_window_events_by_entry_year": {int(k): int(v)
                                            for k, v in oos_by_year.items()},
    }

    lines = ["# I20-i buyback tender-drift IS sweep (LONG futures, ann->rec-date, net)",
             "",
             "| arm | n | mean | t | WR | PF | 2022 | 2023 | 2024 | exTop5 | bootCI |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, m in blocks.items():
        by = m.get("by_year", {})
        ci = m.get("boot_ci", [None, None])
        lines.append(
            f"| {name} | {m['n']} | {m['mean']} | {m['t']} | {m['wr']} | "
            f"{m['pf']} | {by.get(2022,'-')} | {by.get(2023,'-')} | "
            f"{by.get(2024,'-')} | "
            f"{'-' if m['excl_top5_mean'] != m['excl_top5_mean'] else m['excl_top5_mean']} | "
            f"{ci[0]},{ci[1]} |")
    lines += ["", "## Diagnostics",
              "", "```json",
              json.dumps(diag, indent=1), "```", "",
              "## Sample matched texts (10)", ""]
    lines += [f"{k+1}. {s}" for k, s in enumerate(samples)]
    md = "\n".join(lines) + "\n"

    (RESULTS_DIR / "i20i_buyback_is.md").write_text(md)
    (RESULTS_DIR / "i20i_buyback_is.json").write_text(
        json.dumps({"arms": blocks, "diagnostics": diag}, indent=1))
    print(md)
