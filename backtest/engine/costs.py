"""Cost routes — EXACT ports of the old scripts' formulas (parity-critical).

Two shapes exist in the old code and both are kept:
  - per-fill  (backtest.py fill_costs): charged at each fill, value+side
  - roundtrip (st_*/overnight_bt): charged once per trade from (buy_val, sell_val)

Routes:
  intraday_equity  cash intraday, per-fill      (backtest.py)
  futures          stock futures, % brokerage capped at 20/order (st_* scripts)
  futures_flat15   stock futures, flat 15/order  (overnight_bt.py fut_costs)
  delivery_btst    cash delivery/BTST            (overnight_bt.py cash_costs)

The engine has NO gross-only mode (house rule 1) — every trade always passes
through one of these.
"""

# ---- per-fill: cash equity intraday (backtest.py) ---------------------------
BROKERAGE_FLAT = 15.0
STT_SELL = 0.00025        # 0.025% sell side (intraday equity)
EXCH_TXN = 0.0000297      # NSE 0.00297%
SEBI_FEE = 0.000001       # 0.0001%
STAMP_BUY = 0.00003       # 0.003% buy side
GST_RATE = 0.18           # on brokerage + exchange txn


def intraday_equity_fill(value, is_buy):
    txn = value * (EXCH_TXN + SEBI_FEE)
    stt = 0.0 if is_buy else value * STT_SELL
    stamp = value * STAMP_BUY if is_buy else 0.0
    return BROKERAGE_FLAT + txn + stt + stamp + GST_RATE * (BROKERAGE_FLAT + txn)


# ---- roundtrip: stock futures (st_overnight_bt.py / st_clean_bt.py) ---------
def futures_rt(buy_val, sell_val):
    """STT 0.05% sell-side only, no DP; brokerage min(20, 0.03%) per order."""
    brok = min(20.0, 0.0003 * buy_val) + min(20.0, 0.0003 * sell_val)
    stt = 0.0005 * sell_val  # STT 0.05%, Budget 2026, eff. 2026-04-01 (was 0.0002)
    txn = 0.0000173 * (buy_val + sell_val)
    sebi = 0.000001 * (buy_val + sell_val)
    stamp = 0.00002 * buy_val
    return brok + stt + txn + sebi + stamp + 0.18 * (brok + txn + sebi)


# ---- roundtrip: overnight_bt.py variants (flat 15 brokerage) ----------------
def futures_flat15_rt(buy_val, sell_val):
    txn = (buy_val + sell_val) * (0.0000173 + 0.000001)
    stt = sell_val * 0.0005  # STT 0.05%, Budget 2026, eff. 2026-04-01 (was 0.0002)
    stamp = buy_val * 0.00002
    return 2 * BROKERAGE_FLAT + txn + stt + stamp + GST_RATE * (2 * BROKERAGE_FLAT + txn)


def delivery_btst_rt(buy_val, sell_val):
    txn = (buy_val + sell_val) * (0.0000297 + 0.000001)
    stt = (buy_val + sell_val) * 0.001
    stamp = buy_val * 0.00015
    return 2 * BROKERAGE_FLAT + txn + stt + stamp + 16.0 + GST_RATE * (2 * BROKERAGE_FLAT + txn)


# ---- roundtrip: stock options, charged on premium value (opt_engine.py) ----
def options_premium_rt(buy_val, sell_val):
    """STT 0.15% on sell premium, NSE txn 0.03503%, flat 15 brokerage/order."""
    txn = (buy_val + sell_val) * 0.0003503
    sebi = (buy_val + sell_val) * 0.000001
    stt = sell_val * 0.0015  # STT 0.15% on sell premium, eff. 2026-04-01 (was 0.001)
    stamp = buy_val * 0.00003
    return 2 * BROKERAGE_FLAT + txn + sebi + stt + stamp \
        + GST_RATE * (2 * BROKERAGE_FLAT + txn)


ROUTES = {
    "intraday_equity": {"style": "fill", "fn": intraday_equity_fill},
    "futures": {"style": "roundtrip", "fn": futures_rt},
    "futures_flat15": {"style": "roundtrip", "fn": futures_flat15_rt},
    "delivery_btst": {"style": "roundtrip", "fn": delivery_btst_rt},
    "options_premium": {"style": "roundtrip", "fn": options_premium_rt},
}


def route(name):
    if name not in ROUTES:
        raise ValueError(f"unknown cost route: {name} (have {list(ROUTES)})")
    return ROUTES[name]
