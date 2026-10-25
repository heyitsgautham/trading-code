"""ICT multi-timeframe primitives: FVG / IFVG / swings / DOL / wick / CISD.

Everything here is strictly non-repainting: a value at index i uses only bars <= i.
Swing points are the one exception and they carry an explicit confirmation lag (see
`swings`) -- callers must use the confirmed-at index, never the swing's own index.

Used by the discovery script ict_mtf_bt.py.
"""
import heapq

import numpy as np
import pandas as pd

# ---------------------------------------------------------------- basics


def atr(h, l, c, n=14):
    """Wilder-ish ATR (simple rolling mean of TR). Returns float64 array."""
    pc = np.empty_like(c)
    pc[0] = c[0]
    pc[1:] = c[:-1]
    tr = np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc)))
    return pd.Series(tr).rolling(n, min_periods=1).mean().to_numpy()


def swings(h, l, k):
    """Fractal swing points with lookback/lookahead k.

    Returns (sh_idx, sh_px, sl_idx, sl_px) where *_idx are the bar indices of the
    swing itself. The swing is only KNOWN at index idx + k -- callers must respect
    that lag. Centre-window comparison; every bar tied with the window extreme
    counts, so a flat top of two equal highs yields two swings at one price.
    """
    n = len(h)
    w = 2 * k + 1
    if n < w:
        e = np.empty(0, dtype=np.int64)
        return e, np.empty(0), e.copy(), np.empty(0)
    hs = pd.Series(h)
    ls = pd.Series(l)
    rmax = hs.rolling(w, center=True).max().to_numpy()
    rmin = ls.rolling(w, center=True).min().to_numpy()
    is_sh = h >= rmax
    is_sl = l <= rmin
    is_sh[:k] = is_sh[n - k:] = False
    is_sl[:k] = is_sl[n - k:] = False
    sh_idx = np.flatnonzero(is_sh)
    sl_idx = np.flatnonzero(is_sl)
    return sh_idx, h[sh_idx], sl_idx, l[sl_idx]


def find_fvgs(h, l, a, min_atr_mult=0.0):
    """3-candle fair value gaps.

    Bullish at i: low[i] > high[i-2]  -> zone [high[i-2], low[i]]
    Bearish at i: high[i] < low[i-2]  -> zone [high[i], low[i-2]]

    Returns (idx, dirn, bot, top) arrays sorted by idx. dirn: +1 bull, -1 bear.
    Gaps smaller than min_atr_mult * ATR(i) are dropped as noise.
    """
    n = len(h)
    if n < 3:
        e = np.empty(0, dtype=np.int64)
        return e, e.copy(), np.empty(0), np.empty(0)
    i = np.arange(2, n)
    bull = l[i] > h[i - 2]
    bear = h[i] < l[i - 2]

    bi = i[bull]
    b_bot, b_top = h[bi - 2], l[bi]
    si = i[bear]
    s_bot, s_top = h[si], l[si - 2]

    idx = np.concatenate([bi, si])
    dirn = np.concatenate([np.ones(len(bi), np.int8), -np.ones(len(si), np.int8)])
    bot = np.concatenate([b_bot, s_bot])
    top = np.concatenate([b_top, s_top])

    keep = (top - bot) >= min_atr_mult * a[idx]
    idx, dirn, bot, top = idx[keep], dirn[keep], bot[keep], top[keep]
    o = np.argsort(idx, kind="stable")
    return idx[o], dirn[o], bot[o], top[o]


def rejection_wicks(o, h, l, c, frac=0.5):
    """Bars whose wick is >= frac of the bar range.

    Returns (bull_idx, bull_bot, bull_top, bear_idx, bear_bot, bear_top).
    Bullish (demand) POI = lower wick, zone [low, body_bot].
    Bearish (supply) POI = upper wick, zone [body_top, high].
    """
    rng = np.maximum(h - l, 1e-12)
    body_bot = np.minimum(o, c)
    body_top = np.maximum(o, c)
    bull = (body_bot - l) / rng >= frac
    bear = (h - body_top) / rng >= frac
    bi = np.flatnonzero(bull)
    si = np.flatnonzero(bear)
    return bi, l[bi], body_bot[bi], si, body_top[si], h[si]


