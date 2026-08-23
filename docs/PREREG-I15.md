# Pre-registration - I15, crypto futures term-structure carry, futures-only

**Locked: 2026-08-23, BEFORE any backtest of this family was run.**
**Author: research session "I15 futures-only carry".**
**Predecessors: `docs/PREREG-I12.md` (I12 registered, DEAD for capital, RESEARCH-LOG §23), `docs/PREREG-I13.md` (rejected at the IS gate, RESEARCH-LOG §24), `docs/PREREG-I14.md` (short-premium NIFTY structures, locked but not yet run as of this writing).**
I9 has no pre-registration document of its own; it predates the pre-registration convention and is recorded directly in RESEARCH-LOG §18.

This is a NEW pre-registration, not an amendment to any of the above.
Everything below - the mechanism claim, the strategy definition, the grid, the falsifiable predictions, and the selection rule - is fixed now, before any I15 code runs.
The OOS split is not to be touched until the IS gate in §7 is passed or failed.

---

## 0. ID allocation

This document proposes **I15** as the next integer, but does not allocate it.
Per `STRATEGY-REGISTRY.md`'s ID-convention section: *"This file is the only place an ID is allocated. Nothing is an `Ix` until it has a row in the table below."*
The row for I15 - whether the outcome is a registered candidate or a `DEAD` entry - is to be added to `STRATEGY-REGISTRY.md` only on completion of this pre-registration's protocol: an IS-gate rejection (§7, no OOS spent) or a spent OOS read (§8), never before either has happened.

For the record, the state of nearby IDs as of this writing:

- `I10`, `I11`, `I13` are consumed labels holding no registry row - each was rejected at its IS gate with the OOS read unspent (RESEARCH-LOG §19, §21, §24).
- `I12` is registered, `DEAD for capital, mechanism validated OOS` (RESEARCH-LOG §23).
- `I14` was allocated in `docs/PREREG-I14.md` (short-premium NIFTY structures) but, as of this writing, has no corresponding RESEARCH-LOG section - it has not yet been run, so it is neither consumed nor registered.
- `STRATEGY-REGISTRY.md`'s own "Next free ID: I13" pointer is stale relative to this trail (I13 and I14 already have locked pre-registrations) and needs correcting to I15 whenever this document's row is finally written, not now.

IDs are permanent and never reused, per the same section, so this work takes the next integer regardless of I14's unresolved status.

---

## 1. Motivation - the same mechanism as I9/I12, a cheaper instrument to hold it in

I9 (RESEARCH-LOG §18) proved the cash-and-carry mechanism is real: delta-neutral, beats both null controls, funding leg alone measured +8.93 bps OOS.
It died on arithmetic, not signal: a spot-vs-perp structure is four legs per round trip (spot in, perp in, spot out, perp out), and the house's own numbers put real Binance VIP0 spot fees at 10.0 bp maker/taker (7.5 bp with the BNB discount) against USDⓈ-M perp fees of 2.0 bp maker (1.8 bp with BNB) and 5.0 bp taker.
The spot leg is the expensive leg in that structure, and it is unavoidable as long as one side of the pair is spot.

I12 (RESEARCH-LOG §23) kept the same spot-vs-perp structure and instead pulled the hold-length and selectivity levers.
It worked: OOS +18.41 bps/trade, PF 2.931, maxDD -0.543%, positive in every OOS year and every regime, beating both nulls.
It still failed the registration bar on two independent grounds - overlap-adjusted t 1.328 against a t≥2/3 bar, and an unlevered CAGR of 2.07%, a capital-efficiency kill rather than a signal kill (RESEARCH-LOG §23f, §23g).

