# Pre-registration — I11, vol-targeted time-series momentum on Binance perps

**Locked: 2026-08-20, BEFORE any backtest of this family was run.**
**Author: research session "profitable I8" (goal: an Ix that beats every existing Ix).**

This document exists so the in-sample selection cannot be rationalised after the fact.
Everything below — the mechanism claim, the grid, the selection rule, and the falsifiable predictions — is fixed now.
The out-of-sample split is not to be touched until the IS gate in §6 is passed or failed.

---

## 0. ID allocation

The strategy under test is **I11**, not I8 and not I10.

- `I8` is permanently taken by the cross-sectional funding-rate book (RESEARCH-LOG §17, status DEAD). Registry rule: IDs are permanent and never reused, including by refuted strategies.
- `I9` is permanently taken by the cash-and-carry basis trade (§18, DEAD for capital).
- `I10` was consumed as the working label of the cross-sectional momentum arm in RESEARCH-LOG §19, which was rejected at the IS gate. It never met the registration bar (a completed OOS read), so it holds no registry row — but the label is spent in the log, and reusing it would make two different strategies read as `I10` in the same document.

Therefore this work takes **I11**. `STRATEGY-REGISTRY.md` is to record that I10 was consumed by the §19 rejected arm.

The user's request was for "a profitable I8". I8 is dead and its ID cannot be recycled; I11 is that request honoured under the repo's own ID convention.

---

## 1. Motivation — why this family and not another

Three crypto strategies have been tested in this repo and all three died in the same place.
Cross-cutting lesson 11 states it directly: **in crypto perps, friction is the binding constraint, not the signal.**

- I7 (structure-break momentum): real IS edge, t 6.48, survived five categories of adversarial attack; died OOS at −25.3 bps. Post-mortem: the return was time-varying BTC beta, not selection.
- I8 (cross-sectional funding rank): headline +42% OOS CAGR on all 51 symbols; the tradeable liquid-25 subset is **negative in-sample** (Sharpe −0.233). An illiquid-tail artifact.
- I9 (cash-and-carry basis): mechanism genuinely real and positive at maker fees (+5.81 bps, t 7.88 OOS), but the unlevered CAGR ceiling is 2.52%/yr — below cash. A capital-efficiency kill.
- I10 (equal-notional cross-sectional momentum): rejected at the IS gate, best cell t 1.96, every one of 45 cells with drawdown worse than −18%.

The one component that has never flipped sign anywhere is the **funding-carry leg**: positive in all six IS/OOS × universe-width cuts tested (+7.83 / +4.75 / +5.68 bps IS, +8.35 / +2.59 / +3.85 bps OOS).
Every directional leg tested has flipped.

Two structural gaps follow, and this pre-registration attacks both.

**Gap 1 — no low-turnover directional strategy has ever been tested here.**
I7 held 48 hours. I8 rebalanced every 72 hours. I10's winning cells were its shortest hold (7 days), and its own pre-registered prediction — that a friction-amortisation mechanism must favour long holds — failed.
Nothing in the crypto corpus has been run at a genuinely low turnover where the 8 bps one-way cost is structurally negligible rather than merely hoped to be.

**Gap 2 — two corrections that were decisive on the NSE side have never been applied to crypto.**

- *Point-in-time universe.* I8 and I10 both ranked liquidity over the full sample period. This is precisely the lookahead that inflated I1–I5 and was worth 7–8 bps/trade when I6 corrected it (§14a). Every crypto universe in this repo currently leaks the future.
- *Volatility scaling.* I10 sized equal-notional, so a 120%-annualised-vol altcoin and a 40%-vol major carried the same dollar risk. This is the most likely direct cause of the >18% drawdown in all 45 of its cells, and §19's own closing note names vol scaling as untested: *"the literature's crypto momentum factor is typically constructed with volatility scaling, larger universes and monthly rebalancing; this is a refutation of the simple equal-notional decile form ... not of the factor in general."*

**Mechanism claim under test.** Crypto perpetual futures exhibit multi-week price trend persistence. A position book that (a) takes the sign of each symbol's own trailing return, (b) sizes each position inversely to its recent realised volatility, and (c) rebalances slowly enough that turnover cost is a rounding error, will earn a positive risk-adjusted return net of the 8 bps cost and of real funding, and will do so in **both** directions — that is, it will make money in a crypto bear market by being short.

That last clause is the load-bearing one, and §5 turns it into a kill condition.

---

## 2. Universe and data

