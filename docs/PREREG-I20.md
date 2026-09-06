# Pre-registration - I20, basis-at-entry filter on I6: avoiding the cost, not tuning the signal

**Locked: 2026-08-23, BEFORE any code ran. Originally numbered I20; RENUMBERED to I20 before any result was recorded.**

> **ID collision, recorded rather than hidden.** This document was locked as `PREREG-I20.md`. While it was being written, a **concurrent Claude session working in the same repository** consumed `I20` for an unrelated experiment (delivery-cost horizon amortisation, RESEARCH-LOG §32, refuted at its IS gate). That session updated `STRATEGY-REGISTRY.md` and RESEARCH-LOG independently.
> The collision was caught by the subagent executing this pre-registration, not by me, and is verified: `backtest/i19_stage1_is.py` and RESEARCH-LOG §32 exist and predate this renumbering.
> Per the registry's rule that IDs are permanent and never reused, this document takes **I20**. Nothing about its mechanism, grid, predictions, or gate changed in the renumber; only the label.
**Predecessors: PREREG-I16 (both families rejected, §27), PREREG-I17 (rejected, §28), PREREG-I18 (IS passed, OOS spent, failed t>=3, §29).**

---

## 0. Why this is not barred by PREREG-I18 §0, stated first because it is the obvious objection

PREREG-I18 §0 committed that if I18 was rejected, "this line of attack stops for the session." That cap was written about **admission-threshold tuning on signal features to raise the t-statistic**, and it holds: no further sweeping of ADX, volume ratio, or any signal-side gate is permitted here, and none is proposed.

I20 is a different object, on four counts:

1. **It filters on a COST variable, not a signal variable.** The basis is a property of the instrument's pricing, not of the setup. No signal parameter moves.
2. **It was documented as pending BEFORE this session.** `docs/VEHICLE-DECISION.md` §6, dated 2026-08-20, lists it verbatim as an open item: *"Basis at entry as a filter. The finding that I6 fires when futures are rich (+26.4 vs +21.2 bps) suggests an obvious test: skip signals where the basis is in its top quartile. That is a free, data-available experiment and it may recover part of the 5.4 bps excess decay. Not yet run."* This is that experiment, run as specified, not one invented after seeing today's failures.
3. **It targets the binding open item identified in §31**, which is the basis drag, not the t-statistic. §30a established the t-stat is noise-dominated at this n; the basis is a systematic bias and is a different kind of problem.
4. **It can make the strategy WORSE and the design admits that**, because it cuts n.

**Nonetheless the multiple-testing burden is now severe.** This session has run 8 + 24 + 6 + 12 = 50 cells across three pre-registrations. §5's bar is set accordingly and is the strictest of the session.

---

## 1. Mechanism claim

Stock futures trade rich to spot (median basis +22.8 bps). That premium decays toward zero, and a long futures holder eats the decay. RESEARCH-LOG §14 / `VEHICLE-DECISION.md` §3 measured that on I6's entry days the decay is **-7.18 bps/day against a -1.74 baseline**, and that the basis on I6 entry days is **elevated** (+26.4 bps median against +21.2 control).

Read plainly: **the CHoCH breakout partly fires when the futures market is already leaning long and the contract is expensive, and that richness reverts overnight.** The signal is systematically buying futures when they are dear.

**Claim under test:** skipping signals whose entry-day basis is in the top quantile of the cross-section removes a disproportionate share of the basis drag, and the surviving trades retain enough edge and enough sample size to leave the book better off after the basis correction is applied.

**This is a cost-avoidance hypothesis, not an alpha hypothesis.** It predicts nothing about the spot-proxy P&L and should not improve it. If it improves the SPOT-PROXY number, that is evidence of accidental signal selection, and §5's P2 treats it as a failure rather than a bonus.

---

## 2. Definition

Base stream: I6's registered trades, unchanged. Signal, universe (PIT-160), exit, vehicle, tiered slippage all as registered.

**Costing convention: one real futures lot**, per `VEHICLE-DECISION.md` §5 decision 4 ("the house Rs1L costing convention should be retired for anything sized in futures"). Fixed here, before results, and applied identically to every arm including the unfiltered baseline. Rs1L figures are reported alongside for continuity but are not the gate basis.

**Basis at entry** for a trade on date D in symbol S: `fut_close(S,D) / cash_close(S,D) - 1`, from `bhav_full` and `sec_bhavdata`, near-month contract, expressed as its **same-day cross-sectional percentile** across that date's eligible PIT-160 universe. Cross-sectional rather than absolute, because the basis level has a strong term-structure component that a fixed bps threshold would confound with days-to-expiry.

**Arms:** skip trades whose entry basis percentile exceeds `q`, for `q` in **{0.75, 0.60, 0.50}**. Three cells. Plus the unfiltered baseline and one null.

**Null control (N):** skip a randomly chosen subset of the same size, seeded, stratified by calendar month so the month mix matches the real arm. This is mandatory: §28 showed a weighting scheme indistinguishable from a random permutation, and a filter that merely reduces n will move statistics for mechanical reasons.

**Coverage rule, fixed now:** a trade whose entry basis is unmeasurable is **KEPT** (not skipped, not dropped). §31b-bis established that basis coverage is non-random and correlates with trade quality at +32 bps in-sample, so dropping unmeasurable trades would import exactly that bias. The count of unmeasurable-and-kept trades must be reported.

---

## 3. Grid - IS ONLY

Three real cells (q in 0.75, 0.60, 0.50), one baseline, one null per q. IS 2022-01-01 to 2024-12-31. The OOS split is not touched until §5 resolves.

Deliberately three cells and no second axis. `q` is the only free parameter and it is swept coarsely.

---

## 4. Falsifiable predictions

