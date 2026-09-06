"""I21 — three UNTESTED overnight stock-futures signal families, event-backtest.

Families (fixed prereg-style grids, IS 2022-24 selection ONLY; OOS read is a
separate locked script, i21_oos_read.py, never run inside this sweep):
  A. OI x price confluence (futures-native): ret_1d >= x AND chg_oi_pct >= y
     (optional arm: OI z-score vs trailing 20d >= 1 instead of raw chg).
     Data: data/fut_oi.csv (date,symbol,fut_oi,chg_oi; OI in SHARES per
     DATA-INVENTORY s5). chg_oi_pct = chg_oi / prior-session fut_oi.
     Audit note: chg_oi != diff(fut_oi) on ~4.9% of rows, clustered on
     expiry weeks (contract roll/settlement) — we use the file's own
     chg_oi column divided by prior fut_oi, both known by D's evening.
  B. Delivery% spike: DELIV_PER >= p95 of the symbol's trailing {40d,60d}
     ROW window ending YESTERDAY (min 20 obs) AND absolute floor in
     {55,60,70}%, optional ret_1d>0 gate. NaN-delivery rows skipped.
  C. Cross-sectional momentum: formation L in {21,42,63}d skipping last 5d
     (ret = c[t-5]/c[t-L] - 1), ranked within the PIT-160 universe,
     LONG top decile / top-N in {10,16}, hold H in {10,21} trading days,
     entered on the month's first trading day OR on entering the top set.
     Newey-West overlap-adjusted t (lag = H) reported beside plain t.

Vehicle/cost convention (house): spot 1m bars for signals+exits, STOCK
FUTURES cost schedule — simulate at flat 3bp/side, then i6_costs.reprice()
(PIT-160 universe by PRIOR-year adv_cr + liquidity-tiered slip, TIERS),
then re-cost from scratch with engine.costs.futures_rt at Rs1L notional
(the exact pipeline that pins I6/I18's registered numbers). Basis is
assessed separately (I20, RESEARCH-LOG s33) and deliberately NOT here.
An explicit zero-slippage gross column (gross0_bps, raw prices) rides on
every trade.

Exits per event:
  o1   exit next trading day's first-bar open
  o3   exit third-day open (jday+3, same convention as smc_bt hor=oN)
  brkSTP TP  bracket sl ST% / tp TP% walked intrabar on 1m bars,
       stop-first-if-both (incl. ties), gap fills at open, max hold
       10 trading days after entry day, then that day's EOD close
  chl  chandelier 3xATR14d off running high (long) / low (short), using
       COMPLETED sessions only: during day jday+k the level uses extremes
       through jday+k-1 and yesterday's completed ATR, ratcheting
       monotonically; max 10 days then EOD close. Early-history NaN ATR ->
       trail inactive (falls to EOD), never lookahead.
  C: hold-to-H (exit Hth-day open) + optional bracket sl2/tp3 capped at H.
Each (signal, exit) pair is simulated as its OWN stream with independent
one-concurrent-position-per-symbol bookkeeping (busy-state ordering hazard
documented in i18_relax_bt.py).
Entries ALWAYS at the next traded session's first-bar OPEN after the signal
date (never same-bar close; opens are 2x-sensitivity traps but next-open is
the house standard). Signals use D's CLOSE/OI/delivery only — all published
by D's evening (delivery PIT-verified, see build_delivery_map).

Nulls: direction-flip (A/B: short the exact same events) and random-entry
(matched count AND matched per-date distribution: sig_dates kept exactly,
symbol drawn uniformly from that date's eligible set, seeded by crc32(key)).

Self-check asserts: daily bar counts == distinct sessions present (build +
reload); zero events before a symbol's first fut_oi.csv date; entry date
strictly after signal date; every statistic computed on IS-only rows
(entry_time < 2025-01-01).

    python3.11 backtest/i21_bt.py               # full sweep (builds cache once)
    python3.11 backtest/i21_bt.py --quick 8     # 8-symbol smoke test
    python3.11 backtest/i21_bt.py --rebuild-cache
Outputs: results/i21_is_sweep.json, results/i21_trades_all.json.gz
"""
import argparse, gzip, json, math, sys, time, zlib
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from engine.data import load_1m, universe, sec_bhavdata_day, RESULTS_DIR  # noqa: E402
from engine.costs import ROUTES, futures_rt                              # noqa: E402
import i6_costs as ic                                                    # noqa: E402

