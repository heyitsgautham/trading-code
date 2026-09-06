# Pre-registration - I17, I6's signal with a participation overlay: delivery-percentage and relative-volume conditioning

**Locked: 2026-08-23, BEFORE any I17 code ran.**
**Author: research session "equity market re-entry", second attempt.**
**Predecessor: `docs/PREREG-I16.md` (both families rejected at the IS gate, RESEARCH-LOG §27).**

Everything below is fixed now: the mechanism claim, the definition, the grid, the falsifiable predictions, the selection rule, and the gate.
The OOS split is not touched until the IS gate in §6 is passed or failed.

---

## 0. ID allocation

Proposes **I17**, does not allocate it. `STRATEGY-REGISTRY.md` is the only place an ID becomes real.
I16 is a consumed label holding no row (RESEARCH-LOG §27). I14 and I15 are allocated by pre-registration but never run.

**This needs its own ID rather than being an I6 variant**, per the registry's rule that a changed sizing or admission mechanism is a new strategy.
The signal, vehicle, horizon and exit are I6's exactly; the position weighting is not.

---

## 1. Motivation - attack the one gate I6 misses, using the one clean signal I16 found

I6 under the Budget 2026 STT schedule is **OOS +14.6 bps, t 2.75, n=846**, positive in all five years, positive after drop-top-10, on the PIT-160 universe at the measured tiered slippage.
It passes every house gate except **OOS t >= 3**, which it misses by 0.25.

This is a small gap and it does not need a new strategy.
At n=846 with I6's observed per-trade dispersion, moving the per-trade mean from +14.6 to about **+16.5 bps** carries t past 3.0.
That is a roughly 13% improvement in edge, not a doubling.

RESEARCH-LOG §27a produced exactly one clean, large, previously-unused cross-sectional reading in this repo:

| same-day delivery quintile (1=low, 5=high) | overnight net bps | t | n |
|---|---:|---:|---:|
| 1 | **-5.22** | -7.24 | 17,961 |
| 2 | -8.46 | -13.36 | 19,002 |
| 3 | -10.27 | -17.68 | 18,895 |
| 4 | -11.06 | -20.67 | 18,722 |
| 5 | **-12.41** | -22.56 | 18,793 |

Monotone across five buckets, 7.2 bps of spread, t from -7.2 to -22.6, on roughly 94,000 name-nights.
**High delivery percentage predicts worse overnight returns.**
Every bucket is negative, which is why §27a concluded it cannot be a standalone selector.
But I6 is not a blanket book, and the question of whether this gradient survives ON TOP of I6's selection is untested and is the entire content of this document.

RESEARCH-LOG §27a also found that **relative volume** (arm B4) was the only selector in a 24-cell grid whose overnight edge survived drop-top-10 (+0.18 on a +5.02 bps arm at t 3.52).
It failed the every-year gate on IS 2022 at -2.18 bps and so is not registrable on its own, but as a second conditioning axis it has independent support.

**Mechanism claim.** I6 selects the right symbol-days. Within that selected set, the overnight payoff is not uniform: name-days where the session's volume was dominated by genuine delivery-taking participation give back more overnight than name-days dominated by churn. Conditioning I6's position sizes on that axis raises the book's per-trade edge without discarding trades.

---

## 2. Why weighting, not filtering

This repo has tested confluence filters on this exact signal repeatedly and the result is consistent and unfavourable.
RESEARCH-LOG §14 B: I4 and I5 both raise net bps per trade over I2/I6 and both LOWER the t-statistic, because each cuts n by 50-70%.
Filtering trades the exact quantity I17 is trying to buy.

A weighting overlay keeps every one of I6's trades and redistributes notional across them.
If the conditioner carries information, mean edge rises while n is preserved, and t rises on both counts.
If the conditioner carries nothing, the weighted book converges to I6 and the result is null rather than noisy.

**A veto arm is included anyway** (arm A), because the prediction "filtering lowers t" should itself be tested rather than assumed, and because a veto is operationally simpler if it happens to win.

---

