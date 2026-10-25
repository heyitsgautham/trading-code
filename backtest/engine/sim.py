"""Trade loops — EXACT ports of the old scripts (parity-critical, don't improve).

simulate_intraday : backtest.py simulate_symbol (exits eod/flip/sl_tp/trail)
simulate_next_open: st_overnight_bt.py / overnight_bt.py loop (hold overnight,
                    exit at next trading day's first bar open)

Both consume a signal-annotated resampled df:
  columns datetime, open, high, low, close, volume, signal (raw ±1/0),
  esig (entry-filtered ±1/0). Entries always fill at the NEXT bar's open
  (house rule 3: signals on closed candles only).

Trade dicts carry FULL-precision floats; rounding for display/parity happens
downstream (the old scripts rounded at record time — the parity harness
replicates that).
"""

from .types import Trade


def simulate_intraday(sym, df, p) -> list[Trade]:
    """Port of backtest.py simulate_symbol. p keys:
    exit_type eod|flip|sl_tp|trail, estart, cutoff, sq_time, sl, tp, trail,
    slip, notional, max_per_day, fill_costs(value, is_buy).
    """
    trades: list[Trade] = []
    variant = p["exit_type"]
    fill_costs = p["fill_costs"]
    estart, cutoff, sq_time = p["estart"], p["cutoff"], p["sq_time"]
    times = df["datetime"]
    for _, day in df.groupby(times.dt.date, sort=False):
        o = day["open"].to_numpy()
        h = day["high"].to_numpy()
        lo = day["low"].to_numpy()
        c = day["close"].to_numpy()
        sig = day["signal"].to_numpy()
        esig = day["esig"].to_numpy()
        dt = day["datetime"].to_numpy()
        bar_t = day["datetime"].dt.time.to_numpy()
        n = len(day)
        sq = next((i for i in range(n) if bar_t[i] >= sq_time), n - 1)
        pos = None
        entries_today = 0
        max_pd = p.get("max_per_day", 0)

        def close_out(i, px, reason):
            nonlocal pos
            d, qty, epx = pos["dir"], pos["qty"], pos["px"]
            xpx = px * (1 - d * p["slip"])  # adverse slippage
            gross = d * (xpx - epx) * qty
            costs = pos["ecost"] + fill_costs(xpx * qty, is_buy=(d < 0))
            trades.append(
                {
                    "symbol": sym,
                    "dir": "LONG" if d > 0 else "SHORT",
                    "entry_time": str(pos["t"]),
                    "exit_time": str(dt[i]),
                    "entry_px": epx,
                    "exit_px": xpx,
                    "qty": qty,
                    "gross": gross,
                    "costs": costs,
                    "net": gross - costs,
                    "exit_reason": reason,
                }
            )
            pos = None

        for i in range(n):
            # 1) manage an open position against bar i
            if pos is not None:
                d = pos["dir"]
                if i >= sq:
                    close_out(i, o[i], "squareoff")
                elif variant == "flip" and pos.get("flip"):
                    close_out(i, o[i], "flip")
                elif variant == "sl_tp":
                    stop = pos["px"] * (1 - d * p["sl"])
                    tgt = pos["px"] * (1 + d * p["tp"])
                    if (d > 0 and lo[i] <= stop) or (d < 0 and h[i] >= stop):
                        close_out(i, stop, "stop")  # both hit -> stop first
                    elif (d > 0 and h[i] >= tgt) or (d < 0 and lo[i] <= tgt):
                        close_out(i, tgt, "target")
                elif variant == "trail":
                    pos["best"] = max(pos["best"], h[i]) if d > 0 else min(pos["best"], lo[i])
                    stop = pos["best"] * (1 - d * p["trail"])
                    if (d > 0 and lo[i] <= stop) or (d < 0 and h[i] >= stop):
                        close_out(i, stop, "trail")
                if pos is not None and variant == "flip" and sig[i] == -d:
                    pos["flip"] = True  # exit at next bar's open
            # 2) enter from the PREVIOUS bar's entry signal at this bar's open
            if (
                pos is None
                and 0 < i < sq
                and esig[i - 1] != 0
                and estart <= bar_t[i] <= cutoff
                and (not max_pd or entries_today < max_pd)
            ):
                d = int(esig[i - 1])
                epx = o[i] * (1 + d * p["slip"])
                qty = int(p["notional"] // epx)
                if qty > 0:
                    pos = {
                        "dir": d,
                        "px": epx,
                        "qty": qty,
                        "t": dt[i],
                        "best": epx,
                        "ecost": fill_costs(epx * qty, is_buy=(d > 0)),
                    }
                    entries_today += 1
        if pos is not None:  # data ended early
            close_out(n - 1, c[n - 1], "eod_close")
    return trades


def simulate_flip_close(sym, df, p) -> list[Trade]:
    """Port of st_clean_bt.py / st_study.py: long-only flip-to-flip, entry at
    the CLOSE of the confirmed BUY-flip bar, exit at the CLOSE of the SELL-flip
    bar (the old studies' entry-at-close convention, kept as-is for
    reproduction). esig[i]=1 marks the ENTRY bar (flip + persistence + gates,
    computed by the signal fn); signal holds the raw trend direction (+1 up).
    An open position at end-of-data is dropped, like the old scripts."""
    esig = df["esig"].to_numpy()
    sig = df["signal"].to_numpy()
    close = df["close"].to_numpy(dtype=float)
    dt = df["datetime"]
    slip, notional, rt_costs = p["slip"], p["notional"], p["rt_costs"]
    trades: list[Trade] = []
    pos = None
    for i in range(len(df)):
        if pos is None:
            if esig[i] == 1:
                pos = i
        elif i > 0 and sig[i] == -1 and sig[i - 1] == 1:  # SELL flip -> exit
            entry = close[pos] * (1 + slip)
            exit_ = close[i] * (1 - slip)
            qty = int(notional // entry)
            if qty > 0:
                bv, sv = entry * qty, exit_ * qty
                gross = sv - bv
                net = gross - rt_costs(bv, sv)
                trades.append(
                    {
                        "symbol": sym,
                        "dir": "LONG",
                        "entry_time": str(dt.iloc[pos]),
                        "exit_time": str(dt.iloc[i]),
                        "entry_px": entry,
                        "exit_px": exit_,
                        "qty": qty,
                        "gross": gross,
                        "costs": gross - net,
                        "net": net,
                        "net_bps": 1e4 * net / bv,
                        "gross_bps": 1e4 * gross / bv,
                        "days": (dt.iloc[i] - dt.iloc[pos]).total_seconds() / 86400,
                        "exit_reason": "flip",
                    }
                )
            pos = None
    return trades


def simulate_next_open(sym, df, p) -> list[Trade]:
    """Port of st_overnight_bt.py / overnight_bt.py: signal on closed bar i ->
    enter at bar i+1 open -> exit at next trading day's first bar open.
    One trade per signal date; the date is consumed only on a successful fill.

    p keys: slip, notional, rt_costs(bv, sv), qty_from_slipped,
    require_same_day_entry, entry_window ((t0, t1) on the ENTRY bar or None).
    """
    esig = df["esig"].to_numpy()
    n = len(df)
    op = df["open"].to_numpy(dtype=float)
    dt = df["datetime"]
    dates = dt.dt.date.to_numpy()
    times = dt.dt.time.to_numpy()

    day_first: dict = {}
    for i in range(n):
        day_first.setdefault(dates[i], i)
    days_sorted = sorted(day_first)
    nxt = {a: day_first[b] for a, b in zip(days_sorted, days_sorted[1:])}

    slip, notional = p["slip"], p["notional"]
    rt_costs = p["rt_costs"]
    window = p.get("entry_window")

    trades: list[Trade] = []
    used = set()
    for i in range(n - 1):
        if esig[i] != 1:  # long-only loop (house rule 4;
            continue  # no old script shorted overnight)
        ei = i + 1
        if p.get("require_same_day_entry") and dates[ei] != dates[i]:
            continue  # flip on last bar -> no same-day entry
        if window and not (window[0] <= times[ei] <= window[1]):
            continue
        # dedup key: entry-bar date (== signal date when require_same_day_entry;
        # overnight_bt.py's busy_until keyed on the entry date)
        edate = dates[ei]
        if edate in used:
            continue
        xi = nxt.get(dates[ei])  # next trading day's first bar
        if xi is None:
            continue
        entry = op[ei] * (1 + slip)
        exit_ = op[xi] * (1 - slip)
        qty = int(notional // (entry if p.get("qty_from_slipped", True) else op[ei]))
        if qty <= 0:
            continue
        bv, sv = entry * qty, exit_ * qty
        gross = sv - bv
        net = gross - rt_costs(bv, sv)
        trades.append(
            {
                "symbol": sym,
                "dir": "LONG",
                "entry_time": str(dt.iloc[ei]),
                "exit_time": str(dt.iloc[xi]),
                "entry_px": entry,
                "exit_px": exit_,
                "qty": qty,
                "gross": gross,
                "costs": gross - net,
                "net": net,
                "gross_bps": 1e4 * gross / bv,
                "net_bps": 1e4 * net / bv,
                "days": (dt.iloc[xi] - dt.iloc[ei]).total_seconds() / 86400,
                "exit_reason": "next_open",
            }
        )
        used.add(edate)
    return trades