def cisd_levels(o, c, min_run=2):
    """Change in state of delivery.

    Bullish CISD at i: the maximal run of consecutive down-close bars ending at i-1
    has length >= min_run, and close[i] > open[first bar of that run].
    Level = open of that first bar (the "opens line"). Bearish mirrored.

    Returns (bull_idx, bull_level, bear_idx, bear_level). Confirmed at index i,
    so usable from bar i onward with no lag.
    """
    n = len(c)
    down = c < o
    up = c > o
    bi, bl, si, sl_ = [], [], [], []
    # run_start[i] = index where the run of same-signed bars ending at i began
    run_start_dn = np.full(n, -1, np.int64)
    run_start_up = np.full(n, -1, np.int64)
    for i in range(n):
        if down[i]:
            run_start_dn[i] = run_start_dn[i - 1] if i and down[i - 1] else i
        if up[i]:
            run_start_up[i] = run_start_up[i - 1] if i and up[i - 1] else i
    for i in range(1, n):
        j = run_start_dn[i - 1]
        if j >= 0 and (i - j) >= min_run and c[i] > o[j]:
            bi.append(i)
            bl.append(o[j])
        j = run_start_up[i - 1]
        if j >= 0 and (i - j) >= min_run and c[i] < o[j]:
            si.append(i)
            sl_.append(o[j])
    return (np.array(bi, np.int64), np.array(bl), np.array(si, np.int64), np.array(sl_))


# ---------------------------------------------------------------- timeframe map


def closed_tf_index(ltf_lbl, ltf_min, htf_lbl, htf_min):
    """Map each LTF bar to the last HTF bar that is FULLY CLOSED at the LTF close.

    Repo resample convention is label="left", closed="left": bar labelled T covers
    [T, T+tf). So HTF bar T is complete only once T+htf_min has passed, and LTF bar
    L completes at L+ltf_min. Condition: T + htf_min <= L + ltf_min.

    Returns int64 array, -1 where no HTF bar is closed yet.
    """
    lt = ltf_lbl.astype("datetime64[ns]").astype(np.int64)
    ht = htf_lbl.astype("datetime64[ns]").astype(np.int64)
    ns = 60_000_000_000
    cutoff = lt + ltf_min * ns - htf_min * ns
    return np.searchsorted(ht, cutoff, side="right") - 1


# ---------------------------------------------------------------- HTF bias