## 3. Strategy definition

**Base trade stream, fixed and not re-derived:** I6's registered trades, `backtest/results/i6_pit160_trades_stt2026.json.gz`, arm `baseline`. n=1,886 IS / 846 OOS. Signal, entry, exit, universe, vehicle, costs and slippage are I6's throughout and are not touched.

**Conditioners, computed from `backtest/data/eq_panel.parquet`, all strictly point-in-time at the entry decision:**

- `D` = the symbol's delivery percentage for the session **before** the entry date, expressed as its **same-day cross-sectional percentile** across that date's eligible PIT-160 universe. Lagged one session because `DELIV_PER` for day X is published after X closes. The cross-sectional form is used rather than the trailing-60 own-symbol form because §27 established the latter is 45% NaN from ticker renames.
- `V` = relative volume, cumulative 09:15 to 15:15 volume on the entry date divided by the symbol's trailing 20-session median of the same measure, expressed as a same-day cross-sectional percentile. Known at 15:15; I6 entries are between 10:00 and 14:30, so **`V` must be computed to the entry bar, not to 15:15**, or it is look-ahead. Use `vol_1115` when the entry is at or before 11:15, `vol_1215` when at or before 12:15, and otherwise treat `V` as unavailable and fall back to weight 1.0 for that trade. The count of fallbacks must be reported.

**Arms:**

| arm | construction |
|---|---|
| **A - veto** | Drop trades whose `D` is in the top `q` of the cross-section. `q` in {0.2, 0.4}. Surviving trades equal-notional. |
| **B - delivery tilt** | Every trade kept. Weight `w = 1 + k * (0.5 - D) * 2`, so `D=0` gets `1+k` and `D=1` gets `1-k`. `k` in {0.3, 0.6}. |
| **C - two-axis tilt** | Every trade kept. `w = 1 + k * [(0.5 - D) + (V - 0.5)] `, favouring low delivery and high relative volume. `k` in {0.3, 0.6}. |
| **N - null overlay** | Every trade kept, weights drawn by a seeded permutation of arm B's weight vector across trades. Not eligible for selection. Establishes what a same-dispersion, zero-information weighting produces. |

**Weight normalisation, fixed now:** within each calendar day, weights are rescaled to sum to the number of trades that day, so daily gross book notional is identical to I6's and no arm can win by quietly levering up. Any weight is floored at 0.1 and capped at 2.0 before normalisation.

**Reporting unit:** notional-weighted mean net bps per trade, which for I6 itself (all weights 1.0) must reproduce +12.8 IS / +14.6 OOS exactly. This is a mandatory harness check, listed as P0.

---

## 4. Grid - IS ONLY

Ten cells: A x {0.2, 0.4}, B x {0.3, 0.6}, C x {0.3, 0.6}, N x {0.3, 0.6}, plus I6 unweighted as the reference, plus one diagnostic (below).
Two of those ten (the N cells) are controls and cannot be selected.
**Eight selectable cells**, deliberately small so the multiple-testing surface stays narrow.

**Diagnostic, not a cell:** I6's IS trades bucketed into delivery quintiles, reporting net bps per quintile. This says directly whether the §27a gradient survives inside I6's selection. It is reported before the arms are interpreted, because if the gradient is absent here the arms cannot work and any positive cell is noise.

---

## 5. Falsifiable predictions - fixed before anything runs

- **P0 (harness).** Arm B at `k=0` and arm A at `q=0` must reproduce I6's registered IS +12.8 / t 3.27 to within 0.1 bps. If not, stop.
- **P1 (the mechanism).** Inside I6's IS trades, the delivery gradient must have the same SIGN as §27a's: low-delivery quintiles must out-earn high-delivery quintiles. A flat or inverted gradient falsifies the mechanism claim outright, and no arm may be selected regardless of its t-statistic.
- **P2 (tilt beats veto).** Per §2, arm B or C must achieve a higher IS t than the best arm A cell. If vetoing beats tilting, the stated reason for preferring weights over filters is wrong, and that must be recorded as a refutation even if a veto cell wins.
- **P3 (dose-response).** The stronger tilt `k=0.6` must move the result further from I6 in the SAME direction as `k=0.3`. A sign flip between the two k values means the surface is noise, not signal.
- **P4 (beats the null overlay).** The best real arm must beat both N cells by at least 1.5 bps. A weighting scheme that does no better than a random permutation of the same weights carries no information.