OOS_START = "2025-01-01"
NOTIONAL = 100_000
MAXRANK = 160
BASE_BP = 3.0
SLIP = BASE_BP * 1e-4
FUT = ROUTES["futures"]["fn"]
CACHE = HERE / "data" / "cache_i21_dailies.parquet"
SWEEP_OUT = RESULTS_DIR / "i21_is_sweep.json"
TRADES_OUT = RESULTS_DIR / "i21_trades_all.json.gz"
IS_YEARS = ("2022", "2023", "2024")
MAX_HOLD_BRACKET = 10          # trading days walked incl. entry day
# Session window for daily aggregation. The raw store has stray post-15:30
# bars (single 19:xx candles on scattered June-2022 days) and a full evening
# Muhurat session on 2023-11-12 (69 bars; the regular session did NOT trade
# that day) — unfiltered they contaminate daily OHLCV. engine.load_1m's
# muhurat_filter only drops 2024-11-01, so this window closes the other gap.
# 09:15..15:29 keeps the continuous session exactly (last archived bar 15:29).
SESSION_START, SESSION_END = "09:15", "15:29"

# ---------------------------------------------------------------- grids ----
A_RET = [0.01, 0.02, 0.03]
A_OI = [5.0, 10.0, 20.0]
A_Z = 1.0
B_WIN = [40, 60]
B_FLOOR = [55.0, 60.0, 70.0]
B_RETGATE = [False, True]
C_L = [21, 42, 63]
C_SEL = ["dec", "t10", "t16"]
C_H = [10, 21]
C_ENTRY = ["month", "set"]
AB_EXITS = ["o1", "o3", ("brk", 1, 2, MAX_HOLD_BRACKET),
            ("brk", 1, 3, MAX_HOLD_BRACKET), ("brk", 2, 2, MAX_HOLD_BRACKET),
            ("brk", 2, 3, MAX_HOLD_BRACKET), "chl"]


def ex_key(e):
    if isinstance(e, str):
        return e
    if e[0] == "brk":
        return f"brk{e[1]}{e[2]}"
    if e[0] == "hold":
        return f"h{e[1]}"
    raise ValueError(e)


def c_exits(H):
    return [("hold", H), ("brk", 2, 3, H)]


# ============================================================ dailies =======
def build_delivery_map(dates):
    """{(sym, Timestamp): deliv_pct} for our universe, EQ rows only.

    PIT VERIFICATION (task-mandated, documented): NSE's cash bhavcopy for
    trade date D carries D's own DELIV_PER and is published D's evening.
    Verified on this archive: the DATE1 column INSIDE each file equals the
    filename date exactly for spot checks {20220103, 20230615, 20240102,
    20250630, 20260706}. Using the file dated D in a D-close signal therefore
    knows nothing beyond D's close -> PIT-safe. Known holes: 2021-11-04
    absent (pre-window), 2022-08-08 corrupt file rejected by the harvester
    (sec_bhavdata_day -> None) -> those symbol-days stay NaN, FAMILY B skips
    them."""
    syms = set(universe("all210"))
    out = {}
    n_missing = 0
    for d in dates:
        df = sec_bhavdata_day(pd.Timestamp(d).strftime("%Y-%m-%d"))
        if df is None:
            n_missing += 1
            continue
        eq = df[df["SERIES"].str.strip() == "EQ"]
        for sym, dp in zip(eq["SYMBOL"].str.strip(), eq["DELIV_PER"]):
            if sym not in syms:
                continue
            v = pd.to_numeric(str(dp).strip(), errors="coerce")
            if v == v:
                out[(sym, d)] = float(v)
    print(f"[i21] delivery map: {len(out)} symbol-days "
          f"({n_missing} calendar days with no readable bhav file)", flush=True)
    return out


def _wilder_atr(h, l, c, n=14):
    pc = np.concatenate([[c[0]], c[:-1]])
    tr = np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc)))
    return pd.Series(tr).ewm(alpha=1 / n, adjust=False).mean().to_numpy()


def build_cache():
    t0 = time.time()
    frames = []
    for i, sym in enumerate(universe("all210")):
        m1 = load_1m(sym, ca_adjust=True, muhurat_filter=True, cache=True)
        tod = m1["datetime"].dt.time.astype(str)
        m1 = m1[(tod >= SESSION_START) & (tod <= SESSION_END)]
        m1["date"] = m1["datetime"].dt.normalize()
        g = m1.groupby("date")
        d = pd.DataFrame({
            "o": g["open"].first(), "h": g["high"].max(),
            "l": g["low"].min(), "c": g["close"].last(),
            "volume": g["volume"].sum()})
        # SELF-CHECK (a): exactly one daily row per session present
        assert len(d) == m1["date"].nunique() and d.index.is_unique, sym
        d["sym"] = sym
        frames.append(d.reset_index())
        if (i + 1) % 50 == 0:
            print(f"[i21-cache] {i+1}/210 syms ({time.time()-t0:.0f}s)", flush=True)
    df = pd.concat(frames, ignore_index=True)
    cal = pd.DatetimeIndex(sorted(pd.Index(df["date"]).unique()))
    deliv = build_delivery_map(list(cal))
    df["deliv"] = [deliv.get((s, d), np.nan)
                   for s, d in zip(df["sym"], df["date"])]
    foi = pd.read_csv(HERE / "data" / "fut_oi.csv", parse_dates=["date"])
    assert not foi.duplicated(["date", "symbol"]).any(), "fut_oi dupes"
    mi = pd.MultiIndex.from_arrays([df["date"], df["sym"]])
    for col, name in (("fut_oi", "oi"), ("chg_oi", "chg_oi")):
        piv = foi.pivot(index="date", columns="symbol", values=col) \
                 .reindex(cal).stack(future_stack=True)                 # (date, sym), keeps NaN
        df[name] = piv.reindex(mi).to_numpy()
    df["first_fut"] = df["sym"].map(foi.groupby("symbol")["date"].min())
    df.to_parquet(CACHE)
    cov = df["deliv"].notna().mean()
    oicov = df["oi"].notna().mean()
    print(f"[i21-cache] wrote {CACHE} rows={len(df)} syms={df['sym'].nunique()} "
          f"dates={len(cal)} deliv_cov={cov:.2%} oi_cov={oicov:.2%} "
          f"({time.time()-t0:.0f}s)", flush=True)
    return df