- **Vehicle:** Binance USDⓈ-M perpetual futures. Same vehicle as I7/I8/I9/I10.
- **Bars:** daily, built by resampling the existing archives. Primary source is the wide 1h perp archive if available (`backtest/data/crypto_perp_1h/`), otherwise the 51-symbol 1m archive (`backtest/data/crypto_1m/`).
- **Funding:** real historical settlements, never a flat approximation, via `crypto_funding.funding_bps()` and its wide-universe equivalent. Long positions pay positive funding; short positions receive it.
- **Universe rule — POINT IN TIME.** At the start of each calendar year, rank all symbols by that symbol's **prior calendar year** median daily quote volume, requiring at least 200 trading days of history in that prior year. The top *N* are eligible for the whole of the following year. A symbol not yet listed in the prior year is not eligible.
  This mirrors `i6_costs.pit_ranks()` exactly and is the first PIT universe applied to crypto in this repo.
- **Primary width: liquid-30 PIT.** Chosen to match I10's width so the result is directly comparable to the arm this one is trying to succeed. Widths 20 and 50 are robustness checks *after* the cell is locked, never inputs to selection.
- **Survivorship:** if the wide archive can only see currently-listed symbols, that bias must be stated in the results and its likely direction argued. It is not to be silently ignored.

---

## 3. Strategy definition

For each rebalance date *t* and each eligible symbol *i*:

1. **Signal.** `s_i = sign( P_i(t) / P_i(t − F) − 1 )`, the sign of the trailing *F*-day return, computed on closes strictly at or before *t*. No lookahead.
2. **Risk estimate.** `v_i` = annualised realised volatility of daily log returns over a trailing 30-day window ending at *t*. Floored at the 10th percentile of the cross-section that day to stop a dead-quiet symbol taking infinite size.
3. **Weight.** `w_i = s_i × (1 / v_i) / Σ_j (1 / v_j)` under `invvol` sizing, or `w_i = s_i / n` under `equal` sizing. `equal` is in the grid solely so the vol-scaling claim is falsifiable.
4. **Portfolio vol target.** Scale the whole book by `k = min(TARGET_VOL / σ_portfolio_est, MAX_LEVERAGE)`, where `σ_portfolio_est` is the trailing 30-day realised volatility of the strategy's own returns. `TARGET_VOL = 25%` annualised and `MAX_LEVERAGE = 3.0` gross, both fixed now and NOT swept.
5. **Hold.** Positions are held until the next rebalance, *R* days later. No stop, no target.
6. **Costs.** 8 bps per unit of one-way turnover (5 bps Binance USDⓈ-M taker + 3 bps slippage), charged on the absolute change in each position's notional. Real funding accrued per settlement on the held notional.

**Exit mix, declared up front as house rules require: 100% time-based.**
There is no stop-loss, no take-profit, and no price-based exit of any kind — positions are re-ranked and resized on the rebalance clock.
This is the same clock-exit mechanism as I2/I4/I5/I6/I7/I8 and is directly against the owner's stated TP/SL/trailing-SL style (§15). It is declared, not hidden. A bracketed variant would be a different strategy needing its own ID.

---

## 4. Grid — IS ONLY

| parameter | values | count |
|---|---|---|
| `F` formation (days) | 14, 30, 60, 90, 120 | 5 |
| `R` rebalance (days) | 7, 14, 30 | 3 |
| sizing | `invvol`, `equal` | 2 |

**30 cells.** Universe width fixed at PIT liquid-30 during selection. Target vol and max leverage fixed. Nothing else is swept.

In-sample period is 2022-01-01 → 2024-12-31, the house convention.
Out-of-sample is 2025-01-01 → 2026-07-31 (capped at 07-31, not 08-18, because the funding archive ends there and a strategy that pays real funding cannot be measured past it).

---

## 5. Falsifiable predictions — stated BEFORE the sweep runs

These are kill conditions, not hopes. Each one, if it fails, is grounds for rejection rather than for reinterpretation.

**P1 — the bear-market test. THE PRIMARY KILL CONDITION.**
Calendar 2022 was a crypto-wide bear market (BTC roughly −64%). A genuine two-sided trend follower must be **net positive in 2022**, because it should have been short for most of it.
If the locked cell is negative in 2022, the strategy is long-side beta wearing a momentum costume — exactly I7's failure mode, which was concentrated in a regime that did not recur — and it is to be **rejected at the IS gate with the OOS read unspent.**

**P2 — the mechanism must favour long formations.**
The claim is multi-week trend persistence at negligible friction. The Sharpe surface must therefore be higher in its long-formation half (`F ≥ 60`) than its short-formation half (`F ≤ 30`), and must not peak at the shortest formation tested.
If the winners cluster at `F = 14`, the friction-amortisation mechanism is contradicted — this is precisely how I10 failed, and repeating that pattern is grounds for suspicion, not acceptance.

