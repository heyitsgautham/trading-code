"""I25 sweep-fade engine -- ICT liquidity sweep -> displacement FVG -> fade, on 1m bars.

Fully vectorised: sweeps, gap confirmation, limit fills and TP/SL resolution are all
window-gather + argmax, never a bar loop. The only Python loop is the final
non-overlap pass over trades (a few thousand per symbol).

Non-repainting contract
-----------------------
* A fractal swing at bar `s` is usable only from bar `s + k` (ict_core.swings lag).
* A 3-bar FVG closing at bar `j` is usable only from bar `j + 1`.
* Entry, stop and target are all fixed at arm time from bars <= arm bar.
* Intrabar ties go to the stop (house convention).
"""
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import ict_core as ic  # noqa: E402

NEG, POS = -1e18, 1e18


# ---------------------------------------------------------------- sweeps

def sweeps(b, k, sweep_buf, max_level_age, side="both"):
    """First breach of the nearest confirmed, still-unswept fractal swing.

    Returns (i, dirn, extreme, level) where `i` is the sweep bar, dirn +1 = swept
    lows (fade long), -1 = swept highs (fade short), `extreme` is the sweep bar's
    own low/high and `level` the liquidity price taken out.
    """
    n = len(b)
    h, l, a, sess = b.h, b.l, b.atr, b.sess
    bars = np.arange(n)
    out = []

    for d in ((1, -1) if side == "both" else (1,) if side == "long" else (-1,)):
        s_idx, s_px, _sl_i, _sl_p = ic.swings(h, l, k)
        if d == 1:
            s_idx, s_px = _sl_i, _sl_p
        if len(s_idx) == 0:
            continue
        conf = s_idx + k                       # first bar the swing is knowable on
        pos = np.searchsorted(conf, bars, side="right") - 1
        ok = pos >= 0
        lvl = np.where(ok, s_px[np.clip(pos, 0, None)], np.nan)
        lvl_bar = np.where(ok, s_idx[np.clip(pos, 0, None)], 0)

        if d == 1:
            breach = ok & (l < lvl - sweep_buf * a)
        else:
            breach = ok & (h > lvl + sweep_buf * a)
        breach &= (bars - lvl_bar) <= max_level_age
        breach &= sess == sess[lvl_bar]        # never sweep a prior session's level

        cand = np.flatnonzero(breach)
        if len(cand) == 0:
            continue
        first = np.empty(len(cand), bool)      # first breach per active level only
        first[0] = True
        first[1:] = np.diff(pos[cand]) > 0
        cand = cand[first]
        out.append((cand, np.full(len(cand), d, np.int8),
                    (l if d == 1 else h)[cand], lvl[cand], lvl_bar[cand]))

    if not out:
        e = np.empty(0, np.int64)
        return e, e.astype(np.int8), np.empty(0), np.empty(0), e.copy()
    i = np.concatenate([o[0] for o in out])
    dirn = np.concatenate([o[1] for o in out])
    ext = np.concatenate([o[2] for o in out])
    lvl = np.concatenate([o[3] for o in out])
    lb = np.concatenate([o[4] for o in out])
    o = np.argsort(i, kind="stable")
    return i[o], dirn[o], ext[o], lvl[o], lb[o]


def gap_after(b, sw_i, dirn, min_gap_atr, W):
    """First displacement FVG in the fade direction within W bars of each sweep.

    Returns (j, prox, size_atr) with j = -1 where no qualifying gap formed. `prox`
    is the proximal (nearest-to-price) gap edge: gap top for a long, bottom for a
    short; `size_atr` is the gap width in ATRs.
    """
    idx, gd, bot, top = ic.find_fvgs(b.h, b.l, b.atr, min_gap_atr)
    j = np.full(len(sw_i), -1, np.int64)
    prox = np.full(len(sw_i), np.nan)
    gsz = np.full(len(sw_i), np.nan)
    for d in (1, -1):
        m = dirn == d
        if not m.any():
            continue
        gi = idx[gd == d]
        if len(gi) == 0:
            continue
        gb, gt = bot[gd == d], top[gd == d]
        # the whole 3-bar gap must form at or after the sweep bar: j - 2 >= sw_i
        p = np.searchsorted(gi, sw_i[m] + 2, side="left")
        good = (p < len(gi))
        pc = np.clip(p, 0, len(gi) - 1)
        good &= gi[pc] <= sw_i[m] + W
        jj = np.where(good, gi[pc], -1)
        j[m] = jj
        prox[m] = np.where(good, (gt if d == 1 else gb)[pc], np.nan)
        gsz[m] = np.where(good, (gt[pc] - gb[pc]) / b.atr[np.clip(gi[pc], 0, len(b) - 1)],
                          np.nan)
    return j, prox, gsz


