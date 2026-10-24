"""Which Indian vehicle should the Ix strategies trade? (RESEARCH-LOG s16)

Three questions, one script:

  cmp    Same I6 signal, same trades, priced as stock futures vs cash
         delivery/BTST. Each vehicle carries its OWN slippage tier table
         (cash books are thinner -- i6_costs.TIERS vs TIERS_CASH) and its OWN
         statutory costs (engine.costs). Sized both at the house Rs1L
         convention and at a real futures lot, because flat brokerage
         amortises and the house convention overstates cost by ~3.3 bps.

  lots   Rs50L feasibility. Stock futures cannot be sized below one lot
         (median ~Rs6.4L notional), so the published 0.26x-notional I6
         sizing is not reachable. Sweeps a concurrency cap instead.

  basis  THE ONE THAT MATTERS. Every futures backtest in this repo runs on
         CASH 1m bars with a futures cost schedule bolted on -- there is no
         expired-futures 1m data (DATA-INVENTORY s3). This measures what that
         proxy omits, from bhav_full (futures close) vs sec_bhavdata (cash
         close), and re-runs I6's headline stats with it applied.

    python vehicle_bt.py cmp
    python vehicle_bt.py lots
    python vehicle_bt.py basis
    python vehicle_bt.py --check
"""
import argparse
import csv
import gzip
import json
import math
import statistics as st
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import i6_costs as ic
from engine.costs import delivery_btst_rt, futures_rt, intraday_equity_fill
from engine.data import load_1m, resample

ROOT = Path(__file__).resolve().parent
DATA, RES = ROOT / "data", ROOT / "results"
RAW = RES / "i6_events_all210_slip3.json.gz"
MAXRANK, CAPITAL, FMT = 160, 5_000_000, "%Y-%m-%d %H:%M:%S"


def load_stream(tiers):
    ev = json.loads(gzip.open(RAW).read())["baseline"]
    tr, _ = ic.reprice(ev, ic.pit_ranks(), base_bp=3.0, max_rank=MAXRANK, tiers=tiers)
    return sorted(tr, key=lambda t: t["entry_time"])


# ---------------------------------------------------------- cash-intraday ---
def intraday_rt(buy_val, sell_val):
    """Roundtrip adapter over the per-fill cash-intraday cost fn, same call
    shape as futures_rt/delivery_btst_rt so it drops into priced() unchanged."""
    return intraday_equity_fill(buy_val, True) + intraday_equity_fill(sell_val, False)


_bar1515_cache = {}


def bar_1515(sym):
    """{'YYYY-MM-DD': open px of that day's 15:15 15m bar}, cached per symbol.

    ponytail: reuses engine.data's own load_1m/resample (the exact functions
    smc_bt.prep uses) instead of re-deriving 15m bars a second way -- one
    session_filter=True resample gives every day's last full bar for free.
    """
    if sym not in _bar1515_cache:
        df = resample(load_1m(sym, ca_adjust=True, muhurat_filter=True, cache=True),
                      15, session_filter=True)
        r = df[df["datetime"].dt.time == datetime.strptime("15:15", "%H:%M").time()]
        _bar1515_cache[sym] = dict(zip(r["datetime"].dt.strftime("%Y-%m-%d"), r["open"]))
    return _bar1515_cache[sym]


