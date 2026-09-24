# Can the Binance funding/basis arbitrage be made profitable?

Session 2026-09-21, answering `ksi-plans/arbitrage-binance.md`.
Owner question: try many combinations and make this strategy profitable, counting fees and unknowns.

This document is a synthesis, not a new pre-registration.
It spends no out-of-sample read.
Supporting numbers live in `docs/CRYPTO-CARRY-REALITY.md`, `backtest/results/quarterly_perp_spread_study.md`,
`backtest/results/i15_is_sweep.md` and `backtest/results/carry_capital_sweep.md`.

## The short answer

The trade in the video is real, it is genuinely delta-neutral, and it does not pay.
Run the way the video describes, unlevered and at taker fees, it earns less than leaving the same
money in a USDT deposit.
Exactly one configuration clears an Indian hurdle rate before tax, and it gets there through 3x
leverage rather than through any edge.
After the most likely reading of Indian VDA tax law, that configuration inverts into a large loss.

The deep reason is in section 4 and it is the only part of this document worth remembering.

## 1. This was already tested here, twice

`ksi-plans/arbitrage-binance.md` describes I9 and I12.

| | I9 (RESEARCH-LOG section 18) | I12 (section 23) |
|---|---|---|
| structure | long spot, short perp | same, much longer holds |
| OOS net per trade | -6.19 bps taker, +5.81 maker | +18.41 bps |
| PF | 0.376 | 2.931 |
| maxDD | not reported | -0.543% |
| unlevered CAGR | 2.52% ceiling at ZERO fees | 2.073% |
| verdict | DEAD for capital | DEAD for capital |

Both were killed on capital efficiency, not on signal.
I8, cross-sectional funding ranking, died separately on a universe-width sign flip.

## 2. What this session tested that those did not

| combination | status before | result |
|---|---|---|
| real asymmetric Binance fees per leg per structure | flat 8 bp/leg house model | table in section 3 |
| capital denominator, spot as collateral | I9 already assumed 1.05-1.20x | no change, lever already spent |
| collateral yield on posted capital | assumed zero | corrected, and it cuts AGAINST the trade |
| futures-only quarterly versus perp | PREREG-I15, never run | refuted, section 4 |
| leverage with a path-based liquidation check | called "arithmetic, not a backtest" | survives to 20x on measured paths |
| Indian VDA tax on a hedged pair | never modelled | decisive, section 6 |
| BFUSD as the wholesale version of the trade | never considered | dominates the retail version |

## 3. Real costs, bps of gross notional per round trip

| structure | taker | taker+BNB | maker | maker+BNB |
|---|---|---|---|---|
| spot + perp | 15.0 | 11.3 | 12.0 | 9.3 |
| perp + quarterly | 10.0 | 9.0 | 4.0 | 3.6 |
| quarterly held to delivery | 7.5-10.0 | 6.5-9.0 | n/a | n/a |

Holding a quarterly to expiry means settlement is the close, so there is no extra fee leg.

Fees turned out to matter far less than expected.
On the I12 stream a fee-tier step moves excess return by 0.3 to 2 points a year.
A leverage step moves it by 5 to 15.
The breakeven round trip is 30.8 bps against 15 bps of real taker cost, so there is 15.8 bps of
headroom and the result does NOT depend on maker fills.
That matters because `crypto_costs.py` sets `MAKER_IS_UNVALIDATED = True` and this repo has no
maker-fill model anywhere.

## 4. The futures-only structure does not work, and why nothing else will either

`docs/PREREG-I15.md` proposed replacing the expensive spot leg with a quarterly futures leg.
Two independent tests killed it.

First, a descriptive measurement, 36 contracts on BTC and ETH, 2022Q1 to 2026Q2, three entry
horizons, 108 observations.
A futures-only book held to settlement earns exactly `realised funding minus basis at entry`,
path independent, so it can be measured without a backtest.

| entry DTE | n | basis at entry | realised funding | net median | frac positive |
|---|---|---|---|---|---|
| 90 | 36 | +5.31% | +4.81% | -0.93% | 42% |
| 60 | 36 | +6.15% | +4.08% | -1.40% | 42% |
| 30 | 36 | +5.20% | +4.49% | -0.98% | 36% |

Second, the locked I15 grid, run IS-only, 64 cells.
REJECTED AT THE IS GATE in both directions, killed at step 1 on trade count, best cell n=22
against a floor of 30.
No OOS read was spent.
Its funding-versus-basis decomposition shows the same near-cancellation, so the two methods agree.

Binance lists quarterly contracts for BTCUSDT and ETHUSDT only, confirmed from the bucket listing.
So even if a premium existed it could never be diversified beyond two correlated names.

