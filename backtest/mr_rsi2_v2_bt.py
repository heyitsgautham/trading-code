"""Wave-2 refinement of daily RSI(2) mean-reversion (wave-1: mr_rsi2_bt.py,
results/mr_rsi2_report.json). Base arm (control, reproduced here exactly):
  RSI(2)<5 at close & close>SMA200(stock), liquid-50, enter next day open
  (futures, 3bp/side slip, notional 1L), exit target +1.0% intraday touch,
  hard stop -4% touch, time-stop 5d. Long only (repo lesson: shorts lose).

GOAL: fix 2023 (IS WR 68.5% but avg_net_bps -9.8 -- profitable win rate,
losing trade) while keeping WR>=60% and net>0 in every IS year (2022-24).

STRICT selection protocol (multiple-comparison discipline):
  - Tune/select ONLY on IS (entry_time < 2025-01-01).
  - Eligibility: IS WR>=60% overall AND WR>=60% in each IS year AND
    avg_net_bps>0 in each IS year (2022,2023,2024) AND n_IS>=150.
  - Per-year table uses EXIT year (matches engine.metrics.summarize's
    convention -- verified this is what wave-1's report numbers use: the
    given "2023 -10bps" matches LONG_X5_sma200|tgt1.0_S4.0_TS5's per_year
    2023 block exactly, which is exit-year grouped).
  - Rank qualifying arms by min-IS-year net bps (maximin), tiebreak pooled
    IS net bps. Only the top 5 get OOS computed. No re-selection after OOS.

Two-stage IS-only grid (prune for runtime, axes per the refinement brief):
  Stage 1 (entry axes, base exit fixed at target+1.0%/stop-4%/ts5d,
  universe=liquid50): market regime {none, nifty>sma200, stock>sma200(base),
  both} x VIX regime {none, vix>sma10, vix<sma10} x entry style {open(base),
  limit@close, limit@close-0.5%} x entry threshold {RSI2<3/5/8, RSI3<5/10,
  Connors RSI2 2-day-sum<35} = 4*3*3*6 = 216 arms. Ranked by maximin score
  (relaxed: n_IS>=150 & WR_IS>=60%, full every-year constraint not required
  yet -- that's what stage 2's exit tuning is for).

  Stage 2 (exit axes, on the best 3 stage-1 entry/regime combos): target
  {0.75,1.0,1.25,1.5}% or {0.5,0.75}xATR(14)daily x stop {-3,-4,-5}% or
  -2xATR x time-stop {3,5,8}d = 6*4*3 = 72 exit specs, x universe
  {liquid50(base), liquid30} = 144 arms per combo x 3 combos = 432 arms.

  Total pool = 216 + 432 = 648 arms, all IS-ranked together; top 5 by the
  eligibility+maximin rule get one-shot OOS.

Fill honesty (same conventions as wave-1): signal on day i's closed daily
bar -> earliest possible fill day i+1. market-at-open: fill = day-i+1 open.
limit styles: fill only if day-i+1 low touches the limit level (signal day's
close, or close-0.5%); entry = min(open, level) (gap-through favors the
trader). Unfilled signals are simply skipped (not queued). Exit: gap-through
stop/target fills at the open; both touched same day -> stop wins
(conservative); exit checks start the day AFTER entry. ATR-scaled exits use
ATR(14) (Wilder) as of the signal day (last closed bar before entry), held
fixed for that trade. 3bp/side slippage + futures route costs on every fill.

Usage: PYTHONPATH=backtest python3.11 mr_rsi2_v2_bt.py
"""
import json
import time as _time

import numpy as np
import pandas as pd

from engine import metrics
from engine.costs import ROUTES
from engine.data import DATA_DIR, RESULTS_DIR, load_1m, universe
from engine.metrics import _block

futures_rt = ROUTES["futures"]["fn"]

NOTIONAL = 100_000
SLIP = 0.0003          # 3bp/side
IDX_DIR = DATA_DIR.parent / "idx_1m"
CFG = {"notional": NOTIONAL,
       "window": {"is": ["2022-01-01", "2025-01-01"],
                  "oos": ["2025-01-01", "2026-12-31"]}}