def load_dailies(rebuild=False):
    if rebuild or not CACHE.exists():
        df = build_cache()
    else:
        df = pd.read_parquet(CACHE)
    # SELF-CHECK (a) on reload
    assert not df.duplicated(["sym", "date"]).any()
    ref = int((df["sym"] == "RELIANCE").sum())
    assert 1080 <= ref <= 1105, f"RELIANCE daily count drifted: {ref}"
    return df.sort_values(["sym", "date"]).reset_index(drop=True)


# ============================================================ signals =======
def eligible_by_date(df, pit):
    """date -> syms tradeable that day: daily bar + listed in fut_oi by then
    (first-listing gate) + PIT rank < MAXRANK that year."""
    yr = df["date"].dt.year.astype(str)
    rank_ok = pd.Series([pit.get(y, {}).get(s, MAXRANK) < MAXRANK
                         for y, s in zip(yr, df["sym"])], index=df.index)
    ok = df[rank_ok & df["first_fut"].notna()
            & (df["date"] >= df["first_fut"])]
    return {d: g["sym"].tolist() for d, g in ok.groupby("date")}


def gen_events_a(df):
    out = defaultdict(list)
    for sym, g in df.groupby("sym"):
        g = g.sort_values("date").reset_index(drop=True)
        ret = g["c"] / g["c"].shift(1) - 1.0
        oip = g["chg_oi"] / g["oi"].shift(1) * 100.0
        mu = oip.shift(1).rolling(20, min_periods=20).mean()
        sd = oip.shift(1).rolling(20, min_periods=20).std(ddof=0)
        z20 = (oip - mu) / sd.replace(0.0, np.nan)
        base = (g["date"] >= g["first_fut"]) & oip.notna() & ret.notna()
        for x in A_RET:
            for y in A_OI:
                k = f"A_ret{int(x*100)}_oi{int(y)}"
                out[k].append(g.loc[base & (ret >= x) & (oip >= y),
                                    ["date", "sym"]])
            k = f"A_ret{int(x*100)}_z20"
            out[k].append(g.loc[base & (ret >= x) & (z20 >= A_Z),
                                ["date", "sym"]])
    return {k: pd.concat(v, ignore_index=True).rename(
        columns={"date": "sig_date"}) for k, v in out.items()}


def gen_events_b(df):
    out = defaultdict(list)
    for sym, g in df.groupby("sym"):
        g = g.sort_values("date").reset_index(drop=True)
        ret = g["c"] / g["c"].shift(1) - 1.0
        dl = g["deliv"]
        base = (g["date"] >= g["first_fut"]) & dl.notna() & ret.notna()
        for w in B_WIN:
            # trailing ROW window ending yesterday (shift 1); pandas counts
            # only non-NaN obs toward min_periods -> NaN-delivery holes
            # shrink the effective baseline rather than poisoning it
            p95 = dl.shift(1).rolling(w, min_periods=20).quantile(0.95)
            for f in B_FLOOR:
                for rg in B_RETGATE:
                    k = f"B_w{w}_f{int(f)}" + ("_r0" if rg else "")
                    m = base & (dl >= p95) & (dl >= f)
                    if rg:
                        m &= ret > 0
                    out[k].append(g.loc[m, ["date", "sym"]])
    return {k: pd.concat(v, ignore_index=True).rename(
        columns={"date": "sig_date"}) for k, v in out.items()}