### The general result

Compare the quarterly basis against SOFR, the dollar risk-free rate, over the same period.

| year | quarterly basis | SOFR | difference |
|---|---|---|---|
| 2022 | +3.57% | +1.89% | +1.69% |
| 2023 | +5.08% | +5.20% | -0.12% |
| 2024 | +14.70% | +5.32% | +9.38% |
| 2025 | +5.48% | +4.37% | +1.12% |
| 2026 | +2.99% | +3.68% | -0.69% |
| pooled | +5.31% | +4.38% | +0.93% |

Outside 2024's mania the crypto basis tracks the dollar rate to within about a point, and in two
of five years it sits below it.

**A delta-neutral crypto carry book is a synthetic dollar deposit.**
I9's 2.52% ceiling, I12's 2.07% CAGR, BFUSD's 4.77% and this 5.31% median basis are the same
underlying quantity seen through different wrappers and reduced by different frictions.
It cannot pay much more than the dollar rate because arbitrageurs price it against exactly that
rate, and every wrapper charges fees on top.

This is also why no change of instrument rescues it.
There is no way to collect funding without owning the long leg, and owning that leg costs either
capital, which then stops earning the dollar rate, or the basis, which prices the funding away.

## 5. The one configuration that clears, before tax

I12 CELL-B, out of sample, excess return per year over simply holding USDT at 6%.

| denominator / leverage | taker | maker+BNB |
|---|---|---|
| 2.00, 1x | -0.33 | +0.23 |
| 1.05, 1x | -0.64 | +0.44 |
| 1.05, 3x | +8.94 | +12.17 |
| 1.05, 5x | +18.53 | +23.90 |

The honest cell is denominator 1.05 at taker fees and 3x leverage, giving +8.94% a year in excess
of cash, against a pre-tax Indian hurdle of roughly 7 to 8%.
I9's stream stays negative in all 32 cells and is unaffected.

Liquidation was checked against the real exchange figures rather than assumed.
Binance requires 5.0% initial and 2.5% maintenance margin per leg at the base tier for BTCUSDT,
ETHUSDT and their quarterlies, with a 0.0125% liquidation fee.
On the measured paths the worst adverse mark of the cross-margined book was 0.97%, giving zero
breaches out to 20x and an analytic breakeven near 29x.

Three qualifications stop this being a recommendation.
The overlap-adjusted t is 1.328, below the house bar of 2, and levering a weak t-statistic levers
the uncertainty with it.
The 0.97% worst mark comes from a 2025-26 window containing no LUNA and no FTX.
Cross-margin has to be genuinely netted, because the same check under isolated margin breaches
even at 1x.

## 6. Indian VDA tax, which decides it

Section 115BBH taxes gains on a virtual digital asset at a flat 30% and denies set-off of a loss
on one VDA against a gain on another.
A delta-neutral pair is built from two legs that move opposite by construction, so this rule bites
harder here than on any directional strategy.

Applied to the I12 leg-level stream at the headline configuration, by Indian financial year, with
the USDT baseline also taxed at 30%.

| scenario | tax %/yr | total post-tax %/yr | excess post-tax %/yr |
|---|---|---|---|
| A, full netting allowed | 4.14 | +10.07 | +5.87 |
| B, no set-off between legs | 174.47 | -160.27 | -164.47 |
| C, spot no set-off, perp nets internally | 131.58 | -117.37 | -121.57 |

Under scenario B the tax bill is 12.6 times the entire pre-tax carry.
A book earning +13.8% a year before tax becomes a -160% a year loss, because each leg moves tens of
percent over these long holds and the legs cancel economically while only the winners are taxed.
Leverage amplifies this, since it is gross leg movement that is taxed and gross leg movement is
what leverage multiplies.

These are scenarios, not advice.
The classification of a USDT-settled perpetual on a foreign exchange is unsettled law, and scenario
B may overstate the liability if the two legs of one hedged position are treated as a single
transaction.
Scenario A is the optimistic reading and the sourcing in `docs/CRYPTO-CARRY-REALITY.md` section 5b
judges it unlikely to be correct.

## 7. What to do instead, if the exposure is wanted

Binance sells BFUSD, whose yield it discloses as delta-hedged funding capture plus ETH staking.
It pays 4.77% as of 2026-01-02, carries a 100% collateral ratio with no haircut, and can serve as
futures margin while accruing.

It is the wholesale version of this exact trade, and it is better on two axes at once.
It requires no execution, no margin management and no roll.
More importantly it is a single appreciating asset, so it never creates a loss leg, which means it
sits in scenario A rather than scenario B and is taxed at 30% of an actual gain.