**P3 — vol scaling must earn its place.**
`invvol` must beat `equal` on median Sharpe across matched `(F, R)` cells, and must reduce median maximum drawdown.
If it does not, then the "I10 failed on construction" hypothesis in §19 is false, the family's premise collapses, and this is a second refutation of crypto momentum rather than a rescue of it.

**P4 — the surface must be a plateau, not a spike.**
The best cell's immediate neighbours in `F` and `R` must also clear the significance bar. A lone significant cell in a noisy field is an overfit, and §19 rejected I10 partly on exactly this ("the parameter surface is noisy rather than monotone ... no coherent gradient in either dimension").

**P5 — it must not merely be leveraged beta.**
The locked cell must beat **volatility-matched BTC buy-and-hold** in-sample, on Sharpe. Being long crypto through a bull market is not an edge and is available for free.

---

## 6. Selection rule and the IS gate

Fixed in advance, applied in this order:

1. Discard every cell failing **P1** (2022 not positive).
2. Among survivors, discard every cell with IS `|t| < 2`. This is the house minimum for spending an OOS read (§19 rejected I10 at t 1.96).
3. Among survivors, take the **highest IS Sharpe**.
4. Check that cell against **P2, P3, P4, P5**.

**If no cell survives steps 1–3, or if the surviving cell fails any of P2–P5, the verdict is REJECTED AT THE IS GATE and the OOS split is NOT READ.**
That outcome is a legitimate and publishable result. Spending the holdout on a candidate already known to be unsound is how holdouts get burned, and §19 explicitly declined to do it.

---

## 7. If the IS gate is passed

The locked cell is run **exactly once** on OOS, together with:

- both null controls, `null_random` (randomised signal signs, matched turnover) and `null_flip` (all signs reversed) — the real signal must beat both;
- per-calendar-year decomposition;
- realised beta to BTC, and the vol-matched BTC buy-and-hold benchmark;
- drop-top-N symbol concentration (no single symbol may carry more than 15% of the edge, §16e);
- the price / funding / cost decomposition, as I8 and I9 both reported;
- robustness at universe widths 20 and 50, and at costs of 12 and 20 bps one-way.

**Registration bar for I11 to be called profitable and beat the Ix field:** OOS positive, OOS t ≥ 3, positive in every calendar year, beats both nulls, beats vol-matched BTC buy-and-hold, survives the cost stress, and posts a better return-per-unit-of-drawdown than I6's 9.90.

Anything less gets written up honestly with whatever status it earned. A profitable answer is the goal; a true answer is the requirement.

---

## 7b. Family register — declared now, for honest multiple-testing accounting

A session that tries family after family until one passes is running an undeclared search, and the eventual "winner" is then a selection artifact.
To stop that happening silently, the **complete** list of families this session may test is fixed here, before any result is known.
Anything not on this list may not be tested in this session; if a new idea looks compelling later, it goes in a fresh pre-registration for a fresh session, not appended to this one.

| # | family | mechanism | why it clears the friction test | status |
|---|---|---|---|---|
| A | vol-targeted time-series momentum (this document, §1-§7) | multi-week trend persistence, two-sided | rebalance 7-30d, turnover a rounding error at 8bps | **RUN, REJECTED AT IS GATE** (0/30 cells reach t>=2, best t 1.648) - RESEARCH-LOG §21 |
| B | cross-sectional low-volatility / betting-against-beta | low-vol perps outperform high-vol per unit of risk; long low-vol, short high-vol, dollar-neutral | vol ranks are highly persistent, so turnover is the lowest of any cross-sectional signal | **RUN, REJECTED AT IS GATE** (0/72 cells reach t>=2, best t 0.636) - RESEARCH-LOG §22 |
| C | trend + carry combination | the funding-carry leg is the only crypto component that never flipped sign (6/6 cuts); it is near-uncorrelated with trend, so a combined book should raise Sharpe over either alone | inherits A's rebalance clock, adds no turnover | **NOT RUN** - foreclosed by its own stated condition, since A failed. RESEARCH-LOG §22c |

**Session outcome, recorded 2026-08-20.** 102 cells tested in total (A 30, B 72).
Zero survive Benjamini-Hochberg at q=0.05 across all 102; the smallest p-value is 0.0994 against a rank-1 threshold of 0.00049.
**No OOS read was spent. The crypto holdout remains clean.**
No strategy from this session earns a registry ID, because the registration bar is a completed OOS read.

**Accounting rule.** Whatever the outcome, the write-up must state how many of these three families were run and what each returned, including the ones that failed.
Reporting only the survivor would misrepresent the search.
With at most three families at roughly 30 cells each, a Benjamini-Hochberg correction at q=0.05 across all cells actually run is to be applied to the in-sample t-statistics before any cell is called significant, exactly as §16e did across I7's 270 cells.