def gen_events_c(df, pit):
    """Universe each day = PIT<160 names with a valid L-day formation return,
    ALSO gated by the symbol's fut_oi first-listing date (task mandate:
    no trades before first date in fut_oi.csv). Ranking order preserved for
    top-N cuts; 'set' fires on entering the set."""
    wide = df.pivot(index="date", columns="sym", values="c").sort_index()
    cal = wide.index
    yr_of = pd.Series(cal.year, index=cal).astype(str)
    ff = df.dropna(subset=["first_fut"]).groupby("sym")["first_fut"].min()
    ranked = {}                                   # L -> {date: [syms best->worst]}
    for L in C_L:
        mom = wide.shift(5) / wide.shift(L) - 1.0
        r = {}
        for d in cal:
            rk = pit.get(yr_of.loc[d], {})
            vals = mom.loc[d]
            elig = [(vals.at[s], s) for s in wide.columns
                    if s in vals.index and vals.at[s] == vals.at[s]
                    and rk.get(s, MAXRANK) < MAXRANK
                    and ff.get(s) is not None and pd.Timestamp(d) >= ff[s]]
            elig.sort(key=lambda t: -t[0])
            r[d] = [s for _, s in elig]
        ranked[L] = r
    month_first = set(cal.to_series().groupby(cal.to_period("M")).min())
    out = {}
    for L in C_L:
        for s_name in C_SEL:
            cut = {"dec": lambda lst: lst[:max(1, math.ceil(0.10 * len(lst)))],
                   "t10": lambda lst: lst[:10],
                   "t16": lambda lst: lst[:16]}[s_name]
            prev = set()
            monthly_rows, set_rows = [], []
            for d in cal:
                cur = cut(ranked[L][d])
                if d in month_first and cur:
                    monthly_rows += [(d, s) for s in cur]
                fresh = [s for s in cur if s not in prev]
                set_rows += [(d, s) for s in fresh]
                prev = set(cur)
            for H in C_H:
                for e in C_ENTRY:
                    rows = monthly_rows if e == "month" else set_rows
                    out[f"C_L{L}_{s_name}_H{H}_{e}"] = pd.DataFrame(
                        rows, columns=["sig_date", "sym"])
    return out


def random_null_events(ev, elig, key):
    """Exact multiset of sig_dates kept; SYMBOL redrawn uniformly from that
    date's eligible set. Matches count AND per-date distribution by
    construction; tests stock-selection vs pure timing."""
    rng = np.random.default_rng(zlib.crc32(key.encode()) % (2**32))
    pool = {d: s for d, s in elig.items() if s}
    rows = []
    for d in ev["sig_date"]:
        cand = pool.get(d)
        if cand:
            rows.append((d, cand[int(rng.integers(len(cand)))]))
    return pd.DataFrame(rows, columns=["sig_date", "sym"])


# ========================================================== simulation ======
class SymData:
    """Per-symbol minute arrays + daily structures for the exit walks."""

    def __init__(self, sym, grp):
        m1 = load_1m(sym, ca_adjust=True, muhurat_filter=True, cache=True)
        tod = m1["datetime"].dt.time.astype(str)
        m1 = m1[(tod >= SESSION_START) & (tod <= SESSION_END)].reset_index(drop=True)
        self.sym = sym
        self.o = m1["open"].to_numpy(float)
        self.h = m1["high"].to_numpy(float)
        self.l = m1["low"].to_numpy(float)
        self.c = m1["close"].to_numpy(float)
        self.ts = m1["datetime"].astype(str).to_numpy()
        days = m1["datetime"].dt.normalize().to_numpy()
        uniq, first = np.unique(days, return_index=True)
        self.day_first = first
        self.day_last = np.concatenate([first[1:] - 1, [len(days) - 1]])
        self.dates = pd.DatetimeIndex(uniq)
        self.n_days = len(self.dates)
        g = grp.set_index("date").reindex(self.dates)
        assert g["o"].notna().all(), f"{sym}: daily/minute session mismatch"
        self.dh = g["h"].to_numpy(float)
        self.dl = g["l"].to_numpy(float)
        self.dc = g["c"].to_numpy(float)
        self.atr = _wilder_atr(g["h"].to_numpy(float), self.dl, self.dc, 14)

    def day_of_bar(self, xb):
        return int(np.searchsorted(self.day_first, xb, side="right")) - 1