At 4.77% pre-tax it is roughly 3.34% post-tax, against an Indian FD at 6.45 to 7.45% taxed at slab.
So even the wholesale version does not beat a fixed deposit for an Indian resident.
That is the honest end of this line of work.

## 8. Findings worth keeping regardless of the verdict

Funding cadence is not 8 hours for most of the universe.
Of 658 USDT perpetuals, 237 fund every 8h, 417 every 4h and 4 every 1h.
`crypto_funding.funding_bps()` sums actual settlement rows, so funding ACCRUAL in I9 and I12 is
correct and their P&L is sound.
But their selection parameters are in settlement units, so I12's `L=63` spans 21 days on an 8h
symbol and 10.5 days on a 4h symbol, across a universe that is 53% 4h.
This is the same class of units error as I7's 15m-bars-size-25 issue in section 16.
Related, `crypto_funding._self_check()` asserts 95% of settlements fall on the 0/8/16 UTC grid,
which passes only because it tests an 8h symbol.

`crypto_funding.py` returns zero past the end of its data rather than raising.
`crypto_funding_wide` ends 2026-08-31 and I12 CELL-B holds up to 4320 hours, so late funding on
trades opened near the end of the window books as zero.
I12's published numbers are therefore a floor, not a ceiling.

The fetch scripts overwrote rather than merged, so a narrow date range truncated history.
This was hit during this session, caught, and rebuilt from the `_raw/` cache.
Five scripts were patched to merge before writing.
The archive was independently verified afterwards and is intact.

`DATA-INVENTORY.md` documents none of `crypto_funding_wide`, `crypto_perp_1h`,
`crypto_spot_1h_wide` or `crypto_quarterly_1h`.

## 9. The two structures the tax result pointed at

Section 6 taxes REALISED leg P&L.
Carry over a hold is `r*t` and the taxed leg move grows as `sigma*sqrt(t)`, so the ratio is
`r*sqrt(t)/sigma`.
That is good at very long holds and good again at a very high carry rate, and worst in the middle.
I12 sits in the middle, at 4320h holds on roughly 5% a year funding, and 4320h was only the top of
its grid rather than a tested ceiling.
Both ends were therefore untested, and both were tested here, in-sample only.

### 9a. Permanent hedge, never closed

Enter long spot and short perp once, hold for the whole window, collect funding.
No leg is ever realised, so section 6's no-set-off trap never fires and only funding is taxed.

Net excess per year over USDT, pre-tax, taker fees, USDT at 6%.

| denominator | 1x | 2x | 3x |
|---|---|---|---|
| 1.05 | -1.44% | +2.84% | +7.12% |
| 2.00 | -0.76% | +1.49% | +3.74% |

Pre-tax funding on the equal-weight book is +4.55% a year at 1x.
Because nothing is ever realised, the only taxable item is funding received, so tax is 30% of
funding and scales with leverage while the rest of the return does not attract it.

The table above is excess over a USDT baseline, which is the right frame for "should I just hold
USDT" and the WRONG frame for "should I just buy an FD".
For the FD comparison the like-for-like figure is total return on capital, which is the
`usdt_0.0` row of the same sweep.

| leverage | total pre-tax | funding | tax at 30% | total post-tax |
|---|---|---|---|---|
| 1x | 4.28% | 4.55% | 1.36% | 2.91% |
| 2x | 8.55% | 9.10% | 2.73% | 5.82% |
| 3x | 12.83% | 13.65% | 4.09% | **8.73%** |

An Indian FD at 6.45 to 7.45% pre-tax pays 4.51 to 5.21% post-tax at the 30% slab.
At 3x the permanent hedge returns 8.73% post-tax against the best FD's 5.21%, an advantage of
**+3.52 percentage points**.

Against the closing version's -160.27% under scenario B, this is the first structure in this line
of work that survives tax at all instead of inverting, and the first that beats the benchmark.

Margin survival is comfortable.
The worst adverse mark on the pooled book was 0.1133% of gross notional on 2024-03-05, giving a
maximum safe leverage of 21.96x, far better than I12's single-pair 0.97% because pooling 128
symbols cancels idiosyncratic risk.

The failure modes a never-closed book has and a closing book does not:

| check | result |
|---|---|
| symbols with negative whole-window funding | 20 of 128, 15.6% |
| worst 90-day funding | TRBUSDT -13,027 bps, LPTUSDT -6,383, SOLUSDT -4,238 |
| mid-window delistings, which force realisation | 1, and this is a floor not a ceiling |
| concentration | TRBUSDT 8.3% of funding P&L, passes the 15% cap |
| null control, funding set to zero | -0.03% a year, entry cost only, as expected |

