"""I7 -- CHoCH (I2 "SMC s25 CHoCH") port to Binance USDS-M perps, 2-sided.

Signal: smc_core.detect_structure(size=25), CHoCH events only, filtered by
volume-ratio>=1.5 and ADX14>=20 on the 15m break bar -- identical definitions
to smc_bt.py's s25_CHoCH_L_mkt_swing_rr1.5_o1_vr1.5_adx20 arm (imported, not
reimplemented). Entry = market at open of the bar after the break. Stop =
opp_level (opposite swing pivot). Target = entry +/- 1.5R. Time exit = fixed
HORIZON hours after entry (I2's "next day's open" has no 24/7 analogue).

Reused as-is (not reimplemented):
  smc_core.detect_structure   -- structure/CHoCH detection
  engine.data.resample        -- 1m->15m, label="left", closed="left"
  crypto_ic_bt.load_crypto_1m -- data/crypto_1m/{SYM}.csv.gz loader
  crypto_ic_bt.walk_exit      -- 1m bracket exit walk, stop-first-on-tie
  smc_bt.adx_fn                -- ADX(14), Wilder RMA

Importable, no side effects at import (all module-level code is pure
constant/function definitions).
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "alert-system"))

from engine.data import resample, RESULTS_DIR          # noqa: E402
from smc_core import detect_structure                  # noqa: E402
from smc_bt import adx_fn                               # noqa: E402
from crypto_ic_bt import load_crypto_1m, walk_exit      # noqa: E402

DATA_DIR = HERE / "data" / "crypto_1m"
NOTIONAL = 100_000
IS_START = "2022-01-01"
OOS_START = "2025-01-01"

STRUCT_SIZE = 25          # I2's s25
VOL_SMA_N = 20            # matches smc_bt.py e["vr"] window
VOL_RATIO_MIN = 1.5       # matches I2's vr1.5
ADX_N = 14
ADX_MIN = 20.0            # matches I2's adx20
RR = 1.5                  # matches I2's rr1.5
MIN_RISK_BPS = 5.0        # degenerate-trade floor: R/entry < 5bps -> skip
SEED = 7


# ---------------------------------------------------------------- data
def list_symbols():
    """Whatever .csv.gz files exist right now in data/crypto_1m, sorted."""
    return sorted(p.name[:-7] for p in DATA_DIR.glob("*.csv.gz"))


def prep(sym):
    """Load 1m, resample to 15m (label=left/closed=left via engine.data),
    detect CHoCH structure at size=25, and precompute the volume-ratio and
    ADX filter arrays on the 15m series. Pure function, no I/O side effects
    beyond the read."""
    df1 = load_crypto_1m(sym)
    df15 = resample(df1, 15)

    o = df15["open"].to_numpy(float)
    h = df15["high"].to_numpy(float)
    l = df15["low"].to_numpy(float)
    c = df15["close"].to_numpy(float)
    v = df15["volume"].to_numpy(float)
    ts15 = df15["datetime"].to_numpy()

    events, _bias = detect_structure(o, h, l, c, STRUCT_SIZE)
    # volume SMA: rolling(20).mean() INCLUSIVE of the bar itself, exactly
    # matching smc_bt.py's e["vr"] = v[i] / vsma[i] (vsma computed the same
    # unshifted way there -- see smc_bt.py build_events).
    vsma = pd.Series(v).rolling(VOL_SMA_N).mean().to_numpy()
    adx = adx_fn(h, l, c, ADX_N)

    return dict(
        sym=sym,
        ts15=ts15, o=o, h=h, l=l, c=c, v=v, n15=len(c),
        ts1=df1["datetime"].to_numpy(),
        o1=df1["open"].to_numpy(float), h1=df1["high"].to_numpy(float),
        l1=df1["low"].to_numpy(float), c1=df1["close"].to_numpy(float),
        n1=len(df1),
        events=events, vsma=vsma, adx=adx,
    )


# ---------------------------------------------------------------- signal
def _filter_events(P):
    """CHoCH events at size=25 passing volume-ratio>=1.5 and ADX>=20 on the
    break bar, with a next bar to enter on."""
    out = []
    for e in P["events"]:
        if e["tag"] != "CHoCH":
            continue
        i = e["i"]
        if i + 1 >= P["n15"]:
            continue
        vs = P["vsma"][i]
        if not (vs == vs and vs > 0 and P["v"][i] / vs >= VOL_RATIO_MIN):
            continue
        if not (P["adx"][i] >= ADX_MIN):
            continue
        out.append(e)
    return out


# ---------------------------------------------------------------- pricing
def _price_trade(P, j, direc, stop_raw, tag, sig_time, horizon_hours,
                  taker_bps, slip_bps, funding_bps8):
    """Entry at open of 15m bar j. Stop/target fixed at entry. 1m exit walk
    (crypto_ic_bt.walk_exit -- stop-first on an ambiguous bar) for
    min(horizon_hours, data end). Costs: taker fee both sides + slippage
    both sides + prorated funding (long pays, short receives)."""
    if j >= P["n15"] or stop_raw is None or not np.isfinite(stop_raw):
        return None
    raw_entry = P["o"][j]
    risk = direc * (raw_entry - stop_raw)
    if not (np.isfinite(risk) and risk > 0):
        return None
    risk_bps = risk / raw_entry * 1e4
    if risk_bps < MIN_RISK_BPS:
        return None
    tp_raw = raw_entry + direc * RR * risk

    entry_ts = P["ts15"][j]
    j0 = int(np.searchsorted(P["ts1"], entry_ts, side="left"))
    if j0 >= P["n1"] or P["ts1"][j0] != entry_ts:
        return None
    horizon_min = int(round(horizon_hours * 60))
    j_end = min(j0 + horizon_min - 1, P["n1"] - 1)

    slip = slip_bps / 1e4
    xk, raw_exit, reason = walk_exit(P["o1"], P["h1"], P["l1"], P["c1"],
                                      j0, j_end, direc, raw_entry, stop_raw,
                                      tp_raw, risk, False)
    exit_ts = P["ts1"][xk]

    entry = raw_entry * (1 + direc * slip)
    exit_px = raw_exit * (1 - direc * slip)
    qty = NOTIONAL / entry
    gross = direc * (exit_px - entry) * qty
    fee_cost = (entry * qty + exit_px * qty) * taker_bps / 1e4
    hold_hours = (exit_ts - entry_ts) / np.timedelta64(1, "h")
    funding_cost = direc * (hold_hours / 8.0) * funding_bps8 / 1e4 * NOTIONAL
    net = gross - fee_cost - funding_cost

    return dict(
        sym=P["sym"], dir=int(direc), tag=tag,
        sig_time=sig_time,
        entry_time=str(pd.Timestamp(entry_ts)), exit_time=str(pd.Timestamp(exit_ts)),
        entry=float(entry), exit=float(exit_px),
        entry_raw=float(raw_entry), stop_raw=float(stop_raw), tp_raw=float(tp_raw),
        reason=reason,
        gross=float(gross), gross_bps=float(gross / NOTIONAL * 1e4),
        fee_cost=float(fee_cost), funding_cost=float(funding_cost),
        net=float(net), net_bps=float(net / NOTIONAL * 1e4),
        risk_bps=float(risk_bps), hold_hours=float(hold_hours),
    )


# ---------------------------------------------------------------- modes
def simulate_real(P, horizon_hours=24.0, taker_bps=5.0, slip_bps=3.0, funding_bps8=1.0):
    trades = []
    for e in _filter_events(P):
        i = e["i"]
        t = _price_trade(P, i + 1, e["dir"], e["opp_level"], "real",
                          str(pd.Timestamp(P["ts15"][i])),
                          horizon_hours, taker_bps, slip_bps, funding_bps8)
        if t is not None:
            trades.append(t)
    return trades


def simulate_flip(P, horizon_hours=24.0, taker_bps=5.0, slip_bps=3.0, funding_bps8=1.0):
    """Real signal, direction inverted: same entry bar (same signal), new
    direction = -real_dir, stop mirrored about raw_entry so |R| is
    unchanged (2*raw_entry - opp_level)."""
    trades = []
    for e in _filter_events(P):
        i = e["i"]
        j = i + 1
        opp = e["opp_level"]
        if opp is None or not np.isfinite(opp):
            continue
        raw_entry = P["o"][j]
        new_dir = -e["dir"]
        stop_mirror = 2 * raw_entry - opp
        t = _price_trade(P, j, new_dir, stop_mirror, "null_flip",
                          str(pd.Timestamp(P["ts15"][i])),
                          horizon_hours, taker_bps, slip_bps, funding_bps8)
        if t is not None:
            trades.append(t)
    return trades


def simulate_random(P, real_trades_sym, horizon_hours, taker_bps, slip_bps,
                     funding_bps8, rng):
    """Null-random control for ONE symbol: n = len(real_trades_sym) (matched
    count), directions = a seeded permutation of the real per-symbol dirs
    (exact matched long/short proportion), stop distances drawn WITH
    REPLACEMENT from the real per-symbol risk_bps distribution, entry bars
    drawn uniformly at random over the symbol's whole 15m timeline."""
    n = len(real_trades_sym)
    if n == 0:
        return []
    dirs = np.array([t["dir"] for t in real_trades_sym])
    risk_bps_pool = np.array([t["risk_bps"] for t in real_trades_sym])
    dirs_shuf = dirs[rng.permutation(n)]
    picked_bps = rng.choice(risk_bps_pool, size=n, replace=True)
    js = rng.integers(0, P["n15"] - 1, size=n)

    trades = []
    for k in range(n):
        j = int(js[k])
        direc = int(dirs_shuf[k])
        raw_entry = P["o"][j]
        risk = picked_bps[k] / 1e4 * raw_entry
        stop_raw = raw_entry - direc * risk
        t = _price_trade(P, j, direc, stop_raw, "null_random", None,
                          horizon_hours, taker_bps, slip_bps, funding_bps8)
        if t is not None:
            trades.append(t)
    return trades


