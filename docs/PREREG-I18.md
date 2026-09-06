# Pre-registration - I18, I6 with its own entry gates relaxed: buying sample size back

**Locked: 2026-08-23, BEFORE any I18 code ran.**
**Author: research session "equity market re-entry", third attempt.**
**Predecessors: `docs/PREREG-I16.md` (both families rejected, RESEARCH-LOG §27), `docs/PREREG-I17.md` (rejected, §28).**

Everything below is fixed now. The OOS split is not touched until the IS gate in §6 is passed or failed.

---

## 0. ID allocation and the session's multiple-testing burden

Proposes **I18**. `STRATEGY-REGISTRY.md` is the only place an ID becomes real.
I16 and I17 are consumed labels holding no row.

**This is the third pre-registered attempt in a single research session, and that has to be priced in.**
This session has already tested 8 cells (I16 Family A), 24 cells (I16 Family B) and 6 cells (I17): **38 cells**, all rejected.
Adding a fourth family raises the probability that something clears by luck rather than by edge.
Two consequences, fixed here:

1. **The IS t bar is raised to 3.6**, above I17's 3.3 and well above I6's own 3.27. A Bonferroni-style adjustment across roughly 50 session cells at a nominal 0.05 would demand about t 3.5 on a two-sided per-trade test; 3.6 is that, rounded against me.
2. **If I18 is rejected, this line of attack stops for the session.** Continuing past a fourth rejection would be fishing, and the result would not be believable even if it passed. This is written down now so the decision is not made after seeing the numbers.

---

## 1. Motivation - the one untested implication of a three-times-confirmed lesson

RESEARCH-LOG cross-cutting lesson 29, established independently three times, states: **on this signal family, filters raise net bps per trade and do not raise the t-statistic, because they buy edge with sample size.**

- I4 (CHoCH + IFVG): +20.2 bps at t 3.61 IS against I6's +15.8 at t 4.04. Higher bps, lower t.
- I5 (three-condition): +23.2 at t 3.28. Higher bps, lower t.
- I17 arm A_0.4 (delivery veto): +17.74 at t 3.23 against I6's +12.82 at t 3.27. Higher bps, no t gain, on a genuinely null-beating filter.

Every one of those tests added a filter to I6 and watched t fail to improve.
**The reverse direction has never been run.**
If adding filters reliably costs t, then I6's own inherited entry gates may be costing t too.

**I6 hard-filters its event stream at ADX(14) >= 20 and break-bar volume ratio >= 1.5.**
Verified directly on `results/i6_events_all210_slip3.json.gz`: minimum ADX in the stream is 20.01, minimum `vr` is 1.50. Nothing below those thresholds exists in any I6 result anywhere in this repo.

Those two thresholds were selected in RESEARCH-LOG §10, on IS, during I2's original construction, for their effect on **net bps per trade**.
They have never been evaluated for their effect on **the t-statistic**, which is the only gate I6 now fails.

**Mechanism claim.** I6's ADX and volume gates discard marginal-but-positive signals. Each discarded signal has a smaller expected edge than the average retained one, so removing the gates lowers mean bps. But if the discarded signals' mean edge is still positive, and there are enough of them, the sample-size gain outweighs the mean loss and t rises. `t` is proportional to `mean / (sd / sqrt(n))`, so a gate that cuts n by 40% must raise the mean by about 29% merely to break even on t.

**This attempt makes the strategy SIMPLER, not more fitted.** Every other idea this session added a feature, a filter, or a weighting. This one removes two existing constraints. A relaxed-gate winner has fewer free parameters than I6, not more, which is the opposite of the overfitting risk that killed I16's Family B.

---

## 2. Why this is not re-optimising a selected parameter

The obvious objection is that ADX and `vr` are already-selected parameters and re-sweeping them is exactly the p-hacking this repo guards against.
Three reasons this is admissible, stated before the result is known:

1. **The sweep direction is pre-committed and one-sided.** Only values at or below I6's current thresholds are tested. No cell can tighten a gate. This cannot discover a new, more selective, better-looking configuration.
2. **The hypothesis is falsifiable and the repo has a strong prior against it.** Lesson 6 says filters that measure trend existence (ADX >= 20) and flip persistence HELP, and that was measured. If lesson 6 is right, relaxing ADX will hurt on every axis and I18 dies. If lesson 29 is right, it will help t. **The two established lessons make opposite predictions here, and that is precisely why the test is worth running.**
3. **The endpoint is fixed in advance**: the selected cell must beat I6 on OOS t, which is the only gate I6 fails. There is no other outcome that counts as success.

