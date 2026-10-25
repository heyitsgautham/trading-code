#!/usr/bin/env python3
"""I6 -- generalised portfolio allocation sim (pluggable sizing/ranking/caps).

`ict_capital.py` found (RESEARCH-LOG 12e) that ₹50L @ 2%-risk, risk-parity
sizing (`notional = base*risk_pct_target / trade.risk_pct`) reproduces I2's
published figure. Separately (ad hoc, on the committed 743-trade I2 dump) the
exponent on that formula was swept: `notional ~ 1/risk_pct**alpha` gets
monotonically BETTER per-trade Sharpe/t-stat as alpha goes 1.0 -> 0.0, both
IS and OOS -- i.e. the incumbent risk-parity rule (alpha=1) is not the best
sizing exponent. This script is the harness to test that (and other
allocation policies) properly, at the portfolio level, with drawdown
matching -- not just per-trade stats.

Every policy defaults OFF so that `--sizing risk --rank fcfs` (the defaults)
reproduce `ict_capital.py` bit-for-bit. See `--check`.

  ./i6_alloc.py --check                                  # validate vs I2 figure
  ./i6_alloc.py --src results/ict_i2_conf_liq50_w8_trades.json.gz --arm baseline \
      --sizing alpha:0.5 --dd-match 7.5 --split OOS
"""
import argparse
import gzip
import json
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from engine.costs import route  # noqa: E402
from engine.data import RESULTS_DIR  # noqa: E402
from smc_bt import OOS_START  # noqa: E402  (house convention: import, never redefine)

FUT = route("futures")["fn"]
CAPITAL = 50_00_000
RISK_PCT = 0.02

# Outcome fields -- anything settled only once the trade has closed. A rank
# expression may NEVER reference one of these: doing so would size/prioritise
# a trade using information not available at entry time (look-ahead into the
# very P&L being ranked). This is the single most important guard in the file.
FORBIDDEN_RANK_FIELDS = {"exit_time", "exit", "reason", "gross", "costs", "net", "net_bps"}


# --------------------------------------------------------------------------
# loading / splitting (verbatim ict_capital.py convention)
# --------------------------------------------------------------------------
def resolve_path(p):
    if os.path.exists(p):
        return p
    cand = os.path.join(HERE, p)
    if os.path.exists(cand):
        return cand
    raise FileNotFoundError(f"trades file not found: {p} (also tried {cand})")


def load(path, arm):
    path = resolve_path(path)
    d = json.load(gzip.open(path, "rt"))
    if arm not in d:
        raise KeyError(f"arm '{arm}' not in {path} (have {list(d.keys())})")
    df = pd.DataFrame(d[arm])
    df["ent"] = pd.to_datetime(df["entry_time"])
    df["ext"] = pd.to_datetime(df["exit_time"])
    return df.sort_values("ent").reset_index(drop=True)


def split_df(df, split):
    if split == "full":
        return df
    if split == "IS":
        return df[df.entry_time < OOS_START]
    if split == "OOS":
        return df[df.entry_time >= OOS_START]
    raise ValueError(f"unknown split: {split}")


def parse_src_arg(src_arg, arm_arg):
    """Return [(label, path, arm), ...].

    Either a single PATH (paired with --arm), or a comma list of
    'label=path:arm' triples so several strategies can be tabulated side by
    side in one run.
    """
    if "=" in src_arg:
        out = []
        for item in src_arg.split(","):
            item = item.strip()
            label, rest = item.split("=", 1)
            path, arm = rest.rsplit(":", 1)
            out.append((label.strip(), path.strip(), arm.strip()))
        return out
    if not arm_arg:
        raise ValueError("--arm is required when --src is a single path")
    return [(arm_arg, src_arg, arm_arg)]