def htf_components(o, h, l, c, a, k_swing=3, min_gap_atr=0.10, fvg_lookback=40,
                   min_dol_atr=1.0):
    """The two halves of the HTF bias condition, separately.

    fvg_up[i]  — "respecting price gaps in your direction": a bullish FVG formed
                 within `fvg_lookback` bars is un-invalidated (no close below its
                 bot) and price sits above it.
    dol_up[i]  — "heading toward an obvious major swing high": an unswept confirmed
                 swing high exists above price at >= min_dol_atr * ATR.
    Also returns the DOL prices. Mirrored *_dn for shorts. Non-repainting.
    """
    n = len(c)
    fvg_up = np.zeros(n, bool); fvg_dn = np.zeros(n, bool)
    dol_up = np.zeros(n, bool); dol_dn = np.zeros(n, bool)
    px_up = np.full(n, np.nan); px_dn = np.full(n, np.nan)

    f_idx, f_dir, f_bot, f_top = find_fvgs(h, l, a, min_gap_atr)
    formed = {}
    for p in range(len(f_idx)):
        formed.setdefault(int(f_idx[p]), []).append(p)

    sh_idx, sh_px, sl_idx, sl_px = swings(h, l, k_swing)
    sh_conf, sl_conf = {}, {}
    for p in range(len(sh_idx)):
        sh_conf.setdefault(int(sh_idx[p]) + k_swing, []).append(float(sh_px[p]))
    for p in range(len(sl_idx)):
        sl_conf.setdefault(int(sl_idx[p]) + k_swing, []).append(float(sl_px[p]))

    up_heap, dn_heap, live_bull, live_bear = [], [], [], []
    for i in range(n):
        for px in sh_conf.get(i, ()):
            heapq.heappush(up_heap, px)
        for px in sl_conf.get(i, ()):
            heapq.heappush(dn_heap, -px)
        while up_heap and up_heap[0] <= h[i]:
            heapq.heappop(up_heap)
        while dn_heap and -dn_heap[0] >= l[i]:
            heapq.heappop(dn_heap)

        live_bull = [g for g in live_bull if c[i] >= g[1]]
        live_bear = [g for g in live_bear if c[i] <= g[2]]
        for p in formed.get(i, ()):
            g = (int(f_idx[p]), float(f_bot[p]), float(f_top[p]))
            (live_bull if f_dir[p] > 0 else live_bear).append(g)

        lo = i - fvg_lookback
        bulls = [g for g in live_bull if g[0] >= lo]
        bears = [g for g in live_bear if g[0] >= lo]
        fvg_up[i] = bool(bulls) and c[i] > bulls[-1][1]
        fvg_dn[i] = bool(bears) and c[i] < bears[-1][2]

        u = up_heap[0] if up_heap else np.nan
        dn = -dn_heap[0] if dn_heap else np.nan
        px_up[i], px_dn[i] = u, dn
        dol_up[i] = u == u and (u - c[i]) >= min_dol_atr * a[i]
        dol_dn[i] = dn == dn and (c[i] - dn) >= min_dol_atr * a[i]
    return fvg_up, dol_up, px_up, fvg_dn, dol_dn, px_dn


def htf_bias(o, h, l, c, a, k_swing=3, min_gap_atr=0.10, fvg_lookback=40,
             n_respect=1, min_dol_atr=1.0):
    """Per-HTF-bar directional bias + draw-on-liquidity target.

    Bias is +1 (long) when the last `n_respect` bullish HTF FVGs formed within
    `fvg_lookback` bars are all un-invalidated (no HTF CLOSE below zone_bot) and
    price sits above the newest one's bot, AND an unswept swing high exists above
    price at distance >= min_dol_atr * ATR.

    Returns (bias int8[n], dol float[n]).  dol = nan where no target.
    Both are decided on bar i using only bars <= i.
    """
    n = len(c)
    bias = np.zeros(n, np.int8)
    dol = np.full(n, np.nan)
    dol_dn = np.full(n, np.nan)

    f_idx, f_dir, f_bot, f_top = find_fvgs(h, l, a, min_gap_atr)
    # per-bar list of gaps formed at that bar
    formed = {}
    for p in range(len(f_idx)):
        formed.setdefault(int(f_idx[p]), []).append(p)

    sh_idx, sh_px, sl_idx, sl_px = swings(h, l, k_swing)
    # swing confirmed at idx + k
    sh_conf = {}
    for p in range(len(sh_idx)):
        sh_conf.setdefault(int(sh_idx[p]) + k_swing, []).append(float(sh_px[p]))
    sl_conf = {}
    for p in range(len(sl_idx)):
        sl_conf.setdefault(int(sl_idx[p]) + k_swing, []).append(float(sl_px[p]))

    up_heap = []      # min-heap of unswept swing highs
    dn_heap = []      # max-heap (negated) of unswept swing lows
    live_bull = []    # [(form_idx, bot, top)] un-invalidated bullish gaps
    live_bear = []

    for i in range(n):
        for px in sh_conf.get(i, ()):
            heapq.heappush(up_heap, px)
        for px in sl_conf.get(i, ()):
            heapq.heappush(dn_heap, -px)
        while up_heap and up_heap[0] <= h[i]:
            heapq.heappop(up_heap)
        while dn_heap and -dn_heap[0] >= l[i]:
            heapq.heappop(dn_heap)

        # invalidate gaps on CLOSE through the far edge
        if live_bull:
            live_bull = [g for g in live_bull if c[i] >= g[1]]
        if live_bear:
            live_bear = [g for g in live_bear if c[i] <= g[2]]
        for p in formed.get(i, ()):
            g = (int(f_idx[p]), float(f_bot[p]), float(f_top[p]))
            (live_bull if f_dir[p] > 0 else live_bear).append(g)

        # drop stale
        lo_cut = i - fvg_lookback
        bulls = [g for g in live_bull if g[0] >= lo_cut]
        bears = [g for g in live_bear if g[0] >= lo_cut]

        up_t = up_heap[0] if up_heap else np.nan
        dn_t = -dn_heap[0] if dn_heap else np.nan
        dol[i] = up_t
        dol_dn[i] = dn_t

        long_ok = (len(bulls) >= n_respect and c[i] > bulls[-1][1]
                   and up_t == up_t and (up_t - c[i]) >= min_dol_atr * a[i])
        short_ok = (len(bears) >= n_respect and c[i] < bears[-1][2]
                    and dn_t == dn_t and (c[i] - dn_t) >= min_dol_atr * a[i])
        if long_ok and not short_ok:
            bias[i] = 1
        elif short_ok and not long_ok:
            bias[i] = -1
        # both / neither -> 0 (no clean bias)

    return bias, dol, dol_dn


