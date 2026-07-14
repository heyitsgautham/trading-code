"""SMC structure detection — faithful port of indicators/smart-money-concepts.pine
(LuxAlgo). Signals on CLOSED candles only, pivot confirmed `size` bars late,
matching Pine `leg()` semantics exactly. No repainting.

Emits event records (BOS/CHoCH, swing+internal) with context so exit/filter
grids can be swept without re-running detection.
"""
import numpy as np

BULLISH, BEARISH = 1, -1


def atr(high, low, close, n=200):
    prev_c = np.concatenate([[close[0]], close[:-1]])
    tr = np.maximum(high - low, np.maximum(abs(high - prev_c), abs(low - prev_c)))
    out = np.full(len(tr), np.nan)
    if len(tr) >= n:
        # Wilder RMA to match ta.atr
        out[n - 1] = tr[:n].mean()
        for i in range(n, len(tr)):
            out[i] = (out[i - 1] * (n - 1) + tr[i]) / n
    return out


def detect_structure(o, h, l, c, size):
    """Port of leg(size) + getCurrentStructure + displayStructure cross logic.

    Returns list of dicts: one per BOS/CHoCH event.
      i: bar index of event (signal on this bar's close)
      dir: +1 bull break, -1 bear break
      tag: 'BOS' | 'CHoCH'
      level: broken pivot level
      pivot_i: bar index of the broken pivot
      opp_level: last opposite pivot level at event time (candidate SL anchor)
      opp_i: its bar index
      trail_top/trail_bottom: trailing extremes (premium/discount range)
    Also returns bias array (trend bias after each bar, 0 until first event).
    """
    n = len(c)
    events = []
    bias_arr = np.zeros(n, dtype=np.int8)

    leg = 0
    ph_level = np.nan; ph_i = -1; ph_crossed = True
    pl_level = np.nan; pl_i = -1; pl_crossed = True
    bias = 0
    trail_top = np.nan; trail_bottom = np.nan

    # rolling max/min of last `size` bars (inclusive current)
    for i in range(size, n):
        # pivot detection (confirmed at bar i, pivot located at i-size)
        w_h = h[i - size + 1:i + 1].max()
        w_l = l[i - size + 1:i + 1].min()
        new_leg_high = h[i - size] > w_h
        new_leg_low = l[i - size] < w_l
        prev_leg = leg
        if new_leg_high:
            leg = 0
        elif new_leg_low:
            leg = 1
        if leg != prev_leg:
            if leg == 1:  # startOfBullishLeg -> pivot LOW at i-size
                pl_level = l[i - size]; pl_i = i - size; pl_crossed = False
                trail_bottom = pl_level
                if np.isnan(trail_top):
                    trail_top = h[max(0, i - size):i + 1].max()
            else:          # pivot HIGH at i-size
                ph_level = h[i - size]; ph_i = i - size; ph_crossed = False
                trail_top = ph_level
                if np.isnan(trail_bottom):
                    trail_bottom = l[max(0, i - size):i + 1].min()
        # trailing extremes update (updateTrailingExtremes)
        if not np.isnan(trail_top):
            trail_top = max(trail_top, h[i])
            trail_bottom = min(trail_bottom, l[i])

        # bullish structure break: crossover(close, ph_level)
        if (not ph_crossed and not np.isnan(ph_level)
                and c[i] > ph_level and c[i - 1] <= ph_level):
            tag = 'CHoCH' if bias == BEARISH else 'BOS'
            events.append(dict(i=i, dir=BULLISH, tag=tag, level=ph_level,
                               pivot_i=ph_i,
                               opp_level=pl_level, opp_i=pl_i,
                               trail_top=trail_top, trail_bottom=trail_bottom))
            ph_crossed = True
            bias = BULLISH
        # bearish structure break: crossunder(close, pl_level)
        if (not pl_crossed and not np.isnan(pl_level)
                and c[i] < pl_level and c[i - 1] >= pl_level):
            tag = 'CHoCH' if bias == BULLISH else 'BOS'
            events.append(dict(i=i, dir=BEARISH, tag=tag, level=pl_level,
                               pivot_i=pl_i,
                               opp_level=ph_level, opp_i=ph_i,
                               trail_top=trail_top, trail_bottom=trail_bottom))
            pl_crossed = True
            bias = BEARISH
        bias_arr[i] = bias
    return events, bias_arr