**I15 attacks the instrument instead of the hold length.** Replace the spot leg with a second futures leg - a Binance USDⓈ-M quarterly delivery contract on the same underlying - and hold both legs, quarterly and perpetual, in the same USDⓈ-M margin account.
At maker rates with the BNB discount, a spot-vs-perp round trip costs (2×7.5 + 2×1.8)/2 = **9.3 bp per unit of gross notional**, the same `/2` convention `i9_basis_bt.py` and `i12_carry_bt.py` already use to express cost per unit of a two-leg delta-neutral gross book (RESEARCH-LOG's `i12_carry_bt.py:296` note, restated in `prompts/I15-plan.md` §2.3).
A futures-only round trip costs (4×1.8)/2 = **3.6 bp per unit of gross notional** - 2.6x cheaper, for the same delta-neutrality, plus a mechanical anchor I9/I12 never had: **a hard contractual expiry**, at which the quarterly contract cash-settles against the index and the basis is arithmetically forced to zero.
I9/I12's "convergence" was a soft signal (funding turning negative, or a hold-length cap); I15's is a settlement date.

**A caution that must be stated up front, not discovered later.** The 2.6x figure above is a maker-plus-BNB comparison, and the entire structural cost advantage lives there.
At real VIP0 taker rates (10 bp spot / 5 bp perp, no BNB), the comparison narrows to 15.0 bp (spot-vs-perp) versus **10.0 bp** (futures-only, assuming the quarterly delivery contract shares the perp's USDⓈ-M taker schedule - flagged as an assumption in §4 and §9) - a 1.5x advantage, not 2.6x.
And at the house's own flat 8 bp/leg convention, used throughout §5 onward for comparability with I9/I12, the advantage **disappears entirely**: 4 legs × 8 bp / 2 = 16 bp/unit gross for both structures, because that convention is deliberately instrument-blind.
The house-convention row in every table below will therefore show I15 and I9/I12 facing identical friction. That is expected and is not a bug in the comparison - it is exactly why the maker+BNB and real-taker rows in §4 exist as separate, mandatory reporting lines rather than being folded into one number.

**Mechanism claim under test.** The annualized basis between a Binance USDⓈ-M quarterly delivery contract and the perpetual on the same underlying is priced away from zero - richer in contango-dominant (typically bullish) regimes, flat to inverted in bearish ones - and a delta-neutral book that shorts the richer leg and longs the cheaper leg captures this premium, net of real historical funding accrued on the perp leg for the whole hold and net of a genuinely lower four-leg futures-only friction, converging mechanically to zero basis at the quarterly's cash settlement.

---

## 2. Prior art - what this extends, and what actually differs

| | I9 (§18) | I12 (§23) | I15 (this doc) |
|---|---|---|---|
| legs | long spot, short perp | long spot, short perp | long/short quarterly, long/short perp (both futures) |
| carry source | perp funding + small basis | perp funding, selected for size | **quarterly term premium** (basis to a dated contract), plus perp funding for the whole hold |
| convergence anchor | none (funding-flip or 720h cap) | none (funding-flip or hold cap up to 4320h) | **contractual expiry** - basis is arithmetically forced to zero |
| round-trip friction, maker+BNB | 9.3 bp/unit gross | 9.3 bp/unit gross | **3.6 bp/unit gross** |
| round-trip friction, house 8bp/leg | 16 bp/unit gross | 16 bp/unit gross | 16 bp/unit gross (identical - see §1 caution) |
| OOS result | -6.19 bps, t -8.41. DEAD for capital. | +18.41 bps, PF 2.931, maxDD -0.543%, adj t 1.328, CAGR 2.07%. DEAD for capital, mechanism validated. | untested |

I15 differs from both predecessors on **two independent axes at once**, and both must be true for the "new strategy" framing to be honest rather than a relabeled re-run:

1. **Instrument structure.** Futures-only, no spot leg - a genuine cost-structure change (§1), not a re-parameterization of I9/I12's grid.
2. **Carry source.** The quarterly term premium is a different economic driver from perp funding, even though the perp leg held here still accrues real funding for the duration (§4) exactly as I9/I12's perp legs did. §6's P2 makes this a falsifiable claim: if the realized P&L turns out to be funding-carry with the basis/convergence component negligible or negative, I15 has not demonstrated anything beyond I12's already-registered (and capital-dead) mechanism, and that must be stated plainly in the write-up rather than presented as a new result.

---

## 3. The honest objections, stated before testing

**Objection 1 - the trade is regime-dependent by construction, and OOS is the wrong regime.** Quarterly basis is rich in contango-dominant bull markets and compresses to flat or inverted in bear markets. RESEARCH-LOG §20 establishes that OOS 2025-26 is bear-dominated (EW regime share 51.9% BEAR against 33.7% IS, per the §20 regime study). A weak or negative OOS read is therefore the *expected* outcome of this family, not evidence of a broken split, and per house convention the holdout is never redrawn regardless of what it shows (§8).

**Objection 2 - the sample is structurally thin.** Binance lists a new BTCUSDT/ETHUSDT quarterly roughly every three months. Two symbols and four contract-cycles a year means the number of independent quarterly-settlement events available in the entire 2022-2024 IS window is small - well under the 30-trade minimum I12 and I13 both used as their discard floor. This tension is not resolved by lowering the bar (§7 keeps the house n≥30 convention); it is named here and again in §9 as a live risk that a family built on 3-4 events a year does not share with I11-I14's daily or hourly signals, and "REJECTED AT THE IS GATE for insufficient trade count" is an entirely plausible, legitimate outcome for this family specifically.

**Objection 3 - settlement and roll mechanics carry risk this repo has not modeled before.** Every prior crypto carry family (I8, I9, I12) traded instruments with no expiry. I15's quarterly leg has a hard settlement date, a documented Binance settlement procedure, and a liquidity taper into the final days before expiry that a simple `ann_basis` formula does not capture. A `ROLL=on` cell that chains into the next quarter adds a second, distinct risk: the roll itself is a transaction, priced at whatever the new contract's basis happens to be at roll time, not at the basis that triggered the original entry.

**Objection 4 - the two legs are not neutral intraday, only at expiry.** "Delta-neutral" describes the position at entry and its guaranteed convergence at settlement; it does not describe the path between those two points. A funding shock on the perp leg, a liquidation cascade, or quarterly-specific illiquidity can make the two legs gap apart intraday even while both are mechanically guaranteed to meet at expiry, producing real mark-to-market drawdown and margin calls a static basis calculation does not show.

**Objection 5 - this repo has no maker-fill or adverse-selection model, at all.** The maker+BNB cost row in §4 is the cheapest row in every table this document produces, and it is also the least validated: it assumes 100% fill at the quoted maker price with zero adverse selection. That assumption has never been tested against real order-book data in this repo. It is reported because the house convention (I12 §2) requires it be visible, not because it is believed.

**Objection 6 - the effect is one of the most closely watched trades on the exchange.** Quarterly-perp basis capture is a textbook crypto cash-and-carry variant and is run by every sophisticated market maker on Binance. If an edge survives IS testing at all, the honest prior is that it is thin, as I13 warned for liquidation-reversal (§13 §2) and as I9 already demonstrated for the perp-vs-spot version of this same family.

---

## 4. Strategy definition

**Vehicle.** Binance USDⓈ-M quarterly delivery futures paired against the Binance USDⓈ-M perpetual on the same underlying, both legs in the same margin account. **Futures-only. No spot leg**, which is the entire point of §1.

**Universe.** BTCUSDT and ETHUSDT first - the only two symbols with deep, continuous quarterly-contract history on Binance USDⓈ-M. Quarterly kline availability confirmed this session: `data.binance.vision/data/futures/um/monthly/klines/BTCUSDT_240329/1h/BTCUSDT_240329-1h-2024-01.zip` and the ETHUSDT_240329 equivalent both return HTTP 200 for 2024-01. Expansion to any further symbol requires that symbol to independently show ≥2 years of continuous quarterly contract data, checked and documented before it is added - never assumed. Universe width is not a swept selection dimension (§5): both symbols are run in every cell and reported per-symbol and pooled, the same treatment I11 gave its universe-width robustness checks.

**Data required, and its state.** Perp klines (`backtest/data/crypto_perp_1h/`, on disk, 2022-01-01 to 2026-08-19) and real funding (`backtest/data/crypto_funding_wide/`, on disk, 8h grid, through 2026-07-31) already exist. Quarterly contract klines do **not** yet exist on disk and must be fetched from `data.binance.vision/data/futures/um/monthly/klines/<SYMBOL>_<EXPIRY>/...` before any backtest runs; availability is confirmed (above) but the archive itself is not yet built.

**Signal.** `ann_basis = (F_quarterly / P_perp - 1) * 365 / days_to_expiry`, computed from closes at the decision bar only - both `F_quarterly` and `P_perp` observed strictly at or before the decision point, no lookahead.

**Legs and direction - both tested, per house Hard Rule 5.**
- `long-basis` (contango): when `ann_basis >= +T`, **short** the quarterly (the richer leg), **long** the perp (the cheaper leg). Dollar-neutral, equal notional.
- `short-basis` (backwardation): when `ann_basis <= -T`, **long** the quarterly (the cheaper leg), **short** the perp (the richer leg). Dollar-neutral, equal notional.

**Exit, whichever comes first:**
- **hold to quarterly settlement** - the position closes by contractual cash settlement, `ann_basis` forced to zero by construction;
- **basis-collapse exit** - close early if `ann_basis` reverts to within `[-T_exit, +T_exit]` before expiry, locking in the bulk of the convergence without sitting through the contract's thinnest final days;
- **roll** (`ROLL=on` cells only) - at a fixed days-before-expiry cutoff, close the expiring quarterly leg and open the next quarter's contract if its own `ann_basis` against the perp still clears `T`, chaining the position; `ROLL=off` cells close flat at expiry and do not re-enter.

**Funding.** The perp leg accrues real historical 8h-settlement funding for every settlement across the entire hold, from `crypto_funding_wide/`, sign per side (a short perp receives positive funding, a long perp pays it). This is reported as its own decomposition line - funding / basis-convergence / cost - exactly as I8, I9, and I12 all reported it, and it is treated as a first-order P&L term, never a flat approximation.

**Sizing.** Equal notional per pair, gross 1.0x, unlevered. At most 2 concurrent pairs (BTC and ETH may each hold one open position at a time; the universe itself caps concurrency, so no `N`-style parameter is needed or swept).

**Costs - three rows, all three reported for every result, none substituted for another:**
1. **House 8 bp/leg** flat convention, for comparability with I9/I12. Per §1, this row shows **no** structural advantage for the futures-only design - 16 bp/unit gross either way - and must not be read as evidence either for or against the §1 cost claim.
2. **Maker+BNB, 1.8 bp/leg.** The cheapest row and the one carrying §3 Objection 5's caveat verbatim: this assumes 100% fill at quote and zero adverse selection, which is unvalidated anywhere in this repo.
3. **Real-taker, 5 bp/leg**, assuming the quarterly delivery contract shares the perpetual's USDⓈ-M taker fee schedule - an assumption, not a confirmed fact (flagged again in §9), since `prompts/I15-plan.md`'s verified fee table covers spot and perp but was never checked specifically against a quarterly delivery contract's fee tier.

**Exit mix, declared up front as house rules require.** This is a convergence/carry trade: expect settlement (time) exits and basis-collapse exits to dominate the mix, the same category of clock-and-level-driven exit that carried 100% of I9's and I12's P&L. There is no stop-loss and no take-profit keyed to the underlying's *price* anywhere in this design - only `ann_basis` drives every exit. This is directly against the owner's stated TP/SL/trailing-SL trading style (RESEARCH-LOG §15); it is declared here, not discovered later.

---

## 5. Grid - IS ONLY

| parameter | values | count |
|---|---|---|
| `T` entry threshold, annualized basis | 5%, 10%, 20%, 40% | 4 |
| `T_exit` basis-collapse exit threshold, annualized | 0%, 2% | 2 |
| `ROLL` roll policy | off, on | 2 |
| `DTE_MIN` entry floor, days to expiry required at entry | 30, 60 | 2 |
| direction | `long-basis`, `short-basis` | 2 |

**64 cells.** Universe (BTCUSDT, ETHUSDT) is run in every cell and reported per-symbol and pooled; it is not a grid multiplier, matching how I11 treated universe width.

In-sample 2022-01-01 to 2024-12-31, the house convention. Out-of-sample 2025-01-01 to 2026-12-31, per instruction. Note that 2026-12-31 has not yet elapsed as of this document's lock date (2026-08-23); as with every other Ix crypto family in this repo, any OOS read actually taken is capped at whatever date the perp, funding, and quarterly-kline archives extend to on the day the read happens - this is a data-availability cap, identical in kind to I11's cap at 2026-07-31, not a redraw of the split.

**Multiple testing.** 64 cells is the complete, planned grid for this pre-registration and is the count that Benjamini-Hochberg FDR at q=0.05 is applied against, following the precedent RESEARCH-LOG §16e set for I7's 270 cells and the selection-stage application PREREG-I14 §4/§6 used for its 216. BH is applied to IS t-statistics as a discard step inside §7's selection rule, not as an after-the-fact report-only check. If this grid is ever run in the same session as another family, the combined cross-family cell count must be used instead, per the PREREG-I11 §7b precedent.

---

## 6. Falsifiable predictions - stated BEFORE the sweep runs

**P1 - MECHANISM TEST.** Realized net return per trade must increase monotonically with the entry threshold `T` across 5% → 10% → 20% → 40%, for the winning `(T_exit, ROLL, DTE_MIN)` combination, checked separately for each direction. This is the same mechanism test I12's P1 ran on funding thresholds, and I12's own result is the cautionary precedent: I12's Lever 1 (raising the threshold) failed exactly this test - realized forward funding was non-monotone and collapsed at the top (RESEARCH-LOG §23b). If `ann_basis` at entry does not translate into proportionally richer realized carry, threshold selectivity here carries no information either, and any profitable cell is profitable for an unidentified reason.

**P2 - THE DIFFERENTIATION TEST.** The funding / basis-convergence / cost decomposition (§4) must show the basis-convergence component as a materially positive contributor to net P&L, not merely a passenger on funding carry. If the basis/convergence component is negative or negligible while funding alone explains the profitable cells, then I15 has not demonstrated a carry source distinct from I12's - the §2 "differs by carry source" claim is false, and the write-up must retract it rather than present I15 as novel.

**P3 - SAMPLE INTEGRITY.** No single contract-quarter (e.g. one specific `BTCUSDT_240329` trade) may contribute more than 15% of total P&L, the same limit that flagged I12's CELL-C at a 15.74% breach (RESEARCH-LOG §23e). Given §3 Objection 2's small-sample risk, this is a real and not a theoretical test here: a family with structurally few trades is exactly where one outsized settlement can masquerade as an edge.

**P4 - must beat both null controls**, `null_random` (randomized entry timing, matched trade count and hold-length distribution) and `null_flip` (reversed direction), on the house protocol, same as I11-I13.

**P5 - ROLL must earn its place, not just avoid a data artifact.** `ROLL=on` cells must not out-earn economically matched `ROLL=off` cells purely by skipping the illiquid final days-to-expiry window at contract turnover. The decomposition must show `ROLL=on`'s advantage, if any, coming from genuinely captured additional term premium on the new contract - not from an artifact of thin, noisy prints in a quarterly's last trading days. This is the direct test of §3 Objection 3.

---

## 7. Selection rule and the IS gate

Fixed in advance, applied in this order:

1. Discard cells with fewer than 30 completed round trips in-sample (pooling BTCUSDT + ETHUSDT within a direction), the same floor I12 and I13 both used. **§3 Objection 2 already flags that this floor may be very hard to reach given the instrument's quarterly cadence - that tension is not resolved here by lowering the bar.** If every cell is discarded at this step, the verdict is REJECTED AT THE IS GATE for insufficient trade count, and that is a legitimate, fully expected outcome for this family, not a design failure.
2. Among survivors, discard cells with overlap-adjusted IS `t < 2`, using `adj_t = nominal_t * sqrt(min(eff_n, n)/n)` per RESEARCH-LOG §23d, computed separately per direction.
3. Among survivors, discard cells not positive in all three IS calendar years (2022, 2023, 2024).
4. Among survivors, discard cells not surviving Benjamini-Hochberg at q=0.05 across the 64 IS t-statistics (§5).
5. For every surviving cell, compute and report the BULL/BEAR/FLAT regime split on the equal-weight universe index (50-day SMA plus its 21-day slope, ±2% flat deadzone, per RESEARCH-LOG §20) - reported at this stage for every survivor, per the house crypto rule; this is a disclosure requirement, not itself a discard filter.
6. Among the remaining survivors, take the highest IS net bps/trade at the house 8 bp/leg convention (§4 row 1, for comparability) - **selected independently per direction**, since Hard Rule 5 requires both `long-basis` and `short-basis` to be tested and reported on equal footing, not just whichever wins.
7. Check the chosen cell(s) against P1, P2, P3, P4, P5.

**Kill rule.** If no cell survives steps 1-4 for a given direction, or if that direction's surviving cell fails P1 or P2, the verdict for that direction is REJECTED AT THE IS GATE and its OOS split is NOT read. If both directions are rejected, I15 as a whole is REJECTED AT THE IS GATE: no OOS read happens, the ID is consumed with no registry row, and the result is written to RESEARCH-LOG as a refutation, exactly as I10, I11, and I13 were.

---

## 8. If the IS gate is passed

**Pre-committed OOS cells.** The cell(s) read OOS are exactly whatever §7's selection rule mechanically produces - up to one per direction (`long-basis`, `short-basis`). If only one direction clears §7, only that one is read; the other is reported as REJECTED AT THE IS GATE alongside it. No cell outside that deterministic output may be read, and no direction that failed §7 gets a second look.

Each surviving cell is run **exactly once** on OOS, with:

- both null controls (`null_random`, `null_flip`);
- per-calendar-year decomposition (2025, 2026 as available - see §5's data-cap note);
- per-regime decomposition (BULL/BEAR/FLAT, equal-weight index, RESEARCH-LOG §20 gate);
- the funding / basis-convergence / cost decomposition (P2);
- **all three cost rows from §4** - house 8 bp/leg, maker+BNB 1.8 bp/leg, real-taker 5 bp/leg - with the maker+BNB row explicitly labeled as an unvalidated upper bound (§3 Objection 5, §4);
- contract-level concentration, no single contract-quarter above 15% of total P&L (P3);
- overlap-adjusted t (RESEARCH-LOG §23d formula);
- PF, CAGR, maxDD, Sharpe, and return/|maxDD|, the same panel I12 §23e reported;
- the ROLL-vs-no-ROLL decomposition required by P5.

**Registration bar for I15 to count as beating the Ix field**, evaluated at the **real-taker** cost row as the primary, capital-credible basis (the house row is retained only for comparability per §1, and the maker+BNB row only as a disclosed, unvalidated upper bound - neither substitutes for the real-taker figure here):

- OOS positive net of real-taker costs (5 bp/leg);
- overlap-adjusted OOS t ≥ 2, matching the bar I12 failed at 1.328 - this is the number I15 exists to try to clear where I12 could not;
- positive in every OOS calendar year read;
- beats both null controls;
- no contract-quarter above the 15% concentration limit;
- an unlevered CAGR reported plainly against I9's ~2.5% and I12's 2.07% ceilings - a positive, significant edge that still cannot beat cash is a capital-efficiency failure and must be reported as one, exactly as §23g required for I12.

Anything less is written up honestly with whatever status it earned, per the same standard PREREG-I11 §7 set: a profitable answer is the goal, a true answer is the requirement.

---

## 9. Known risks

- **Regime dependency is structural, not incidental.** Quarterly basis is rich in contango-dominant bull markets and compresses toward flat or inverted in bear markets. RESEARCH-LOG §20 already establishes OOS 2025-26 as the bear-dominated window (51.9% EW BEAR days). A weak or negative OOS read is the expected outcome of this specific family in this specific holdout, and it is not grounds for redrawing the split (§8).
- **Settlement and roll mechanics are untested territory for this repo.** No prior crypto family here has held an instrument with a contractual expiry. Roll timing, roll-time basis on the new contract, and the quarterly's liquidity taper into its final days are all real costs a static `ann_basis` calculation does not capture, and P5 is the only check this design has for them.
- **The two legs are not neutral intraday.** Convergence at expiry is a mechanical guarantee; convergence *before* expiry is not. A funding shock, a cascade on the perp leg, or quarterly-specific illiquidity can make the legs gap apart with real mark-to-market and margin consequences between entry and settlement.
- **The sample is structurally thin.** Two symbols and roughly four quarterly cycles a year is an order of magnitude fewer independent events than any other Ix crypto family has worked with. §7 keeps the house n≥30 floor rather than inventing a bespoke lower one, which means a REJECTED AT THE IS GATE outcome via insufficient trade count is a live, non-hypothetical risk for this design specifically.
- **No maker-fill or adverse-selection model exists anywhere in this repo.** The maker+BNB cost row assumes 100% fill at quote and zero adverse selection. It is reported because the house convention requires visibility into it, not because it is believed to be achievable.
- **The quarterly-vs-perp taker fee assumption is unverified.** §4's real-taker row assumes the quarterly delivery contract shares the perpetual's 5 bp USDⓈ-M taker schedule; this was never independently checked against Binance's quarterly-contract fee tier and should be confirmed before the real-taker row is treated as authoritative.
- **This is one of the most closely watched trades on the exchange.** If it survives IS testing, the honest prior is a thin edge, per §3 Objection 6.

---

## 10. What would make this fail, expected in advance

- **Most likely: the bear-dominated OOS window compresses the basis to a level below round-trip friction**, exactly as §3 Objection 1 and §9 predict. This is the correct, harsh test that the house convention requires be run and reported regardless of the answer - not a reason to redraw the split.
- **Second: the trade count never clears 30 in the first place.** Given only 2 symbols and ~4 contract-cycles/year, this is a structural risk unique to this family (§7, §9) and, if it happens, is a clean and legitimate REJECTED AT THE IS GATE result, not a failed design.
- **Third: P2 fails and the edge turns out to be funding carry wearing a term-structure costume.** If the basis-convergence component is negligible relative to funding, I15 reduces to a slightly cheaper repackaging of I12's already-registered, already-capital-dead mechanism, and the write-up must say so rather than claim novelty.
- **Fourth: the same capital-efficiency ceiling that killed I9 and I12 reappears.** Even a genuinely positive, significant edge on a book this selective (2 symbols, quarterly cadence) may simply not generate enough annual turnover to beat cash unlevered - the same ending as both predecessors, arrived at by a different route.

If P1 or P2 fails outright, the honest conclusion is not that the quarterly instrument was a bad choice - §1's cost arithmetic is real and independently verifiable - but that a mechanically cheaper wrapper around a carry signal cannot manufacture edge that was not present in the underlying basis/funding dynamics to begin with, and the family should be abandoned rather than re-parameterized.