---

## 6. Selection rule and the IS gate

A cell is **eligible** only if, on IS, all of the following hold. Constraints are applied AT selection, per cross-cutting lesson 25.

1. Weighted net bps per trade **strictly greater than I6's own IS +12.8**.
2. IS per-trade t **>= 3.3**, a bar set above I6's own 3.27 so a cell cannot qualify by merely reproducing it.
3. Positive in **all three** IS years, including 2022, which is I6's weakest at +0.5.
4. Positive after dropping the ten highest-contribution symbols.
5. Beats both N control cells by >= 1.5 bps.

**The IS gate is passed** if at least one cell is eligible AND P0 holds AND P1 holds AND P4 holds.
P2 and P3 are recorded as mechanism evidence; a P3 failure disqualifies the arm family it occurs in, since a sign flip across `k` means that family's surface is noise.

**Selection among eligible cells:** highest IS t. Ties broken by higher net bps, then by the SIMPLER arm (A before B before C), because a simpler overlay has fewer ways to be an artifact.

**If no cell is eligible, the verdict is REJECTED AT THE IS GATE and the OOS split is NOT read.**

---

## 7. If the IS gate is passed

The single selected cell is run **exactly once** on OOS, nothing free to move. Mandatory reporting:

1. OOS weighted net bps, t, n, PF - **against the t >= 3 house gate, which is the entire point of this document**.
2. Per-year, all five years.
3. Per-regime, BULL/BEAR/FLAT.
4. Drop-top-10.
5. Both N control cells on OOS.
6. Rs50L capital curve: CAGR, maxDD, return / |maxDD|, against I6's registered **7.95** on the same methodology. A cell that raises t but lowers return per unit of drawdown has not improved anything tradeable and must be reported as such.
7. Exit mix, stated plainly. Unchanged from I6: approximately 100% time exits. **I17 does not fix the mismatch with the owner's TP/SL/trailing-SL style and does not claim to.**
8. Break-even slippage per side.
9. Count of trades that fell back to weight 1.0 for missing `V`.

**Registration bar unchanged:** OOS t >= 3, all five years positive, drop-top-10 positive, on the PIT universe at measured slippage. A cell passing the IS gate but missing this bar gets a `DEAD` row with honest numbers.

---

## 8. The honest objections, stated before testing

1. **I6's OOS has been read many times across this repo's history.** I17 is built on I6's signal, so its OOS is not virgin ground in the way a genuinely new signal's would be. This is a real and unfixable contamination and it must be stated in the registry row if I17 registers. The mitigating fact is that the overlay's conditioners were measured on the blanket universe in §27a, not on I6's trades, and their interaction with I6's selection is untested.
2. **A 0.25 t-stat gap is exactly the size of thing that noise closes.** If a cell lands at t 3.1 OOS, the honest reading is "I6 with a plausible overlay, still around the bar", not "gate cleared". §7's requirement to lead with return per drawdown rather than t exists to keep that in view.
3. **Delivery percentage may be collinear with liquidity rank**, in which case arm B is a covert universe-width tilt rather than a participation signal. The diagnostic in §4 plus a reported correlation between `D` and `pit_rank` will show this.
4. **The 2022 condition is the likely killer.** I6's 2022 is +0.5 bps. Any overlay that reweights toward or away from 2022's trades can flip that year, and condition 3 will catch it.
5. **This is a modest, incremental idea, and that is deliberate.** After I16's two rejections and seven crypto arms, the highest-value remaining move is to close a 0.25 gap on a strategy that already passes four of five gates, not to search for a new mechanism.

## 9. What failure looks like, expected in advance