def squareoff_1515(trades):
    """I6-family trades hold overnight to next-day open ('time' exits, ~96% of
    the stream) or hit SL/TP intraday on the entry day itself (bracket_walk in
    smc_bt.simulate never looks past that day's close, so those exits are
    already <=15:15 and pass through untouched). This forces every 'time' exit
    to the ENTRY day's 15:15 bar instead of the next day's open -- the cash-
    intraday route's decisive re-pricing. Same 3bp-embedded-price convention
    the source dumps use, so i6_costs.reprice's back-out/reapply step still
    works unmodified on the result.

    ponytail: fill = that bar's OPEN (the price prevailing AT 15:15), exactly
    the convention smc_bt already uses for its own next-day-open time exits --
    not a real order-book match, but the same approximation as everywhere else
    in this repo's clock exits.
    Returns (transformed_trades, n_dropped_missing_1515_bar).
    """
    out, dropped = [], 0
    for t in trades:
        if t.get("reason") != "time":
            out.append(t)
            continue
        date = t["entry_time"][:10]
        px = bar_1515(t["sym"]).get(date)
        if px is None:
            dropped += 1
            continue
        d = t["dir"]
        out.append(dict(t, exit=px * (1 - d * 3e-4), exit_time=f"{date} 15:15:00",
                         reason="sqoff1515"))
    return out, dropped


def lot_sizes():
    return json.loads((RES / "fut_lot_sizes.json").read_text())


def priced(tr, costfn, notional_of):
    """[(net_bps, year)] with each trade sized at notional_of(t)."""
    out = []
    for t in tr:
        n = notional_of(t)
        if not n:
            continue
        qty, d = n / t["entry"], t["dir"]
        bv, sv = ((t["entry"] * qty, t["exit"] * qty) if d > 0
                  else (t["exit"] * qty, t["entry"] * qty))
        gross = d * (t["exit"] - t["entry"]) * qty
        out.append(((gross - costfn(bv, sv)) / n * 1e4, t["entry_time"][:4]))
    return out


def stats(x):
    if len(x) < 2:
        return None
    m = st.mean(x)
    return len(x), m, m / (st.stdev(x) / math.sqrt(len(x)))


def split(rows):
    return (stats([v for v, y in rows if y <= "2024"]),
            stats([v for v, y in rows if y >= "2025"]))


# ---------------------------------------------------------------- cmp -------
def cmd_cmp():
    fut, cash, lots = load_stream(ic.TIERS), load_stream(ic.TIERS_CASH), lot_sizes()
    lotn = lambda t: lots[t["sym"]] * t["entry"] if t["sym"] in lots else None
    one = lambda t: 100_000

    print("I6 signal @ PIT-160, identical trades, priced as two vehicles.\n")
    hdr = (f"{'sizing':22s} {'vehicle':20s} | {'IS n':>5s} {'IS net':>7s} {'IS t':>6s}"
           f" | {'OOS n':>5s} {'OOS net':>8s} {'OOS t':>6s}")
    print(hdr); print("-" * len(hdr))
    for lbl, nf in [("Rs1L (house conv.)", one), ("1 futures lot (real)", lotn)]:
        for vn, tr, cf in [("stock futures", fut, futures_rt),
                           ("cash delivery/BTST", cash, delivery_btst_rt)]:
            i, o = split(priced(tr, cf, nf))
            print(f"{lbl:22s} {vn:20s} | {i[0]:5d} {i[1]:7.1f} {i[2]:6.2f}"
                  f" | {o[0]:5d} {o[1]:8.1f} {o[2]:6.2f}")

    ln = sorted(lots[t["sym"]] * t["entry"] for t in fut if t["sym"] in lots)
    print(f"\nmedian lot notional Rs{st.median(ln):,.0f}. Flat brokerage (Rs40 RT) is "
          f"{40/st.median(ln)*1e4:.2f} bps there vs {40/1e5*1e4:.2f} bps at Rs1L,")
    print("so the house Rs1L convention charges I6 ~3.3 bps/trade it would not pay.\n")
    print("Round-trip statutory cost at Rs1L notional:")
    for n, fn in [("stock futures", futures_rt), ("cash delivery/BTST", delivery_btst_rt)]:
        c = fn(1e5, 1e5); print(f"  {n:22s} Rs{c:7.2f} = {c/1e5*1e4:6.2f} bps")
    c = intraday_equity_fill(1e5, True) + intraday_equity_fill(1e5, False)
    print(f"  {'cash intraday':22s} Rs{c:7.2f} = {c/1e5*1e4:6.2f} bps  (not reachable: "
          "I6 holds overnight)")