# --------------------------------------------------------------------------
# sizing normalisation -- calibrated from the IS split ONLY, held fixed
# --------------------------------------------------------------------------
def build_calibration(df_full):
    """Median-notional calibration for --sizing alpha:K / equal.

    Pure ratio-space (notional / base), so it needs no equity trajectory and
    no simulation to compute -- just a statistic over IS `risk_pct`. That
    also means it is independent of `risk_pct_target` (it cancels in the
    ratio), so the same calibration is reused across a --dd-match binary
    search without recomputing it.
    """
    is_df = df_full[df_full.entry_time < OOS_START]
    rp = pd.to_numeric(is_df["risk_pct"], errors="coerce")
    rp = rp[np.isfinite(rp) & (rp > 0)]
    if rp.empty:
        raise ValueError("no valid IS risk_pct values available to calibrate sizing")
    return dict(rp_is=rp, median_recip_rp=float((1.0 / rp).median()), _pow_cache={})


def _alpha_C(calib, K):
    cache = calib["_pow_cache"]
    if K not in cache:
        med_pow = float((1.0 / (calib["rp_is"] ** K)).median())
        cache[K] = calib["median_recip_rp"] / med_pow
    return cache[K]


def sizing_ratio(t, policy, param, risk_target, calib):
    """notional / base for one trade. None means 'cannot size -> skip, no row'
    (mirrors ict_capital.py's `if not finite(rp) or rp<=0: continue`)."""
    if policy == "risk":
        rp = t["risk_pct"]
        if not np.isfinite(rp) or rp <= 0:
            return None
        return risk_target / rp
    if policy == "alpha":
        rp = t["risk_pct"]
        if not np.isfinite(rp) or rp <= 0:
            return None
        return _alpha_C(calib, param) * risk_target / (rp ** param)
    if policy == "equal":
        return risk_target * calib["median_recip_rp"]
    if policy == "vol":
        ap = t["atr_pct"]
        if not np.isfinite(ap) or ap <= 0:
            return None
        return risk_target / (param * ap)
    raise ValueError(f"unknown sizing policy: {policy}")


def parse_sizing_arg(s):
    if ":" in s:
        policy, param = s.split(":", 1)
        return policy, float(param)
    return s, None


# --------------------------------------------------------------------------
# ranking -- daily best-first, entry-time-known fields only
# --------------------------------------------------------------------------
def parse_rank_expr(expr):
    terms = []
    for part in expr.split(","):
        part = part.strip()
        if not part:
            continue
        if "*" in part:
            field, w = part.split("*", 1)
            w = float(w)
        else:
            field, w = part, 1.0
        field = field.strip()
        if field in FORBIDDEN_RANK_FIELDS:
            raise ValueError(
                f"rank field '{field}' is an OUTCOME field (settled only at exit) -- "
                f"using it to rank/allocate trades is look-ahead. Forbidden fields: "
                f"{sorted(FORBIDDEN_RANK_FIELDS)}")
        terms.append((field, w))
    if not terms:
        raise ValueError("empty rank expression")
    return terms


def compute_score(df, terms):
    score = pd.Series(0.0, index=df.index)
    for field, w in terms:
        if field not in df.columns:
            raise ValueError(
                f"rank field '{field}' not found on trades (available: {list(df.columns)})")
        col = df[field]
        if col.dtype == bool:
            col = col.astype(float)
        score = score + w * pd.to_numeric(col, errors="raise").astype(float)
    return score


# --------------------------------------------------------------------------
# core simulator
# --------------------------------------------------------------------------
def _skip_row(t, eq):
    return dict(ts=t["ent"], sym=t["sym"], skipped=True, net=0.0, equity=eq,
                notional=0.0, r=0.0, pct_notional=0.0)