- P1 fails: the delivery gradient is a property of the blanket universe and vanishes inside I6's selected symbol-days, because I6 already selects on something correlated with it. **This is the single most likely outcome.**
- The tilt works directionally but is too small: cells land at IS t 3.0-3.2, below the 3.3 bar, and the gate correctly refuses them.
- A cell passes IS and lands at OOS t between 2.5 and 3.0, leaving I6's situation unchanged and costing an OOS read.

---

## 10. OUTCOME (recorded 2026-08-23, after execution)

**REJECTED AT THE IS GATE. The OOS split was never read.**
`I17` is a consumed label holding no row in `STRATEGY-REGISTRY.md`.
Full numbers: RESEARCH-LOG §28. Results: `backtest/results/i17_overlay_is.{json,md}`.

| prediction | outcome |
|---|---|
| P0 harness | **PASS** - arm B at k=0 and arm A at q=0 both reproduce I6's IS +12.82 / t 3.27 exactly. |
| P1 mechanism sign | **PASS as written, but the test was too weak.** Q1 (9.92) beats Q5 (1.62), yet the gradient is hump-shaped, not monotone: Q3 pays best at +17.53. §5's endpoint formulation could not distinguish the two. |
| P2 tilt beats veto | **PASS on t, REVERSED on substance.** Tilt wins on t-stat (3.44 vs 3.32) purely because it keeps n. The veto carries the information (beats null by 4.1 bps); the tilt carries none (0.155). |
| P3 dose-response | **PASS** for all three arm families - k=0.6 moves further than k=0.3 in the same direction. |
| P4 beats null overlay | **FAIL, and this is the decisive result.** Best tilt C_0.6 beats N_0.6 by 0.155 bps against a 1.5 bar. B_0.3 is worse than its own null. |

**Two cells missed on one condition each and were NOT rescued:**

- **A_0.2** passes conditions 1-4 and fails condition 5 by **0.047 bps** (null margin 1.453 against 1.500).
- **A_0.4** passes conditions 1, 3, 4, 5 and fails condition 2 by **0.07** (t 3.23 against 3.30).

Both thresholds were fixed in §5 and §6 before any code ran, the t bar deliberately set above I6's own 3.27.
Moving either now is the post-hoc rule editing this document exists to prevent.

**§9 predicted the shape of this failure and got it half right.**
§9's most-likely outcome was that the delivery gradient vanishes inside I6's selection. It does not vanish; it survives at the top quintile and flattens elsewhere.
§9's second outcome, cells landing just under the bar, is what actually happened, twice, on the two veto cells.
The failure mode §9 did NOT anticipate is the one that decided it: that the tilt arms would be indistinguishable from randomly permuted weights.

**What is worth carrying forward.**
Dropping the top 40% of I6's trades by delivery percentage is a real, null-beating improvement in per-trade edge (+12.82 to +17.74 bps IS, drop-top-10 from 4.25 to 6.19).
It fails here because it costs 35% of the sample and t does not move.
It is not a route to the t >= 3 gate, and it should not be re-tried as one.

**Two authoring defects in this document, recorded not patched.**

1. **§4 says "eight selectable cells"; §3's arms table defines six** (A x2, B x2, C x2). The six literal combinations were run. The count was wrong when locked.
2. **§5's P1 was specified as an endpoint comparison** (Q1 versus Q5) rather than as monotonicity across all buckets, so it could not distinguish a monotone gradient from the hump-shaped one actually present. A stronger P1 would have flagged the mechanism as only partly surviving, before the arms were interpreted.

Both are left in place. Editing a locked pre-registration after seeing its results is the failure mode the document exists to prevent, and the defects are more useful on the record than corrected out of it.

**A measurement limit worth carrying forward:** `V` was uncomputable without look-ahead on **860 of 1,886 IS trades** (46%), because I6 entries run to 14:30 while the panel's pre-entry volume checkpoints stop at 12:15. Arm C was therefore arm B on about half its sample. A future two-axis overlay needs a relative-volume definition evaluable at an arbitrary entry bar.