# ------------------------------------------------------------ intraday -----
def cmd_intraday():
    """I6 alone, forced 15:15 same-day square-off vs the registered overnight
    hold -- the family-wide version (I2/I4/I5 too) is equity_route_cmp.py,
    which reuses squareoff_1515/intraday_rt defined above."""
    ev = json.loads(gzip.open(RAW).read())["baseline"]
    sq, dropped = squareoff_1515(ev)
    print(f"I6: {len(ev)} raw trades, {dropped} dropped (no 15:15 bar) before PIT-160/tier repricing.\n")

    pit, one = ic.pit_ranks(), lambda t: 100_000
    hdr = (f"{'route':20s} | {'IS n':>5s} {'IS gr':>6s} {'IS net':>7s} {'IS t':>6s}"
           f" | {'OOS n':>5s} {'OOS gr':>7s} {'OOS net':>8s} {'OOS t':>6s}")
    print(hdr); print("-" * len(hdr))
    for lbl, src, tiers, cf in [
        ("stock futures", ev, ic.TIERS, futures_rt),
        ("cash delivery/BTST", ev, ic.TIERS_CASH, delivery_btst_rt),
        ("cash intraday@15:15", sq, ic.TIERS_CASH, intraday_rt),
    ]:
        tr, _ = ic.reprice(src, pit, base_bp=3.0, max_rank=MAXRANK, tiers=tiers)
        net_rows, gross_rows = [], []
        for t in tr:
            n = one(t); qty, d = n / t["entry"], t["dir"]
            bv, sv = ((t["entry"] * qty, t["exit"] * qty) if d > 0
                      else (t["exit"] * qty, t["entry"] * qty))
            gross = d * (t["exit"] - t["entry"]) * qty
            net_rows.append(((gross - cf(bv, sv)) / n * 1e4, t["entry_time"][:4]))
            gross_rows.append((gross / n * 1e4, t["entry_time"][:4]))
        ni, no = split(net_rows); gi, go = split(gross_rows)
        print(f"{lbl:20s} | {ni[0]:5d} {gi[1]:6.1f} {ni[1]:7.1f} {ni[2]:6.2f}"
              f" | {no[0]:5d} {go[1]:7.1f} {no[1]:8.1f} {no[2]:6.2f}")


# --------------------------------------------------------------- lots -------
def _sim(tr, costfn, notional_of, k, capital, oos):
    eq = peak = capital
    dd, opn, taken, skipped, peak_gross = 0.0, [], 0, 0, 0.0
    for t in tr:
        y = t["entry_time"][:4]
        if (y >= "2025") != oos:
            continue
        ent = datetime.strptime(t["entry_time"], FMT)
        opn = [p for p in opn if p[0] > ent]
        n = notional_of(t)
        if n is None or len(opn) >= k:
            skipped += 1; continue
        qty, d = n / t["entry"], t["dir"]
        bv, sv = ((t["entry"] * qty, t["exit"] * qty) if d > 0
                  else (t["exit"] * qty, t["entry"] * qty))
        eq += d * (t["exit"] - t["entry"]) * qty - costfn(bv, sv)
        taken += 1
        opn.append((datetime.strptime(t["exit_time"], FMT), n))
        peak_gross = max(peak_gross, sum(p[1] for p in opn))
        peak = max(peak, eq); dd = min(dd, eq / peak - 1)
    return taken, skipped, (eq / capital - 1) * 100, dd * 100, peak_gross / capital


