# Pre-registration — I12, selective long-horizon funding carry on Binance perps

**Locked: 2026-08-20, BEFORE any backtest of this family was run.**
**Author: research session "profitable I8".**
**Predecessor: `docs/PREREG-I11.md`, whose families A and B were both rejected at the IS gate (RESEARCH-LOG §21, §22).**

This is a NEW pre-registration, not an amendment to `PREREG-I11.md`.
PREREG-I11 §7b fixed a closed list of three families and stated that anything not on that list may not be tested in that session, and that a new idea requires a fresh pre-registration.
Family D below was not on that list, so it gets this document rather than being appended to the old one.
That rule is being followed literally, because a pre-registration that can absorb new families on demand provides no protection at all.

---

## 0. ID allocation

The strategy under test is **I12**.

`I11` is spent on the vol-targeted time-series momentum family (RESEARCH-LOG §21), which was rejected at the IS gate and therefore earns no registry row but has consumed the label.
Family B in §22 was run as a variant under the I11 pre-registration and did not take a separate ID.
Per `STRATEGY-REGISTRY.md`, IDs are permanent and never reused, so this work takes the next integer.

---

## 1. Motivation — the one thing in crypto that has never flipped sign

Across four sessions and six families, exactly one component has been positive in every cut ever measured: **the funding-carry leg.**

- I8 (§17): the funding leg was positive in all six IS/OOS × universe-width cuts tested. +7.83 / +4.75 / +5.68 bps in-sample, +8.35 / +2.59 / +3.85 bps out-of-sample. Its *price* leg is what flipped sign and killed it.
- I9 (§18): deleted the price leg entirely and isolated the carry. The funding leg measured **+8.93 bps out-of-sample**, and delta-neutrality genuinely worked, with the basis leg contributing only +0.88 bps. Real beat both null controls.

I9 nonetheless died, and the cause is arithmetic rather than statistical.
A cash-and-carry pair is four legs per round trip (spot in, perp in, spot out, perp out). At the house 8 bps/leg that is a fixed **16 bps** of friction per round trip, against a gross of +9.81 bps.
Breakeven is ~4.9 bps/leg, so the trade is positive at maker fees (+5.81 bps, t 7.88) and negative at taker (-6.19 bps, t -8.41).

**This is a cost-structure failure sitting on top of a signal that works.** That is a materially different situation from I7, I10 and I11, which failed on signal.

### The two levers, and why they are untested

The fixed cost per round trip does not grow with the size of the carry or with the length of the hold. Only two things can therefore close a 16 bps gap, and neither has been tried.

**Lever 1 — selectivity.** I9 entered any pair whose trailing mean funding cleared **0.5 bps**, the lowest threshold in its grid. That admits the marginal trade, where carry barely exceeds noise. Demanding a much higher entry threshold takes fewer, richer trades, where accumulated carry is large relative to a fixed 16 bps. This lever was never swept upward: I9's grid topped out where this one starts.

**Lever 2 — hold length, where I9's own gradient already points the way and then stops.**
Carry accumulates with time while the round-trip cost does not. I9's own sweep found exactly this shape: *"every MAXH=72h cell is negative, MAXH=240h is mixed, and MAXH=720h at threshold >=0.5bps is positive in 5 of 6 (L, threshold) cells tested."*
That is a monotone gradient in the mechanism's predicted direction. **And 720h was the longest hold tested.** Nobody has looked past 30 days.

Lever 2 is the stronger of the two, precisely because its direction is already established by an independent prior study rather than hypothesised here.

**Lever 3, minor — universe.** I9 ran 49 symbols. The wide archives fetched this session cover roughly 199 perps, so the number of candidate pairs at any given threshold is several times larger, which is what makes a high threshold feasible without the trade count collapsing.

**Mechanism claim under test.** The funding stream paid by crowded longs on Binance perps is large enough, on the richest pairs and over holds materially longer than 30 days, to clear a fixed four-leg taker friction of 16 bps and deliver a positive net return that is genuinely delta-neutral.

---

## 2. The honest objection to this idea, stated before testing

**Funding mean-reverts.** Selecting on high *trailing* funding does not guarantee high *forward* funding, and the gap between the two is precisely what killed the naive version of many carry trades.

