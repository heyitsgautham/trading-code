"""SMC structure-break backtest: bracket walk, the per-arm trade simulator and
the IS/OOS stats helpers.

Moved out of smc_bt.py unchanged; smc_bt re-exports every name."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from smc_prep import (
    FUT,
    NOTIONAL,
    OOS_START,
    SWING_SIZE,
    load_regime,
)


# ---------------------------------------------------------------- simulation
def bracket_walk(d, j, end_j, direc, sl, tp):
    """Bars j..end_j with active SL/TP; entry filled at open[j]. Gaps fill at
    open, stop-first on ambiguous bars. Returns (idx, raw_px, reason)."""
    o, h, l = d["o"], d["h"], d["l"]
    end_j = min(end_j, d["n"] - 1)
    for k in range(j, end_j + 1):
        if direc == 1:
            if o[k] <= sl: return k, o[k], "sl"
            if l[k] <= sl: return k, sl, "sl"
            if tp is not None:
                if o[k] >= tp: return k, o[k], "tp"
                if h[k] >= tp: return k, tp, "tp"
        else:
            if o[k] >= sl: return k, o[k], "sl"
            if h[k] >= sl: return k, sl, "sl"
            if tp is not None:
                if o[k] <= tp: return k, o[k], "tp"
                if l[k] <= tp: return k, tp, "tp"
    return None


def simulate(d, evs, biases, opp_next, arm, slip):
    """arm: size, tag(BOS|CHoCH|ANY), dir, entry(mkt|retest|ob), stop(swing|
    atrK|ob), rr(float|None), hor(eod|oN|flip), win, zone, vr, adx, align."""
    trades = []
    n = d["n"]
    busy_until = -1
    last_entry_day = -1
    sbias = biases[SWING_SIZE]
    opp = opp_next[arm["size"]][arm["dir"]]
    for e in evs[arm["size"]]:
        if arm["tag"] != "ANY" and e["tag"] != arm["tag"]:
            continue
        if e["dir"] != arm["dir"]:
            continue
        i = e["i"]
        if i <= busy_until or i + 1 >= n:
            continue
        if arm["win"] and not (arm["win"][0] <= d["mod"][i] <= arm["win"][1]):
            continue
        if arm["zone"] is not None:
            z = e["zone"]
            if arm["dir"] == 1 and z > arm["zone"]:
                continue
            if arm["dir"] == -1 and z < 1 - arm["zone"]:
                continue
        if arm["vr"] is not None and e["vr"] < arm["vr"]:
            continue
        if arm["adx"] is not None and not (d["adx"][i] >= arm["adx"]):
            continue
        if arm.get("sweep") and not e["sweep"]:
            continue
        if arm.get("fvg") and not e["fvg"]:
            continue
        if arm.get("brk") is not None and e["brk"] < arm["brk"]:
            continue
        if arm.get("vix") or arm.get("mkt"):
            fl = load_regime().get(d["ts"][i][:10], {})
            if arm.get("vix") and fl.get("vix_hi") is not True:
                continue
            if arm.get("mkt") and fl.get("mkt_up") is not True:
                continue
        if arm.get("gapc") and d["o"][i + 1] <= d["c"][i]:
            continue
        if arm.get("dbias") and d["dbias"][arm["dbias"]][i] != arm["dir"]:
            continue
        if arm["align"] and arm["size"] != SWING_SIZE and sbias[i] != arm["dir"]:
            continue
        eday = d["day_id"][i]
        if eday == last_entry_day:                      # 1 entry/symbol/day
            continue

        direc = arm["dir"]
        # ---- entry fill
        if arm["entry"] == "mkt":
            j, raw_entry = i + 1, d["o"][i + 1]
        elif arm["entry"] == "eodE":            # enter at open of day's last bar
            j = d["day_last"][eday]
            if j <= i:
                continue
            raw_entry = d["o"][j]
        else:
            if arm["entry"].startswith("dip"):
                lim = d["o"][i + 1] * (1 - direc * float(arm["entry"][3:]) / 100)
            else:
                lim = e["level"] if arm["entry"] == "retest" else (
                    e["ob_top"] if direc == 1 else e["ob_bottom"])
            if direc == 1 and lim >= d["c"][i]:
                lim = min(lim, e["level"])
            if direc == -1 and lim <= d["c"][i]:
                lim = max(lim, e["level"])
            j = None
            for k in range(i + 1, min(i + d["val"], n - 1) + 1):
                if direc == 1:
                    if d["o"][k] <= lim: j, raw_entry = k, d["o"][k]; break
                    if d["l"][k] <= lim: j, raw_entry = k, lim; break
                else:
                    if d["o"][k] >= lim: j, raw_entry = k, d["o"][k]; break
                    if d["h"][k] >= lim: j, raw_entry = k, lim; break
            if j is None:
                continue
        jd = d["day_id"][j]
        if arm["hor"] == "eod" and j >= d["day_last"][jd]:
            continue
        if arm.get("pmin") and raw_entry < arm["pmin"]:
            continue

        entry = raw_entry * (1 + direc * slip)
        # ---- stop
        if arm["stop"] == "swing":
            sl_raw = e["opp_level"]
        elif arm["stop"] == "ob":
            sl_raw = e["ob_bottom"] if direc == 1 else e["ob_top"]
        else:
            a = d["a14"][i]
            sl_raw = raw_entry - direc * float(arm["stop"][3:]) * a if a == a else np.nan
        if np.isnan(sl_raw):
            continue
        risk = direc * (raw_entry - sl_raw)
        if risk <= 0 or risk / raw_entry > 0.10:
            continue
        if arm.get("tgt") == "eqh":
            lvl = e["tgt_liq"]     # liquidity-pool target, rr = min-RR floor
            if lvl is None or direc * (lvl - raw_entry) < (arm["rr"] or 1.5) * risk:
                continue
            tp_raw = lvl
        else:
            tp_raw = raw_entry + direc * arm["rr"] * risk if arm["rr"] else None

        # ---- horizon
        if arm["hor"][0] == "c":          # conditional hold: losers out at
            N = int(arm["hor"][1:])       # next open, winners ride to day N
            cur, done = j, None
            for dstep in range(1, N + 1):
                tgt_day = jd + dstep
                if tgt_day > len(d["day_first"]) - 1:
                    done = (n - 1, d["o"][n - 1], "time"); break
                xbar = d["day_first"][tgt_day]
                hit = bracket_walk(d, cur, xbar - 1, direc, sl_raw, tp_raw)
                if hit:
                    done = hit; break
                if dstep == N or direc * (d["o"][xbar] - raw_entry) <= 0:
                    done = (xbar, d["o"][xbar], "time"); break
                cur = xbar
            x, raw_exit, reason = done
            exit_px = raw_exit * (1 - direc * slip)
            qty = NOTIONAL / entry
            gross = direc * (exit_px - entry) * qty
            costs = FUT(entry * qty, exit_px * qty)
            trades.append(dict(sym=d["sym"], dir=direc,
                               entry_time=d["ts"][j], exit_time=d["ts"][x],
                               entry=entry, exit=exit_px, reason=reason,
                               gross=gross, costs=costs, net=gross - costs,
                               net_bps=(gross - costs) / NOTIONAL * 1e4,
                               i=e["i"]))  # ponytail: additive metadata for downstream flag-joining
            busy_until = x
            last_entry_day = eday
            continue
        if arm["hor"] == "eod":
            end_j = d["day_last"][jd] - 1
            tstop_j = d["day_last"][jd]
        elif arm["hor"] == "flip":
            nxt = opp[np.searchsorted(opp, j)] if np.searchsorted(opp, j) < len(opp) else None
            cap_day = min(jd + 20, len(d["day_first"]) - 1)
            cap_j = d["day_first"][cap_day] if cap_day > jd else n - 1
            tstop_j = min(nxt + 1, cap_j) if nxt is not None else cap_j
            end_j = tstop_j - 1
        elif arm["hor"][0] == "m":       # next day, exit K bars after open
            if jd + 1 > len(d["day_first"]) - 1:
                continue
            tstop_j = min(d["day_first"][jd + 1] + int(arm["hor"][1:]),
                          d["day_last"][jd + 1])
            end_j = tstop_j - 1
        else:
            tgt_day = jd + int(arm["hor"][1:])
            if tgt_day > len(d["day_first"]) - 1:
                continue
            tstop_j = d["day_first"][tgt_day]
            end_j = tstop_j - 1
        hit = bracket_walk(d, j, end_j, direc, sl_raw, tp_raw)
        if hit is None:
            x = min(tstop_j, n - 1)
            raw_exit, reason = d["o"][x], "time"
        else:
            x, raw_exit, reason = hit
        exit_px = raw_exit * (1 - direc * slip)

        qty = NOTIONAL / entry
        gross = direc * (exit_px - entry) * qty
        costs = FUT(entry * qty, exit_px * qty)
        net = gross - costs
        trades.append(dict(sym=d["sym"], dir=direc,
                           entry_time=d["ts"][j], exit_time=d["ts"][x],
                           entry=entry, exit=exit_px, reason=reason,
                           gross=gross, costs=costs, net=net,
                           net_bps=net / NOTIONAL * 1e4,
                           risk_pct=risk / raw_entry,
                           i=e["i"]))  # ponytail: additive metadata for downstream flag-joining
        busy_until = x
        last_entry_day = eday
    return trades


# ---------------------------------------------------------------- metrics
def stats(trades):
    if not trades:
        return dict(n=0)
    nb = np.array([t["net_bps"] for t in trades])
    wins = nb[nb > 0]; losses = nb[nb <= 0]
    wr = len(wins) / len(nb) * 100
    rr = (wins.mean() / abs(losses.mean())) if len(wins) and len(losses) and losses.mean() != 0 else np.nan
    pf = wins.sum() / abs(losses.sum()) if len(losses) and losses.sum() != 0 else np.inf
    t = nb.mean() / (nb.std(ddof=1) / np.sqrt(len(nb))) if len(nb) > 1 and nb.std() > 0 else 0.0
    per_year = {}
    for tr in trades:
        per_year.setdefault(tr["entry_time"][:4], []).append(tr["net_bps"])
    py = {y: dict(n=len(v), net=round(float(np.mean(v)), 1),
                  wr=round(sum(1 for x in v if x > 0) / len(v) * 100, 1))
          for y, v in sorted(per_year.items())}
    return dict(n=len(nb), wr=round(wr, 1), rr=round(float(rr), 2) if rr == rr else None,
                pf=round(float(pf), 2), net_bps=round(float(nb.mean()), 1),
                tstat=round(float(t), 2), per_year=py)


def split(trades):
    return ([t for t in trades if t["entry_time"] < OOS_START],
            [t for t in trades if t["entry_time"] >= OOS_START])