def _walk_bracket(sd, jday, direc, sl, tp, cap):
    """Days jday..jday+cap against fixed levels on 1m bars. Stop-first-if-both
    INCLUDING same-bar ties; gaps beyond the level fill at that bar's open.
    Returns (exit_day, exit_bar, raw_px, reason); EOD timeout -> that day's
    last-minute close."""
    end_day = min(jday + cap, sd.n_days - 1)
    for k in range(jday, end_day + 1):
        a, b = sd.day_first[k], sd.day_last[k]
        so, sh, sl_ = sd.o[a:b + 1], sd.h[a:b + 1], sd.l[a:b + 1]
        if direc == 1:
            stop = (so <= sl) | (sl_ <= sl)
            tgt = ((so >= tp) | (sh >= tp)) if tp is not None else stop
        else:
            stop = (so >= sl) | (sh >= sl)
            tgt = ((so <= tp) | (sl_ <= tp)) if tp is not None else stop
        tgt = tgt & ~stop                       # stop-first on ties
        if stop.any():
            i = int(np.argmax(stop))
            gap = (so[i] <= sl) if direc == 1 else (so[i] >= sl)
            return k, a + i, (so[i] if gap else sl), "sl"
        if tgt.any():
            i = int(np.argmax(tgt))
            gap = (so[i] >= tp) if direc == 1 else (so[i] <= tp)
            return k, a + i, (so[i] if gap else tp), "tp"
    xb = sd.day_first[end_day]
    return end_day, xb, sd.c[sd.day_last[end_day]], "eod"


def _walk_chandelier(sd, jday, direc, cap):
    """Chandelier 3xATR14d off running high (long) / running low (short),
    completed-session data only: during day jday+k the level uses extremes
    through jday+k-1 and yesterday's completed ATR; ratchets monotonically;
    entry day anchors on the entry print with atr[jday-1]. NaN-ATR early
    history leaves the trail INACTIVE (never lookahead)."""
    atr = sd.atr
    lvl = hh = None
    end_day = min(jday + cap, sd.n_days - 1)
    for k in range(jday, end_day + 1):
        a, b = sd.day_first[k], sd.day_last[k]
        if k == jday:
            hh = sd.o[a]
            ay = atr[max(k - 1, 0)]
            lvl = hh - 3 * ay if direc == 1 else hh + 3 * ay
        elif direc == 1:
            hh = max(hh, float(np.nanmax(sd.dh[jday:k])))
            cand = hh - 3 * atr[k - 1]
            lvl = max(lvl, cand) if cand == cand else lvl
        else:
            hh = min(hh, float(np.nanmin(sd.dl[jday:k])))
            cand = hh + 3 * atr[k - 1]
            lvl = min(lvl, cand) if cand == cand else lvl
        if lvl != lvl:
            continue
        so, sh, sl_ = sd.o[a:b + 1], sd.h[a:b + 1], sd.l[a:b + 1]
        hit = (sl_ <= lvl) if direc == 1 else (sh >= lvl)
        if hit.any():
            i = int(np.argmax(hit))
            gap = (so[i] <= lvl) if direc == 1 else (so[i] >= lvl)
            return k, a + i, (so[i] if gap else lvl), "trail"
    return end_day, sd.day_first[end_day], sd.c[sd.day_last[end_day]], "eod"


def run_stream(sd, sig_rows, exit_spec, direc):
    """ONE (signal-config, exit) stream for this symbol. Entries at the next
    traded session's first-bar open; one concurrent position per symbol.
    Raw trade tuples: (sym, dir, entry_time, exit_time, entry, exit, reason,
    gross0_bps, hold_days) — flat 3bp slip baked into entry/exit."""
    trades = []
    ek = ex_key(exit_spec)
    busy_until = -1                            # last exit DAY index
    for sig_row in sig_rows:
        jday = sig_row + 1
        if jday >= sd.n_days or jday <= busy_until:
            continue
        # SELF-CHECK (c): entry strictly after the signal date
        assert sd.dates[jday] > sd.dates[sig_row]
        raw_e = sd.o[sd.day_first[jday]]
        if exit_spec == "o1":
            if jday + 1 >= sd.n_days:
                continue
            xday, xb = jday + 1, sd.day_first[jday + 1]
            raw_x, reason = sd.o[xb], "o1"
        elif exit_spec == "o3":
            if jday + 3 >= sd.n_days:
                continue
            xday, xb = jday + 3, sd.day_first[jday + 3]
            raw_x, reason = sd.o[xb], "o3"
        elif exit_spec[0] == "hold":
            H = exit_spec[1]
            if jday + H >= sd.n_days:
                continue
            xday, xb = jday + H, sd.day_first[jday + H]
            raw_x, reason = sd.o[xb], f"h{H}"
        elif exit_spec[0] == "brk":
            _, slp, tpp, cap = exit_spec
            sl = raw_e * (1 - direc * slp / 100.0)
            tp = raw_e * (1 + direc * tpp / 100.0)
            xday, xb, raw_x, reason = _walk_bracket(sd, jday, direc, sl, tp, cap)
        elif exit_spec == "chl":
            xday, xb, raw_x, reason = _walk_chandelier(sd, jday, direc,
                                                       MAX_HOLD_BRACKET)
        else:
            raise ValueError(exit_spec)
        entry = raw_e * (1 + SLIP)
        exit_px = raw_x * (1 - SLIP)
        qty = NOTIONAL / entry
        gross = direc * (exit_px - entry) * qty
        gross0 = round(direc * (raw_x - raw_e) / raw_e * 1e4, 3)
        costs = FUT(entry * qty, exit_px * qty)     # reprice() expects these
        trades.append((sd.sym, direc, str(sd.ts[sd.day_first[jday]]),
                       str(sd.ts[xb]), entry, exit_px, reason,
                       gross0, xday - jday, gross, costs))
        busy_until = xday
    return trades