def order_block(o, h, l, c, atr200, pivot_i, event_i, direction):
    """storeOrdeBlock port: OB = bar with extreme parsed low/high in
    [pivot_i, event_i). parsed = inverted for high-volatility bars
    (range >= 2*atr). Returns (ob_top, ob_bottom, ob_i)."""
    lo, hi = pivot_i, event_i
    if hi <= lo:
        hi = lo + 1
    seg = slice(lo, hi)
    rng = h[seg] - l[seg]
    a = atr200[seg]
    hv = rng >= 2 * np.where(np.isnan(a), np.inf, a)
    p_high = np.where(hv, l[seg], h[seg])
    p_low = np.where(hv, h[seg], l[seg])
    if direction == BULLISH:
        k = int(np.argmin(p_low))
    else:
        k = int(np.argmax(p_high))
    return float(p_high[k]), float(p_low[k]), lo + k


def fvg_events(o, h, l, c):
    """drawFairValueGaps port (chart timeframe, auto threshold).
    Returns list of (i, dir, top, bottom) where i = bar of confirmation."""
    n = len(c)
    out = []
    cum = 0.0
    for i in range(2, n):
        delta = (c[i - 1] - o[i - 1]) / (o[i - 1] * 100)
        cum += abs(delta)
        thr = cum / (i + 1) * 2
        if l[i] > h[i - 2] and c[i - 1] > h[i - 2] and delta > thr:
            out.append((i, BULLISH, l[i], h[i - 2]))
        if h[i] < l[i - 2] and c[i - 1] < l[i - 2] and -delta > thr:
            out.append((i, BEARISH, l[i - 2], h[i]))   # normalized: top > bottom
    return out


def equal_pivots(h, l, atr200, length=3, thr=0.1):
    """EQH/EQL port (getCurrentStructure equalHighLow=true): consecutive
    pivot-`length` highs/lows within thr*ATR200. Returns [(i, 'EQH'|'EQL',
    level)] — i = confirmation bar, level = extreme of the pair."""
    n = len(h)
    out = []
    leg = 0
    last_ph = np.nan; last_pl = np.nan
    for i in range(length, n):
        w_h = h[i - length + 1:i + 1].max()
        w_l = l[i - length + 1:i + 1].min()
        nlh = h[i - length] > w_h
        nll = l[i - length] < w_l
        prev = leg
        if nlh:
            leg = 0
        elif nll:
            leg = 1
        if leg != prev:
            a = atr200[i]
            if leg == 1:
                lvl = l[i - length]
                if a == a and last_pl == last_pl and abs(last_pl - lvl) < thr * a:
                    out.append((i, 'EQL', min(last_pl, lvl)))
                last_pl = lvl
            else:
                lvl = h[i - length]
                if a == a and last_ph == last_ph and abs(last_ph - lvl) < thr * a:
                    out.append((i, 'EQH', max(last_ph, lvl)))
                last_ph = lvl
    return out


def _self_check():
    rng = np.random.default_rng(7)
    n = 3000
    steps = rng.normal(0, 1, n).cumsum()
    c = 100 + steps
    o = np.concatenate([[100], c[:-1]])
    h = np.maximum(o, c) + abs(rng.normal(0, .5, n))
    l = np.minimum(o, c) - abs(rng.normal(0, .5, n))
    ev, bias = detect_structure(o, h, l, c, 5)
    assert len(ev) > 10, "no events on random walk?"
    for e in ev:
        i = e['i']
        # no lookahead: broken level must be a pivot strictly before event
        assert e['pivot_i'] <= i - 5
        if e['dir'] == BULLISH:
            assert c[i] > e['level'] and c[i - 1] <= e['level']
        else:
            assert c[i] < e['level'] and c[i - 1] >= e['level']
    # first event must be BOS (bias 0), CHoCH only after opposite bias
    assert ev[0]['tag'] == 'BOS'
    prev_bias = 0
    for e in ev:
        if e['tag'] == 'CHoCH':
            assert prev_bias == -e['dir']
        prev_bias = e['dir']
    a = atr(h, l, c, 200)
    top, bot, k = order_block(o, h, l, c, a, ev[5]['pivot_i'], ev[5]['i'], ev[5]['dir'])
    assert bot <= top and ev[5]['pivot_i'] <= k < ev[5]['i']
    fv = fvg_events(o, h, l, c)
    for i, d, top, bottom in fv:
        assert top > bottom
    print(f"self-check OK: {len(ev)} structure events, {len(fv)} FVGs")


if __name__ == '__main__':
    _self_check()