def cmd_lots():
    fut, cash, lots = load_stream(ic.TIERS), load_stream(ic.TIERS_CASH), lot_sizes()
    lotn = lambda t: lots[t["sym"]] * t["entry"] if t["sym"] in lots else None

    ln = sorted(lots[t["sym"]] * t["entry"] for t in fut
                if t["sym"] in lots and t["entry_time"][:4] >= "2025")
    q = lambda p: ln[int(p * len(ln))]
    print(f"Stock-futures lot notional, 2025-26 trades: p10 Rs{q(.1):,.0f} | "
          f"median Rs{st.median(ln):,.0f} | p90 Rs{q(.9):,.0f}")
    print(f"Published I6 sizing at Rs50L is 0.26x peak notional = Rs{0.26*CAPITAL:,.0f} "
          "GROSS across all open positions,")
    print("which is smaller than ONE lot of the median name. The published sizing is "
          "not reachable at Rs50L;")
    print("what follows sizes 1 lot per name and caps concurrency instead.\n")

    hdr = (f"{'cap k':>5s} {'vehicle':20s} {'taken':>6s} {'skip':>5s} {'ret %':>7s}"
           f" {'maxDD %':>8s} {'peak x':>7s}")
    print("Rs50L, OOS 2025-26, both vehicles at the SAME peak notional")
    print(hdr); print("-" * len(hdr))
    for k in (2, 4, 6, 10, 22):
        tk, sk, r, d, pg = _sim(fut, futures_rt, lotn, k, CAPITAL, True)
        print(f"{k:5d} {'futures (1 lot)':20s} {tk:6d} {sk:5d} {r:7.1f} {d:8.1f} {pg:7.2f}")
        tgt = pg * CAPITAL / k
        tk, sk, r, d, pg2 = _sim(cash, delivery_btst_rt, lambda t, n=tgt: n, k, CAPITAL, True)
        print(f"{'':5s} {'cash (matched)':20s} {tk:6d} {sk:5d} {r:7.1f} {d:8.1f} {pg2:7.2f}")
    print("\nCash clears the lot constraint (it has none) and captures ~0.5% more "
          "signals for it -- and still loses money.")


# -------------------------------------------------------------- basis -------
def _basis_map(day, syms):
    """{sym: (near_expiry, futures/cash - 1)} for one session, or {}."""
    fp, sp = DATA / "bhav_full" / f"{day}.csv.gz", DATA / "sec_bhavdata" / f"{day}.csv.gz"
    if not (fp.exists() and sp.exists()):
        return {}
    fut = {}
    with gzip.open(fp, "rt") as f:
        for r in csv.DictReader(f):
            if r["FinInstrmTp"] != "STF" or r["TckrSymb"] not in syms:
                continue
            cur = fut.get(r["TckrSymb"])
            if cur is None or r["XpryDt"] < cur[0]:      # near month
                fut[r["TckrSymb"]] = (r["XpryDt"], float(r["ClsPric"]))
    cash = {}
    with gzip.open(sp, "rt") as f:
        for r in csv.DictReader(f):
            if r["SERIES"].strip() != "EQ":
                continue
            s = r["SYMBOL"].strip()
            if s in syms:
                cash[s] = float(r["CLOSE_PRICE"])
    return {s: (fut[s][0], fut[s][1] / cash[s] - 1)
            for s in fut if cash.get(s, 0) > 0}


