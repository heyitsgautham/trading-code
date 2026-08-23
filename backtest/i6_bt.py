"""I2 baseline event stream, re-emitted with per-trade metadata for downstream
flag-joining (I4/I5/regime slicing without re-running the simulator).

NOT a new signal: this is the exact same `baseline` arm ict_i2_bt.py / ict_three_opt.py
already emit -- same prep(), same build_events(), same simulate(I2, slip). The only
addition is a second pass, keyed by the event bar index smc_bt.simulate() now stamps
onto every trade (`i=e["i"]`, added there specifically for this script), that stamps
extra columns:

  c1        I5's winning HTF gate: draw-on-liquidity only, k_swing=5, min_dol_atr=1.0,
            daily bars, lagged 1 day (ict_three_opt.py's "C1dol_k5_d1.0")
  c2        60m POI tap within the last 24 15m bars (I2/I5's C2, mtf=60/w24)
  c3        15m inversion-FVG within the last 8 bars (I4's filter, w8)
  atr_pct   ATR14(15m) at the entry bar / entry price (I2's entry is always "mkt",
            so entry bar = event bar + 1, deterministically)
  adx       ADX(14) at the EVENT bar (not the entry bar)
  vr        break-bar volume / SMA20 volume, straight off the event dict
  brk_atr   displacement at the event bar, straight off the event dict -- see the
            note by BRK_IS_ALREADY_ATR below for why no extra normalisation is needed
  dow       entry weekday, 0=Mon
  hh        entry hour (IST, same tz the 1m archive is stored in)

  ./i6_bt.py --universe liquid50 --slip-bp 3.0 --workers 11
"""
import argparse
import gzip
import json
import os
import sys
import time
from datetime import datetime
from multiprocessing import Pool

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from engine.data import load_1m, universe, RESULTS_DIR             # noqa: E402
from smc_bt import prep, build_events, simulate, split, stats      # noqa: E402
from ict_i2_bt import trigger_masks, tf_masks, _any_in             # noqa: E402
import ict_core as ic                                               # noqa: E402

# recovered programmatically from make_grid(3, "15") via arm_key() ==
# "s25_CHoCH_L_mkt_swing_rr1.5_o1_vr1.5_adx20"  (registry I2)
I2 = {"adx": 20, "align": False, "dir": 1, "entry": "mkt", "hor": "o1", "rr": 1.5,
      "size": 25, "stop": "swing", "tag": "CHoCH", "val": 16, "vr": 1.5,
      "win": (600, 870), "zone": None}

GAP_ATR = 0.10               # noise gate on FVG size, same as ict_i2_bt.py / ict_three_opt.py
C3_WINDOW = 8                 # 15m IFVG lookback bars (I4's winner, "_w8")
C2_WINDOW = 24                # 60m POI-tap lookback bars, on the 15m grid (I2/I5's C2)
C1_MTF_MIN = 60

# I5's winning C1 parameterisation (ict_three_opt.py c1_name for this spec is
# "C1dol_k5_d1.0"): kind="dol" only (no fvg-respect half), k_swing=5, min_dol_atr=1.0,
# fvg_lookback left at masks_for()'s default of 40 (the "dol" half ignores it anyway).
C1_K_SWING = 5
C1_FVG_LOOKBACK = 40
C1_MIN_DOL_ATR = 1.0

CROSS_CHECK_FILE = RESULTS_DIR / "ict_i2_conf_liq50_w8_trades.json.gz"
CROSS_CHECK_ARM = "ifvg15_w8"

REG_IS = dict(n=509, net_bps=31.6, pf=1.81, tstat=4.34)
REG_OOS = dict(n=234, net_bps=32.6, pf=1.90, tstat=3.34)