MIN_IS_TRADES = 150
IS_YEARS = ("2022", "2023", "2024")

BASE_EXIT = ("pct", 1.0, "pct", 4.0, 5, "tgt1.0pct_stop4.0pct_ts5")
BASE_TAG = "rsi2_5|stock|none|open"   # == wave-1 control arm

THRESHOLDS = ["rsi2_3", "rsi2_5", "rsi2_8", "rsi3_5", "rsi3_10", "connors35"]
REGIMES = ["none", "nifty", "stock", "both"]
VIX_REGIMES = ["none", "vix_above", "vix_below"]
STYLES = ["open", "limit_close", "limit_close_m0.5"]

TARGETS = [("pct", 0.75), ("pct", 1.0), ("pct", 1.25), ("pct", 1.5),
           ("atr", 0.5), ("atr", 0.75)]
STOPS = [("pct", 3.0), ("pct", 4.0), ("pct", 5.0), ("atr", 2.0)]
TS_VALS = [3, 5, 8]


def build_exit_grid():
    specs = []
    for ttype, tval in TARGETS:
        for stype, sval in STOPS:
            for TS in TS_VALS:
                ttag = f"{tval}pct" if ttype == "pct" else f"{tval}xATR"
                stag = f"{sval}pct" if stype == "pct" else f"{sval}xATR"
                specs.append((ttype, tval, stype, sval, TS,
                              f"tgt{ttag}_stop{stag}_ts{TS}"))
    return specs


EXIT_GRID = build_exit_grid()   # 72 specs, includes BASE_EXIT's shape


def rsi(close, n):
    """Wilder RSI (RMA smoothing) -- same formula as mr_rsi2_bt.py."""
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


def daily_bars(sym):
    raw = load_1m(sym, ca_adjust=True, muhurat_filter=True, cache=True)
    d = raw["datetime"].dt.date.rename("date")
    g = raw.groupby(d, sort=True)
    out = pd.DataFrame({
        "open": g["open"].first(), "high": g["high"].max(),
        "low": g["low"].min(), "close": g["close"].last(),
    }).reset_index()
    return out


def load_index_daily(sym):
    df = pd.read_parquet(IDX_DIR / f"{sym}.parquet")
    dt = pd.to_datetime(df["timestamp"] + 19800, unit="s")
    d = dt.dt.date.rename("date")
    g = df.groupby(d, sort=True)
    return pd.DataFrame({"close": g["close"].last()}).reset_index()


def build_index_regimes():
    nifty = load_index_daily("NIFTY")
    nifty["sma200"] = nifty["close"].rolling(200, min_periods=200).mean()
    nifty_above = pd.Series((nifty["close"] > nifty["sma200"]).to_numpy(),
                             index=nifty["date"].to_numpy())

    vix = load_index_daily("INDIAVIX")
    vix["sma10"] = vix["close"].rolling(10, min_periods=10).mean()
    vix_above = pd.Series((vix["close"] > vix["sma10"]).to_numpy(),
                           index=vix["date"].to_numpy())
    vix_below = pd.Series((vix["close"] < vix["sma10"]).to_numpy(),
                           index=vix["date"].to_numpy())
    return nifty_above, vix_above, vix_below


def align(series_bool, dates):
    return series_bool.reindex(dates).ffill().fillna(False).to_numpy()


def record_trade(bucket, sym, entry_date, entry_px, exit_date, exit_px, qty):
    buy_val, sell_val = entry_px * qty, exit_px * qty
    gross = (exit_px - entry_px) * qty
    cost = futures_rt(buy_val, sell_val)
    bucket.append({
        "symbol": sym, "dir": "LONG", "entry_time": str(entry_date),
        "exit_time": str(exit_date), "entry_px": entry_px, "exit_px": exit_px,
        "qty": qty, "gross": gross, "costs": cost, "net": gross - cost,
    })


def entry_fill(style, open_, low, close, i):
    """Returns (filled, raw_entry_price) for a signal from day i-1 executed
    on day i."""
    if style == "open":
        return True, open_[i]
    level = close[i - 1] if style == "limit_close" else close[i - 1] * 0.995
    if low[i] <= level:
        return True, min(open_[i], level)
    return False, None