There is direct evidence of this in I9's own numbers. It entered at trailing funding ≥0.5 bps per 8h settlement and held on average 308–560 hours, which is 38–70 settlements. Naively that should have accumulated far more than the +8.93 bps of funding actually measured. Realised forward funding was therefore well below the entry threshold, which is exactly the mean-reversion signature.

**This makes §5's P1 the decisive test, and it is a test the mechanism can fail outright.** If realised forward funding does not scale with the entry threshold, Lever 1 is dead on arrival regardless of what the net P&L table says, and any positive result would be coming from somewhere other than the claimed mechanism.

A second objection, recorded for completeness: the house cost model charges a flat 8 bps/leg, but Binance **spot** taker is 10 bps at VIP0 against 5 bps on USDⓈ-M futures. The uniform 8 bps is therefore optimistic on the two spot legs and pessimistic on the two perp legs. §3 keeps 8 bps for comparability with I9 and requires an explicit asymmetric-cost sensitivity row so this is visible rather than buried.

---

## 3. Strategy definition

Evaluated on the 8-hour funding cadence, as I9 was.

- **Universe.** Symbols with a perp, a spot listing, and funding history all present. Point-in-time liquid-N by the prior calendar year's median quote volume, per `i11_core.pit_universe()`. Symbols carrying a 1000x multiplier prefix on the perp leg must have that scaling applied to align against spot.
- **Entry.** For each symbol, compute trailing mean funding over the last `L` settlements strictly before the decision point. Enter a pair (long spot, short perp, equal notional) when that trailing mean is at or above threshold `T`. Rank candidates by trailing funding and hold at most `N` concurrent pairs, taking the richest first.
- **Exit.** Close when trailing mean funding falls below `T_exit`, or when the hold reaches `MAXH`, whichever comes first.
- **Costs.** 8 bps per leg, four legs per round trip, per the house crypto model. Real historical funding accrued per settlement on the short perp leg. No approximation.
- **Sizing.** Equal notional per pair, gross 1.0x, unlevered. No vol targeting: §21d established that trailing-window vol targeting does not control risk in crypto, and this book is delta-neutral by construction so it does not need it.

**Exit mix, declared up front: 100% carry-logic exit.** Funding-threshold exit or the `MAXH` cap. No stop-loss, no take-profit, no price-based exit of any kind. Same as I9, and against the owner's stated TP/SL/trailing-SL style.

---

## 4. Grid — IS ONLY

| parameter | values | count |
|---|---|---|
| `T` entry threshold (bps per 8h) | 0.5, 2, 5, 10 | 4 |
| `MAXH` max hold (hours) | 720, 2160, 4320 | 3 |
| `L` trailing window (settlements) | 21, 63 | 2 |
| `N` max concurrent pairs | 10, 25 | 2 |

**48 cells.** `T_exit` is fixed at `0` (funding turns negative) and is NOT swept, matching I9's exit rule so the comparison is clean.

`T = 0.5` and `MAXH = 720` are included deliberately as the **I9 replication cell**. If the harness is correct, that cell must reproduce I9's published IS behaviour within a small tolerance. This is a correctness check on the new code, not a candidate.

In-sample 2022-01-01 to 2024-12-31. Out-of-sample 2025-01-01 to 2026-07-31, capped at the funding archive's end.

Note `MAXH = 4320` is 180 days, which spans a large fraction of the 3-year in-sample. Cells at that hold will have few completed round trips and their per-trade statistics must be read with that in mind; the write-up must report completed-trade counts per cell, not only per-trade bps.

---

## 5. Falsifiable predictions — stated BEFORE the sweep runs

**P1 — forward funding must scale with the entry threshold. THE MECHANISM TEST.**
Measure realised funding actually collected per trade, bucketed by entry threshold `T`. It must increase monotonically in `T` across 0.5 → 2 → 5 → 10.
If realised forward funding is flat or non-monotone in `T`, then selecting on trailing funding does not select richer forward carry, Lever 1 is refuted, and any profitable cell is profitable for an unidentified reason and must NOT be advanced to OOS on that basis.
This is measured and reported **regardless of whether the P&L is positive.**