def _execute(t, state, sizing, sizing_param, risk_target, calib, capital, compound,
             per_sym_cap, gross_cap, sym_window_cap, sym_window_days,
             max_concurrent, rows):
    open_pos = state["open_pos"]
    open_pos[:] = [p for p in open_pos if p[0] > t["ent"]]

    base = state["eq"] if compound else float(capital)
    risk_rs = base * risk_target

    ratio = sizing_ratio(t, sizing, sizing_param, risk_target, calib)
    if ratio is None:
        return
    notional = ratio * base

    gross_now = sum(p[1] for p in open_pos)
    sym_now = sum(p[1] for p in open_pos if p[2] == t["sym"])

    # per-symbol cap CLIPS (I2 house convention); gross-exposure cap SKIPS.
    if per_sym_cap is not None:
        notional = min(notional, max(0.0, per_sym_cap * base - sym_now))

    if sym_window_cap is not None:
        hist = state["sym_window_hist"].setdefault(t["sym"], [])
        window_start = t["ent"] - pd.Timedelta(sym_window_days, unit="D")
        hist[:] = [(ts, n) for ts, n in hist if ts >= window_start]
        used = sum(n for _, n in hist)
        # rolling-window cap CLIPS too -- same per-symbol-concentration family
        # as per_sym_cap, just measured over calendar time instead of open
        # positions. (Not specified by the incumbent script; resolved to
        # match per_sym_cap's clip convention rather than gross_cap's skip.)
        notional = min(notional, max(0.0, sym_window_cap * base - used))

    blocked = max_concurrent is not None and len(open_pos) >= max_concurrent
    if notional <= 0 or blocked or (gross_cap is not None
                                     and gross_now + notional > gross_cap * base):
        rows.append(_skip_row(t, state["eq"]))
        return

    qty = notional / t["entry"]
    gross = t["dir"] * (t["exit"] - t["entry"]) * qty
    bv, sv = ((t["entry"] * qty, t["exit"] * qty) if t["dir"] > 0
              else (t["exit"] * qty, t["entry"] * qty))
    net = gross - FUT(bv, sv)
    state["eq"] += net
    open_pos.append((t["ext"], notional, t["sym"]))
    if sym_window_cap is not None:
        state["sym_window_hist"][t["sym"]].append((t["ent"], notional))
    rows.append(dict(ts=t["ent"], sym=t["sym"], skipped=False, net=net, equity=state["eq"],
                      notional=notional, r=net / max(1e-9, risk_rs),
                      pct_notional=net / notional * 100))


def simulate(df, sizing="risk", sizing_param=None, rank="fcfs", rank_expr=None,
             capital=CAPITAL, risk=RISK_PCT, compound=True,
             per_sym_cap=1.0, gross_cap=4.0,
             sym_window_cap=None, sym_window_days=None,
             max_concurrent=None, calib=None):
    if sizing == "vol" and "atr_pct" not in df.columns:
        raise ValueError(
            "sizing 'vol' requires an 'atr_pct' field on every trade; this trade "
            f"source does not provide one (columns: {list(df.columns)})")
    if calib is None and sizing in ("alpha", "equal"):
        raise ValueError(f"sizing '{sizing}' needs an IS-calibrated `calib` (see build_calibration)")
    if sym_window_cap is not None and not sym_window_days:
        raise ValueError("--sym-window-cap requires --sym-window-days > 0")

    state = dict(eq=float(capital), open_pos=[], sym_window_hist={})
    rows = []
    kw = dict(sizing=sizing, sizing_param=sizing_param, risk_target=risk, calib=calib,
              capital=capital, compound=compound, per_sym_cap=per_sym_cap,
              gross_cap=gross_cap, sym_window_cap=sym_window_cap,
              sym_window_days=sym_window_days, max_concurrent=max_concurrent, rows=rows)

    if rank == "fcfs":
        for _, t in df.sort_values("ent").iterrows():
            _execute(t, state, **kw)
    elif rank == "daily":
        terms = parse_rank_expr(rank_expr)
        d = df.copy()
        d["_score"] = compute_score(df, terms)
        d["_date"] = d["ent"].dt.normalize()
        for _, grp in d.groupby("_date", sort=True):
            grp = grp.sort_values("_score", ascending=False, kind="stable")
            for _, t in grp.iterrows():
                _execute(t, state, **kw)
    else:
        raise ValueError(f"unknown rank policy: {rank}")

    return pd.DataFrame(rows)


def parse_rank_arg(s):
    """'fcfs' | 'daily:<expr>' -> (rank, expr)."""
    if s.startswith("daily:"):
        return "daily", s[len("daily:"):]
    if s == "daily":
        raise ValueError("--rank daily requires an expression: daily:<field*w,...>")
    return s, None