**Family C is explicitly conditional on A passing its IS gate.** It is not a fallback. If A fails, C fails with it, because C is A plus an overlay.
Family B is independent of A and may be run whether A passes or fails.

---

## 8. What would make this fail in a way I should expect

Recorded now so that hindsight cannot dress a failure up as a surprise.

- Trend following in crypto is a crowded, well-known trade; the honest prior is Sharpe near 1.0, not near 3.0. At a 25% vol target that is roughly a 25% CAGR with a 20–25% drawdown, which would beat I6 on CAGR and **lose badly to it on return-per-drawdown (I6: 9.90)**. That is the most likely outcome and it should be reported as such rather than spun.
- 2025-26 has been a strong crypto bull. A long-biased book will look good OOS for reasons that have nothing to do with skill. P5 and the BTC benchmark exist to catch this, and they must be applied even if the headline number is attractive.
- Funding is a real drag on a persistently long book. A trend follower that is long through a bull market pays funding continuously, and this is charged in full here.

---

## 9. ADDENDUM, 2026-08-20 — regime study result, and a disclosure

**Ordering, for the record.** Sections 0 through 8 above were written and saved BEFORE the crypto regime study was commissioned, and before any of its output existed.
The grid (§4), the falsifiable predictions (§5), and the selection rule (§6) were therefore fixed with no knowledge of the findings below, and they are NOT amended by this addendum.
Nothing in this section changes a parameter, a gate, or a threshold.

**Disclosure.** The regime study (`backtest/results/crypto_regime_study.json`) is a descriptive characterisation of market conditions across both splits, commissioned as the Phase B methodology work `docs/MULTI-MARKET-PLAN.md` requires and which had never been run.
Producing it necessarily revealed what the 2025-26 market did.
A reader is entitled to know that the author saw OOS *market* conditions before the OOS *strategy* read, so it is recorded here rather than left to be discovered.
The mitigation is that the selection rule was already locked in writing and is mechanical: discard cells failing P1, discard `|t| < 2`, take the highest IS Sharpe. There is no discretionary step left for this knowledge to leak into.
It would nevertheless be improper to now add, drop, or reweight any cell, and that is not done.

**The finding, and it falsifies my own §8 prior.**
Section 8 predicted that 2025-26 was "a strong crypto bull" and that a long-biased book would flatter itself out of sample.
That is wrong, and in the opposite direction:

| | IS 2022-2024 | OOS 2025-2026 |
|---|---|---|
| BTC total return | +96.1% | **-31.6%** |
| equal-weight universe return | -11.9% | **-74.7%** |
| BTC annualised vol | 54.5% | 43.1% |
| BTC max drawdown | -66.7% | -53.0% |
| EW days classified BEAR | 33.7% | **51.9%** |
| average pairwise correlation | 0.561 | 0.662 |
| cross-sectional dispersion | 3.13% | 2.60% |
| funding, annualised, median symbol | **+7.07%** | +1.31% |
| funding, annualised, mean symbol | +5.39% | **-0.81%** |

Per-year BTC return: 2022 -65.3%, 2023 +154.7%, 2024 +111.5%, 2025 -7.4%, 2026 negative with 37.8% bear days.

Three implications, none of which alter the locked design:

1. **The in-sample period contains a full cycle**, not a one-directional regime. A -65% year followed by two years above +100% is a better in-sample than assumed, and it means P1 (2022 must be positive) is a genuine two-sided test rather than a technicality.
2. **The out-of-sample period is bear-dominated**, with the alt complex down 74.7% and correlation rising to 0.66. The risk in §8 was stated backwards: the OOS danger is not that a long bias gets rewarded, it is that a strategy unable to actually take short positions will be destroyed. P5 (must beat vol-matched BTC buy-and-hold) becomes a much weaker hurdle than intended, since the benchmark itself is negative, and the write-up must say so rather than claim an easy pass.
3. **Funding economics do not transfer across the splits.** Longs paid roughly 7%/yr in-sample; out of sample mean funding across symbols is *negative*, so a short book pays instead. Any carry intuition calibrated on the in-sample period is invalid out of sample, which is directly relevant to family C in §7b and is a caution I did not have when writing it.

**A tension worth flagging against the existing record.** RESEARCH-LOG §16 explains I7's out-of-sample failure partly by saying its short-side edge belonged to 2022's crypto bear and "that regime did not recur".
On this study's own classification the bear regime *did* recur, and more intensely by the equal-weight measure (51.9% of OOS days versus 33.7% in-sample).
That explanation therefore needs revisiting on its own terms. It is not re-litigated here, but it should not be repeated uncritically.
