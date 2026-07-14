"""Final consolidation of the RSI(2) mean-reversion family (wave-1:
mr_rsi2_bt.py, wave-2: mr_rsi2_v2_bt.py, audit: mr_rsi2_verify.py +
data/fut_oi.csv). Four finalist arms, all long, futures execution (3bp/side
default slip, 1L notional), run on liquid50 AND liquid30 with the audit's
per-symbol futures-listing gate applied to every entry.

Arms (specs fixed by the consolidation brief, logic reused verbatim from
wave-2's simulate_arm/entry_fill/rsi/atr14/load_index_daily -- see that file
for the original grid this is a fixed slice of):
  F1_base:        RSI(2)<5 & close>SMA200(stock), open entry, target +1.0%,
                   stop -4%, ts5d.                 [== wave-2 BASE_TAG/base_arm_control]
  F2_base_wide:    same as F1, target +1.5%.       [new: not in wave-1/wave-2 pool]
  F3_refined:      RSI(2)<5 & close>SMA200 & VIX>SMA10(VIX), limit entry at
                   signal-close-0.5%, target 0.75xATR14, stop 2xATR14, ts8d.
                   [== wave-2 top5 arm "rsi2_5|stock|vix_above|limit_close_m0.5
                   |tgt0.75xATR_stop2.0xATR_ts8"]
  F4_refined_alt:  RSI(3)<10, same regime/entry style as F3, target 0.75xATR14,
                   stop -5%, ts8d.                 [== wave-2 top5 arm
                   "rsi3_10|...|tgt0.75xATR_stop5.0pct_ts8"]

Listing gate (audit issue #1): fut_oi.csv's per-symbol first-appearance date
is used as a hard floor on entry eligibility -- same derivation as
mr_rsi2_verify.py's C3b poke (`fut_oi.groupby("symbol")["date"].min()`), not
hand-hardcoded per symbol.

VIX regime (per consolidation brief): idx_1m/INDIAVIX.parquet (1m spot,
resampled to daily close), NOT the buggy idx/INDIAVIX_daily.csv.gz -- same
as wave-2's build_index_regimes/load_index_daily.

Fill honesty (identical conventions to wave-1/wave-2): exit checks start the
day after entry (structural -- entry happens at the end of a day's processing,
exit-checks for that position first run the following iteration); gap-through
level fills at the open; stop-and-target-same-day -> stop wins; ATR held
fixed from the signal day (day before entry); ~~no repaint~~ (signal formed
on closed daily bar i-1, earliest fill day i).

Sensitivities (S1-S4, computed for all 4 arms on liquid50-gated since it's
cheap given data is already loaded once):
  S1: entry at day-i's 09:30 1m open instead of 09:15 daily open (F1/F2);
      for F3/F4 (limit orders) additionally restrict the fill-low check to
      bars >=09:30 (drops the 09:15-09:29 auction print from the touch test).
  S2: slip 5bp/side instead of 3bp/side.
  S3: OOS per-symbol net contribution (top 10) + OOS stats with the top-3
      contributor symbols excluded -- computed only for the 2 maximin-OOS-
      year-best arms (liquid50 gated).
  S4: max-concurrent-open-positions distribution per arm (capital-realism
      context only, no cap enforced) -- swept from (entry_time, exit_time)
      trade intervals against the union trading calendar.

Usage: PYTHONPATH=backtest python3.11 mr_rsi2_final_bt.py
"""
import json
import sys
import time as _time
from pathlib import Path

import numpy as np
import pandas as pd

from engine import metrics
from engine.costs import ROUTES
from engine.data import RESULTS_DIR, DATA_DIR, load_1m, universe

futures_rt = ROUTES["futures"]["fn"]

HERE = Path(__file__).resolve().parent
IDX_DIR = DATA_DIR.parent / "idx_1m"

NOTIONAL = 100_000
SLIP = 0.0003          # 3bp/side (base)
CFG = {"notional": NOTIONAL,
       "window": {"is": ["2022-01-01", "2025-01-01"],
                  "oos": ["2025-01-01", "2026-12-31"]}}
OOS_START = CFG["window"]["oos"][0]
T0930 = pd.Timestamp("09:30").time()