**P2 — net return must increase with hold length.**
Gross carry scales with time, the 16 bps round-trip cost does not. Mean net bps/trade must therefore rise from `MAXH` 720 → 2160 → 4320, extending the monotone gradient I9 already observed at 72 → 240 → 720.
If longer holds do not help, the friction-amortisation mechanism is contradicted in the same way it was contradicted for I10 and I11, and that is grounds for rejection rather than reinterpretation.

**P3 — the basis leg must stay small.**
The whole point of the structure is delta-neutrality. The basis (price) leg must remain small relative to the funding leg, as it did for I9 (+0.88 vs +8.93 bps).
If the basis leg becomes a large share of P&L, the book has acquired directional risk and is no longer the trade being described. Given §20's finding that OOS is bear-dominated, an unnoticed directional leg is a live risk, not a theoretical one.

**P4 — it must beat both null controls**, `null_random` (randomised entry timing, matched trade count) and `null_flip` (reversed direction), on the house protocol.

**P5 — the I9 replication cell must reproduce I9.**
The `T=0.5 / MAXH=720 / L=21` cell must land close to I9's published in-sample behaviour. A large divergence means the harness is wrong and every other number in the sweep is void.

---

## 6. Selection rule and the IS gate

Fixed in advance, applied in this order:

1. Verify **P5**. If the replication cell does not reproduce I9, STOP and fix the harness. No selection occurs on a harness that fails its own control.
2. Discard cells with fewer than 30 completed round trips in-sample, as too thin to measure.
3. Discard cells with IS `|t| < 2`, the house minimum for spending an OOS read.
4. Among survivors, take the highest IS net bps per trade.
5. Check that cell against **P1, P2, P3, P4**.

**If no cell survives, or the surviving cell fails P1 or P2, the verdict is REJECTED AT THE IS GATE and the OOS split is NOT READ.**

Note that per-trade t-statistics are used here, not portfolio-Sharpe t-statistics. This family generates discrete round trips, so the per-trade statistic is the natural one and is directly comparable to I9's published t and to the NSE arms. §21f showed these two statistics are not interchangeable; this family sits on the per-trade side of that divide, as I9 did.

---

## 7. If the IS gate is passed

The locked cell is run **exactly once** on OOS, with:

- both null controls;
- per-calendar-year decomposition, and per-regime on the equal-weight index per §20's recommended regime gate;
- the funding / basis / cost decomposition, as I8 and I9 both reported;
- **a fee-sensitivity table**, which is the single most decision-relevant output given I9's history: net at 8, 6, 4, and 2 bps/leg, plus an **asymmetric row at 10 bps on the two spot legs and 5 bps on the two perp legs**, which is the true Binance VIP0 taker structure;
- symbol concentration, with no single symbol permitted more than 15% of the edge;
- the unlevered CAGR, stated plainly against I9's 2.52% ceiling, because a positive per-trade edge that still cannot beat cash is a capital-efficiency failure and must be reported as one rather than as a win.

**Registration bar for I12 to count as beating the Ix field:** OOS positive net of taker costs, OOS per-trade t ≥ 3, positive in every calendar year, beats both nulls, survives the asymmetric fee row, and posts an unlevered CAGR above cash. Comparison against I6 is on CAGR and return-per-drawdown, never on raw t, per §21f.

---

## 8. What would make this fail, expected in advance

- **Most likely failure: P1.** Funding mean-reverts, high trailing funding does not deliver proportionally high forward funding, and raising the threshold buys fewer trades without buying richer ones. §2 gives the direct evidence from I9's own numbers that this effect is present and material.
- **Second most likely: trade count collapse.** At `T = 10` bps per 8h there may simply not be enough qualifying pairs, even across 199 symbols, to produce a measurable sample.
- **Third: the capital-efficiency ceiling reappears.** Even if net per-trade bps turn positive, an unlevered delta-neutral book with long holds may still return only low single digits annually. I9 died there at 2.52% with a *positive* gross edge. A positive result here must be checked against that ceiling before any celebration, and §7 requires it explicitly.
- If this family fails, the honest conclusion is that crypto perp carry is not harvestable at retail taker fees by any construction tested here, and the remaining path is maker execution, which is an execution-infrastructure question rather than a research question.