# ---------------------------------------------------------------- MTF POI taps


def mtf_taps(o, h, l, c, a, poi_types=("fvg", "wick", "cisd"), min_gap_atr=0.10,
             wick_frac=0.5, cisd_min_run=2, poi_max_age=60):
    """Per-MTF-bar POI tap detection.

    A tap fires on the bar where price first trades into an UNTESTED POI zone of
    that direction. Each POI fires at most once. A POI is killed when an MTF bar
    CLOSES through its far edge.

    Returns (tap_long, tap_short, zone_bot_l, zone_top_l, zone_bot_s, zone_top_s)
    -- bool arrays and the tapped zone edges (nan where no tap).
    """
    n = len(c)
    tl = np.zeros(n, bool)
    ts = np.zeros(n, bool)
    zbl = np.full(n, np.nan)
    ztl = np.full(n, np.nan)
    zbs = np.full(n, np.nan)
    zts = np.full(n, np.nan)

    born_l = {}   # bar -> [(bot, top)] demand POIs available from that bar on
    born_s = {}

    def add(d, i, bot, top):
        d.setdefault(int(i), []).append((float(bot), float(top)))

    if "fvg" in poi_types:
        f_idx, f_dir, f_bot, f_top = find_fvgs(h, l, a, min_gap_atr)
        for p in range(len(f_idx)):
            add(born_l if f_dir[p] > 0 else born_s, f_idx[p], f_bot[p], f_top[p])
    if "wick" in poi_types:
        bi, bb, bt, si, sb, st = rejection_wicks(o, h, l, c, wick_frac)
        for p in range(len(bi)):
            add(born_l, bi[p], bb[p], bt[p])
        for p in range(len(si)):
            add(born_s, si[p], sb[p], st[p])
    if "cisd" in poi_types:
        ci, cl, di, dl = cisd_levels(o, c, cisd_min_run)
        # opens-line retest: treat as a thin zone anchored at the level
        for p in range(len(ci)):
            add(born_l, ci[p], cl[p] - 0.15 * a[min(int(ci[p]), n - 1)], cl[p])
        for p in range(len(di)):
            add(born_s, di[p], dl[p], dl[p] + 0.15 * a[min(int(di[p]), n - 1)])

    live_l = []   # [birth, bot, top]
    live_s = []
    for i in range(n):
        if live_l:
            keep = []
            hit = None
            for g in live_l:
                if c[i] < g[1] or (i - g[0]) > poi_max_age:
                    continue                      # invalidated / stale
                if l[i] <= g[2] and i > g[0]:
                    if hit is None or g[2] > hit[2]:
                        hit = g                   # tapped -> consumed
                    continue
                keep.append(g)
            live_l = keep
            if hit is not None:
                tl[i] = True
                zbl[i], ztl[i] = hit[1], hit[2]
        if live_s:
            keep = []
            hit = None
            for g in live_s:
                if c[i] > g[2] or (i - g[0]) > poi_max_age:
                    continue
                if h[i] >= g[1] and i > g[0]:
                    if hit is None or g[1] < hit[1]:
                        hit = g
                    continue
                keep.append(g)
            live_s = keep
            if hit is not None:
                ts[i] = True
                zbs[i], zts[i] = hit[1], hit[2]
        for b, t in born_l.get(i, ()):
            live_l.append([i, b, t])
        for b, t in born_s.get(i, ()):
            live_s.append([i, b, t])

    return tl, ts, zbl, ztl, zbs, zts


