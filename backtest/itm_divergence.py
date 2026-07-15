"""Nifty ITM option divergence strategy — pure logic, feed-agnostic.

Spec: buy ITM CE/PE when the option's %-move outperforms the index's
%-move by >= div_pct AND the option's own move >= move_pct, inside the
entry windows. Exit via step trailing stop: initial SL = entry - 20
ticks; at every new 20-tick favourable milestone m, SL = entry +
(m - 5) ticks.

Feed snapshots via Strategy.on_price() — live LTPs, or 1m closes for
research (data: data/dhan_options_1m/NIFTY/ rolling series + ITM legs
~ ATM-1_CALL / ATM+1_PUT, spot: data/idx_1m/NIFTY.parquet; costs:
engine.costs ROUTES["options_premium"]; mind the rolling-series trap
in docs/DATA-INVENTORY.md).

Assumptions (spec was silent/contradictory):
- %-change baseline = first price seen each day (day open if fed from
  09:15). Call seed_baseline() first to use prev close instead.
- PE divergence = pe_pct - (-idx_pct); the spec's literal formula
  "(-pe_pct) - idx_pct" contradicts its own intent note — intent wins.
- One position at a time; CE checked before PE; re-entry allowed.
- EOD square-off at 15:15 (configurable) — options can't ride overnight.

STATUS: NOT BACKTESTED. RESEARCH-LOG priors are hostile: option-buying
died on real premiums (§4), chase-extended entry filters refuted (§5d,
§10), trailing exits refuted (§8b). Backtest before paper.
"""

from dataclasses import dataclass, field
from datetime import time


@dataclass
class Params:
    # entry windows (start, end) inclusive
    windows: tuple = ((time(9, 20), time(11, 30)), (time(13, 0), time(14, 30)))
    div_pct: float = 1.5          # option must beat index %-move by this
    move_pct: float = 10.0        # option's own %-move floor
    tick: float = 0.05            # NSE option tick size (₹)
    initial_sl_ticks: int = 20
    step_ticks: int = 20          # trail milestone spacing
    lock_offset_ticks: int = 5    # SL = milestone - offset
    square_off: time = time(15, 15)


class TrailingStop:
    def __init__(self, entry: float, p: Params):
        self.entry = entry
        self.p = p
        self.sl = entry - p.initial_sl_ticks * p.tick
        self._milestone = 0

    def on_price(self, ltp: float) -> bool:
        """Advance the trail; return True if stopped out."""
        if ltp <= self.sl:
            return True
        up_ticks = int((ltp - self.entry) / self.p.tick + 1e-9)
        m = (up_ticks // self.p.step_ticks) * self.p.step_ticks
        if m > self._milestone:
            self._milestone = m
            self.sl = self.entry + (m - self.p.lock_offset_ticks) * self.p.tick
        return False


def pct(cur: float, base: float) -> float:
    return (cur - base) / base * 100.0


def entry_signal(idx_pct: float, ce_pct: float, pe_pct: float, p: Params):
    """Return "CE", "PE", or None. CE has precedence.

    PE moves inverse to the index, so its outperformance vs the index's
    down-move is pe_pct - (-idx_pct) = pe_pct + idx_pct.
    """
    if ce_pct - idx_pct >= p.div_pct and ce_pct >= p.move_pct:
        return "CE"
    if pe_pct + idx_pct >= p.div_pct and pe_pct >= p.move_pct:
        return "PE"
    return None


class Strategy:
    """One position at a time; caller supplies spot + chosen ITM CE/PE LTPs."""

    def __init__(self, p: Params = None):
        self.p = p or Params()
        self.pos = None            # ("CE"|"PE", TrailingStop) or None
        self._day = None
        self._base = None          # (spot, ce, pe) baseline prices

    def seed_baseline(self, day, spot: float, ce: float, pe: float):
        """Optional: set %-change baseline (e.g. prev close) for `day`."""
        self._day, self._base = day, (spot, ce, pe)

    def in_window(self, t: time) -> bool:
        return any(a <= t <= b for a, b in self.p.windows)

    def on_price(self, now, spot: float, ce: float, pe: float):
        """Feed one snapshot (datetime + LTPs). Returns None or:
        {"action": "BUY",  "leg": "CE"|"PE", "price": x}
        {"action": "EXIT", "leg": ...,       "price": x, "reason": "sl"|"eod"}
        """
        if now.date() != self._day:
            self._day, self._base = now.date(), (spot, ce, pe)
        t = now.time()

        if self.pos:
            leg, trail = self.pos
            ltp = ce if leg == "CE" else pe
            if trail.on_price(ltp):
                self.pos = None
                return {"action": "EXIT", "leg": leg, "price": ltp, "reason": "sl"}
            if t >= self.p.square_off:
                self.pos = None
                return {"action": "EXIT", "leg": leg, "price": ltp, "reason": "eod"}
            return None

        if not self.in_window(t):
            return None
        b_spot, b_ce, b_pe = self._base
        leg = entry_signal(pct(spot, b_spot), pct(ce, b_ce), pct(pe, b_pe), self.p)
        if leg:
            price = ce if leg == "CE" else pe
            self.pos = (leg, TrailingStop(price, self.p))
            return {"action": "BUY", "leg": leg, "price": price}
        return None


if __name__ == "__main__":
    from datetime import datetime

    p = Params()

    # trailing math per spec: entry 100 -> SL 99.0; +20t -> +15t; +40t -> +35t
    tr = TrailingStop(100.0, p)
    assert abs(tr.sl - 99.0) < 1e-9
    assert not tr.on_price(101.0) and abs(tr.sl - 100.75) < 1e-9
    assert not tr.on_price(102.0) and abs(tr.sl - 101.75) < 1e-9
    assert tr.on_price(101.70)

    # signals
    assert entry_signal(0.5, 12.0, 0.0, p) == "CE"
    assert entry_signal(-1.0, 0.0, 11.0, p) == "PE"
    assert entry_signal(2.0, 9.0, 0.0, p) is None      # move floor fails
    assert entry_signal(11.0, 12.0, 0.0, p) is None    # divergence 1.0 < 1.5

    # end-to-end: baseline, window gate, CE entry, SL exit, PE entry, EOD exit
    s = Strategy(p)
    d = lambda h, m: datetime(2026, 7, 15, h, m)
    assert s.on_price(d(9, 15), 25000, 200.0, 200.0) is None   # sets baseline
    assert s.on_price(d(9, 19), 25050, 224.0, 200.0) is None   # before window
    a = s.on_price(d(9, 20), 25050, 224.0, 200.0)              # ce +12%, idx +0.2%
    assert a == {"action": "BUY", "leg": "CE", "price": 224.0}
    a = s.on_price(d(9, 21), 25050, 222.9, 200.0)              # -22 ticks
    assert a["action"] == "EXIT" and a["reason"] == "sl"
    a = s.on_price(d(13, 5), 24700, 200.0, 226.0)              # pe +13%, idx -1.2%
    assert a == {"action": "BUY", "leg": "PE", "price": 226.0}
    a = s.on_price(d(15, 15), 24700, 200.0, 226.5)
    assert a["action"] == "EXIT" and a["reason"] == "eod"
    print("all checks pass")
