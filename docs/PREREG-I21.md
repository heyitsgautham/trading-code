# Pre-registration — I21, NSE stock-futures cross-sectional momentum

**Locked: 2026-08-24, BEFORE any OOS data was touched by this family.**
**Author: research session "I21 futures momentum" (goal-driven).**
**Predecessors: RESEARCH-LOG §27a (B4 relative-volume overnight selector, strongest
near-miss), §26/§27b (cash intraday closed), VEHICLE-DECISION.md (futures vehicle).**
This is a NEW pre-registration. Everything below — mechanism claim, locked
parameters, nulls already run, and the falsifiable OOS protocol — was fixed now,
before the one OOS read. Per owner instruction, ALL iterations of this work carry
the I21 label as sub-variants (I21-a, I21-b, …); no other top-level IDs are
allocated for them.

---

## 0. ID allocation

Registry state at lock time: **next free ID = I21** (STRATEGY-REGISTRY.md ID
convention). This document does NOT allocate the row; the row is written only
after the §5 protocol completes (IS-gate rejection with OOS unspent, or one spent
OOS read). Sub-variant labels I21-a/I21-b/… are owner-mandated labels inside the
I21 record, not registry IDs.

## 1. Mechanism claim

Cross-sectional momentum continuation in NSE F&O names: stocks ranked top by
trailing formation return (skip most recent week to avoid short-term reversal)
continue to outperform over the following month. Executed on stock futures because
the holding period is multi-week (delivery's 27.36bp statutory toll is fatal;
futures RT ≈ 4–10bp amortised). The repo has never tested equity cross-sectional
momentum (only its crypto analogue, I10, DEAD there). Lesson 27 notes momentum
beats reversal in the NSE cross-section.

## 2. What was tried in the IS sweep (all IS-only, 2022–24, PIT-160, tiered slip,
futures_rt statutory; `backtest/results/i21_is_sweep.json`, 648 cells)

- **Family A — OI×price confluence (long buildup)**: best gate-passer
  A_ret2_oi20|o3|rnd +52.2 t 2.19 — weak, drop-top-10 barely positive. NOT selected.
- **Family B — delivery%-spike**: best B_w40_f70_r0|chl +45.3 t 2.70, 2024 weak,
  fails gates in most cells. NOT selected.
- **Family C — cross-sectional momentum**: dominant. Monthly-entry cells carry real
  selection alpha over the matched random-entry null (+88…+196 bps/trade);
  set-entry cells mostly do not (+0…+83).
- **Bracket exits (sl2%/tp3%, cap 10d) destroy Family C everywhere**: every brk23
  cell net-negative (−9…−40), median hold 1 day, ~58% stop-outs on 1m bars. The
  P&L mechanism is the HOLD; tight TL/SL exits churn it dead (consistent with RL
  §8b/§12/§15). **Owner exit-style conflict declared up front: I21-a is a 100%
  time-exit strategy (exit at 21st-trading-day open). TP/SL conversion is refuted
  at the tested widths.**
- **Short side (rule-5)**: full short mirror of A/B/C run IS-only
  (`results/i21_short_mirror_is.json.gz`): C_L21_t10_H21_month|h21|short −388.2
  t −7.92, every year ≈ −370…−400. Tenth consecutive short-side failure. LONG-ONLY
  is locked.

## 3. Locked strategy — **I21-a**

| Parameter | Value |
|---|---|
| Universe | PIT-160 (prior-calendar-year adv_cr ranks, `i6_costs.pit_ranks()`), gated by fut_oi.csv first-listing date |
| Signal | Formation return = close(D−26)/close(D−5) − 1 (21d lookback skipping last 5 sessions), CA-adjusted closes |
| Selection | Top 10 by formation return among eligible universe |
| Entry | First-bar open of the NEXT trading day after each month's first session ("month" entry scheme), equal-notional ₹1L convention |
| Exit | Open of the 21st trading day after entry (`h21`). **Exit mix: 100% time. No TP, no SL, no trail** (refuted at 2%/3% widths) |
| Costs | engine.costs.futures_rt (STT 0.05% sell-side post-hike) + i6_costs.TIERS tiered slip @ PIT rank (base 3bp backed out first) |
| Concurrency | One position per symbol; monthly batches overlap (H21 > 1 month), realistic |

IS evidence (n=318, 34 entry dates): **net +344.36 bps/trade, plain t 7.04,
NW(21)-overlap t on date means 6.56, PF 2.81, WR 65.1%**, gross-before-costs
+372.6, drop-top-10 +228.3, years 2022 +331.8 / 2023 +344.3 / 2024 +354.9 (all
positive), matched-random-null gap +196.2 bps. Plateau across L∈{21,42,63} ×
N∈{t10,t16,dec} — all pass both IS gates; I21-a chosen pre-OOS as the fastest-
formation/top-10 member, NOT the max-score member (C_L63_t10 scores higher by
2024-weighting; declaring that choice here so the OOS read cannot be accused of
picking the luckiest cell).

## 4. Known caveats (declared before the read)

1. Absolute numbers are regime-flattered: matched random entries still net
   +148…+233 bps IS (midcap bull). The selection alpha is the +90…+200 gap.
   OOS 2025–26 is the regime test.
