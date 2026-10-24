"""I21 stock-futures event study: constants and grids, the daily panel cache
(delivery, ATR), and the A/B/C event generators with their random nulls.

Moved out of i21_bt.py unchanged; i21_bt re-exports every name.
See docs/PREREG-I21.md."""

import math
import sys
import time
import zlib
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from engine.costs import ROUTES  # noqa: E402
from engine.data import RESULTS_DIR, load_1m, sec_bhavdata_day, universe  # noqa: E402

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