# ---- reused verbatim from mr_rsi2_v2_bt.py ---------------------------------
def rsi(close, n):
    """Wilder RSI (RMA smoothing)."""
    d = close.diff()
    up = d.clip(lower=0)
    dn = -d.clip(upper=0)
    ru = up.ewm(alpha=1 / n, adjust=False).mean()
    rd = dn.ewm(alpha=1 / n, adjust=False).mean()
    rs = ru / rd
    return (100 - 100 / (1 + rs)).to_numpy()


def atr14(high, low, close):
    prev_close = np.roll(close, 1)
    prev_close[0] = close[0]
    tr = np.maximum(high - low, np.maximum(np.abs(high - prev_close),
                                            np.abs(low - prev_close)))
    return pd.Series(tr).ewm(alpha=1 / 14, adjust=False).mean().to_numpy()


def load_index_daily(sym):
    df = pd.read_parquet(IDX_DIR / f"{sym}.parquet")
    dt = pd.to_datetime(df["timestamp"] + 19800, unit="s")
    d = dt.dt.date.rename("date")
    g = df.groupby(d, sort=True)
    return pd.DataFrame({"close": g["close"].last()}).reset_index()


def build_vix_regime():
    vix = load_index_daily("INDIAVIX")
    vix["sma10"] = vix["close"].rolling(10, min_periods=10).mean()
    return pd.Series((vix["close"] > vix["sma10"]).to_numpy(),
                      index=vix["date"].to_numpy())


def align(series_bool, dates):
    return series_bool.reindex(dates).ffill().fillna(False).to_numpy()


# ---- listing gate (audit derivation, mr_rsi2_verify.py C3b) ----------------
def load_listing_gate():
    fut_oi = pd.read_csv(HERE / "data" / "fut_oi.csv", parse_dates=["date"])
    first_listed = fut_oi.groupby("symbol")["date"].min()
    return {s: str(d.date()) for s, d in first_listed.items()}


# ---- per-symbol data: daily bars + 09:30 lookups, one 1m load -------------
def build_sym_data(syms, vix_above, listing_gate):
    sym_data = {}
    for sym in syms:
        try:
            raw = load_1m(sym, ca_adjust=True, muhurat_filter=True, cache=True)
        except FileNotFoundError:
            continue
        day = raw["datetime"].dt.date
        t = raw["datetime"].dt.time
        g = raw.groupby(day, sort=True)
        d = pd.DataFrame({
            "date": list(g.groups.keys()),
            "open": g["open"].first().values, "high": g["high"].max().values,
            "low": g["low"].min().values, "close": g["close"].last().values,
        }).sort_values("date").reset_index(drop=True)
        if len(d) < 210:
            continue
        dates = d["date"].to_numpy()
        close = d["close"].to_numpy()
        open_ = d["open"].to_numpy()
        high = d["high"].to_numpy()
        low = d["low"].to_numpy()
        rsi2 = rsi(pd.Series(close), 2)
        rsi3 = rsi(pd.Series(close), 3)
        sma200 = pd.Series(close).rolling(200, min_periods=200).mean().to_numpy()

        raw2 = raw.assign(_d=day, _t=t)
        open0930_s = raw2.loc[raw2["_t"] == T0930].set_index("_d")["open"]
        low0930_s = raw2.loc[raw2["_t"] >= T0930].groupby("_d")["low"].min()
        idx = pd.Index(dates)
        open0930 = open0930_s.reindex(idx).to_numpy(dtype=float)
        low0930 = low0930_s.reindex(idx).to_numpy(dtype=float)

        sym_data[sym] = {
            "dates": dates, "open": open_, "high": high, "low": low, "close": close,
            "rsi2": rsi2, "rsi3": rsi3, "atr": atr14(high, low, close),
            "stock_above": close > sma200,
            "vix_above": align(vix_above, dates),
            "min_entry_date": listing_gate.get(sym),
            "open0930": open0930, "low0930": low0930,
        }
    return sym_data