2. Basis drag uncorrected: house futures backtests run cash bars + futures costs.
   Multi-week holds should expect roughly −20…−40 bps/trade basis decay (median
   richness +22.8bp decaying ~1.7bp/day); will be quantified as context AFTER the
   read via `vehicle_bt.py basis` logic, never used to rescue a fail.
3. Roll handling: positions crossing expiry are held through roll implicitly
   (cash-bar proxy). Roll cost unquantified repo-wide (VD §6).
4. Sizing: live book is k=6 lots vs a top-10 signal list — paper-phase question,
   out of scope here.

## 5. Falsifiable OOS protocol (pre-committed)

ONE read: `python3.11 backtest/i21_bt.py --oos-read backtest/results/i21_locked.json`
(keys = ["C_L21_t10_H21_month|h21"]), entry_time ≥ 2025-01-01, never re-run with a
different config, never re-parameterised on what it shows.

**Pass bar (all must hold):**
- n ≥ 50 OOS trades
- net mean > 0 AND plain per-trade t ≥ 3.0 (house registration bar, I18 precedent)
- bootstrap 95% CI of mean net (10k resamples) excludes 0
- reported honestly regardless: per-year sign, drop-top-10, TIERS_CASH stress,
  PIT-50 view, liquid-50 slice, basis context

Fail ⇒ I21 recorded DEAD/consumed in RESEARCH-LOG + registry note, OOS spent,
no variant retries against the same holdout.

---

# ADDENDUM A (2026-08-24, pre-OOS) — variant **I21-b**: expiry-week drift

Distinct mechanism from I21-a (calendar flow vs cross-sectional momentum).
Academic anchor: IGIDR MFC-11 (positive abnormal return/volume in days before
NSE single-stock-futures expiry); recon `i21_recon_report.md`.

## Locked definition
- **Instrument: NEXT-month stock-futures series** (validated: drift identical on
  near vs next contract closes — gross +166.8 vs +170.4 — so NO roll is needed;
  holds never require rolling).
- **Entry:** close auction of session E−1 (E = monthly STF expiry date, taken per-
  contract from bhav_full XpryDt; Thursday era through Aug-2025, Tuesday era from
  Sep-2025). All eligible names each month.
- **Exit:** close auction of session E+1 (`cH2`: two-session hold through expiry).
- **Universe:** PIT-160 (`i6_costs.pit_ranks()`), fut_oi.csv first-listing gate,
  volume>0 on the traded series at entry, corporate-action guard [E−3,E+1].
- **Costs:** engine.costs.futures_rt + PIT-tiered slip both sides (house tiers).
  Priced on REAL futures EOD closes (bhav_full STF ClsPric), not cash proxy.

## IS evidence (2022–24, n=4,538 trades / 35 months)
net **+140.9 bps/trade** · month-clustered t **5.37-equivalent family** (locked
cell mc-t computed in sweep; refine table 4–5.8 across cells) · drop-top-10
**+126.5** · bootstrap 95% CI of month-mean **[+86.9, +193.9]** · years
2022/23/24 all positive (+137..+169 band across slices).
Nulls: matched random mid-month windows **−30bps** (gap ≈ +170);
direction-flip strongly negative (rule-5 satisfied). oE-entry and H∈{1,3}
variants form a coherent plateau (+89..+150); cH2/all chosen for breadth +
exposure minimisation, declared here to avoid post-hoc picking.

## Declared caveats
Close-auction fills assumed filled at close ± tiered slip; monthly concurrency
~135 sym-events is an allocation problem deferred to paper phase; earnings
events not excluded (drift coexists with results-season months — per-month
means stay positive in Oct/Jan/Apr/May).

## Falsifiable OOS protocol (ONE read)
From `results/i21b_next_trades.parquet`, rows entry_time ≥ 2025-01-01,
kind=real, config cm1|all|cH2 only. Pass bar (ALL must hold):
month-clustered t ≥ 3.0 · net mean > 0 · drop-top-10 > 0 · bootstrap 95% CI
excludes 0. Fail ⇒ recorded DEAD, holdout not retried.

---

# Addendum B (2026-08-24, post-reads) — outcomes recorded

- **I21-a** `C_L21_t10_H21_month|h21`: OOS read spent 2026-08-24 → **FAIL**
  (n=164, net −16.66 bps/trade, t −0.2; gross-before-cost +372.6 IS → +11.7 OOS;
  drop-top-10 −175.8). DEAD per §5; holdout not retried. RESEARCH-LOG §35b.
- **I21-b** `cm1|all|cH2` on next-month STF series: OOS read spent 2026-08-24 →
  **gate FAIL on significance only**: n=2,762, net +48.0 bps, month-clustered
  t 1.51 < 3.0, boot95 [−13.8,+105.7]; both years positive (+40.8/+61.9),
  drop-top-10 +35.3. Registered as WATCHLIST/paper-log row (registry precedent:
  I5 at t 1.38), with a pre-committed SINGLE re-read when the archive reaches
  2026-12-31 — same protocol as RL §30 for I6/I18. No parameter may change
  before that read.
- **I21-c** (PEAD-lite) and **I21-d** (basis sorts): refuted at the IS gate,
  OOS reads never spent. Dividend-fade scrap: concentration-fragile under house
  costing (excl-top10 −33.3), stays unregistered. RESEARCH-LOG §35d.