# ============================================================ costing =======
def price_trades(raw_trades):
    """House pipeline: back out the flat 3bp, apply PIT-160 + tiered slip via
    i6_costs.reprice, re-cost from scratch with futures_rt @ Rs1L notional
    (the vehicle_bt.priced method proven against the registry numbers)."""
    pit = ic.pit_ranks()
    dicts = [dict(sym=t[0], dir=t[1], entry_time=t[2], exit_time=t[3],
                  entry=t[4], exit=t[5], reason=t[6], gross0_bps=t[7],
                  hold_days=t[8], gross=t[9], costs=t[10])
             for t in raw_trades]
    repriced, dropped = ic.reprice(dicts, pit, base_bp=BASE_BP,
                                   max_rank=MAXRANK, tiers=ic.TIERS)
    out = []
    for t in repriced:
        qty, d = NOTIONAL / t["entry"], t["dir"]
        bv, sv = ((t["entry"] * qty, t["exit"] * qty) if d > 0
                  else (t["exit"] * qty, t["entry"] * qty))
        net_bps = (d * (t["exit"] - t["entry"]) * qty - futures_rt(bv, sv)) \
            / NOTIONAL * 1e4
        out.append(dict(sym=t["sym"], dir=d, entry_time=t["entry_time"],
                        exit_time=t["exit_time"], reason=t["reason"],
                        net_bps=net_bps, gross0_bps=t["gross0_bps"],
                        hold_days=t["hold_days"], slip_bp=t.get("slip_bp")))
    return out, dropped


# ============================================================== stats =======
def newey_west_t(series, lag):
    """HAC (Bartlett kernel) t of the mean — i7_robustness port."""
    x = np.asarray(series, float)
    n = len(x)
    if n < 3:
        return None
    e = x - x.mean()
    lrv = float(np.dot(e, e)) / n
    for j in range(1, min(lag, n - 1) + 1):
        w = 1.0 - j / (lag + 1)
        lrv += 2 * w * float(np.dot(e[j:], e[:-j])) / n
    var = lrv / n
    return round(x.mean() / math.sqrt(var), 2) if var > 0 else None


def stats(rows, nw_lag=None, years=IS_YEARS, gates=True):
    if not rows:
        return dict(n=0)
    nb = np.array([r["net_bps"] for r in rows])
    wins, losses = nb[nb > 0], nb[nb <= 0]
    wr = len(wins) / len(nb) * 100
    if len(losses) and losses.sum() != 0:
        pf = min(wins.sum() / abs(losses.sum()), 999.0)
    else:
        pf = 999.0 if len(wins) else None
    t = nb.mean() / (nb.std(ddof=1) / math.sqrt(len(nb))) \
        if len(nb) > 1 and nb.std(ddof=1) > 0 else 0.0
    by_year, by_date = defaultdict(list), defaultdict(list)
    for r in rows:
        by_year[r["entry_time"][:4]].append(r["net_bps"])
        by_date[r["entry_time"][:10]].append(r["net_bps"])
    py = {y: dict(n=len(v), net=round(float(np.mean(v)), 2),
                  wr=round(100 * sum(1 for x in v if x > 0) / len(v), 1),
                  pos=bool(np.mean(v) > 0))
          for y, v in sorted(by_year.items())}
    date_means = [float(np.mean(by_date[d])) for d in sorted(by_date)]
    contrib = defaultdict(float)
    for r in rows:
        contrib[r["sym"]] += r["net_bps"]
    top = sorted(contrib, key=lambda s: -contrib[s])[:10]
    rem = [r["net_bps"] for r in rows if r["sym"] not in set(top)]
    mix = defaultdict(int)
    for r in rows:
        mix[r["reason"]] += 1
    st = dict(
        n=int(len(nb)),
        net_bps=round(float(nb.mean()), 2),
        tstat=round(float(t), 2),
        pf=round(float(pf), 2) if pf is not None else None,
        wr=round(wr, 1),
        gross0_bps=round(float(np.mean([r["gross0_bps"] for r in rows])), 2),
        date_mean_net=round(float(np.mean(date_means)), 2),
        n_dates=len(date_means),
        drop_top10_net=round(float(np.mean(rem)), 2) if rem else None,
        drop_top10_syms=top,
        median_hold=round(float(np.median([r["hold_days"] for r in rows])), 1),
        exit_mix={k: round(100.0 * v / len(rows), 1)
                  for k, v in sorted(mix.items())},
        per_year=py,
    )
    if nw_lag is not None:
        st["nw_t_lagH_on_date_means"] = newey_west_t(date_means, nw_lag)
    if gates:
        pos_years = sum(1 for y in years if py.get(y, {}).get("pos"))
        st["n_pos_is_years"] = pos_years
        st["score"] = round(st["net_bps"] * pos_years, 2)
        st["gate_every_is_year_pos"] = pos_years == len(years)
        st["gate_drop10_pos"] = bool(st["drop_top10_net"] is not None
                                     and st["drop_top10_net"] > 0)
        st["gate_pass"] = st["gate_every_is_year_pos"] and st["gate_drop10_pos"]
    return st


