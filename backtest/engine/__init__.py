"""Backtest engine — refactor of backtest.py per docs/BACKTEST-ENGINE-PLAN.md.

A strategy = one YAML config + one signal function (see strategies/).
House rules enforced mechanically here:
  1. net-of-costs only (no gross output mode; gross shown as diagnostic)
  2. purpose=tune -> loader refuses OOS data
  3. signals on closed bars only (entry at NEXT bar open)
  4. long-only default; shorts need allow_short: true (+ warning)
  5. VALIDATED stamp only on liquid50 + >=3bp slip runs
  6. registry config-hash dedup ("already tested")

Config schema (defaults in runner.DEFAULTS):
  name: str                     # required, run name
  universe: all210|liquid50|[SYMS]
  timeframe: 15                 # minutes
  session_filter: false         # keep only 09:15-15:25 bars after resample
  signal: signals/foo.py::entries   # relative to the YAML's directory
  signal_params: {}             # passed to the signal fn
  warmup: {days: 30}            # or {bars: N} (mask first N bars' signals)
  min_bars: 0                   # skip symbol if fewer resampled bars
  side: long                    # long|both|short; both/short need allow_short
  allow_short: false
  entry: {window: null, max_per_day: 0, squareoff: "15:15"}
  exit: {type: eod}             # eod|flip|sl_tp{sl,tp}|trail{trail}|next_open
  costs: {route: futures}       # see costs.ROUTES
  slippage_bp: 3
  qty_from_slipped: true        # false = old overnight_bt convention
  notional: 100000
  window: {is: [..], oos: [..]} # IS/OOS split for the report
  date_from/date_to: null       # extra data trims
  purpose: research             # research|tune (tune locks out OOS)
"""

__version__ = "0.1.0"
