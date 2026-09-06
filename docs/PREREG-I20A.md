# Pre-registration — I20, delivery%-spike multi-day continuation (stock futures)

**Locked: 2026-08-24, BEFORE any OOS (2025-26) scoring of this family.**
**Author: research session "profitable Ix".**
**Labeling: owner-directed.** The owner assigned label **I20** to this session's
output with sub-variants `I20-a`, `I20-b`, ... for iterations. Registry note:
`I20` was previously consumed by the §33 basis-filter rejection (no row). Per
explicit owner instruction this prereg re-uses **I20** for the delivery-spike
family; §33's arm remains recorded in RESEARCH-LOG under its own section.
Session candidates so far: **I20-a** delivery-spike continuation (this doc),
**I20-b** results-drift PEAD-lite (**DEAD at IS gate**, best arm t 1.49,
drop-top10-negative — no OOS read), **I20-c** announcement-pop fade
(**DEAD at IS gate**, all arms ≤ t 0.11 on clean rules-only construction,
n≤184 — contradicts the coarse §7b reading; recorded as refutation).

---

## 1. Mechanism claim under test

A stock whose **delivery percentage** (deliverable qty / traded qty, NSE
sec_bhavdata) spikes relative to its own trailing distribution ON AN UP DAY is
absorbing institutional position-building; that accumulation continues over
the following ~week of sessions. The trade rides it LONG via single-stock
futures with time exits. This matches every structural fact the repo has
established: overnight/multi-day horizon (intraday everything is dead), long
side only, clock exits, cross-sectional breadth over concentration.

**Not earnings-driven:** only 1.5% of signals fall within ±0 days of a
results announcement (i20a4 diagnostic) — this is distinct from the dead
PEAD-lite family.

## 2. Honest objections, stated before the OOS read

1. **Overlap inflates naive t.** Holds span ~7 sessions; trades overlap.
   Per-trade t (~5–6) overstates significance. Overlap-adjusted t on IS is
   ~2.1–2.2; day-block bootstrap CIs are positive but their lower bounds sit
   near zero for h≥8 arms. We therefore report BOTH conventions everywhere and
   gate primarily on the honest ones plus the pre-declared decision rule in §5.
2. **2024 H2 hole.** Sep/Oct/Dec 2024 (midcap correction) produced −215/−663/
   −216 bps monthly means on q80_h6_op. Any long continuation book has this
   drawdown shape. No regime filter is applied (none survived prior families).
3. **Survivorship in the symbol list.** The 210-file library is today's F&O
   set; PIT turnover ranks mitigate but cannot cure delisting bias. Same
   limitation as every prior study here.
4. **Delivery% regime drift.** Absolute floors drifted across years; the
   selected threshold form is self-normalizing (trailing 60d percentile).
5. **Selection over ~60 arms across 3 IS sweeps.** Mitigated by selecting a
   mid-plateau unfiltered cell, not the max-t cell; the ridge is continuous
   across q∈[70,85]×h∈[4,8] (not an isolated spike), filters don't move it,
   and exTop10 means stay +34…+48bps.

## 3. Locked final spec (selected BEFORE OOS scoring)

- **Signal day t (all inputs closed):**
  - `ret_t ∈ [+0.5%, +9%]` (close-to-close)
  - `volume_t ≥ med20(volume)`
  - `DELIV_PER_t ≥ 75th percentile` of the symbol's trailing 60-session
    DELIV_PER (min 30 obs)
- **Entry:** next session open, long futures, qty = ⌊₹1L / open⌋.
- **Exit:** open of session sig+1+6 (h=6, OPEN exit — close exits tested and
  strictly worse: +48 vs +68 on q80; open keeps one extra overnight gap which
  carries the premium).
- **Costs:** `engine.costs.futures_rt` (post-STT-hike 0.05% sell) + 3bp/side
  slippage adverse both legs. Sensitivity at 5bp/side reported.
- **Universe:** PIT top-160 by prior-calendar-year median traded qty
  (`sec_bhavdata`); liquid-50 subset (same rule, top-50) reported separately
  for the promotion gate. Muhurat glitch date dropped; CA-adjusted prices.
- **No TP/SL/trailing.** Exit mix: **100% clock** (h=6 sessions). Reported per
  house rule.

## 4. IS evidence summary (already run, 2022-01→2025-01 lockout enforced)

q75_h6_op, PIT-160, futures net @3bp slip: **n=2158, +63.3bps/trade,
per-trade t 5.76, overlap-adj t 2.18, WR 55.0%, PF 1.40**; 2022 +78.0,
2023 +109.1, 2024 −20.1; exTop10 +33.9; block-CI [4.9, 109.0]; near-results
share 1.5%. Neighbors confirm plateau: q70/q75/q80 × h6 all +56–68bps.

## 5. Pre-declared OOS protocol and decision rule

Run the identical pipeline restricted to entry dates ≥ 2025-01-01 through
data end (2026-07-24). Report n, mean net bps, per-trade t, overlap-adj t,
WR, PF, per-year means (2025, 2026), exTop10 mean, day-block CI, liquid-50
subset stats, 5bp-slip sensitivity. ONE read; no re-tuning regardless of
outcome.

**REGISTER as I20 iff ALL hold:**
1. OOS net mean > **+20 bps/trade**;
2. Day-block bootstrap CI lower bound > **0**;
3. Both 2025 and 2026 yearly means positive;
4. Liquid-50 subset net mean positive at 3bp slip.

If any fails → record DEAD in RESEARCH-LOG (like I18), spend nothing further
on re-parameterisations, move to the next session candidate.