# ---- finalist arm specs -----------------------------------------------------
ARMS = {
    "F1_base": dict(
        style="open", ttype="pct", tval=1.0, stype="pct", sval=4.0, TS=5,
        sig=lambda sd: (sd["rsi2"] < 5) & sd["stock_above"],
        desc="RSI(2)<5 & close>SMA200 | open entry | target +1.0% | stop -4% | ts5d"),
    "F2_base_wide": dict(
        style="open", ttype="pct", tval=1.5, stype="pct", sval=4.0, TS=5,
        sig=lambda sd: (sd["rsi2"] < 5) & sd["stock_above"],
        desc="RSI(2)<5 & close>SMA200 | open entry | target +1.5% | stop -4% | ts5d"),
    "F3_refined": dict(
        style="limit", ttype="atr", tval=0.75, stype="atr", sval=2.0, TS=8,
        sig=lambda sd: (sd["rsi2"] < 5) & sd["stock_above"] & sd["vix_above"],
        desc="RSI(2)<5 & close>SMA200 & VIX>SMA10(VIX) | limit@close-0.5% "
             "| target 0.75xATR14 | stop 2xATR14 | ts8d"),
    "F4_refined_alt": dict(
        style="limit", ttype="atr", tval=0.75, stype="pct", sval=5.0, TS=8,
        sig=lambda sd: (sd["rsi3"] < 10) & sd["stock_above"] & sd["vix_above"],
        desc="RSI(3)<10 & close>SMA200 & VIX>SMA10(VIX) | limit@close-0.5% "
             "| target 0.75xATR14 | stop -5% | ts8d"),
}