# ============================================================ configs =======
def collect_configs(events_real, elig, include_nulls=True):
    """{full_key: (event_df, dir, exit_spec, nw_lag)}. Every (signal, exit)
    pair is an independent stream; flips/rnd are separate keys."""
    cfg = {}
    for k, ev in events_real.items():
        fam = k.split("_")[0]
        if fam in ("A", "B"):
            specs = AB_EXITS
        else:
            H = int(k.split("_H")[1].split("_")[0])
            specs = c_exits(H)
        lag = H if fam == "C" else None
        for ex in specs:
            base = f"{k}|{ex_key(ex)}"
            cfg[base] = (ev, 1, ex, lag)
            if include_nulls:
                cfg[base + "|flip"] = (ev, -1, ex, None) if fam in ("A", "B") \
                    else None
                cfg[base + "|rnd"] = ("__random__", 1, ex, lag)
    if include_nulls:
        for k in list(cfg):
            if cfg[k] is None:
                del cfg[k]
            elif isinstance(cfg[k][0], str) and cfg[k][0] == "__random__":
                src_key = k[:-4]
                cfg[k] = (random_null_events(cfg[src_key][0], elig, k),
                          1, cfg[src_key][2], cfg[src_key][3])
    return cfg


# ================================================================= main =====
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", type=int, default=0, help="N-symbol smoke test")
    ap.add_argument("--rebuild-cache", action="store_true")
    ap.add_argument("--skip-nulls", action="store_true")
    ap.add_argument("--out", default=None)
    ap.add_argument("--oos-read", metavar="LOCKED_JSON",
                    help="locked-config OOS read (prints OOS metrics from the "
                         "trades dump; NEVER part of IS selection)")
    args = ap.parse_args()

    if args.oos_read:
        oos_read(args.oos_read)
        return

    t0 = time.time()
    df = load_dailies(rebuild=args.rebuild_cache)
    syms = universe("all210")
    tag = ""
    if args.quick:
        syms = syms[:args.quick]
        df = df[df["sym"].isin(set(syms))].reset_index(drop=True)
        tag = f"_q{args.quick}"
    pit = ic.pit_ranks()
    print(f"[i21] {df['sym'].nunique()} syms x {df['date'].nunique()} sessions "
          f"in scope ({time.time()-t0:.0f}s)", flush=True)

    events = {}
    events.update(gen_events_a(df))
    events.update(gen_events_b(df))
    events.update(gen_events_c(df, pit))

    # SELF-CHECK (b): zero events before the symbol's first fut_oi.csv date
    ff = df.dropna(subset=["first_fut"]).groupby("sym")["first_fut"].min()
    for k, ev in events.items():
        if len(ev) == 0:
            continue
        joined = ev.join(ff.rename("ff"), on="sym")
        bad = joined[joined["sig_date"] < joined["ff"]]
        assert len(bad) == 0, f"{k}: {len(bad)} pre-first-listing events"

    elig = {} if args.skip_nulls else eligible_by_date(df, pit)
    configs = collect_configs(events, elig, include_nulls=not args.skip_nulls)
    n_ev = {k: len(v[0]) for k, v in configs.items()}
    print(f"[i21] {len(configs)} config-streams; event-count quartiles "
          f"{np.percentile([n for n in n_ev.values()], [0,25,50,75,100]).astype(int).tolist()}",
          flush=True)

    ev_by_sym = defaultdict(lambda: defaultdict(list))
    for key, (ev, d, ex, lag) in configs.items():
        if len(ev) == 0:
            continue
        for sdt, ss in zip(ev["sig_date"], ev["sym"]):
            ev_by_sym[ss][key].append(sdt)

    raw_trades = defaultdict(list)      # key -> list of raw tuples
    nsim = 0
    for si, sym in enumerate(sorted(ev_by_sym)):
        sd = SymData(sym, df[df["sym"] == sym])
        date_to_row = {d: i for i, d in enumerate(sd.dates)}
        for key, sig_dates in ev_by_sym[sym].items():
            ev, d, ex, lag = configs[key]
            rows = sorted({date_to_row[x] for x in sig_dates
                           if x in date_to_row})
            if not rows:
                continue
            got = run_stream(sd, rows, ex, d)
            if got:
                raw_trades[key].extend(got)
            nsim += 1
        if (si + 1) % 25 == 0:
            print(f"[i21-sim] {si+1}/{len(ev_by_sym)} syms, {nsim} passes "
                  f"({time.time()-t0:.0f}s)", flush=True)
    print(f"[i21-sim] done: {nsim} passes ({time.time()-t0:.0f}s)", flush=True)

    sweep, priced_all = {}, {}
    for key in sorted(configs):
        raw = raw_trades.get(key, [])
        priced, dropped = price_trades(raw)
        # ABSOLUTE RULE: IS-only statistics. split() HERE, once, before stats.
        is_rows = [r for r in priced if r["entry_time"] < OOS_START]
        assert all(r["entry_time"] < OOS_START for r in is_rows)
        lag = configs[key][3]
        sweep[key] = stats(is_rows, nw_lag=lag)
        sweep[key]["n_raw_full_period"] = len(raw)
        sweep[key]["dropped_not_pit160"] = dropped
        priced_all[key] = priced           # FULL period kept for the OOS read

    with gzip.open(TRADES_OUT.with_name(TRADES_OUT.name.replace(".json.gz", f"{tag}.json.gz")), "wt") as f:
        json.dump(priced_all, f, default=str)
    out = Path(args.out) if args.out else SWEEP_OUT.with_name(
        SWEEP_OUT.name.replace(".json", f"{tag}.json"))
    out.write_text(json.dumps(dict(meta=dict(
        families=dict(A="OI x price confluence (long)", B="delivery% spike (long)",
                      C="cross-sectional momentum (long)"),
        oos_start=OOS_START, mode="IS_ONLY_SELECTION — OOS never touched",
        notional=NOTIONAL, max_rank=MAXRANK, base_slip_bp=BASE_BP,
        tiers="i6_costs.TIERS", statutory="engine.costs.futures_rt @Rs1L",
        session_window=f"{SESSION_START}..{SESSION_END}",
        score_def="score = net_bps * n_positive_IS_years — operationalisation "
                  "of 'ranked by net-bps x min(year-sign-count)': multiplier "
                  "in {0,1,2,3}, zeroing any config negative in ANY IS year",
        gates="gate_pass = every-IS-year-positive AND drop-top-10-positive",
        nulls="|flip = same events shorted (A/B); |rnd = dates fixed, symbols "
              "redrawn uniformly from the date's eligible set (crc32 seed)",
        n_configs=len(configs), elapsed_s=round(time.time() - t0, 1)),
        cells=sweep), indent=1, default=str))
    print(f"[i21] wrote {out}", flush=True)
    print(f"[i21] wrote trades dump (full period, priced)", flush=True)

    for fam in ("A", "B", "C"):
        cells = [(k, v) for k, v in sweep.items()
                 if k.startswith(fam + "_") and v.get("n", 0) > 0
                 and not k.endswith("|flip") and not k.endswith("|rnd")]
        cells.sort(key=lambda kv: -(kv[1].get("score") or -9e9))
        print(f"\n=== FAMILY {fam}: top-10 IS by score ===")
        def _f(x, w=8, p=2):
            return f"{x:+{w}.{p}f}" if x is not None else " " * (w - 4) + "None"
        for k, v in cells[:10]:
            yrs = " ".join(f"{y[2:]}:{(v['per_year'].get(y) or {}).get('net')}"
                           for y in IS_YEARS)
            print(f"  {k:26s} n={v['n']:6d} net={_f(v['net_bps'])} "
                  f"t={_f(v['tstat'], 6)} pf={v['pf']} wr={v['wr']:4.1f} "
                  f"g0={_f(v['gross0_bps'], 7, 1)} d10={_f(v['drop_top10_net'], 7)} "
                  f"sc={_f(v['score'])} | {yrs}")
        gated = [k for k, v in cells if v.get("gate_pass")]
        print(f"  gates-pass (every-year-pos AND drop10-pos): "
              f"{gated if gated else 'NONE'}")


def oos_read(locked_json_path):
    """--oos-read LOCKED_JSON — locked configs only, prints OOS metrics from
    results/i21_trades_all.json.gz. NOT part of IS selection. NEVER run it
    until IS selection is frozen and written down."""
    locked = json.loads(Path(locked_json_path).read_text())
    keys = locked["keys"] if isinstance(locked, dict) and "keys" in locked \
        else locked
    data = json.load(gzip.open(TRADES_OUT, "rt"))
    for k in keys:
        rows = [r for r in data[k] if r["entry_time"] >= OOS_START]
        st = stats(rows, years=("2025", "2026"), gates=False)
        print(f"[i21-oos-read] {k}\n  {json.dumps(st, default=str)}")


if __name__ == "__main__":
    main()