def simulate_arm(sym, dates, open_, high, low, close, atr, entry_signal,
                  style, exit_specs, tags, arm_trades):
    """One (symbol, entry-signal, style) day-loop managing len(exit_specs)
    parallel exit configs -- shares the OHLC walk across exits."""
    n = len(close)
    N = len(exit_specs)
    pos_px = [None] * N
    pos_i = [None] * N
    pos_qty = [None] * N
    pos_atr = [None] * N
    for i in range(1, n):
        sig_prev = entry_signal[i - 1]
        for ci in range(N):
            was_open = pos_px[ci] is not None
            if was_open:
                ttype, tval, stype, sval, TS, _tag = exit_specs[ci]
                entry_px = pos_px[ci]
                entry_i = pos_i[ci]
                eatr = pos_atr[ci]
                stop_px = entry_px * (1 - sval / 100.0) if stype == "pct" \
                    else entry_px - sval * eatr
                target_px = entry_px * (1 + tval / 100.0) if ttype == "pct" \
                    else entry_px + tval * eatr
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
                    exit_fill = exit_raw * (1 - SLIP)
                    record_trade(arm_trades[tags[ci]], sym, dates[entry_i],
                                 entry_px, dates[i], exit_fill, pos_qty[ci])
                    pos_px[ci] = None
            if (not was_open) and sig_prev:
                filled, raw_entry = entry_fill(style, open_, low, close, i)
                if filled:
                    entry_px = raw_entry * (1 + SLIP)
                    qty = int(NOTIONAL // entry_px)
                    if qty > 0:
                        pos_px[ci] = entry_px
                        pos_i[ci] = i
                        pos_qty[ci] = qty
                        pos_atr[ci] = atr[i - 1]
    for ci in range(N):
        if pos_px[ci] is not None:
            exit_fill = close[-1] * (1 - SLIP)
            record_trade(arm_trades[tags[ci]], sym, dates[pos_i[ci]],
                         pos_px[ci], dates[-1], exit_fill, pos_qty[ci])


def get_regime_mask(sd, regime):
    if regime == "none":
        return np.ones(len(sd["close"]), dtype=bool)
    if regime == "nifty":
        return sd["nifty_above"]
    if regime == "stock":
        return sd["stock_above"]
    return sd["stock_above"] & sd["nifty_above"]      # both


def get_vix_mask(sd, vix):
    if vix == "none":
        return np.ones(len(sd["close"]), dtype=bool)
    return sd["vix_above"] if vix == "vix_above" else sd["vix_below"]


def get_threshold_sig(sd, name):
    if name == "rsi2_3":
        return sd["rsi2"] < 3
    if name == "rsi2_5":
        return sd["rsi2"] < 5
    if name == "rsi2_8":
        return sd["rsi2"] < 8
    if name == "rsi3_5":
        return sd["rsi3"] < 5
    if name == "rsi3_10":
        return sd["rsi3"] < 10
    return sd["cum2"] < 35                            # connors35


def build_sym_data(syms, nifty_above, vix_above, vix_below):
    sym_data = {}
    for sym in syms:
        try:
            d = daily_bars(sym)
        except FileNotFoundError:
            continue
        if len(d) < 210:
            continue
        close = d["close"].to_numpy()
        open_ = d["open"].to_numpy()
        high = d["high"].to_numpy()
        low = d["low"].to_numpy()
        dates = d["date"].to_numpy()
        rsi2 = rsi(d["close"], 2)
        rsi3 = rsi(d["close"], 3)
        cum2 = rsi2 + np.concatenate(([np.nan], rsi2[:-1]))
        sma200 = d["close"].rolling(200, min_periods=200).mean().to_numpy()
        sym_data[sym] = {
            "dates": dates, "open": open_, "high": high, "low": low,
            "close": close, "rsi2": rsi2, "rsi3": rsi3, "cum2": cum2,
            "atr": atr14(high, low, close),
            "stock_above": close > sma200,
            "nifty_above": align(nifty_above, dates),
            "vix_above": align(vix_above, dates),
            "vix_below": align(vix_below, dates),
        }
    return sym_data


def light_full(trades):
    if not trades:
        return {"is": {"trades": 0}, "oos": {"trades": 0}, "per_year": {}}
    t = pd.DataFrame(trades)
    t["net_bps"] = 1e4 * t["net"] / (t["entry_px"] * t["qty"])
    oos_start = CFG["window"]["oos"][0]
    per_year = {y: _block(g, NOTIONAL)
                for y, g in t.groupby(t["exit_time"].str[:4])}
    return {"is": _block(t[t["entry_time"] < oos_start], NOTIONAL),
            "oos": _block(t[t["entry_time"] >= oos_start], NOTIONAL),
            "per_year": per_year}


def eligible(light):
    isb = light["is"]
    if isb.get("trades", 0) < MIN_IS_TRADES:
        return False
    if (isb.get("win_rate_pct") or 0) < 60:
        return False
    for y in IS_YEARS:
        yb = light["per_year"].get(y)
        if not yb or yb.get("trades", 0) == 0:
            return False
        if (yb.get("win_rate_pct") or 0) < 60:
            return False
        if (yb.get("avg_net_bps") if yb.get("avg_net_bps") is not None else -1e9) <= 0:
            return False
    return True


def maximin_score(light):
    vals = [light["per_year"][y]["avg_net_bps"] for y in IS_YEARS
            if y in light["per_year"] and light["per_year"][y].get("avg_net_bps") is not None]
    return min(vals) if len(vals) == 3 else -1e9


def pooled_is_bps(light):
    return light["is"].get("avg_net_bps") if light["is"].get("avg_net_bps") is not None else -1e9


def main():
    t0 = _time.time()
    syms50 = universe("liquid50")
    syms30 = universe("liquid30")
    nifty_above, vix_above, vix_below = build_index_regimes()
    sym_data = build_sym_data(syms50, nifty_above, vix_above, vix_below)
    print(f"[{_time.time()-t0:.0f}s] loaded {len(sym_data)}/{len(syms50)} symbols")

    # ---------------- STAGE 1: entry axes, base exit, liquid50 ----------
    stage1_meta = {}         # tag -> (threshold, regime, vix, style)
    arm_trades_s1 = {}
    for th in THRESHOLDS:
        for regime in REGIMES:
            for vix in VIX_REGIMES:
                for style in STYLES:
                    tag = f"{th}|{regime}|{vix}|{style}"
                    stage1_meta[tag] = (th, regime, vix, style)
                    arm_trades_s1[tag] = []

    for sym, sd in sym_data.items():
        for th in THRESHOLDS:
            th_sig = get_threshold_sig(sd, th)
            for regime in REGIMES:
                r_mask = get_regime_mask(sd, regime)
                sig_r = th_sig & r_mask
                for vix in VIX_REGIMES:
                    v_mask = get_vix_mask(sd, vix)
                    sig_rv = sig_r & v_mask
                    for style in STYLES:
                        tag = f"{th}|{regime}|{vix}|{style}"
                        simulate_arm(sym, sd["dates"], sd["open"], sd["high"],
                                     sd["low"], sd["close"], sd["atr"], sig_rv,
                                     style, [BASE_EXIT], [tag], arm_trades_s1)
    print(f"[{_time.time()-t0:.0f}s] stage 1 done: {len(stage1_meta)} arms")

    light_s1 = {tag: light_full(trades) for tag, trades in arm_trades_s1.items()}
    stage1_ranked = sorted(
        stage1_meta.keys(),
        key=lambda tg: (-maximin_score(light_s1[tg]), -pooled_is_bps(light_s1[tg])))
    # relaxed stage-1 gate: enough IS trades + decent overall WR (full
    # every-year net>0 constraint is what stage 2's exit tuning targets)
    stage1_candidates = [tg for tg in stage1_ranked
                         if light_s1[tg]["is"].get("trades", 0) >= MIN_IS_TRADES
                         and (light_s1[tg]["is"].get("win_rate_pct") or 0) >= 60]
    top3_entry = (stage1_candidates or stage1_ranked)[:3]
    print("top3 entry/regime combos carried to stage 2:", top3_entry)

    # ---------------- STAGE 2: exit axes x universe, on top3 entries -----
    stage2_meta = {}
    arm_trades_s2 = {}
    for entry_tag in top3_entry:
        th, regime, vix, style = stage1_meta[entry_tag]
        for uni_name, syms in (("liquid50", syms50), ("liquid30", syms30)):
            tags_here = []
            for spec in EXIT_GRID:
                tag = f"{entry_tag}||{uni_name}||{spec[5]}"
                stage2_meta[tag] = (th, regime, vix, style, uni_name, spec)
                arm_trades_s2[tag] = []
                tags_here.append(tag)
            for sym in syms:
                sd = sym_data.get(sym)
                if sd is None:
                    continue
                th_sig = get_threshold_sig(sd, th)
                sig = th_sig & get_regime_mask(sd, regime) & get_vix_mask(sd, vix)
                simulate_arm(sym, sd["dates"], sd["open"], sd["high"], sd["low"],
                             sd["close"], sd["atr"], sig, style, EXIT_GRID,
                             tags_here, arm_trades_s2)
    print(f"[{_time.time()-t0:.0f}s] stage 2 done: {len(stage2_meta)} arms")

    light_s2 = {tag: light_full(trades) for tag, trades in arm_trades_s2.items()}

    # ---------------- pool + final selection (IS-only) --------------------
    pool_light = {**light_s1, **light_s2}
    pool_desc = {}
    for tag, (th, regime, vix, style) in stage1_meta.items():
        pool_desc[tag] = (f"RSI-thresh={th} regime={regime} vix={vix} style={style} "
                          f"| exit={BASE_EXIT[5]} | universe=liquid50")
    for tag, (th, regime, vix, style, uni_name, spec) in stage2_meta.items():
        pool_desc[tag] = (f"RSI-thresh={th} regime={regime} vix={vix} style={style} "
                          f"| exit={spec[5]} | universe={uni_name}")

    eligible_pool = [tg for tg, lt in pool_light.items() if eligible(lt)]
    print(f"[{_time.time()-t0:.0f}s] {len(eligible_pool)}/{len(pool_light)} arms clear "
          f"full every-IS-year constraint")

    ranked_eligible = sorted(eligible_pool,
                             key=lambda tg: (-maximin_score(pool_light[tg]),
                                            -pooled_is_bps(pool_light[tg])))
    top5 = ranked_eligible[:5]

    # base-arm control (must exist in stage1 pool verbatim)
    base_light = light_s1[BASE_TAG]

    arms_trades_lookup = {**arm_trades_s1, **arm_trades_s2}
    report_tags = list(dict.fromkeys(top5 + [BASE_TAG]))
    full_stats = {tg: metrics.summarize(pd.DataFrame(arms_trades_lookup[tg]), CFG)
                  for tg in report_tags}

    # stage-1 sweep summary table: top 10 combos that actually CLEAR the
    # every-IS-year constraint (WR>=60% + net>0/yr, base exit), ranked by
    # maximin IS-year net bps. (Raw maximin over all 216 arms surfaces tiny-n
    # combos like rsi3_5|.../limit_close_m0.5 with n_IS<30 -- huge bps on
    # a handful of trades, not a usable signal -- so we gate on eligibility
    # first, same rule as final selection.)
    stage1_clearing = [tg for tg in stage1_ranked if eligible(light_s1[tg])]
    stage1_top10 = stage1_clearing[:10] if stage1_clearing else stage1_ranked[:10]

    def row_light(tg, light):
        isb = light["is"]
        row = {"n_IS": isb.get("trades", 0), "WR_IS": isb.get("win_rate_pct"),
               "bps_IS": isb.get("avg_net_bps"), "t_IS": isb.get("tstat")}
        for y in IS_YEARS:
            yb = light["per_year"].get(y, {})
            row[f"WR_{y}"] = yb.get("win_rate_pct")
            row[f"bps_{y}"] = yb.get("avg_net_bps")
            row[f"n_{y}"] = yb.get("trades", 0)
        row["clears_constraint"] = eligible(light)
        return row

    stage1_summary = {tg: {"desc": pool_desc[tg], **row_light(tg, light_s1[tg])}
                      for tg in stage1_top10}

    # liquid-30 sensitivity check on the top5 (house rule 4 extended one level
    # further: does the edge survive restricting to the MOST liquid 30, or is
    # it partly an illiquidity mirage within liquid-50 itself, ranks 31-50?)
    def liquid30_check(tg):
        if tg not in stage2_meta:
            return None      # top5 are always stage-2 arms in practice
        th, regime, vix, style, uni_name, spec = stage2_meta[tg]
        trades = []
        for sym in syms30:
            sd = sym_data.get(sym)
            if sd is None:
                continue
            th_sig = get_threshold_sig(sd, th)
            sig = th_sig & get_regime_mask(sd, regime) & get_vix_mask(sd, vix)
            simulate_arm(sym, sd["dates"], sd["open"], sd["high"], sd["low"],
                         sd["close"], sd["atr"], sig, style, [spec], ["x"],
                         {"x": trades})
        lt = light_full(trades)
        return {"is": lt["is"], "oos": lt["oos"], "per_year": lt["per_year"]}

    top5_report = {}
    for tg in top5:
        fs = full_stats[tg]
        top5_report[tg] = {
            "desc": pool_desc[tg],
            "is": fs.get("is"), "oos": fs.get("oos"),
            "per_year": fs.get("per_year"),
            "headline": fs.get("headline"),
            "liquid30_sensitivity": liquid30_check(tg),
        }

    base_report = {
        "desc": pool_desc[BASE_TAG],
        "is": full_stats[BASE_TAG].get("is"),
        "oos": full_stats[BASE_TAG].get("oos"),
        "per_year": full_stats[BASE_TAG].get("per_year"),
        "headline": full_stats[BASE_TAG].get("headline"),
    }

    report = {
        "strategy": "daily RSI(2) mean-reversion wave-2 refinement (long only)",
        "base_arm_wave1": pool_desc[BASE_TAG],
        "window": CFG["window"], "notional": NOTIONAL, "slippage_bp": 3.0,
        "costs": "futures",
        "selection_protocol": "IS-only (entry_time<2025-01-01); eligibility = "
            "WR_IS>=60% overall AND WR>=60% AND avg_net_bps>0 in each of "
            "2022/2023/2024 (exit-year grouped, matches wave-1 convention) "
            "AND n_IS>=150; ranked by maximin IS-year net bps, tiebreak "
            "pooled IS net bps; OOS computed only for the top 5 after selection.",
        "n_stage1_arms": len(stage1_meta), "n_stage2_arms": len(stage2_meta),
        "n_pool_arms": len(pool_light), "n_eligible": len(eligible_pool),
        "top3_entry_combos_to_stage2": [
            {"tag": tg, "desc": pool_desc[tg]} for tg in top3_entry],
        "stage1_top10_by_maximin": stage1_summary,
        "top5_final_arms": top5_report,
        "base_arm_control": base_report,
    }
    out = RESULTS_DIR / "mr_rsi2_v2_report.json"
    out.write_text(json.dumps(report, indent=1, default=str))
    print(f"[{_time.time()-t0:.0f}s] saved {out}")

    print("\n=== STAGE-1 TOP 10 (maximin IS-year net bps) ===")
    for tg in stage1_top10:
        lt = light_s1[tg]
        print(tg, "clears=" ,eligible(lt), "n_IS=", lt["is"].get("trades"),
              "WR_IS=", lt["is"].get("win_rate_pct"), "bps_IS=", lt["is"].get("avg_net_bps"),
              {y: (lt["per_year"].get(y, {}).get("win_rate_pct"),
                   lt["per_year"].get(y, {}).get("avg_net_bps")) for y in IS_YEARS})

    print("\n=== TOP 5 FINAL ARMS (IS-selected, one-shot OOS) ===")
    for tg in top5:
        print(tg, "->", pool_desc[tg])
        print("  IS:", full_stats[tg]["is"], "\n  OOS:", full_stats[tg]["oos"])

    print("\n=== BASE ARM CONTROL ===")
    print(pool_desc[BASE_TAG])
    print("  IS:", base_report["is"], "\n  OOS:", base_report["oos"])
    print(f"\ntotal runtime {_time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