# ---------------------------------------------------------------- LTF trigger


def ifvg_triggers(o, h, l, c, a, min_gap_atr=0.10, full_body=False, max_age=30):
    """Inversion-FVG triggers on the LTF.

    A BULLISH trigger at bar i = some bearish FVG (formed within max_age bars) has
    a candle body close completely through its top:
        close[i] > zone_top          (full_body=False)
        min(open,close)[i] > top     (full_body=True)
    The inverted zone becomes the trigger's structural floor.

    Returns (trig_long, trig_short, src_idx_l, zbot_l, ztop_l, src_idx_s, zbot_s,
    ztop_s). src_idx = bar the source gap formed on, so the caller can enforce
    "formed strictly inside the leg that tapped the MTF POI".
    """
    n = len(c)
    tl = np.zeros(n, bool)
    ts = np.zeros(n, bool)
    sil = np.full(n, -1, np.int64)
    sis = np.full(n, -1, np.int64)
    zbl = np.full(n, np.nan)
    ztl = np.full(n, np.nan)
    zbs = np.full(n, np.nan)
    zts = np.full(n, np.nan)

    f_idx, f_dir, f_bot, f_top = find_fvgs(h, l, a, min_gap_atr)
    born = {}
    for p in range(len(f_idx)):
        born.setdefault(int(f_idx[p]), []).append(p)

    live_bear = []   # bearish gaps -> invert to bullish
    live_bull = []
    for i in range(n):
        probe = min(o[i], c[i]) if full_body else c[i]
        if live_bear:
            keep = []
            hit = None
            for g in live_bear:
                if (i - g[0]) > max_age:
                    continue
                if i > g[0] and probe > g[2]:
                    if hit is None or g[0] > hit[0]:
                        hit = g                   # newest inverted gap wins
                    continue
                keep.append(g)
            live_bear = keep
            if hit is not None:
                tl[i] = True
                sil[i], zbl[i], ztl[i] = hit[0], hit[1], hit[2]
        if live_bull:
            probe_s = max(o[i], c[i]) if full_body else c[i]
            keep = []
            hit = None
            for g in live_bull:
                if (i - g[0]) > max_age:
                    continue
                if i > g[0] and probe_s < g[1]:
                    if hit is None or g[0] > hit[0]:
                        hit = g
                    continue
                keep.append(g)
            live_bull = keep
            if hit is not None:
                ts[i] = True
                sis[i], zbs[i], zts[i] = hit[0], hit[1], hit[2]
        for p in born.get(i, ()):
            g = [int(f_idx[p]), float(f_bot[p]), float(f_top[p])]
            (live_bull if f_dir[p] > 0 else live_bear).append(g)

    return tl, ts, sil, zbl, ztl, sis, zbs, zts


# ---------------------------------------------------------------- self-check


