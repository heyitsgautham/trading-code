"""Options P&L on REAL premiums from dhan_options_1m (rolling-series data).

Rolling-series semantics (DATA-INVENTORY §3 — the trap): a file like
RELIANCE/MONTH/ATM+1_CALL.parquet holds, on each date, the contract that was
ATM+1 of the FRONT expiry that day. The actual strike is the per-row `strike`
column. A held position therefore fixes (strike, side) at entry and tracks
THAT contract by filtering all offset files for rows with strike == K.

Price chain (house rule: never silently synthesize):
  1. dhan 1m rows (real traded prices)          <- intraday entries/exits
  2. bhav_full ClsPric                          <- EOD-granularity fallback
  3. refuse (trade skipped, counted in the log)
Black-Scholes synthetics stay in the old opt_engine.py; the engine only uses
them if a config ever sets allow_synthetic: true (not implemented on purpose).

Units: Dhan history is CA-adjusted (strike AND premium in post-split units),
matching the engine's CA-adjusted spot loader. Lot sizes scale inversely so
rupee P&L is preserved; per-lot size approximated as NSE's ~17.5L notional
target (real historical lot-size table doesn't exist in the archive — flagged
in every report as lot_approx).
"""
from collections import OrderedDict
from pathlib import Path

import pandas as pd

from .data import HERE

OPT_DIR = HERE / "data" / "dhan_options_1m"
BHAV_DIR = HERE / "data" / "bhav_full"

IST_OFFSET = 19800
OFFSETS = range(-3, 4)          # stock coverage ATM-3..ATM+3


def lot_size(spot):
    """NSE targets ~15-20L notional/lot; ponytail: approx, no historical table."""
    return max(1, int(round(1_750_000 / spot / 25) * 25))


# ---------------- bhav_full expiry calendar ----------------
_bhav_cache = OrderedDict()


def bhav_day(date):
    """Stock-options frame for a date (or None on holiday/missing)."""
    key = str(date)
    if key in _bhav_cache:
        _bhav_cache.move_to_end(key)
        return _bhav_cache[key]
    f = BHAV_DIR / f"{key.replace('-', '')}.csv.gz"
    df = None
    if f.exists():
        df = pd.read_csv(f, usecols=["FinInstrmTp", "TckrSymb", "XpryDt",
                                     "StrkPric", "OptnTp", "ClsPric"])
        df = df[df["FinInstrmTp"] == "STO"]
    _bhav_cache[key] = df
    if len(_bhav_cache) > 40:
        _bhav_cache.popitem(last=False)
    return df


def front_expiry(sym, date):
    """Front (nearest >= date) listed expiry for a stock, from that day's bhav."""
    df = bhav_day(date)
    if df is None:
        return None
    ex = pd.to_datetime(df.loc[df["TckrSymb"] == sym, "XpryDt"].unique())
    ex = ex[ex >= pd.Timestamp(date)]
    return ex.min() if len(ex) else None


def bhav_close(sym, date, strike, side, expiry):
    """EOD fallback premium; None if the contract didn't trade that day."""
    df = bhav_day(date)
    if df is None:
        return None
    rows = df[(df["TckrSymb"] == sym) & (df["OptnTp"] == side[:2].upper().replace("CA", "CE").replace("PU", "PE"))
              & (df["StrkPric"] == strike)]
    if expiry is not None:
        rows = rows[pd.to_datetime(rows["XpryDt"]) == pd.Timestamp(expiry).normalize()]
    return float(rows["ClsPric"].iloc[0]) if len(rows) else None


# ---------------- rolling-series access ----------------
class SymbolOptions:
    def __init__(self, sym, flag="MONTH"):
        self.sym = sym
        self.dir = OPT_DIR / sym / flag
        self._frames = {}

    @staticmethod
    def _fname(offset, side):
        off = "ATM" if offset == 0 else f"ATM{offset:+d}"
        return f"{off}_{side}.parquet"

    def frame(self, offset, side):
        key = (offset, side)
        if key not in self._frames:
            f = self.dir / self._fname(offset, side)
            if not f.exists():
                self._frames[key] = None
            else:
                df = pd.read_parquet(f)
                df["ist"] = pd.to_datetime(df["ts"] + IST_OFFSET, unit="s")
                self._frames[key] = df.sort_values("ist").reset_index(drop=True)
        return self._frames[key]

    def row_at(self, ts, offset, side):
        """The series row at exactly minute ts (entry fill), else None."""
        df = self.frame(offset, side)
        if df is None:
            return None
        rows = df[df["ist"] == ts]
        return rows.iloc[0] if len(rows) else None

    def contract_rows(self, strike, side, t0, t1):
        """All 1m rows of the FIXED contract (strike==K) across every offset
        file in [t0, t1] — this is how a held position is tracked."""
        parts = []
        for off in OFFSETS:
            df = self.frame(off, side)
            if df is None:
                continue
            m = df[(df["strike"] == strike) & (df["ist"] >= t0) & (df["ist"] <= t1)]
            if len(m):
                parts.append(m)
        if not parts:
            return pd.DataFrame()
        out = pd.concat(parts).drop_duplicates(subset="ist").sort_values("ist")
        return out.reset_index(drop=True)