- **P0 (harness).** The unfiltered baseline at real lot must reproduce §31a: IS n=1,869, +16.5 bps, t 4.18. If not, stop.
- **P1 (the mechanism, measured directly and reported BEFORE any P&L).** On I6's IS trades, mean basis DECAY over the hold must be monotonically worse in the entry-basis percentile: the top quartile must decay more than the middle, which must decay more than the bottom. **If the decay is flat in entry basis, the filter cannot work and no arm may be selected regardless of its P&L**, because the claimed mechanism is absent.
- **P2 (it must NOT be an alpha filter).** The filtered arm's **spot-proxy** net bps must not improve materially over baseline - tolerance +2 bps. A large spot-proxy improvement means the filter is selecting on signal quality, which is the refuted move (lesson 29) wearing a cost-shaped disguise, and disqualifies the arm.
- **P3 (the payoff).** On the **basis-corrected** measurement, restricted to basis-covered trades so the comparison is apples-to-apples, the filtered arm must beat the unfiltered arm by at least **3 bps**.
- **P4 (beats the null).** The filtered arm must beat its size-matched stratified null by at least **2 bps** on the basis-corrected measurement.

---

## 5. Selection rule and the IS gate

A cell is eligible only if ALL hold on IS:

1. Basis-corrected net bps beats the unfiltered baseline by >= 3 bps (P3).
2. Beats its size-matched null by >= 2 bps (P4).
3. IS t **>= 3.8** on the basis-corrected, real-lot measurement. Raised from I18's 3.6 for this session's 50-cell burden.
4. Positive in all three IS years, 2022 included.
5. Spot-proxy net bps does NOT improve by more than 2 bps over baseline (P2).

**Gate passes** only if at least one cell is eligible AND P0 holds AND **P1 holds**. P1 is a hard mechanism precondition: a flat decay gradient kills the family outright.

**Selection:** highest IS basis-corrected t. Ties to the LOOSEST `q` (fewest trades removed).

**If no cell is eligible, REJECTED AT THE IS GATE, the OOS split is NOT read, and this session ends with no further attempts.** That is now an absolute cap, not a soft one.

---

## 6. If the gate passes

One OOS read. Report, in this order: basis-corrected OOS net/t/n at real lot on covered trades; the same on all trades with unmeasurable-basis kept; per-year all five; drop-top-10; both nulls; coverage rate per year (per lesson 45); Rs50L 1-lot/k=6 curve against I6's +14.8%; and the exit mix (unchanged, ~96% clock).

**Registration bar:** OOS t >= 3 on the basis-corrected real-lot measurement, all five years positive, drop-top-10 positive, beats both nulls. **This is a harder bar than any Ix has faced, because it is the first to require clearing t>=3 with the basis drag already subtracted.**

---

## 7. Expected failure modes

- **Most likely: P1 is flat.** The elevated entry basis may not translate into worse decay per trade, in which case the correlation §14 found is a level effect, not a cost effect, and the filter has nothing to bite on.
- **Second: P3 fails on arithmetic.** Removing 25% of trades costs sqrt(n) about 13%, so the basis-corrected mean must rise more than that to be worth it.
- **Third: it works but coverage kills it.** Only 72% of IS trades have measurable basis; a filter defined on a variable missing for a quarter of the sample may be unimplementable live even if it backtests well. Live, the basis IS observable at entry, so this is a data-history limitation rather than a strategy limitation - but it must be stated.

---

## 8. OUTCOME (recorded 2026-08-23)

**REJECTED AT THE IS GATE. The OOS split was never read.** `I20` is a consumed label holding no row. Full numbers: RESEARCH-LOG §33.

| prediction | outcome |
|---|---|
| P0 harness | **PASS** - baseline reproduces n=1,869, +16.49 bps, t 4.183. |
| P1 mechanism | **PASS, decisively.** Basis decay by entry-basis quartile: **+8.66 / +0.11 / -8.94 / -17.06 bps**, monotone across all four, spanning 25.7 bps. §7 predicted a flat gradient as the most likely failure; it was wrong. |
| P2 must NOT be an alpha filter | **FAIL, all three arms.** Spot-proxy improvement +3.4 / +6.0 / +8.4 bps against a +2 tolerance. |
| P3 basis-corrected gain >= 3 bps | **PASS, all three** (+5.95 / +11.44 / +14.53). |
| P4 beats stratified null >= 2 bps | **PASS at q0.60 and q0.50** (+12.54, +15.32); fails at q0.75 (+1.47). |
| IS t >= 3.8 | **FAIL, all three.** Best is q0.50 at **3.10**. |

**Two independent grounds for rejection**, either sufficient: P2 and the t bar.

**The finding that matters is P1, not the rejection.** The 25.7 bps monotone gradient is direct trade-level confirmation that I6 enters when futures are rich and eats the reversion. That is a real, quantified defect in the signal.

**Why P2 was the right condition to have written in advance.** The q0.50 arm reads basis-corrected +17.0 bps at t 3.10 and beats its month-stratified null by +15.3 bps. On those numbers alone it looks like a genuine cost-avoidance win. But it also lifts the SPOT-PROXY figure by +8.4 bps, and the spot proxy contains no basis, so the improvement cannot be cost avoidance. Entry basis is correlated with setup quality, so the filter is largely selecting better trades - the move refuted three times already, in cost-shaped disguise. **P2 existed to catch exactly that, and it was fixed before any number was seen.**

**One live idea survives, and it is not a backtest.** A filter drops the trade and forfeits its alpha, which is what P2 detected. **Delaying or repricing an entry when the contract is rich does not drop the trade.** Whether that is achievable is a question about fills, answerable only in the paper phase.

**Per §5, this session ends here with no further attempts.** That cap was absolute and pre-committed.
