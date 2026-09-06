# PREREG-I24 — Amendment #4 (locked 2026-08-24, before any amended run)

## 0. State

Amend3: **both carry books positive in EVERY IS year** — CARRY1 rank book Sharpe
0.84, +482 bps/segment ×1.5-stress over just 15 segments (tiny turnover);
CARRY2 sign book Sharpe 0.59, also all-years-positive. Both miss only the §E2 bar
(Sharpe ≥ 1.0). X1 fails (t 0.49) — the reversion escalation ladder is now closed.

## 1. Cells (2, locked)

The one documented mechanism left for lifting a carry book's risk-adjusted return
is RISK MANAGEMENT of the carry-crash regime (Bali–Bradley–Murphy "risk-managed
carry"; the entire carry-crash literature): carry loses are concentrated in
high-realized-volatility phases (Aug-2024-style unwinds). Two pre-declared forms,
no parameters swept:

- **K3:** CARRY2 sign-book, position forced FLAT on any day the bucket's mean 20d
  annualized daily-return σ exceeds its trailing 252d 75th percentile.
- **K4:** CARRY1 rank-book, positions scaled by min(2, 0.10 / bucket σ) — the
  same vol-targeting machinery family T used, applied at bucket level.

Judge/gates/costs/OOS rules unchanged. Top eligible cell takes the single OOS read
as I24-a. If neither reaches eligibility, the FX-spot track is CLOSED at the IS
stage with a full refutation record — no further amendments without new data or a
new vehicle decision.

## 2. Predictions

K3 lifts Sharpe above 1.0 by cutting the 2022 H1 and Nov-2022 vol spikes' bleed;
K4 helps less (its problem is concentration, not scaling). If both stay below the
bar, that is the refutation signal: the carry premium net-of-costs on 10 pairs
over exactly 3 years is real but too small/noisy to clear an honest gate.