# ---------------- intraday option simulation ----------------
def simulate_option_intraday(sym, df, p):
    """Spot esig on closed 15m bar i -> buy the option at bar i+1's first
    minute (real 1m open), exit on premium sl/tp checked at 15m closes of the
    tracked contract, square off at the 15:15 bar (first trade >= 15:15, else
    the day's last print). One trade per day (first signal).

    p: side ("CALL"/"PUT"), exit_type ("prem_sl_tp"|"eod"), sl, tp,
       rt_costs(bv, sv), sq_time (pd time), opts (SymbolOptions), log(fn).
    """
    esig = df["esig"].to_numpy()
    dt = df["datetime"]
    dates = dt.dt.date.to_numpy()
    times = dt.dt.time.to_numpy()
    opts, side = p["opts"], p["side"]
    sq_time = p["sq_time"]

    trades, used, skipped = [], set(), 0
    for i in range(1, len(df)):
        if esig[i - 1] != 1 or dates[i] != dates[i - 1] or dates[i] in used:
            continue
        if times[i] >= sq_time:
            continue
        ts = dt.iloc[i]
        row = opts.row_at(ts, 0, side)
        if row is None or row["open"] < p.get("min_premium", 0.5):
            skipped += 1        # near-zero premium prints are unfillable at size
            continue            # (iv_calibration2 skipped <=0.5 the same way)
        K, entry_prem, spot = float(row["strike"]), float(row["open"]), float(row["spot"])
        day_end = pd.Timestamp(str(dates[i])) + pd.Timedelta(hours=15, minutes=29)
        path = opts.contract_rows(K, side, ts, day_end)
        if path.empty:
            skipped += 1
            continue
        lot = lot_size(spot if spot > 0 else float(df["close"].iloc[i]))

        # decision points: contract 15m closes strictly before square-off
        path = path.copy()
        path["bin"] = path["ist"].dt.floor("15min")
        closes = path.groupby("bin")["close"].last()
        sq_ts = pd.Timestamp(str(dates[i])) + pd.Timedelta(hours=sq_time.hour,
                                                           minutes=sq_time.minute)
        exit_prem, exit_ts, reason = None, None, "eod"
        if p["exit_type"] == "prem_sl_tp":
            for b, c in closes.items():
                if b < ts.floor("15min") or b >= sq_ts:
                    continue
                pct = (c - entry_prem) / entry_prem
                if pct <= -p["sl"] or pct >= p["tp"]:
                    exit_prem, exit_ts = float(c), b + pd.Timedelta(minutes=15)
                    reason = "stop" if pct <= -p["sl"] else "target"
                    break
        if exit_prem is None:                       # square off
            after = path[path["ist"] >= sq_ts]
            if len(after):
                exit_prem, exit_ts = float(after["open"].iloc[0]), after["ist"].iloc[0]
            else:                                   # thin series: last print
                exit_prem, exit_ts = float(path["close"].iloc[-1]), path["ist"].iloc[-1]
            reason = "squareoff" if reason == "eod" else reason
        bv, sv = entry_prem * lot, exit_prem * lot
        gross = sv - bv
        costs = p["rt_costs"](bv, sv)
        trades.append({
            "symbol": sym, "dir": "LONG", "opt_side": side, "strike": K,
            "entry_time": str(ts), "exit_time": str(exit_ts),
            "entry_px": entry_prem, "exit_px": exit_prem, "qty": lot,
            "gross": gross, "costs": costs, "net": gross - costs,
            "net_bps": 1e4 * (gross - costs) / bv,
            "pct_prem": 100 * (gross - costs) / bv, "exit_reason": reason,
        })
        used.add(dates[i])
    if skipped:
        p["log"](f"  {sym}: {skipped} signals skipped (no real premium at entry "
                 "minute — refused, never synthesized)")
    return trades