# --------------------------------------------------------------------------
# metrics (identical shape/names to ict_capital.py)
# --------------------------------------------------------------------------
def metrics(res, capital=CAPITAL):
    if res.empty:
        return {}
    taken = res[~res.skipped]
    eq = pd.Series([capital] + list(res["equity"]), dtype=float)
    peak = eq.cummax()
    dd = (eq - peak) / peak
    yrs = max(1e-9, (res.ts.iloc[-1] - res.ts.iloc[0]).days / 365.25)
    final = float(res["equity"].iloc[-1])
    pnl = final - capital
    return dict(
        trades=int(len(taken)), skipped=int(res.skipped.sum()),
        pnl=round(pnl), ret_pct=round(pnl / capital * 100, 1),
        cagr_pct=round(((final / capital) ** (1 / yrs) - 1) * 100, 1),
        max_dd_pct=round(float(dd.min()) * 100, 1),
        worst_trade_pct=round(float((taken.net / taken["equity"].shift(1).fillna(capital))
                                    .min()) * 100, 2) if len(taken) else 0.0,
        best_trade_pct=round(float((taken.net / taken["equity"].shift(1).fillna(capital))
                                   .max()) * 100, 2) if len(taken) else 0.0,
        avg_R=round(float(taken.r.mean()), 3) if len(taken) else 0.0,
        worst_pct_notional=round(float(taken.pct_notional.min()), 2) if len(taken) else 0.0,
        max_notional_x=round(float(taken.notional.max() / capital), 2) if len(taken) else 0.0,
        years=round(yrs, 2), final=round(final),
    )


# --------------------------------------------------------------------------
# drawdown matching -- binary search risk_pct_target so realised maxDD == target
# --------------------------------------------------------------------------
def find_dd_match_risk(df_split, target_dd_pct, sim_kw, capital=CAPITAL,
                        lo=0.001, hi=0.50, tol=0.05, max_iter=40):
    """sim_kw: everything simulate() needs except `risk`. Returns risk_pct_target
    whose realised |maxDD%| is closest to target_dd_pct (bisection; maxDD grows
    ~monotonically with risk for these sizing policies)."""
    def dd_at(risk):
        res = simulate(df_split, risk=risk, capital=capital, **sim_kw)
        m = metrics(res, capital)
        return abs(m.get("max_dd_pct", 0.0)) if m else 0.0

    dd_lo, dd_hi = dd_at(lo), dd_at(hi)
    tries = 0
    while dd_hi < target_dd_pct and tries < 15:
        hi *= 1.5
        dd_hi = dd_at(hi)
        tries += 1

    best_risk, best_gap = lo, abs(dd_lo - target_dd_pct)
    if abs(dd_hi - target_dd_pct) < best_gap:
        best_risk, best_gap = hi, abs(dd_hi - target_dd_pct)

    for _ in range(max_iter):
        mid = (lo + hi) / 2
        dd_mid = dd_at(mid)
        gap = abs(dd_mid - target_dd_pct)
        if gap < best_gap:
            best_gap, best_risk = gap, mid
        if gap <= tol:
            return mid
        if dd_mid < target_dd_pct:
            lo = mid
        else:
            hi = mid
    return best_risk


# --------------------------------------------------------------------------
# --check: reproduce ict_capital.py's published I2 figure
# --------------------------------------------------------------------------
CHECK_SRC = "results/ict_i2_conf_liq50_w8_trades.json.gz"
CHECK_ARM = "baseline"
CHECK_EXPECTED = dict(pnl=1.45e7, ret_pct=290.0, cagr_pct=36.1,
                      max_dd_pct=-8.4, worst_trade_pct=-2.71)