def run_mode(P, mode, horizon_hours=24.0, taker_bps=5.0, slip_bps=3.0,
             funding_bps8=1.0, rng=None):
    if mode == "real":
        return simulate_real(P, horizon_hours, taker_bps, slip_bps, funding_bps8)
    if mode == "null_flip":
        return simulate_flip(P, horizon_hours, taker_bps, slip_bps, funding_bps8)
    if mode == "null_random":
        real = simulate_real(P, horizon_hours, taker_bps, slip_bps, funding_bps8)
        if rng is None:
            rng = np.random.default_rng(SEED)
        return simulate_random(P, real, horizon_hours, taker_bps, slip_bps,
                                funding_bps8, rng)
    raise ValueError(f"unknown mode: {mode}")


# ---------------------------------------------------------------- metrics
def split(trades):
    is_t = [t for t in trades if IS_START <= t["entry_time"] < OOS_START]
    oos_t = [t for t in trades if t["entry_time"] >= OOS_START]
    return is_t, oos_t


def stats(trades):
    if not trades:
        return dict(n=0)
    nb = np.array([t["net_bps"] for t in trades])
    gb = np.array([t["gross_bps"] for t in trades])
    rb = np.array([t["risk_bps"] for t in trades])
    rg = np.array([t["gross"] / (t["risk_bps"] / 1e4 * NOTIONAL) for t in trades])
    hh = np.array([t["hold_hours"] for t in trades])
    n = len(trades)
    wins = nb[nb > 0]
    losses = nb[nb <= 0]
    pf = float(wins.sum() / abs(losses.sum())) if len(losses) and losses.sum() != 0 else float("inf")
    tstat = float(nb.mean() / (nb.std(ddof=1) / np.sqrt(n))) if n > 1 and nb.std(ddof=1) > 0 else 0.0

    reasons = [t["reason"] for t in trades]
    exit_mix = {r: round(100.0 * reasons.count(r) / n, 1) for r in ("tp", "sl", "time")}

    per_year, per_sym = {}, {}
    for t in trades:
        per_year.setdefault(t["entry_time"][:4], []).append(t["net_bps"])
        per_sym.setdefault(t["sym"], []).append(t["net_bps"])
    py = {y: dict(n=len(v), net_bps=round(float(np.mean(v)), 2))
          for y, v in sorted(per_year.items())}
    ps = {s: dict(n=len(v), net_bps=round(float(np.mean(v)), 2))
          for s, v in sorted(per_sym.items())}

    return dict(
        n=n,
        gross_bps=round(float(gb.mean()), 2),
        net_bps=round(float(nb.mean()), 2),
        pf=round(pf, 3) if pf != float("inf") else None,
        tstat=round(tstat, 3),
        avg_R=round(float(rg.mean()), 4),
        stop_bps_median=round(float(np.median(rb)), 2),
        avg_hold_hours=round(float(hh.mean()), 2),
        exit_mix=exit_mix,
        per_year=py, per_sym=ps,
    )