# ---------------------------------------------------------------- fills / exits

def _pad(b, H):
    """Right-pad price arrays so a window gather never runs off the end."""
    n = len(b)
    h = np.concatenate([b.h, np.full(H, NEG)])
    l = np.concatenate([b.l, np.full(H, POS)])
    c = np.concatenate([b.c, np.full(H, np.nan)])
    o = np.concatenate([b.o, np.full(H, np.nan)])
    se = np.concatenate([b.sess_end, np.ones(H, bool)])
    valid = np.concatenate([np.ones(n, bool), np.zeros(H, bool)])
    return h, l, c, o, se, valid


def _first_true(mask):
    """Index of first True per row, or -1 if the row is all False."""
    any_ = mask.any(1)
    return np.where(any_, mask.argmax(1), -1)


# A window gather is (events x horizon) floats. On a 2.4M-bar crypto series that
# is ~500k events x 241 bars = ~1GB per array, so every gather runs in blocks.
CHUNK_CELLS = 8_000_000


def _blocks(n, H):
    step = max(1, CHUNK_CELLS // max(H, 1))
    return [(i, min(i + step, n)) for i in range(0, n, step)]


def limit_fill(b, arm, price, dirn, X):
    """Resting limit at `price` armed on bar `arm+1`, alive X bars. -1 = never filled."""
    if len(arm) == 0:
        return np.empty(0, np.int64)
    H = X + 1
    h, l, _c, _o, se, valid = _pad(b, H + 2)
    out = np.empty(len(arm), np.int64)
    off = np.arange(H)[None, :]
    for s0, s1 in _blocks(len(arm), H):
        w = arm[s0:s1, None] + 1 + off
        touch = np.where(dirn[s0:s1, None] == 1, l[w] <= price[s0:s1, None],
                         h[w] >= price[s0:s1, None])
        touch &= valid[w]
        # a session boundary kills the resting order before it can fill
        dead = np.cumsum(se[w], 1) - se[w] > 0
        touch &= ~dead
        f = _first_true(touch)
        out[s0:s1] = np.where(f < 0, -1, arm[s0:s1] + 1 + f)
    return out


def resolve(b, ent_i, ent_px, sl, tp, dirn, max_hold):
    """Walk each open trade forward to its exit. Stop wins intrabar ties.

    Returns (exit_i, exit_px, reason) with reason 0=TP 1=SL 2=time/session.
    """
    H = max_hold + 1
    h, l, c, _o, se, valid = _pad(b, H + 2)
    n = len(ent_i)
    ex_i = np.empty(n, np.int64)
    px = np.empty(n)
    reason = np.empty(n, np.int8)
    hz = np.arange(H)[None, :]
    BIG = H + 10
    for s0, s1 in _blocks(n, H):
        w = ent_i[s0:s1, None] + hz
        long_ = dirn[s0:s1, None] == 1
        hit_tp = np.where(long_, h[w] >= tp[s0:s1, None], l[w] <= tp[s0:s1, None]) & valid[w]
        hit_sl = np.where(long_, l[w] <= sl[s0:s1, None], h[w] >= sl[s0:s1, None]) & valid[w]
        # forced flatten: session end, end of data, or the hold cap (last window bar)
        forced = se[w] | ~valid[w]
        forced[:, -1] = True

        f_tp, f_sl, f_fx = _first_true(hit_tp), _first_true(hit_sl), _first_true(forced)
        a_tp = np.where(f_tp < 0, BIG, f_tp)
        a_sl = np.where(f_sl < 0, BIG, f_sl)
        a_fx = np.where(f_fx < 0, H - 1, f_fx)

        # stop wins ties; a forced flatten only applies if it lands strictly first
        rs = np.full(s1 - s0, 2, np.int8)
        rs = np.where((a_sl <= a_tp) & (a_sl <= a_fx), 1, rs)
        rs = np.where((a_tp < a_sl) & (a_tp <= a_fx), 0, rs)
        off = np.minimum(np.select([rs == 1, rs == 0], [a_sl, a_tp], a_fx), H - 1)

        xi = ent_i[s0:s1] + off
        p = np.select([rs == 0, rs == 1], [tp[s0:s1], sl[s0:s1]],
                      c[np.clip(xi, 0, len(c) - 1)])
        reason[s0:s1] = rs
        ex_i[s0:s1] = xi
        px[s0:s1] = np.where(np.isfinite(p), p, ent_px[s0:s1])
    return np.minimum(ex_i, len(b) - 1), px, reason


def dedupe(ent_i, ex_i, order):
    """One position at a time: greedily keep trades that start after the last exit."""
    keep = np.zeros(len(ent_i), bool)
    free = -1
    for t in order:
        if ent_i[t] > free:
            keep[t] = True
            free = ex_i[t]
    return keep


# ---------------------------------------------------------------- one config

def regime_sign(b, idx, n):
    """Sign of the trailing n-bar return at each bar, using closes <= idx only.

    +1 = the market has been rising into this bar, -1 = falling. This is the
    switch I25's OOS read pointed at: the sweep signal's edge is large in BOTH
    directions (|z| 7-13) and only its sign depends on the regime.
    """
    if b.smas is None:
        b.smas = {}
    key = ("ret", n)
    if key not in b.smas:
        c = b.c
        prev = np.empty(len(c))
        prev[:n] = np.nan
        prev[n:] = c[:-n]
        b.smas[key] = c / prev - 1.0
    r = b.smas[key][idx]
    return np.where(np.isnan(r), 0, np.sign(r)).astype(np.int8)


def trend_ok(b, idx, dirn, n):
    """Is the bar's own close on the right side of its SMA(n)?

    A long-only fade of downside sweeps is structurally short volatility in a
    crash: every swept low keeps going. This is the standard trend gate, decided
    on bar `idx` from closes <= idx, so it never repaints.
    """
    if n <= 0:
        return np.ones(len(idx), bool)
    if b.smas is None:
        b.smas = {}
    if n not in b.smas:
        b.smas[n] = pd.Series(b.c).rolling(n, min_periods=n).mean().to_numpy()
    m = b.smas[n][idx]
    up = b.c[idx] > m
    return np.where(dirn == 1, up, ~up) & np.isfinite(m)


def sizing_atr(b, n):
    """ATR(n) on the same 1m bars, used to scale stop/target.

    n=14 is the signal-scale vol; n=240 is ~4h vol. Decoupling the risk scale
    from the signal scale is what lets a 1m-frequency book carry trades wide
    enough to clear a fixed per-trade cost.

    Memoised ON the Bars object, never in a module dict keyed by id() -- CPython
    reuses addresses after GC, so a worker that processes several symbols would
    hand back a previous symbol's ATR array.
    """
    if n == 14:
        return b.atr
    if b.atrs is None:
        b.atrs = {}
    if n not in b.atrs:
        b.atrs[n] = ic.atr(b.h, b.l, b.c, n)
    return b.atrs[n]


def run_symbol(b, cfg):
    """Backtest one symbol. Returns a dict of per-trade arrays (gross, pre-cost)."""
    sw_i, dirn, ext, lvl, lvl_bar = sweeps(b, cfg["k"], cfg["sweep_buf"],
                                           cfg["max_level_age"], cfg["side"])
    if len(sw_i) == 0:
        return None
    a = b.atr
    # mode "fade" trades against the sweep (classic ICT); "cont" trades with it.
    # They differ in two places: the traded direction, and what invalidates the
    # idea -- a fade dies if the sweep extreme gives way, a continuation dies if
    # price reclaims the level it just took out.
    # Realized depth of the bar that actually fired, in ATRs. Distinct from
    # cfg["sweep_buf"], which is a DETECTION threshold and changes which bar
    # fires at all. Filtering on realized depth keeps first-touch detection and
    # then selects the violent sweeps; both are known at the sweep bar's close.
    msd = cfg.get("min_sweep_depth", 0.0)
    if msd > 0:
        keep_d = np.abs(ext - lvl) / np.maximum(a[sw_i], 1e-12) >= msd
        sw_i, dirn, ext, lvl, lvl_bar = (x[keep_d] for x in
                                         (sw_i, dirn, ext, lvl, lvl_bar))
        if len(sw_i) == 0:
            return None
    fade = cfg.get("mode", "fade") == "fade"
    if not fade:
        dirn = (-dirn).astype(np.int8)
    stop_ref = ext if fade else lvl

    if cfg["entry"] == "market_sweep":          # A1: no gap confirmation at all
        arm = sw_i
        ent_i = np.minimum(sw_i + 1, len(b) - 1)
        ent_px = b.o[ent_i]
        ok = (sw_i + 1) < len(b)
        j = sw_i.copy()
        gsz = np.zeros(len(sw_i))
    else:
        j, prox, gsz = gap_after(b, sw_i, dirn, cfg["min_gap_atr"], cfg["W"])
        ok = j >= 0
        if cfg.get("max_gap_atr", 0):
            ok &= gsz <= cfg["max_gap_atr"]
        sw_i, dirn, ext, lvl, lvl_bar, stop_ref, j, prox, gsz = (
            x[ok] for x in (sw_i, dirn, ext, lvl, lvl_bar, stop_ref, j, prox, gsz))
        if len(sw_i) == 0:
            return None
        arm = j
        if cfg["entry"] == "market_gap":        # market on the bar after the gap closes
            ent_i = np.minimum(j + 1, len(b) - 1)
            ent_px = b.o[ent_i]
            ok = (j + 1) < len(b)
        else:                                   # limit_gap: rest at the proximal edge
            ent_i = limit_fill(b, j, prox, dirn, cfg["X"])
            ok = ent_i >= 0
            ent_px = np.where(ok, prox, np.nan)

    sw_i, dirn, ext, lvl, lvl_bar, stop_ref, j, gsz, ent_i, ent_px = (
        x[ok] for x in (sw_i, dirn, ext, lvl, lvl_bar, stop_ref, j, gsz, ent_i, ent_px))
    if len(sw_i) == 0:
        return None

    risk_ref = sizing_atr(b, cfg.get("stop_atr_n", 14))[sw_i]
    sl = np.where(dirn == 1, stop_ref - cfg["stop_buf"] * risk_ref,
                  stop_ref + cfg["stop_buf"] * risk_ref)
    r = np.abs(ent_px - sl)
    good = np.isfinite(r) & (r > 0) & np.isfinite(ent_px)
    tn = cfg.get("trend_n", 0)
    if tn:
        good &= trend_ok(b, sw_i, dirn, tn)
    rn = cfg.get("regime_n", 0)
    if rn:
        # trade only when the side this sweep implies agrees with the regime
        good &= dirn == regime_sign(b, sw_i, rn)
    mar = cfg.get("min_atr_ratio", 0.0)
    if mar > 0:
        slow0 = sizing_atr(b, 240)
        good &= (a[sw_i] / np.maximum(slow0[sw_i], 1e-12)) >= mar
    mab = cfg.get("min_atr_bps", 0.0)
    if mab > 0:
        good &= (a[sw_i] / b.c[sw_i] * 1e4) >= mab
    floor = cfg.get("min_risk_bps", 0.0)
    if floor > 0:
        # a trade whose stop is closer than the floor can never outrun a fixed
        # per-trade cost, whatever its hit rate
        good &= (r / ent_px * 1e4) >= floor
    cap = cfg.get("max_risk_bps", 0.0)
    if cap > 0:
        good &= (r / ent_px * 1e4) <= cap
    sw_i, dirn, ext, lvl, lvl_bar, j, gsz, ent_i, ent_px, sl, r = (
        x[good] for x in (sw_i, dirn, ext, lvl, lvl_bar, j, gsz, ent_i, ent_px, sl, r))
    if len(sw_i) == 0:
        return None

    if cfg["target"] == "dol":
        tp = _dol_target(b, ent_i, dirn, cfg["k"], ent_px, r)
    elif cfg["target"] == "time":
        tp = np.where(dirn == 1, ent_px * 1e6, ent_px * -1e6)
    else:
        rr = float(cfg["target"][2:])
        tp = np.where(dirn == 1, ent_px + rr * r, ent_px - rr * r)

    ex_i, ex_px, reason = resolve(b, ent_i, ent_px, sl, tp, dirn, cfg["max_hold"])
    order = np.argsort(ent_i, kind="stable")
    keep = dedupe(ent_i, ex_i, order)
    if not keep.any():
        return None

    sel = np.flatnonzero(keep)
    sel = sel[np.argsort(ent_i[sel], kind="stable")]
    d, ei, xi = dirn[sel], ent_i[sel], ex_i[sel]
    epx, xpx = ent_px[sel], ex_px[sel]
    ret = d * (xpx - epx) / epx * 1e4          # gross bps, signed by direction
    slow = sizing_atr(b, 240)
    si = sw_i[sel]
    # raw forward returns from the fill, no TP/SL -- signal quality decoupled
    # from exit design, so a bad exit cannot hide a good signal or vice versa.
    fwd = {}
    for hz in (5, 15, 60, 240, 480, 1440):
        k2 = np.minimum(ei + hz, len(b) - 1)
        fwd[f"fwd{hz}"] = d * (b.c[k2] - epx) / epx * 1e4
    tod = (b.dt[ei].astype("datetime64[m]").astype(np.int64) % 1440) // 60
    return dict(sym=b.sym, dt=b.dt[ei], ent_i=ei, ex_i=xi, dirn=d,
                ent=epx, exit=xpx, bps=ret, reason=reason[sel],
                hold=(xi - ei).astype(np.int32), risk_bps=r[sel] / epx * 1e4,
                # --- entry-time features, all fixed before the fill ---
                gap_atr=gsz[sel],
                sweep_depth=np.abs(ext[sel] - lvl[sel]) / np.maximum(b.atr[si], 1e-12),
                level_age=(si - lvl_bar[sel]).astype(np.int32),
                disp_bars=(j[sel] - si).astype(np.int32),
                entry_delay=(ei - j[sel]).astype(np.int32),
                atr_bps=b.atr[si] / b.c[si] * 1e4,
                atr_ratio=b.atr[si] / np.maximum(slow[si], 1e-12),
                tod=tod.astype(np.int32), **fwd)


def _dol_target(b, ent_i, dirn, k, ent_px, r):
    """Target = nearest opposite-side confirmed swing beyond entry, capped at 5R."""
    sh_i, sh_p, sl_i, sl_p = ic.swings(b.h, b.l, k)
    tp = np.where(dirn == 1, ent_px + 2.0 * r, ent_px - 2.0 * r)
    for d, idx, px in ((1, sh_i, sh_p), (-1, sl_i, sl_p)):
        m = dirn == d
        if not m.any() or len(idx) == 0:
            continue
        conf = idx + k
        p = np.searchsorted(conf, ent_i[m], side="right") - 1
        # walk back to the most recent swing that is actually beyond entry
        cand = np.full(m.sum(), np.nan)
        for back in range(0, 12):
            pp = p - back
            v = pp >= 0
            q = np.where(v, px[np.clip(pp, 0, None)], np.nan)
            beyond = v & (q > ent_px[m] if d == 1 else q < ent_px[m])
            cand = np.where(np.isnan(cand) & beyond, q, cand)
        far = np.where(dirn[m] == 1, ent_px[m] + 5 * r[m], ent_px[m] - 5 * r[m])
        near = np.where(dirn[m] == 1, ent_px[m] + 0.5 * r[m], ent_px[m] - 0.5 * r[m])
        q = np.where(np.isnan(cand), far, cand)
        q = np.where(dirn[m] == 1, np.clip(q, near, far), np.clip(q, far, near))
        tp[m] = q
    return tp
