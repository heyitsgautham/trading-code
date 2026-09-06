# PREREG-I24 — Amendment #3 (locked 2026-08-24, before any amended run)

## 0. State

Two amendments, zero eligible cells. Convergent evidence so far: daily counter-trend
fading shows a REAL but sub-gate edge in three independent parameterisations
(D_sma_d t 0.98 → R1 t 1.78 → G1 t 1.99, all n>270, PF up to 1.26); trend (unit-slot
AND vol-scaled) and all intraday session/breakout families are refuted at these costs;
trailing-stop exits on 4h breakouts earn ≈ 0 net (E1/E2).

Per amend2 §2, this amendment executes the two remaining pre-listed escalations.
This is the FINAL planned mechanism sweep; if it produces nothing eligible, the
FX-spot track records a full IS-stage refutation.

## 1. Rate-differential table (declared inputs)

Monthly policy rates (%, month-end, public central-bank paths) hand-tabulated for
USD, EUR, JPY, GBP, CHF, AUD, CAD, NZD covering 2022-01 .. 2026-08. Accuracy note:
paths are exact to the author's knowledge through early 2025 (±25bp); beyond that,
rates are HELD FLAT at last-known values — a declared approximation that can only
matter in OOS (which is read at most once, after IS gates). Pair carry =
rate(base) − rate(quote), annualized, refreshed at each month's first trading day.

## 2. Cells (3, locked)

**CARRY1 — ranked carry book (judge: IS daily Sharpe ≥ 1.0):** at each month start,
rank the 10 pairs by carry; LONG the top 3, SHORT the bottom 3, equal notional,
held to the next month-start. Turnover charged half-RT per unit change (ledger).

**CARRY2 — signed-carry every pair (judge: IS daily Sharpe ≥ 1.0):** every pair held
sign(carry) all month (long positive-carry, short negative-carry), equal slots.

**X1 — cross-sectional USD-shock fade (judge: per-trade t ≥ 2, n ≥ 100):**
usd_leg_ret(p,t) = s_p · ret(p,t), s_p = +1 for USD-base pairs, −1 for XXXUSD.
m(t) = mean across the 7 USD-containing pairs. σ_m = rolling 60d std of m.
Event day: m(t) ≥ +2·σ_m ⇒ next day SHORT all 7 USD pairs (fade broad USD
strength); m(t) ≤ −2·σ_m ⇒ LONG all 7. One-day hold, exit at that day's close
(time exit, 100%). Max one event/day; overlapping signals ignored while a hold
day is live. Mechanism: systematic (macro-flow) USD shocks mean-revert — the
documented post-move FX overshoot pattern, aggregated cross-sectionally instead
of per-pair (the fix for the diluted per-pair near-misses).

## 3. Gates / selection / OOS

Unchanged (base §4/§5/§6). Costs identical; CARRY books get the same ×1.5 stress on
their turnover ledger. Top eligible cell takes the single OOS read as I24-a.

## 4. Predictions (pre-registered)

- CARRY1/CARRY2: strongly positive 2022–2024 IS (the USD-vs-JPY/AUD differential
  blew out to ~5%+) and survive ×1.5 costs easily (monthly turnover is tiny).
  Main risk is the judge bar (Sharpe ≥ 1.0 on 3 years) rather than sign. CARRY2
  likely beats CARRY1 on breadth. If either passes, expect OOS decay from the
  Aug-2024 carry-unwind onward — the OOS bar will be the honest test.
- X1: positive but lumpy; n ~200–500; t lands 1–2.5. Its value over G1 is
  independence from single-pair noise.