def count_overlaps(trades):
    """Per symbol, sorted by entry_time: count trades whose entry occurs
    before the running-max exit_time of all prior trades on that symbol
    (i.e. it opens while an earlier trade on the same symbol is still
    open). Returns (n_overlapping, n_total). Overlaps are ALLOWED in this
    engine (every qualifying signal prices a trade independent of any
    position-management state) -- this just counts and reports them."""
    by_sym = {}
    for t in trades:
        by_sym.setdefault(t["sym"], []).append(t)
    n_over = 0
    for sym, ts in by_sym.items():
        ts_sorted = sorted(ts, key=lambda t: t["entry_time"])
        running_max_exit = None
        for t in ts_sorted:
            if running_max_exit is not None and t["entry_time"] < running_max_exit:
                n_over += 1
            if running_max_exit is None or t["exit_time"] > running_max_exit:
                running_max_exit = t["exit_time"]
    return n_over, len(trades)


# ---------------------------------------------------------------- self-check
def _self_check():
    ok = True

    def check(name, cond):
        nonlocal ok
        status = "PASS" if cond else "FAIL"
        if not cond:
            ok = False
        print(f"  [{status}] {name}")

    print("i7 self-check")

    # 1. resample boundaries, label="left"
    print("-- resample boundaries (label=left) --")
    ts1 = pd.date_range("2024-01-01 00:00:00", periods=45, freq="1min")
    df1 = pd.DataFrame(dict(
        datetime=ts1,
        open=np.arange(45, dtype=float),
        high=np.arange(45, dtype=float) + 0.5,
        low=np.arange(45, dtype=float) - 0.5,
        close=np.arange(45, dtype=float) + 0.2,
        volume=np.ones(45),
    ))
    df15 = resample(df1, 15)
    check("3 bars from 45 1m bars", len(df15) == 3)
    check("bar0 label = first bar's own timestamp (left)",
          df15["datetime"].iloc[0] == ts1[0])
    check("bar1 label = 15 min after bar0 (left, contiguous)",
          df15["datetime"].iloc[1] == ts1[0] + pd.Timedelta(minutes=15))
    check("bar0 open = first constituent 1m open",
          df15["open"].iloc[0] == df1["open"].iloc[0])
    check("bar0 close = last (14th) constituent 1m close",
          df15["close"].iloc[0] == df1["close"].iloc[14])
    check("bar0 high/low = max/min of its 15 constituents",
          df15["high"].iloc[0] == df1["high"].iloc[:15].max()
          and df15["low"].iloc[0] == df1["low"].iloc[:15].min())

    # real data run for the remaining checks
    syms = list_symbols()
    sym = "BTCUSDT" if "BTCUSDT" in syms else syms[0]
    print(f"-- live checks on {sym} --")
    P = prep(sym)
    real = simulate_real(P)
    flip = simulate_flip(P)
    rng = np.random.default_rng(SEED)
    rnd = simulate_random(P, real, 24.0, 5.0, 3.0, 1.0, rng)
    check("real trades exist", len(real) > 20)
    check("flip trades exist", len(flip) > 20)
    check("null_random trades exist", len(rnd) > 20)

    # 2. no lookahead
    print("-- no-lookahead (entry strictly after signal bar's own bar) --")
    lookahead_ok = True
    for t in real[:500]:
        sig = pd.Timestamp(t["sig_time"])
        ent = pd.Timestamp(t["entry_time"])
        # entry must be the very next 15m bar's open == signal bar's close,
        # and strictly after the signal bar's own opening label.
        if not (ent > sig and ent == sig + pd.Timedelta(minutes=15)):
            lookahead_ok = False
            break
    check("entry == signal_open+15m, strictly after signal_open", lookahead_ok)

    # 3. R-bucket identity: sum over exit types (share * avg gross R) ==
    # overall mean gross R
    print("-- R-bucket identity (gross R) --")
    for label, trades in (("real", real), ("null_flip", flip), ("null_random", rnd)):
        rg = np.array([t["gross"] / (t["risk_bps"] / 1e4 * NOTIONAL) for t in trades])
        reasons = np.array([t["reason"] for t in trades])
        overall = rg.mean()
        recon = 0.0
        for r in ("tp", "sl", "time"):
            mask = reasons == r
            if mask.any():
                recon += (mask.sum() / len(trades)) * rg[mask].mean()
        check(f"{label}: bucket recon == overall mean (tol 1e-6)",
              abs(recon - overall) < 1e-6)

    # 4. overlap counting -- synthetic correctness + report on real data
    print("-- overlap counting --")
    synth = [
        dict(sym="X", entry_time="2024-01-01 00:00:00", exit_time="2024-01-01 02:00:00"),
        dict(sym="X", entry_time="2024-01-01 01:00:00", exit_time="2024-01-01 03:00:00"),  # overlaps prev
        dict(sym="X", entry_time="2024-01-01 04:00:00", exit_time="2024-01-01 05:00:00"),  # clean
    ]
    n_over, n_tot = count_overlaps(synth)
    check("synthetic overlap count == 1/3", n_over == 1 and n_tot == 3)
    n_over_real, n_tot_real = count_overlaps(real)
    print(f"    real ({sym}): {n_over_real}/{n_tot_real} trades open while a prior "
          f"same-symbol trade was still open (overlaps ALLOWED by design, reported here)")

    # 5. stop/target on correct sides of entry
    print("-- stop/target sides --")
    sides_ok = True
    for t in real + flip + rnd:
        d = t["dir"]
        e, s, tp = t["entry_raw"], t["stop_raw"], t["tp_raw"]
        if d == 1:
            if not (s < e < tp):
                sides_ok = False; break
        else:
            if not (s > e > tp):
                sides_ok = False; break
    check("stop below/above entry, target beyond entry, per direction", sides_ok)

    print("\nself-check " + ("ALL PASS" if ok else "FAILED -- see above"))
    if not ok:
        raise SystemExit(1)


if __name__ == "__main__":
    _self_check()
