# PREREG-I24 — Amendment #1 (locked 2026-08-24, before any amended run)

Base sweep (`results/i24_fx_sweep.csv`, 23 cells, IS-only) produced **zero eligible
cells** under the §5 gates. Per base §6, this amendment locks a SMALL follow-up grid
aimed at the two near-misses and one implementation gap. No OOS row has been read yet;
variant letters remain unspent.

## 0. Accounting correction (logged)

Family-A segment exits carried an off-by-one: the old leg was recorded exiting at the
flip bar's PREVIOUS close while the turnover ledger correctly earns it THROUGH the flip
bar's close. Fixed pre-amendment; it affected segment stats only (the daily ledger,
and hence every printed Sharpe/year figure, was always correct — verified EURUSD SMA30
ledger 407 vs fixed segments 358 bps IS, residual = cost-basis timing). Uniform across
all A cells; no selection had been made on the buggy numbers beyond ranking, which the
fix did not change (order preserved, magnitudes corrected downward).

## 1. What the base sweep established (IS facts)

- Intraday session family (B) has NO gross edge on this data: every B1/B2 arm is ≤0
  before stress at ~1.2–2.5 pip RT costs. Session momentum on majors 2022–24 is dead
  at these costs. Not revisited in this amendment.
- Hourly RSI(2) reversion is strongly negative (costs + counter-trend bleed).
- Daily RSI(2) WITH sma200 filter (D_sma_d) is the best event cell: +3.09 bps/trade
  x1.5-stress, n 489, but t 0.98 (<2) and 2024 negative.
- Turn-of-month SHORT (C_short) is positive in EVERY IS year (+66/+42/+88 bps/slot),
  n 360, +5.42 bps/trade x1.5, PF 1.12, but t 0.94 (<2).
- Always-in-market unit-slot trend (family A as specified) tops out at Sharpe 0.16 —
  but this was NOT the literature construction: no volatility scaling, no low-frequency
  rebalance. MOSP/Kim-Tse-Wald put most of TSMOM's risk-adjusted return in the VOL
  SCALING, which base family A deliberately omitted. Testing it properly is owed
  before any trend verdict.

## 2. Amended grid (9 cells, locked)

**T — vol-scaled time-series momentum (daily ledger, judged on IS daily Sharpe ≥ 1.0):**
position_p(t) at each rebalance = sign(momentum_L) · min(2, 0.10/σ_ann,p), σ = 63-day
std of daily returns, momentum uses closes through the last bar BEFORE the rebalance
bar (no repaint); turnover charged |Δpos|·half-RT as in base family A.
- T1: L=63, monthly · T2: L=126, monthly · T3: L=252, monthly
- T4: blend(sign63+sign126+sign252)/3, monthly
- T5: T4 signal, WEEKLY (Mondays) rebalance
- T6: T4 signal, vol target 0.15 (sensitivity probe, not a tuning axis)

**R — daily RSI(2)+sma200 refinements (judged on per-trade t ≥ 2, n ≥ 100):**
- R1: D_sma_d entered ONLY when 14d ATR/close is at-or-below its trailing 252d median
  (mechanism: reversion works in calm regimes; one gate, no parameter search)
- R3: D_sma_d SHORT side alone (hard-rule-5 isolation; mechanism: does the whole
  D edge live on the short side like C_short?)

**M — turn-of-month short with regime gate:**
- M1: C_short taken ONLY when the 20d return at the entry decision is negative
  (mechanism: month-end flows reverse depreciation months; one gate, no tuning)

## 3. Gates, selection, OOS

Unchanged from base §4/§5/§6 (same costs, same stress, same E1–E5, same judging
metrics). Selection among ELIGIBLE amended cells AND any base cell that somehow became
comparable — none are — ranks by the same judge metric; ties → fewer parameters →
larger n. The top cell takes the single OOS read as **I24-a**.

If zero cells are eligible again: the track records the refutation and the NEXT
amendment must change MECHANISM (not parameters) — candidates in priority order:
carry-proxy construction (needs an explicit rate-differential table built first),
4-hourly breakout with ATR trailing stop (explicitly a NEW exit mechanism = new letter),
or abandoning FX spot for the NSE-listed USDINR route (vehicle change).

## 4. Predictions (pre-registered)

- T cells: T3/T4 clear Sharpe ≥ 1.0 IS (2022–24 was a trending decade for USD);
  weekly rebalance T5 ≈ T4 minus a hair (more turnover). If T4 fails E3 the whole
  trend thesis on this universe/period dies.
- R1 improves D_sma_d's per-trade edge but cuts n below 100 → likely ineligible on n.
- R3 mirrors C_short's finding: short side carries the reversion edge.
- M1 lifts C_short's t above 1.5 but likely not above 2 → ineligible; its value is
  the mechanism read for any future combination.