def cmd_basis():
    tr, lots = load_stream(ic.TIERS), lot_sizes()
    for t in tr:                                   # net bps at real lot size
        n = lots[t["sym"]] * t["entry"] if t["sym"] in lots else 100_000
        qty, d = n / t["entry"], t["dir"]
        bv, sv = ((t["entry"] * qty, t["exit"] * qty) if d > 0
                  else (t["exit"] * qty, t["entry"] * qty))
        t["nb"] = (d * (t["exit"] - t["entry"]) * qty - futures_rt(bv, sv)) / n * 1e4

    syms = {t["sym"] for t in tr}
    days = sorted({t["entry_time"][:10] for t in tr} | {t["exit_time"][:10] for t in tr})
    B = {d: _basis_map(d.replace("-", ""), syms) for d in days}

    def adj(t):
        """dir-signed basis change over the hold; None if unmeasurable or rolls."""
        a = B.get(t["entry_time"][:10], {}).get(t["sym"])
        b = B.get(t["exit_time"][:10], {}).get(t["sym"])
        if not a or not b or a[0] != b[0]:
            return None
        return (b[1] - a[1]) * 1e4 * t["dir"]

    lvl = [v[1] * 1e4 for d in B for v in [B[d].get(s) for s in B[d]] if v]
    print(f"Near-month basis LEVEL over the sample: median {st.median(lvl):+.1f} bps of spot "
          "(futures trade RICH).\n")
    print("I6, spot-proxy (what the repo backtests) vs the same trades with the real "
          "futures basis applied:\n")
    for tag, lo, hi in [("IS  2022-24", "2022", "2024"), ("OOS 2025-26", "2025", "2026")]:
        sub = [t for t in tr if lo <= t["entry_time"][:4] <= hi]
        raw = stats([t["nb"] for t in sub])
        pair = [(t, adj(t)) for t in sub]
        pair = [(t, a) for t, a in pair if a is not None]
        new = stats([t["nb"] + a for t, a in pair])
        drag = st.mean([a for _, a in pair])
        yrs = {}
        for t, a in pair:
            yrs.setdefault(t["entry_time"][:4], []).append(t["nb"] + a)
        print(f"{tag}  spot proxy      n={raw[0]:5d}  {raw[1]:+6.1f} bps  t={raw[2]:5.2f}")
        print(f"{'':11s}  + real basis    n={new[0]:5d}  {new[1]:+6.1f} bps  t={new[2]:5.2f}"
              f"   (drag {drag:+.1f} bps/trade, coverage {new[0]/raw[0]*100:.0f}%)")
        print(f"{'':11s}  per-year: " +
              "  ".join(f"{y} {st.mean(v):+.1f}" for y, v in sorted(yrs.items())))
    print("\nCAVEAT: the basis is measured close-to-close, a window LONGER than the trade's")
    print("(mid-afternoon entry -> next-day open). The drag above is therefore an UPPER")
    print("bound. Settling it needs futures intraday data, which this repo does not have.")


# -------------------------------------------------------------- check -------
def run_check():
    """cmp's futures/Rs1L arm must reproduce I6's registered figures."""
    i, o = split(priced(load_stream(ic.TIERS), futures_rt, lambda t: 100_000))
    # Post-Budget-2026 STT (futures sell-side 0.02% -> 0.05%, eff. 2026-04-01).
    # Pre-hike literals were IS 15.8/4.04, OOS 17.6/3.32; see STRATEGY-REGISTRY.md.
    for got, want, name in [(i[1], 12.8, "IS net"), (i[2], 3.27, "IS t"),
                            (o[1], 14.6, "OOS net"), (o[2], 2.75, "OOS t")]:
        assert abs(got - want) < 0.06, f"{name}: {got:.2f} != registry {want}"
    assert i[0] == 1886 and o[0] == 846, f"n drift: {i[0]}/{o[0]} != 1886/846"
    c = delivery_btst_rt(1e5, 1e5) - futures_rt(1e5, 1e5)
    assert 16 < c / 1e5 * 1e4 < 18, "delivery-vs-futures gap should be ~17 bps (STT, post-hike)"
    print(f"OK - reproduces I6 registry figures (IS {i[1]:.1f}/{i[2]:.2f}, "
          f"OOS {o[1]:.1f}/{o[2]:.2f}); delivery costs {c/1e5*1e4:.1f} bps more than futures")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("cmd", nargs="?", choices=["cmp", "lots", "basis", "intraday"])
    p.add_argument("--check", action="store_true")
    a = p.parse_args()
    if a.check or not a.cmd:
        run_check()
    else:
        {"cmp": cmd_cmp, "lots": cmd_lots, "basis": cmd_basis,
         "intraday": cmd_intraday}[a.cmd]()