def _demo():
    # FVG detection: hand-built 3-bar bullish gap (bar2 low 12 > bar0 high 10)
    o = np.array([9.0, 10.5, 13.0, 13.0, 12.0])
    h = np.array([10.0, 12.0, 14.0, 13.5, 12.5])
    l = np.array([8.0, 10.0, 12.0, 12.0, 11.0])
    c = np.array([9.5, 11.5, 13.5, 13.0, 11.5])
    a = np.ones(5) * 0.5
    idx, d, bot, top = find_fvgs(h, l, a, 0.0)
    assert list(idx) == [2] and d[0] == 1, (idx, d)
    assert bot[0] == 10.0 and top[0] == 12.0, (bot, top)

    # bearish gap: bar2 high < bar0 low
    h2 = np.array([12.0, 10.0, 8.0])
    l2 = np.array([11.0, 9.0, 7.0])
    idx2, d2, bot2, top2 = find_fvgs(h2, l2, np.ones(3) * 0.1, 0.0)
    assert list(idx2) == [2] and d2[0] == -1 and (bot2[0], top2[0]) == (8.0, 11.0)

    # min-size filter kills the gap
    assert len(find_fvgs(h, l, np.ones(5) * 100.0, 1.0)[0]) == 0

    # swings: peak at index 3
    hh = np.array([1.0, 2, 3, 9, 3, 2, 1])
    ll = np.array([1.0, 2, 3, 9, 3, 2, 1])
    sh_i, sh_p, sl_i, sl_p = swings(hh, ll, 2)
    assert list(sh_i) == [3] and sh_p[0] == 9.0, (sh_i, sh_p)

    # CISD: 3 down bars then a close above the first one's open
    oo = np.array([100.0, 98, 96, 94])
    cc = np.array([98.0, 96, 94, 101])
    bi, bl, si, sl2 = cisd_levels(oo, cc, min_run=2)
    assert list(bi) == [3] and bl[0] == 100.0, (bi, bl)
    assert len(cisd_levels(oo, cc, min_run=5)[0]) == 0

    # rejection wick: long lower wick
    ow = np.array([10.0]); hw = np.array([10.2]); lw = np.array([8.0]); cw = np.array([10.1])
    bi, bb, bt, *_ = rejection_wicks(ow, hw, lw, cw, 0.5)
    assert list(bi) == [0] and bb[0] == 8.0 and bt[0] == 10.0

    # IFVG: bearish gap then a close above its top
    h3 = np.array([12.0, 10.0, 8.0, 9.0, 11.5])
    l3 = np.array([11.0, 9.0, 7.0, 8.0, 9.0])
    o3 = np.array([11.5, 9.5, 7.5, 8.5, 9.5])
    c3 = np.array([11.2, 9.2, 7.2, 8.8, 11.2])
    tl, ts_, sil, zbl, ztl, *_ = ifvg_triggers(o3, h3, l3, c3, np.ones(5) * 0.1, 0.0)
    assert tl[4] and sil[4] == 2 and ztl[4] == 11.0, (tl, sil, ztl)

    # htf_components must agree with htf_bias where both fire
    rng = np.random.default_rng(0)
    hh2 = np.cumsum(rng.normal(0, 1, 300)) + 100
    h2 = hh2 + 0.5; l2 = hh2 - 0.5; c2 = hh2; o2 = np.roll(hh2, 1); o2[0] = hh2[0]
    a2 = atr(h2, l2, c2)
    fu, du, _, _, _, _ = htf_components(o2, h2, l2, c2, a2, 3, 0.1, 40, 1.0)
    b2, _, _ = htf_bias(o2, h2, l2, c2, a2, 3, 0.1, 40, 1, 1.0)
    both = fu & du
    assert ((b2 == 1) <= both).all(), "htf_bias long implies fvg_up & dol_up"

    # closed_tf_index: 5m LTF vs 15m HTF
    ltf = pd.date_range("2024-01-01 09:15", periods=6, freq="5min").values
    htf = pd.date_range("2024-01-01 09:15", periods=2, freq="15min").values
    m = closed_tf_index(ltf, 5, htf, 15)
    # 09:15,09:20,09:25 -> nothing closed; 09:30 onward -> htf bar 0
    assert list(m) == [-1, -1, 0, 0, 0, 1], list(m)

    print("ict_core self-check OK")


if __name__ == "__main__":
    _demo()