An independent check of the load-bearing number: across 207 symbols in the IS window, funding
received by a short perp is +6.79% mean and +7.90% median, positive in 85% of symbols.
The sign is right and the magnitude is consistent.

### 9b. Funding settlement capture, refuted

Enter shortly before a settlement on symbols whose trailing funding is extreme, hold 1 to 9
settlements, exit. 90 cells, in-sample.

The decisive check is the one I12 section 23b ran: realised forward funding as a fraction of the
trailing rate that triggered entry.
I12 measured 5.6% to 35.7% at long horizons.
This test measures **0.14 to 0.44 at short horizons**, so the mean reversion is just as severe and
the refutation transfers.

Of 46 cells with n >= 30, exactly one is positive at taker fees.
That cell, threshold 100% annualised, hold 9, top-25 universe, 4h lead, reads n=93, +2.043 bps,
t=2.06, against null_random -11.386 and null_flip -46.232, with gross +17.043 bps of which funding
is +15.894.
The signal is therefore real and beats both nulls, and it still loses, because four-leg taker
friction of about 15 bps consumes it.
That is precisely how I9 died.

It also fails on fragility and on multiple testing.
Its 1h-lead twin is -0.396 at t=-0.42, so a three-hour change in entry timing flips the sign, and
t=2.06 does not survive a Benjamini-Hochberg correction across 90 cells.
The two cells with higher net bps both have n=1 and a single-symbol concentration of 1.00, so they
carry no statistical content.

## 10. Final answer

One configuration clears the benchmark: the permanent hedge at 3x, in sample.

All figures are TOTAL return on capital so the rows are comparable, at taker fees.

| configuration | total pre-tax | total post-tax |
|---|---|---|
| the source video's trade, unlevered, taker | below a USDT deposit | deeply negative under scenario B |
| I12 selective carry, 3x, taker | +14.94% | -160.27% under scenario B |
| futures-only quarterly versus perp | no premium exists | n/a |
| funding settlement capture | refuted, 1 of 46 cells | n/a |
| BFUSD, wholesale, no effort | +4.77% | +3.34% |
| Indian FD | 6.45 to 7.45% | 4.51 to 5.21% |
| **permanent hedge, 3x, taker** | **+12.83%** | **+8.73%** |

The permanent hedge wins by +3.52 points post-tax over the best FD, and it does so at taker fees,
with no maker-fill assumption anywhere.
It works for two reasons that are both structural rather than lucky.
It never realises a leg, so section 6's no-set-off rule cannot fire and only funding is taxed.
It never pays an exit cost, so the four-leg friction that killed I9 and the settlement-capture test
is halved to a one-time two-leg entry.

An earlier draft of this table compared the hedge's excess over a USDT baseline against the FD's
total return and concluded the hedge lost.
That was a column error, corrected here.

### What has NOT been established

The result is IN SAMPLE ONLY, 2022-2024, and it is not registrable on that basis.
RESEARCH-LOG section 20 measured OOS 2025-26 universe funding at -0.81% annualised against
+5.39% in sample, so the pool this strategy harvests was drained for most of the holdout.
A permanent hedge earning 4.55% a year in sample could earn close to nothing there, and at 3x the
leverage multiplies a small number rather than rescuing it.
The honest prior is that the OOS read is where this dies, exactly as I9 and I12 did.

It also inherits the weaknesses the IS run already measured.
20 of 128 symbols have negative whole-window funding and a never-closed book cannot exit them.
Any delisting forces realisation and triggers the scenario B tax event the design exists to avoid,
and the measured count of 1 is a floor rather than a ceiling.
The 30% funding tax treatment assumes funding income is taxed as received at the flat rate, which
is an assumption about unsettled law, not a fact.

One genuine strength is worth stating because it was nearly missed.
The IS window spans 2022-01 to 2024-12, so it contains both the LUNA collapse in May 2022 and the
FTX failure in November 2022, and the worst adverse mark of the pooled cross-margined book across
both was 0.1133% of gross notional, giving a maximum safe leverage of 21.96x against the 3x used.

Section 4's general result still stands and still bounds this.
A delta-neutral crypto carry book is a synthetic dollar deposit.
The permanent hedge does not escape that, it simply stops paying the two taxes on it, the exit
friction and the realised-leg tax event, and then levers what remains three times.

## 11. What this session did NOT do

No OOS read was spent, on I15 or anything else.
`RESEARCH-LOG.md` and `STRATEGY-REGISTRY.md` were not edited, so I15 still has no registry row and
the next-free-ID pointer still reads I27.
Nothing was committed.
`backtest/data/crypto_perp_1h/BANANAUSDT.csv.gz` is still corrupted and still breaks I12 replays,
which is why the capital agent's replay returned n=156 against the published n=179.