def run_check():
    df = load(CHECK_SRC, CHECK_ARM)
    calib = build_calibration(df)
    d = split_df(df, "full").reset_index(drop=True)
    res = simulate(d, sizing="risk", sizing_param=None, rank="fcfs", rank_expr=None,
                    capital=CAPITAL, risk=RISK_PCT, compound=True,
                    per_sym_cap=1.0, gross_cap=4.0, calib=calib)
    m = metrics(res, CAPITAL)

    print("=== --check: reproduce ict_capital.py's published I2 figure ===")
    print(f"    (defaults: --sizing risk --rank fcfs --per-sym-cap 1.0 --gross-cap 4.0 "
          f"--risk {RISK_PCT} --compound, src={CHECK_SRC} arm={CHECK_ARM} split=full)")
    ok = True
    for name, expected in CHECK_EXPECTED.items():
        actual = m[name]
        rel = abs(actual - expected) / max(1e-9, abs(expected))
        passed = rel <= 0.01
        ok = ok and passed
        print(f"  [{'PASS' if passed else 'FAIL'}] {name:16s} got {actual:>14,.2f}  "
              f"expected {expected:>14,.2f}  (rel err {rel * 100:.2f}%)")
    print(f"\n[check] {'ALL PASS' if ok else 'SOME FAILED'}")
    return ok


# --------------------------------------------------------------------------
# in-module self-check (forbidden-field guard + dd-match on synthetic trades)
# --------------------------------------------------------------------------
def _demo():
    # forbidden-field guard: must reject an outcome field even hidden in a
    # multi-term expression, and must name the field.
    try:
        parse_rank_expr("c3*1,net_bps*0.5")
        raise AssertionError("should have rejected net_bps (outcome field)")
    except ValueError as e:
        assert "net_bps" in str(e)

    # legitimate entry-known expression parses fine and weights correctly
    terms = parse_rank_expr("c3*2,brk_atr")
    assert terms == [("c3", 2.0), ("brk_atr", 1.0)]
    df = pd.DataFrame(dict(c3=[1.0, 0.0, 1.0], brk_atr=[0.5, 0.5, -0.5]))
    score = compute_score(df, terms)
    assert list(score) == [2.5, 0.5, 1.5], list(score)

    # missing field -> hard error naming it
    try:
        compute_score(df, [("nope", 1.0)])
        raise AssertionError("should have raised on missing field")
    except ValueError as e:
        assert "nope" in str(e)

    # sizing calibration sanity: alpha:1.0 must equal the incumbent 'risk'
    # policy (same exponent, C should be ~1.0); alpha:0.0 must equal 'equal'.
    rng = np.random.default_rng(3)
    n = 400
    dates = pd.date_range("2023-01-01", periods=n, freq="6h")
    synth = pd.DataFrame(dict(
        sym=rng.choice(["AAA", "BBB", "CCC"], n),
        dir=rng.choice([1, -1], n),
        entry_time=dates.astype(str),
        exit_time=(dates + pd.Timedelta(3, unit="h")).astype(str),
        entry=100 + rng.normal(0, 5, n).cumsum() * 0 + 100,
        risk_pct=np.abs(rng.normal(0.02, 0.008, n)) + 0.002,
    ))
    synth["exit"] = synth["entry"] * (1 + synth["dir"] * rng.normal(0.001, 0.02, n))
    synth["ent"] = pd.to_datetime(synth["entry_time"])
    synth["ext"] = pd.to_datetime(synth["exit_time"])
    synth = synth.sort_values("ent").reset_index(drop=True)

    calib = build_calibration(synth)  # all synthetic dates are < OOS_START (2023)
    assert abs(_alpha_C(calib, 1.0) - 1.0) < 1e-9, _alpha_C(calib, 1.0)
    c0 = _alpha_C(calib, 0.0)
    ratio_alpha0 = c0 * 0.02 / (synth["risk_pct"].iloc[0] ** 0.0)
    ratio_equal = 0.02 * calib["median_recip_rp"]
    assert abs(ratio_alpha0 - ratio_equal) < 1e-9

    # dd-match binary search on synthetic trades: found risk's realised |DD|
    # should land within tolerance of the target, and increasing target risk
    # should increase (not decrease) size at a fixed target DD is not
    # guaranteed monotonic per se, but the search itself must converge.
    sim_kw = dict(sizing="risk", sizing_param=None, rank="fcfs", rank_expr=None,
                  compound=True, per_sym_cap=1.0, gross_cap=4.0, calib=calib)
    target = 6.0
    r = find_dd_match_risk(synth, target, sim_kw, capital=1_000_000, tol=0.1, max_iter=30)
    res = simulate(synth, risk=r, capital=1_000_000, **sim_kw)
    m = metrics(res, 1_000_000)
    assert abs(abs(m["max_dd_pct"]) - target) < 0.5, (r, m["max_dd_pct"])

    print("i6_alloc self-check OK")


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
COLS = ["label", "arm", "split", "mode", "sizing", "rank", "risk_used", "dd_target",
        "trades", "skipped", "pnl", "ret_pct", "cagr_pct", "max_dd_pct",
        "worst_trade_pct", "best_trade_pct", "avg_R", "max_notional_x",
        "worst_pct_notional", "years", "final"]