**Contamination that cannot be fixed and must be stated:** I6's OOS has been read many times in this repo's history, so I18's OOS read is not virgin ground. If I18 registers, this must appear in its registry row.

---

## 3. Strategy definition

Identical to I6 in every respect except the two entry gates:

- Signal: SMC s25 bullish CHoCH on 15m bars, market entry at the next 15m open, long only.
- Universe: point-in-time top-160 (`i6_costs.pit_ranks()`).
- Exit: next-day open (`o1`), rr 1.5, unchanged.
- Vehicle, costs, slippage: stock futures, `engine/costs.py::futures_rt`, `i6_costs.TIERS`, Rs1L house convention, post-2026-04-01 STT.
- Sizing: equal-notional, I6's convention.
- **Changed, and only this:** the ADX(14) threshold at the event bar, and the break-bar volume-ratio threshold.

Everything is re-run through the existing `smc_bt.build_events` / `simulate` path used by `i6_bt.py`. No new engine.

---

## 4. Grid - IS ONLY

| axis | values |
|---|---|
| ADX(14) minimum | **off**, 10, 15, **20 (I6's own, the reference)** |
| break-bar volume ratio minimum | **off (1.0)**, 1.25, **1.5 (I6's own, the reference)** |

**12 cells**, of which one (ADX 20 / vr 1.5) is I6 itself and serves as the harness check rather than a candidate.
**11 candidate cells.** No other parameter moves. The grid is deliberately a plain 2-D cross with no interactions beyond the product.

---

## 5. Falsifiable predictions - fixed before anything runs

- **P0 (harness).** The ADX 20 / vr 1.5 cell must reproduce I6's registered IS n=1,886, +12.8 bps, t 3.27, to within 0.1 bps and exact n. If not, stop; the re-run disagrees with the registered stream.
- **P1 (the mechanism, and the whole point).** Relaxing the gates must **raise n and lower mean net bps**. If relaxing raises BOTH n and mean bps, the original gates were actively harmful rather than merely n-costly, which contradicts §10's original selection and means something is wrong with one of the two measurements. Report it loudly rather than banking it.
- **P2 (the payoff).** At least one relaxed cell must achieve **IS t above I6's 3.27**. If no relaxed cell beats I6 on t, lesson 29 does not reverse, and the gates are earning their sample-size cost.
- **P3 (interior optimum, not a cliff).** t as a function of each threshold must be smooth and single-peaked, not a spike at one cell with neighbours far below. A lone spike is noise; §19 and §21 both died on exactly this pathology and it is the standard read here.
- **P4 (the discarded trades are positive).** The signals that I6's gates currently exclude, measured alone (ADX < 20 or vr < 1.5), must have a **positive** mean net bps on IS. If they are negative, relaxing cannot help and any positive cell is a mix artifact. This is the most direct test of the mechanism and must be reported before the grid is interpreted.

---

## 6. Selection rule and the IS gate

A cell is **eligible** only if, on IS, all hold. Constraints applied AT selection, per lesson 25.

1. IS per-trade t **>= 3.6** (raised for this session's multiple-testing burden, §0).
2. IS net bps **> 0** and n **> 1,886** (it must actually be a relaxation that gained sample).
3. Positive in **all three** IS years, 2022 included.
4. Positive after dropping the ten highest-contribution symbols.
5. Neighbouring cells in the grid must not be wildly worse (P3): both immediate neighbours on each axis must have IS t **>= 3.0**. This kills lone spikes at selection time rather than after.

**The IS gate is passed** if at least one cell is eligible AND P0 holds AND P4 holds.

**Selection among eligible cells:** highest IS t. Ties broken by the MORE relaxed cell (fewer effective constraints), then by higher n. Deliberately biased toward simplicity rather than toward the best-looking number.

**If no cell is eligible, the verdict is REJECTED AT THE IS GATE, the OOS split is NOT read, and per §0 this line of attack stops for the session.**

---

## 7. If the IS gate is passed

The selected cell runs **exactly once** on OOS. Mandatory reporting, in this order:

1. **OOS t against the t >= 3 house gate.** This is the entire purpose of the document.
2. OOS net bps, n, PF.
3. Per-year, all five years. **2022 is the known fragility** (I6 reads +0.5) and is the most likely failure.
4. Per-regime BULL/BEAR/FLAT.
5. Drop-top-10.
6. Both null controls, direction-flipped and randomised-entry, per the `i7_core.py` pattern.
7. Rs50L capital curve: CAGR, maxDD, return / |maxDD| against I6's registered **7.95**. A cell that raises t while lowering return per drawdown has not improved anything tradeable.
8. Exit mix. Unchanged from I6, approximately 100% time exits. **I18 does not address the owner's TP/SL/trailing-SL preference and does not claim to.**
9. Break-even slippage per side, and the concurrency profile at Rs50L (a relaxed gate means more simultaneous positions, which may breach the k=6 sweet spot from `VEHICLE-DECISION.md` §2; if median concurrency rises materially, the realistic Rs50L return must be re-read at 1 lot per name).

**Registration bar unchanged:** OOS t >= 3, all five years positive, drop-top-10 positive, beats both nulls, on the PIT universe at measured slippage.

---

## 8. Honest objections, stated before testing

1. **Lesson 6 predicts this fails.** ADX >= 20 was found to help because it measures trend existence. If that is the dominant effect, relaxing it degrades everything and I18 dies quickly. I consider this roughly as likely as the mechanism working.
2. **More trades means more concurrency and more real-world slippage.** The backtest prices slippage per trade from a static tier table; it does not model the market impact of running a materially larger book. A relaxed I18 could look better in the sim and be worse in practice. §7 item 9 is the partial check; it is not a full answer.
3. **Third attempt in one session.** §0 raises the bar and caps the attempts. Even so, a cell that passes at t 3.6 IS should be treated as a candidate for further scrutiny, not as a discovery.
4. **A relaxed gate may just re-admit the 2022 trades that make I6's 2022 marginal.** Condition 3 catches it.

## 9. What failure looks like, expected in advance

- P4 fails: the excluded signals have negative mean edge, the gates are doing real work, lesson 6 beats lesson 29, and I18 dies at the first diagnostic. **Most likely single outcome.**
- P2 fails: relaxing raises n but the mean falls faster than sqrt(n) rises, so t never beats 3.27, confirming the gates are correctly priced.
- A cell clears IS at t 3.6+ and then lands OOS between 2.5 and 3.0, changing nothing and spending a read.

---

## 10. OUTCOME (recorded 2026-08-23, after execution)

**IS GATE PASSED. OOS read SPENT. FAILS the registration bar on OOS t.**
`I18` earns an ID and a `DEAD` row in `STRATEGY-REGISTRY.md`, unlike I16 and I17 which never reached an OOS read.
Full numbers: RESEARCH-LOG §29.

| prediction | outcome |
|---|---|
| P0 harness | **PASS** - the ADX20/vr1.5 cell reproduces I6 exactly: n=1,886, +12.83 bps, t 3.27. |
| P1 relax raises n, lowers mean | **PASS**, with one flagged exception: at vr=1.5, ADX 20 to 15 raised both n and mean by +0.08 bps. Inside noise, does not recur at other vr levels. |
| P2 some relaxed cell beats IS t 3.27 | **PASS, emphatically** - all 11 relaxed cells beat it. I6's own cell is the global minimum of t in its own grid. |
| P3 smooth, not a spike | **PASS** on the operational test (neighbours 3.82 and 3.75). Flagged: the header said "interior optimum" while the max sits at a grid corner; the body test is what was applied. |
| P4 excluded signals positive | **PASS** - n=2,660 at +5.48 bps, t 2.14. §9 called a negative P4 the most likely outcome; it was wrong. |

**Selected cell:** ADX gate OFF, vr >= 1.5, by the pre-registered highest-IS-t tie-break. IS n=2,446, +12.54 bps, t 3.76.

**OOS result: n=1,073, +12.96 bps, t 2.79.** Four of five registration conditions pass (all years positive, drop-top-10 +4.39, beats both nulls by -68.68 and -16.71, PIT universe at measured slippage). **OOS t 2.79 against the t >= 3 bar is the single failure.**

**§7 item 6 did its job.** It required leading with return per drawdown rather than t, and that is exactly where the result splits: on I6's equal-notional convention I18 is **worse** (7.77 against 7.95) while raising t. On the realistic Rs50L k=6 config it is better (+17.0% against +14.8%). Without that instruction the report would have led with the friendlier number.

**§9's most likely predicted failure did not occur** (P4 was positive, decisively). The failure that did occur was §9's second: n rose 27%, mean fell 11%, and t moved only 2.75 to 2.79. The exchange rate between sample size and per-trade edge on this signal is almost exactly flat.

**§0's cap is now binding.** It committed, before any result was seen, that a rejection here ends this line of attack for the session. I18 reached an OOS read and failed the bar, so the cap applies. Further admission-threshold tuning on this signal is refuted from both directions (I17 added a filter, I18 removed one, both fail the same gate) and should not be attempted again.