def simulate(sym, sd, spec, slip=SLIP, gate=True,
             entry_open_key="open", entry_low_key="low"):
    """Single-symbol day-loop, single fixed exit spec. entry_open_key/
    entry_low_key select which arrays feed the ENTRY fill test (base: daily
    09:15 open/low; S1: 09:30 1m open / post-09:30 low) -- exits always use
    the daily open/high/low/close, unaffected by the S1 poke."""
    dates, open_, high, low, close = sd["dates"], sd["open"], sd["high"], sd["low"], sd["close"]
    atr = sd["atr"]
    o_arr, l_arr = sd[entry_open_key], sd[entry_low_key]
    sig = spec["sig"](sd)
    style, ttype, tval = spec["style"], spec["ttype"], spec["tval"]
    stype, sval, TS = spec["stype"], spec["sval"], spec["TS"]
    min_entry_date = sd["min_entry_date"] if gate else None

    n = len(close)
    trades = []
    in_pos = False
    entry_i = entry_px = qty = eatr = None
    for i in range(1, n):
        was_open = in_pos
        if in_pos:
            stop_px = entry_px * (1 - sval / 100.0) if stype == "pct" else entry_px - sval * eatr
            target_px = entry_px * (1 + tval / 100.0) if ttype == "pct" else entry_px + tval * eatr
            stop_hit = low[i] <= stop_px
            target_hit = high[i] >= target_px
            exit_raw = None
            if stop_hit:
                exit_raw = open_[i] if open_[i] <= stop_px else stop_px
            elif target_hit:
                exit_raw = open_[i] if open_[i] >= target_px else target_px
            elif (i - entry_i + 1) >= TS:
                exit_raw = close[i]
            if exit_raw is not None:
                exit_fill = exit_raw * (1 - slip)
                buy_val, sell_val = entry_px * qty, exit_fill * qty
                gross = (exit_fill - entry_px) * qty
                cost = futures_rt(buy_val, sell_val)
                trades.append({
                    "symbol": sym, "dir": "LONG", "entry_time": str(dates[entry_i]),
                    "exit_time": str(dates[i]), "entry_px": entry_px, "exit_px": exit_fill,
                    "qty": qty, "gross": gross, "costs": cost, "net": gross - cost})
                in_pos = False
        if (not was_open) and sig[i - 1]:
            if min_entry_date is not None and str(dates[i]) < min_entry_date:
                continue
            raw_o = o_arr[i]
            if raw_o is None or (isinstance(raw_o, float) and np.isnan(raw_o)):
                continue
            if style == "open":
                filled, raw_entry = True, raw_o
            else:
                level = close[i - 1] * 0.995
                l = l_arr[i]
                if not (isinstance(l, float) and np.isnan(l)) and l <= level:
                    filled, raw_entry = True, min(raw_o, level)
                else:
                    filled, raw_entry = False, None
            if filled:
                fill = raw_entry * (1 + slip)
                q = int(NOTIONAL // fill)
                if q > 0:
                    in_pos, entry_i, entry_px, qty, eatr = True, i, fill, q, atr[i - 1]
    if in_pos:
        exit_fill = close[-1] * (1 - slip)
        buy_val, sell_val = entry_px * qty, exit_fill * qty
        gross = (exit_fill - entry_px) * qty
        cost = futures_rt(buy_val, sell_val)
        trades.append({
            "symbol": sym, "dir": "LONG", "entry_time": str(dates[entry_i]),
            "exit_time": str(dates[-1]), "entry_px": entry_px, "exit_px": exit_fill,
            "qty": qty, "gross": gross, "costs": cost, "net": gross - cost})
    return trades


def run_arm(syms, sym_data, spec, slip=SLIP, gate=True,
            entry_open_key="open", entry_low_key="low"):
    trades = []
    for sym in syms:
        sd = sym_data.get(sym)
        if sd is None:
            continue
        trades.extend(simulate(sym, sd, spec, slip=slip, gate=gate,
                                entry_open_key=entry_open_key, entry_low_key=entry_low_key))
    return pd.DataFrame(trades)


def add_bps(t):
    if len(t):
        t = t.copy()
        t["net_bps"] = 1e4 * t["net"] / (t["entry_px"] * t["qty"])
    return t


def concurrency_stats(trades_df, calendar):
    if len(trades_df) == 0:
        return {}
    cal = pd.DatetimeIndex(sorted(pd.Timestamp(d) for d in calendar))
    n = len(cal)
    diff = np.zeros(n + 1)
    for _, r in trades_df.iterrows():
        e, x = pd.Timestamp(r["entry_time"]), pd.Timestamp(r["exit_time"])
        i0 = cal.searchsorted(e, side="left")
        i1 = cal.searchsorted(x, side="right")
        if i0 < n:
            diff[i0] += 1
        if i1 < n:
            diff[i1] -= 1
    concurrent = np.cumsum(diff[:n])
    return {"median": float(np.median(concurrent)), "p90": float(np.percentile(concurrent, 90)),
            "p95": float(np.percentile(concurrent, 95)), "max": int(concurrent.max())}


def main():
    t0 = _time.time()
    listing_gate = load_listing_gate()
    syms50 = universe("liquid50")
    syms30 = set(universe("liquid30"))
    vix_above = build_vix_regime()
    sym_data = build_sym_data(syms50, vix_above, listing_gate)
    print(f"[{_time.time()-t0:.0f}s] loaded {len(sym_data)}/{len(syms50)} symbols "
          f"(listing gate covers {len(listing_gate)} fut_oi symbols)")

    # ---- master 4-arm run, listing-gate ON, liquid50 -----------------------
    arm_trades = {name: run_arm(syms50, sym_data, spec) for name, spec in ARMS.items()}
    print(f"[{_time.time()-t0:.0f}s] base 4-arm simulation done "
          f"({sum(len(v) for v in arm_trades.values())} total trades)")

    master = {}
    for name in ARMS:
        t_all = arm_trades[name]
        t_30 = t_all[t_all["symbol"].isin(syms30)] if len(t_all) else t_all
        master[(name, "liquid50")] = metrics.summarize(t_all, CFG)
        master[(name, "liquid30")] = metrics.summarize(t_30, CFG)

    def maximin_oos(name):
        py = master[(name, "liquid50")].get("per_year", {})
        vals = [py[y]["avg_net_bps"] for y in ("2025", "2026")
                if y in py and py[y].get("trades", 0) > 0 and py[y].get("avg_net_bps") is not None]
        return min(vals) if len(vals) == 2 else -1e9

    ranked = sorted(ARMS.keys(), key=lambda nm: -maximin_oos(nm))
    best2 = ranked[:2]
    print(f"[{_time.time()-t0:.0f}s] maximin-OOS-year ranking (liquid50 gated): {ranked} "
          f"-> best2={best2}")

    # ---- S1: 09:30 entry instead of 09:15 (all 4 arms, liquid50) -----------
    sens_s1 = {}
    for name, spec in ARMS.items():
        t = run_arm(syms50, sym_data, spec, entry_open_key="open0930", entry_low_key="low0930")
        sens_s1[name] = metrics.summarize(t, CFG)
    print(f"[{_time.time()-t0:.0f}s] S1 (09:30 entries) done")

    # ---- S2: 5bp/side slip (all 4 arms, liquid50) ---------------------------
    sens_s2 = {}
    for name, spec in ARMS.items():
        t = run_arm(syms50, sym_data, spec, slip=0.0005)
        sens_s2[name] = metrics.summarize(t, CFG)
    print(f"[{_time.time()-t0:.0f}s] S2 (5bp slip) done")

    # ---- S3: OOS per-symbol contribution + drop-top-3 (best2, liquid50) ----
    sens_s3 = {}
    for name in best2:
        t_all = arm_trades[name]
        oos = t_all[t_all["entry_time"] >= OOS_START] if len(t_all) else t_all
        by_sym = oos.groupby("symbol")["net"].sum().sort_values(ascending=False)
        top10 = {k: round(v) for k, v in by_sym.head(10).items()}
        top3_syms = set(by_sym.head(3).index)
        oos_ex = oos[~oos["symbol"].isin(top3_syms)]
        sens_s3[name] = {
            "oos_top10_symbols_by_net": top10,
            "top3_symbols": list(top3_syms),
            "oos_excl_top3": metrics._block(add_bps(oos_ex), NOTIONAL),
        }
    print(f"[{_time.time()-t0:.0f}s] S3 (OOS concentration) done for {best2}")

    # ---- S4: max concurrent positions (all 4 arms, liquid50) ---------------
    calendar = sorted(set().union(*(set(sd["dates"].tolist()) for sd in sym_data.values())))
    sens_s4 = {name: concurrency_stats(arm_trades[name], calendar) for name in ARMS}
    print(f"[{_time.time()-t0:.0f}s] S4 (concurrency) done")

    report = {
        "strategy": "RSI(2) mean-reversion family — final consolidation (long only)",
        "window": CFG["window"], "notional": NOTIONAL, "base_slippage_bp": 3.0,
        "costs": "futures", "listing_gate": "per-symbol first-appearance date in "
            "data/fut_oi.csv (audit derivation, mr_rsi2_verify.py C3b), applied to ALL entries",
        "arms": {name: spec["desc"] for name, spec in ARMS.items()},
        "master_table": {f"{name}|{uni}": master[(name, uni)]
                          for name in ARMS for uni in ("liquid50", "liquid30")},
        "best2_by_maximin_oos_year_liquid50_gated": best2,
        "sensitivities": {
            "S1_entry_0930": sens_s1,
            "S2_slip_5bp": sens_s2,
            "S3_oos_concentration_best2": sens_s3,
            "S4_max_concurrent_positions": sens_s4,
        },
    }
    out = RESULTS_DIR / "mr_rsi2_final_report.json"
    out.write_text(json.dumps(report, indent=1, default=str))
    print(f"[{_time.time()-t0:.0f}s] saved {out}")

    # ---- console tables ----
    print("\n=== MASTER TABLE (listing-gate ON) ===")
    for name in ARMS:
        for uni in ("liquid50", "liquid30"):
            m = master[(name, uni)]
            isb, oob = m.get("is", {}), m.get("oos", {})
            print(f"{name:16s} {uni:9s} IS  n={isb.get('trades')} WR={isb.get('win_rate_pct')} "
                  f"bps={isb.get('avg_net_bps')} PF={isb.get('profit_factor')} t={isb.get('tstat')}")
            print(f"{'':16s} {'':9s} OOS n={oob.get('trades')} WR={oob.get('win_rate_pct')} "
                  f"bps={oob.get('avg_net_bps')} PF={oob.get('profit_factor')} t={oob.get('tstat')}")

    print(f"\ntotal runtime {_time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