def build_argparser():
    ap = argparse.ArgumentParser(description=__doc__,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="validate vs I2 registry figure")
    ap.add_argument("--src", default="", help="PATH, or 'label=path:arm,label2=path2:arm2'")
    ap.add_argument("--arm", default="", help="arm name (only if --src is a single path)")
    ap.add_argument("--split", default="full", choices=["full", "IS", "OOS"])
    ap.add_argument("--sizing", default="risk",
                    help="risk | alpha:K | equal | vol:K")
    ap.add_argument("--rank", default="fcfs", help="fcfs | daily:<field*w,field2*w2,...>")
    ap.add_argument("--per-sym-cap", type=float, default=1.0)
    ap.add_argument("--gross-cap", type=float, default=4.0)
    ap.add_argument("--sym-window-cap", type=float, default=None)
    ap.add_argument("--sym-window-days", type=int, default=None)
    ap.add_argument("--max-concurrent", type=int, default=None)
    ap.add_argument("--risk", type=float, default=RISK_PCT)
    ap.add_argument("--dd-match", type=float, default=None,
                    help="binary-search risk_pct_target so realised maxDD == this (%%)")
    ap.add_argument("--compound", action="store_true")
    ap.add_argument("--no-compound", action="store_true")
    ap.add_argument("--out", default="")
    return ap


def main():
    ap = build_argparser()
    a = ap.parse_args()

    if a.check:
        ok = run_check()
        _demo()
        sys.exit(0 if ok else 1)

    if not a.src:
        ap.error("--src is required (unless --check)")

    sizing, sizing_param = parse_sizing_arg(a.sizing)
    rank, rank_expr = parse_rank_arg(a.rank)
    modes = [True, False] if not (a.compound or a.no_compound) else \
        ([True] if a.compound else []) + ([False] if a.no_compound else [])

    sources = parse_src_arg(a.src, a.arm)
    out = []
    for label, path, arm in sources:
        df = load(path, arm)
        calib = build_calibration(df) if sizing in ("alpha", "equal") else None
        d = split_df(df, a.split).reset_index(drop=True)
        if d.empty:
            print(f"  [skip] {label}: no trades in split={a.split}")
            continue

        sim_kw = dict(sizing=sizing, sizing_param=sizing_param, rank=rank,
                      rank_expr=rank_expr, per_sym_cap=a.per_sym_cap,
                      gross_cap=a.gross_cap, sym_window_cap=a.sym_window_cap,
                      sym_window_days=a.sym_window_days,
                      max_concurrent=a.max_concurrent, calib=calib)

        for compound in modes:
            if a.dd_match is not None:
                risk_used = find_dd_match_risk(d, a.dd_match, dict(sim_kw, compound=compound),
                                               capital=CAPITAL)
            else:
                risk_used = a.risk
            res = simulate(d, risk=risk_used, capital=CAPITAL, compound=compound, **sim_kw)
            m = metrics(res, CAPITAL)
            if not m:
                continue
            m.update(label=label, arm=arm, split=a.split, mode="compound" if compound else "fixed",
                     sizing=a.sizing, rank=a.rank, risk_used=round(risk_used, 4),
                     dd_target=a.dd_match if a.dd_match is not None else "")
            out.append(m)

    t = pd.DataFrame(out)
    if t.empty:
        print("no results")
        return
    t = t[COLS]
    pd.set_option("display.width", 220)
    print(t.to_string(index=False))
    p = a.out or f"{RESULTS_DIR}/i6_alloc.json"
    t.to_json(p, orient="records", indent=1)
    print(f"\n-> {p}")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        _demo()
    else:
        main()