def c1_dol_mask(d, sym):
    """I5's C1 (dol-only, k_swing=5) daily gate, replicated from ict_three_opt.py's
    masks_for() rather than imported -- that function computes 38 OTHER C1
    parameterisations we don't need per symbol, so a direct single-spec call is both
    simpler and much cheaper. Aggregation/lag logic is copied verbatim."""
    raw = load_1m(sym, ca_adjust=True, muhurat_filter=True, cache=True).copy()
    raw["date"] = raw["datetime"].dt.normalize()
    dd = raw.groupby("date").agg(open=("open", "first"), high=("high", "max"),
                                 low=("low", "min"), close=("close", "last"))
    do, dh, dl, dc = (dd[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    n = d["n"]
    if len(dc) < 60:
        return np.zeros(n, bool)
    da = ic.atr(dh, dl, dc)
    _, dol_up, *_ = ic.htf_components(do, dh, dl, dc, da, C1_K_SWING, GAP_ATR,
                                      C1_FVG_LOOKBACK, C1_MIN_DOL_ATR)
    day = np.minimum(d["day_id"], len(dc) - 1)
    return np.concatenate([[False], dol_up[:-1]])[day]          # yesterday's value only


def run_symbol(job):
    sym, slip, arms = job          # arms: list of (key, arm_dict); arm_dict is I2 with
                                    # hor/rr overridden -- tag/dir/size are constant across
                                    # the sweep so prep/build_events/masks run once per symbol
    try:
        d = prep(sym, "15")
        if d is None:
            return {k: [] for k, _ in arms}
        sz = I2["size"]
        evs, biases, opp_next = build_events(d, [sz])

        # BRK_IS_ALREADY_ATR: build_events() sets
        #   e["brk"] = e["dir"] * (d["c"][i] - e["level"]) / d["a14"][i]
        # i.e. it is ALREADY the direction-adjusted displacement divided by ATR14 at
        # the event bar -- already in ATR multiples. No further normalisation needed;
        # brk_atr below is a straight pass-through of e["brk"].
        # Keyed per direction (not just I2["dir"]) so the short mirror arm's trades
        # get matched against BEARISH CHoCH events instead of always missing (e=None)
        # against the long-only event map.
        ev_by_dir = {direc: {e["i"]: e for e in evs[sz]
                             if e["tag"] == I2["tag"] and e["dir"] == direc}
                    for direc in {arm["dir"] for _, arm in arms}}

        masks = trigger_masks(d, sym)                  # -> ifvg15 (c3)
        tfm = tf_masks(d, sym, mtf_min=C1_MTF_MIN)      # -> tap60 (c2)
        c1m = c1_dol_mask(d, sym)                       # -> I5's daily DOL gate (c1)
        n = d["n"]

        out = {}
        for key, arm in arms:
            trades = simulate(d, evs, biases, opp_next, arm, slip)
            ev_by_i = ev_by_dir[arm["dir"]]
            for t in trades:
                i = t["i"]
                j = i + 1                    # I2 entry="mkt" always fills at open[i+1]
                e = ev_by_i.get(i)
                t["c1"] = bool(c1m[i])
                t["c2"] = bool(_any_in(tfm["tap60"], i - C2_WINDOW + 1, i))
                t["c3"] = bool(_any_in(masks["ifvg15"], i - C3_WINDOW + 1, i))
                t["atr_pct"] = float(d["a14"][j] / t["entry"]) if j < n else None
                t["adx"] = float(d["adx"][i])
                t["vr"] = float(e["vr"]) if e is not None else None
                t["brk_atr"] = float(e["brk"]) if e is not None else None
                ent_dt = datetime.strptime(t["entry_time"], "%Y-%m-%d %H:%M:%S")
                t["dow"] = ent_dt.weekday()          # 0=Mon
                t["hh"] = ent_dt.hour
            out[key] = trades
        return out
    except Exception as ex:
        return {"__err__": f"{sym}: {type(ex).__name__}: {ex}"}


def self_check(trades):
    """MANDATORY acceptance test. Loud PASS/FAIL, hard-exits on FAIL so a broken
    run never gets mistaken for a good dump."""
    ok = True
    is_t, oos_t = split(trades)
    si, so = stats(is_t), stats(oos_t)

    print("\n[i6] === SELF-CHECK 1: registry reproduction (liquid50 @ 3bp) ===")
    for label, got, reg in (("IS", si, REG_IS), ("OOS", so, REG_OOS)):
        n_pass = got.get("n") == reg["n"]
        nb_pass = got.get("net_bps") is not None and abs(got["net_bps"] - reg["net_bps"]) <= 0.15
        print(f"  [{'PASS' if n_pass else 'FAIL'}] {label} n        got={got.get('n')}   want={reg['n']} (exact)")
        print(f"  [{'PASS' if nb_pass else 'FAIL'}] {label} net_bps  got={got.get('net_bps')}   want={reg['net_bps']} (tol 0.15)")
        print(f"  [info] {label} pf={got.get('pf')} (registry {reg['pf']})  "
              f"t={got.get('tstat')} (registry {reg['tstat']})")
        ok = ok and n_pass and nb_pass

    print("\n[i6] === SELF-CHECK 2: c3 flag cross-check vs "
          f"{CROSS_CHECK_FILE.name}::{CROSS_CHECK_ARM} ===")
    if CROSS_CHECK_FILE.exists():
        with gzip.open(CROSS_CHECK_FILE, "rt") as f:
            ref = json.load(f)[CROSS_CHECK_ARM]
        ref_keys = {(t["sym"], t["entry_time"]) for t in ref}
        our_keys = {(t["sym"], t["entry_time"]) for t in trades if t.get("c3")}
        inter = ref_keys & our_keys
        union = ref_keys | our_keys
        rate = 100.0 * len(inter) / len(union) if union else 100.0
        match = ref_keys == our_keys
        print(f"  ref n={len(ref_keys)} (want 252 IS + 127 OOS = 379)   ours c3==True n={len(our_keys)}")
        print(f"  intersection={len(inter)}  match_rate={rate:.2f}%")
        print(f"  [{'PASS' if match else 'FAIL'}] set(sym, entry_time) equality: {match}")
        if not match:
            missing = ref_keys - our_keys
            extra = our_keys - ref_keys
            print(f"    missing from ours (in ref, not us): {len(missing)}")
            print(f"    extra in ours (not in ref): {len(extra)}")
            ok = False
    else:
        print(f"  [FAIL] cross-check file not found: {CROSS_CHECK_FILE}")
        ok = False

    print(f"\n[i6] === SELF-CHECK OVERALL: {'PASS' if ok else 'FAIL'} ===\n", flush=True)
    if not ok:
        print("[i6] SELF-CHECK FAILED -- do not trust this run's dump.", file=sys.stderr)
        sys.exit(1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--universe", default="liquid50")
    ap.add_argument("--slip-bp", type=float, default=3.0)
    ap.add_argument("--workers", type=int, default=11)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out", default="")
    ap.add_argument("--hor", default="o1",
                    help="comma-separated list of horizons, e.g. o1,o2,o3,o5")
    ap.add_argument("--rr", default="1.5",
                    help="comma-separated list of RR multiples, e.g. 1.5,2.5")
    ap.add_argument("--dir", default="1", choices=["1", "-1", "both"],
                    help="event direction: 1=long (default, I2's dir), -1=short "
                         "(bearish CHoCH mirror -- smc_bt.simulate already supports "
                         "dir=-1: opposite swing HIGH stop, short overnight), "
                         "both=long+short, emitted as separate 'long'/'short' keys")
    a = ap.parse_args()

    hors = [h.strip() for h in a.hor.split(",") if h.strip()]
    rrs = [float(r) for r in a.rr.split(",") if r.strip()]
    multi = len(hors) * len(rrs) > 1        # more than one (hor, rr) combo requested
    dirs = [1, -1] if a.dir == "both" else [int(a.dir)]

    arms = []
    for h in hors:
        for r in rrs:
            base_key = f"{h}_rr{r:g}" if multi else "baseline"
            for direc in dirs:
                if a.dir == "both":
                    key = ("long" if direc == 1 else "short") if not multi else \
                          f"{base_key}_{'L' if direc == 1 else 'S'}"
                else:
                    key = base_key          # unchanged naming for single-dir runs
                arms.append((key, dict(I2, hor=h, rr=r, dir=direc)))

    syms = universe(a.universe)
    if a.limit:
        syms = syms[:a.limit]
    slip = a.slip_bp / 1e4
    print(f"[i6] {len(syms)} syms universe={a.universe} slip={a.slip_bp}bp "
          f"arms={[k for k, _ in arms]}", flush=True)

    t0 = time.time()
    trades_by_key = {k: [] for k, _ in arms}
    errs = []
    with Pool(a.workers) as pool:
        for res in pool.imap_unordered(run_symbol, [(s, slip, arms) for s in syms], chunksize=1):
            if "__err__" in res:
                errs.append(res["__err__"])
                continue
            for k, trades in res.items():
                trades_by_key[k].extend(trades)
    elapsed = time.time() - t0

    print(f"\n{'arm':<14} | {'IS n':>5} {'net':>7} {'pf':>6} {'t':>6} "
          f"| {'OOS n':>5} {'net':>7} {'pf':>6} {'t':>6} {'WR':>5}")
    for k, _ in arms:
        is_t, oos_t = split(trades_by_key[k])
        si, so = stats(is_t), stats(oos_t)
        print(f"{k:<14} | {si.get('n',0):>5} {si.get('net_bps','-'):>7} "
              f"{si.get('pf','-'):>6} {si.get('tstat','-'):>6} "
              f"| {so.get('n',0):>5} {so.get('net_bps','-'):>7} "
              f"{so.get('pf','-'):>6} {so.get('tstat','-'):>6} {so.get('wr','-'):>5}")
    if errs:
        print(f"[i6] {len(errs)} errors, first 3: {errs[:3]}")
    print(f"[i6] wall-clock: {elapsed:.1f}s")

    out = a.out or f"{RESULTS_DIR}/i6_events_{a.universe}_slip{a.slip_bp:g}.json.gz"
    with gzip.open(out, "wt") as f:
        json.dump(trades_by_key, f, default=str)
    print(f"[i6] -> {out}  (keys={list(trades_by_key.keys())})")

    if (a.universe == "liquid50" and abs(a.slip_bp - 3.0) < 1e-9
            and a.dir == "1" and "baseline" in trades_by_key):
        self_check(trades_by_key["baseline"])
    else:
        print("[i6] self-check SKIPPED (registry figures only apply to "
              "--universe liquid50 --slip-bp 3.0 --hor o1 --rr 1.5 --dir 1)")


if __name__ == "__main__":
    main()
