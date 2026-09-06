# PREREG-I24-a — USDINR managed-float track (locked 2026-08-24, BEFORE any code ran)

Owner's letter scheme applies: this is the FIRST new idea after the base G10 sweep
consumed no letters (RESEARCH-LOG §36: OOS never spent). If this fails its gates,
the next idea takes I24-b.

## 1. Thesis (documented, falsifiable)

RBI manages USDINR volatility asymmetrically: rupee depreciation is allowed to run
slowly (importer hedging + inflation-target band), while sharp APPRECIATION spikes
are actively capped; stressed depreciation spikes are moderated once started. This
predicts, on daily bars: (i) positive drift to long-USDINR roughly equal to the
INR–US interest differential minus trend depreciation (the classic EM-FX carry
profile, but with an active stabiliser G10 pairs lack); (ii) fast mean-reversion
after outsized one-directional moves; (iii) weak/no trend-followability (the
regime is range-then-step, not trend). Predictions are directionally OPPOSITE to
what the G10 track just refuted — that is why this is a new vehicle, not a retry.

## 2. Data (declared inputs)

- Spot proxy: FRED `DEXINUS`, daily NY-noon buying rate, 2000-01 .. 2026-08,
  6,945 obs (`backtest/data/fx_1m/_usdinr/DEXINUS.csv`). Close-to-close returns;
  NO intraday OHLC exists free — declared limitation: fills modeled at next-day
  close (conservative for a daily system; adds one day of exposure vs an
  open-fill ideal).
- Execution vehicle for live use: NSE USDINR futures. Cost model: 1.5 bps RT
  baseline (brokerage ₹15-20/order + exchange txn + stamp + tick slippage on a
  ~₹65L notional; currency futures carry ZERO STT), ×1.5 stress = 2.25 bps gates.
- Carry overlay for always-in-market cells: futures total return ≈ Δspot +
  daily accrual of (r_INR − r_USD). INR policy-rate table appended to `_R`
  (exact from 2015; coarse declared values 2000–2014: 6.0→8.0 era bands, ±50bp
  tolerance — the differential is 300–600bp wide, errors are second-order).

## 3. Cells (7, locked)

All daily-bar, one instrument, signals on closed prices, fills next close:
- **U0** always-long roll (Sharpe judge ≥ 1.0): the structural-drift hypothesis
  itself, costs included. Not cherry-picked — if THIS fails, thesis (i) dies.
- **U2a/U2b** slow trend: sign(close − SMA{120, 252}), always-in-market
  (Sharpe judge). Prediction: FAILS (thesis iii).
- **U1** z-reversion: 20d return ≤ −2σ20 → SHORT USDINR (fade depreciation spike);
  ≥ +2σ20 → LONG; exit when |z| < 1 or 10 bars (t judge, n ≥ 100).
- **U3** event-conditioned spike fade: U1 entries only when the trigger day's
  |return| exceeds its own trailing 60d mean absolute daily move (t judge).
- **U4a** turn-of-month long-only: enter close of 2nd-to-last td, exit close of
  4th td (importer month-end flows; t judge).
- **U4b** TO-M signed by trailing 63d momentum (both sides; t judge).

IS scoring window: **2000-01 .. 2024-12** (25 years — the deepest IS any track in
this repo has had). OOS: 2025+ untouched, read ONCE for the top eligible cell.
Gates E1–E5 verbatim from base PREREG-I24 §5 (drop-top-period replaces
drop-top-pair: remove the best contributing CALENDAR YEAR, must stay positive).

## 4. Predictions (pre-registered)

- U0 passes Sharpe ≥ 1.0 comfortably (drift+differential historically ~5-7%/yr at
  ~5% vol) BUT will show deep multi-year drawdowns (2011-13, 2018, 2022 were fine;
  2007-08 rupee crash year −20%+ violates E3) → likely ineligible ON E3 despite a
  good Sharpe. The interesting question the gates answer cleanly.
- U1/U3: positive, modest t (1.5–2.5); spike fades are the documented RBI pattern.
- U2a/b: negative-to-flat (thesis iii).
- U4a: weakly positive, high n, likely sub-gate.

## 5. Amendment a2 (locked 2026-08-24, after first read, before its code ran)

First read: U0 Sharpe 1.02 (passes E2 at the bar) but E3 fails (5 losing years of
25: 2003 −125, 2004 −85, 2007 −579, 2009 −72, 2017 −270 bps). Reversion cells
STRONGLY negative (U1 t −4.21, U3 t −2.88) — thesis (ii) refuted: RBI smooths
volatility, not direction, so depreciation spikes persist rather than revert.
Trend/TO-M dead as predicted (thesis iii confirmed).

ONE final cell, the documented completion of the drift thesis (Moreira–Muir):

- **U0v**: always-long USDINR, position = min(2, 0.08/σ_ann(t)), σ = 20d annualized;
  forced FLAT when σ exceeds its trailing 252d 90th percentile. Judge/gates
  unchanged. Pass ⇒ single OOS read as I24-a. Fail ⇒ I24-a CONSUMED, no row,
  track closed permanently.

Prediction: scaling holds Sharpe > 1.0; the gate cannot flip 2007's sign — E3
likely still fails and the track closes. Registered before running so a pass
could not be claimed as foresight.

## 6. Outcome (2026-08-24)

U0v: IS Sharpe **1.14**, judge_x15 1.14, n 3363 segments. E3 STILL FAILS — four
losing years: 2004 −606 (calm-year appreciation at max leverage — the cap cuts both
ways), 2009 −145, 2010 −338, 2017 −499; 2003/2007 flipped positive as hoped but
new losers appeared. **I24-a is CONSUMED with no registry row. The USDINR track is
closed permanently under this ID scheme.** Full table: `backtest/results/i24_fx_usdinr_a.csv`.
OOS (2025+) was NEVER read — nothing earned it.
