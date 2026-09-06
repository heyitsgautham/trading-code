# Vehicle decision — what the Ix strategies should actually trade

**Date:** 2026-08-20.
**Question:** would the Ix strategies do better on cash equity than on futures, should we stick with futures, and what else is tradeable in India?
**Script:** `backtest/vehicle_bt.py` (`cmp` / `lots` / `basis`, plus `--check`, which reproduces I6's registered figures to 0.06 bps).

> **⚠ 2026-08-23 - Budget 2026 STT hike, re-priced.**
> This is a re-pricing of I6, a fixed and already-selected strategy, not a re-selection.
> Same PIT-160 universe, same `vehicle_bt.py` logic, same sizing conventions used throughout this document.
> Effective 2026-04-01, futures STT (sell side) rose 0.02% → 0.05%, and options sell-premium STT rose 0.10% → 0.15%.
> Constants changed: `engine/costs.py:37` (`futures_rt`), `engine/costs.py:47` (`futures_flat15_rt`), `engine/costs.py:64` (`options_premium_rt`), `overnight_bt.py:46` (`fut_costs`), `opt_engine.py:87` (`opt_charges`).
> New result files: `results/i6_events_all210_slip3_stt2026.json.gz`, `results/i6_pit160_trades_stt2026.json.gz`, `results/i6_stt2026_summary.json`.
> Section 1's cost table, section 2's ₹50L k=6 row, and section 3's basis-corrected numbers are updated below with the new figures.
> The pre-hike figures stay in place, labelled, for history.
> **The headline conclusion - stick with stock futures - still holds under the new schedule.**
> Futures round-trip is now 10.35 bps @ ₹1L against cash delivery's unchanged 27.36 bps, a narrower but still decisive ~17 bp/trade gap (was ~20 bp) against a ~24 bp gross edge - see the updated §1 table.
> **GK's decision on I6's status (2026-08-23): I6 stays at paper trading**, not demoted to watchlist, despite its OOS t-stat falling to 2.75 (below the t≥3 house gate) under the new schedule.
> Full re-priced numbers and rationale in `docs/STRATEGY-REGISTRY.md`.

---

## Conclusion first

**Stick with stock futures. Cash equity is not close, and the gap is arithmetic, not preference.**

Running I6 on cash delivery instead of stock futures turns **+21.1 bps/trade OOS (t 3.97) into −5.1 bps/trade (t −0.96)**.
At ₹50L that is the difference between +17.9% and −8.8% over the OOS period, with drawdown going from −3.3% to −15.0%.
No configuration of concurrency, sizing, or universe width rescues it, because the damage is a fixed per-trade toll rather than something the signal can out-earn.

Two things came out of the work that were not the question but matter more than the answer:

1. **The house ₹1L costing convention understates I6's edge by ~3.3 bps/trade.** At a real futures lot (~₹6.4L) the flat ₹20/order brokerage amortises away. I6 is **+21.1 bps OOS at t 3.97**, not +17.6 at t 3.32.
2. **The futures backtests run on cash prices, and that proxy is not free.** Measured against real futures closes, it flatters I6 by **4.6 bps/trade IS and 7.1 bps OOS**. Applying it, I6 goes to **IS +5.8 (t 1.41) / OOS +15.8 (t 2.91)** and 2022 turns negative. This is an upper bound (see §4), but it is the first time the repo's longest-standing caveat has been given a number, and I6 does not clearly clear the house gates once it is applied.

Net of both corrections the vehicle answer does not change — futures still beats cash by ~21 bps/trade — but **I6's status should move from "capital candidate pending a measured fill" to "capital candidate pending a measured fill AND a basis-corrected re-read."**

---

## 1. Would equity be better? No. Here is the whole reason.

Identical trades, identical signal, identical universe (I6 @ PIT-160).
Each vehicle carries its own slippage tier table, because cash books are thinner than futures books by 1.44×–1.93× (RESEARCH-LOG §14b), and its own statutory costs from `engine/costs.py`.

| sizing | vehicle | IS n | IS net | IS t | OOS n | OOS net | OOS t |
|---|---|---|---|---|---|---|---|
| ₹1L (house conv.) | stock futures | 1886 | +15.8 | 4.04 | 846 | **+17.6** | **3.32** |
| ₹1L (house conv.) | cash delivery/BTST | 1886 | −10.6 | −2.72 | 846 | **−8.8** | **−1.67** |
| 1 futures lot (real) | stock futures | 1869 | +19.5 | 4.94 | 842 | **+21.1** | **3.97** |
| 1 futures lot (real) | cash delivery/BTST | 1869 | −6.7 | −1.70 | 842 | **−5.1** | **−0.96** |

**The gap is 26.2 bps/trade at realistic size.** It decomposes into exactly two pieces:

| component | futures | cash delivery | penalty |
|---|---|---|---|
| STT | 0.02% sell side only | 0.10% **both** sides | **−20.0 bps** |
| slippage (measured tiers, rank-weighted) | 4–14 bp/side | 5–20 bp/side | **−6.4 bps** |
| brokerage / txn / stamp / DP | ~1.4 bps | ~1.8 bps | −0.4 bps |
| **total round trip @ ₹1L** | **7.35 bps** | **27.36 bps** | **−20.0 bps** |

**⚠ 2026-08-23 - superseded by the Budget 2026 STT hike** (futures STT 0.02% → 0.05% sell-side, effective 2026-04-01; cash delivery STT unchanged at 0.1% both sides).
The table above is the pre-2026-04-01 schedule, kept for history.
Current:

| component | futures | cash delivery | penalty |
|---|---|---|---|
| STT | 0.05% sell side only | 0.10% **both** sides | **−15.0 bps** |
| slippage (measured tiers, rank-weighted) | 4–14 bp/side | 5–20 bp/side | **−6.4 bps** |
| brokerage / txn / stamp / DP | ~1.4 bps | ~1.8 bps | −0.4 bps |
| **total round trip @ ₹1L** | **10.35 bps** | **27.36 bps** | **−17.0 bps** |

The gap narrows from ~20.0 bps to **~17.0 bps**, but the conclusion is unchanged.
Futures still charge far less than cash, and the gross edge (~24 bps/trade) still clears the futures toll with room, not the cash one.

The STT line is the whole story.
I6's gross edge is +23.7 bps/trade.
Cash delivery charges 27.4 bps to collect it.
There is no version of this that works — you are paying more in tax than the edge is worth, before slippage.

**Per-year, cash is negative in four of five years** (2022 −23.0, 2023 −0.1, 2024 −10.9, 2025 −14.3, 2026 +3.6).

### The one thing cash is genuinely better at, and why it does not matter

Cash has no lot size, so it can express every signal at any size, while futures cannot go below one lot.
Measured: cash captures **846 of 846** signals against futures' **842**.
That advantage is worth **0.5% of the trade count** — against a 26 bps/trade cost penalty.

### What about cash *intraday*?

Cash intraday is the cheapest route in India at **7.06 bps** round trip — marginally cheaper than futures.
It is unreachable here.

> **⚠ 2026-08-23 - this is no longer an argument, it is a measurement.**
> RESEARCH-LOG §26 forced all four winning signals (I2/I4/I5/I6) to square off at 15:15 instead of the next-day open, priced on the cash-intraday route, PIT-160, tiered cash slippage.
> **Every one of them goes negative on GROSS bps**, both splits: I2/I6 −14.0 IS / −11.5 OOS, I4 −8.6 / −13.1, I5 −4.9 / −12.5.
> Cash delivery loses money the signal first earned; cash intraday never earns enough of it to pay the fill.
> **Decomposed at zero slippage**, I6's raw edge splits **+7.6 bps IS / +10.4 OOS** for the entry-to-15:15 leg and **+30.8 / +30.0** for the overnight gap.
> The intraday leg is mildly positive, not negative; it fails because ~21 bps of round-trip cash slippage is charged against a ~10 bps drift.
> Roughly **80% of the raw edge is the overnight gap**, which is why squaring off at 15:15 deletes the strategy.
> Script `backtest/equity_route_cmp.py`, data `results/equity_route_cmp.json`.
Every Ix strategy with an edge is an **overnight** strategy: I2/I4/I5/I6 hold from a 10:00–14:30 entry to the next day's open, and 94–96% of exits are that clock exit (RESEARCH-LOG §15).
The edge *is* the overnight gap.
Squaring off at 15:15 to get the intraday STT rate deletes the thing being harvested.
And the repo has tested intraday edges repeatedly and found none: §1 (4-cond, negative gross), §5a (Supertrend flip→EOD, negative gross), §9 (floor pivots), §8 (gap fade), lesson #5.

---

## 2. So we stick with futures. What does that cost us at ₹50L?

One real constraint, and it is not the one I expected.

**Stock futures cannot be sized below one lot.** Median lot notional on I6's 2025–26 trades is **₹6.40 lakh** (p10 ₹5.15L, p90 ₹8.73L).
I6's published sizing — 0.64% risk, equal-notional, 0.26× peak notional — allocates **₹13L gross across *all* open positions**, which is smaller than one lot of the median name.
**The published I6 sizing is not reachable at ₹50L.** It is a ₹5cr+ configuration.

The fix is not more capital, it is to size 1 lot per name and cap concurrency:

| concurrency cap | signals taken | skipped | OOS return | OOS maxDD | peak notional |
|---|---|---|---|---|---|
| 2 | 487 / 846 | 359 | +10.8% | −3.4% | 0.43× |
| 4 | 703 / 846 | 143 | +14.6% | −3.7% | 0.70× |
| **6** | **779 / 846** | **67** | **+17.9%** | **−3.3%** | **0.94×** |
| 10 | 826 / 846 | 20 | +20.9% | −3.3% | 1.38× |
| 22 (uncapped) | 842 / 846 | 4 | +22.7% | −3.2% | 2.84× |

**⚠ 2026-08-23 - k=6 re-priced under the Budget 2026 STT hike.**
Other concurrency caps were not rerun; this is a straight re-pricing, not a re-selection, so k=6 stays the sweet spot by construction.
Signals taken/skipped are unchanged at 779/846 (67 skipped) and peak notional is unchanged at 0.94×, because sizing and admission depend on lot size and concurrency, not on the cost formula.
OOS return **+14.8%** (was +17.9%), OOS maxDD **−3.6%** (was −3.3%).

**k=6 is the sweet spot at ₹50L**: it captures 92% of signals at 0.94× peak notional, which is roughly 19% of capital as SPAN+exposure margin.
Going to k=10 buys 3 points of return for 1.4× notional; k=22 needs 2.84× notional, which is real leverage and a margin-call surface, for another 1.8 points.

Concurrency is rarely the binding constraint anyway — median concurrent positions is **2**, p90 is **6**, and the 22 peak is a handful of days.

⚠ These drawdowns are measured on closed-trade equity, not marked-to-market.
True intraday/overnight drawdown is worse. Treat −3.3% as a floor, not a forecast.

---

## 3. Futures beats cash. But the futures numbers themselves are proxied.

This is the finding that matters most, and it is not what the question asked.

**Every futures backtest in this repo runs on cash 1-minute bars with a futures cost schedule bolted on.**
`i6_bt.py:72` calls `load_1m(sym)`, which reads the spot archive.
There is no expired-futures 1m data anywhere in the repo, and none available — DATA-INVENTORY §3: *"No expired-futures 1m (Dhan doesn't offer it — no Indian retail source does)."*
RESEARCH-LOG:103 flagged this as unresolved back in §2 and it was never closed.

It is now measured, from `bhav_full` (futures close) against `sec_bhavdata` (cash close), on I6's own trades:

| | n | net bps | t | per-year |
|---|---|---|---|---|
| **IS 2022–24** spot proxy | 1886 | +19.3 | 4.92 | — |
| **IS 2022–24** + real basis | 1361 | **+5.8** | **1.41** | 2022 −7.0 · 2023 +15.5 · 2024 +6.4 |
| **OOS 2025–26** spot proxy | 846 | +21.6 | 4.07 | — |
| **OOS 2025–26** + real basis | 752 | **+15.8** | **2.91** | 2025 +9.1 · 2026 +30.2 |

**Mechanism.** Stock futures trade **rich** to cash — median basis +22.8 bps of spot.
That premium decays toward zero as expiry approaches, and a long futures position eats the decay.
Baseline decay across all symbol-days is −1.74 bps/day.
**On I6 entry days it is −7.18 bps/day** — and the basis on entry days is *elevated* (+26.4 bps median vs +21.2 control).

That is a **−5.44 bps/day signal-specific excess**, and it has an unpleasant reading: the CHoCH breakout partly fires when the futures market is already leaning long and the contract is rich, and that richness reverts overnight.
The signal is buying futures when they are expensive relative to the thing they track.

**Consequences for the house gates:**

- OOS t falls from 3.32 to **2.91** — below the t ≥ 3 gate.
- IS t falls from 4.04 to **1.41**.
- 2022 goes to **−7.0 bps**, breaking the "positive in all five calendar years" gate, which was I6's headline claim.

### Why this is an upper bound, not a verdict

The basis is measured **close-to-close**, a full session.
The trade holds from a mid-afternoon entry to the **next day's open** — a shorter window.
`bhav_full` has no futures OPEN price, so the trade's actual window cannot be measured with the data in this repo.
The true drag is somewhere between roughly −3 and −7 bps/trade, putting I6's honest OOS between **+15.8 and +18.5 bps at t 2.9–3.4**.

Coverage is also partial (72% IS, 89% OOS) because `sec_bhavdata` thins out in the early years, and 24 OOS trades span an expiry roll and were excluded rather than guessed at.

**This does not change the vehicle decision.** Cash equity has no basis — it *is* the spot — so the basis drag is a futures-only cost, and it narrows the futures-vs-cash gap from 26.2 to ~21 bps. Futures still wins by a wide margin.
What it changes is confidence in I6's absolute numbers.

### 2026-08-23 update - re-priced under the Budget 2026 STT hike

⚠ The table above (spot proxy vs. real basis) is the pre-2026-04-01 STT schedule, kept for history.
Re-run on the same trades, same `vehicle_bt.py basis` command, under the new 0.05% STT:

| | n | net bps | t | per-year |
|---|---|---|---|---|
| **IS 2022-24** spot proxy | 1886 | +16.3 | 4.16 | - |
| **IS 2022-24** + real basis | 1361 | **+2.8** | **0.67** | 2022 −10.0 · 2023 +12.5 · 2024 +3.4 |
| **OOS 2025-26** spot proxy | 846 | +18.6 | 3.50 | - |
| **OOS 2025-26** + real basis | 752 | **+12.8** | **2.36** | 2025 +6.1 · 2026 +27.2 |

The STT hike and the basis correction compound in the same direction.
IS collapses further, from t 1.41 to **t 0.67** - no longer distinguishable from noise.
2022 basis-adjusted goes from −7.0 to **−10.0 bps**.
OOS holds up better: t 2.91 → **2.36**, still below the t≥3 gate but not collapsed, and both 2025 and 2026 stay positive.
This does not change the vehicle decision - cash has no basis exposure and its STT is unchanged, so the cash-vs-futures gap narrows only from the STT hike (≈26.2 to ≈21 bps, per §1), not from the basis finding.
It sharpens the caveat instead: I6's IS numbers now rest on a combination of two corrections that together erase the IS edge, while the OOS edge survives both, smaller than published.
GK's decision (2026-08-23, recorded in `docs/STRATEGY-REGISTRY.md`): I6 stays at paper trading on the strength of the surviving OOS edge, not the IS one.

---

## 4. What can actually be traded in India

Ranked by whether a ~20 bps/trade overnight edge survives the toll.

### Viable for this repo's edges

| vehicle | round-trip cost | granularity | verdict |
|---|---|---|---|
| **Stock futures** (~220 names) | **7.4 bps @ ₹1L, 4.1 bps @ ₹6.4L** (pre-2026-04-01; now **10.35 bps @ ₹1L**, §1) | 1 lot ≈ ₹6.4L | **THE route.** Only vehicle where a 20 bps edge clears. STT 0.05% sell-side only (was 0.02%, eff. 2026-04-01); ~15–20% margin; monthly expiry. |
| Index futures (NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY) | same schedule, deeper books | 1 lot, larger | Cost structure works, but the repo has **no index edge**: §6 and §8 found index overnight drift 6–8 bps gross against an 11 bps hurdle. Ix signals are cross-sectional and stock-specific. |

### Tested and refuted

| vehicle | round-trip cost | why it fails |
|---|---|---|
| Cash delivery / BTST | 27.4 bps @ ₹1L, ~20.6 bps @ ₹6.4L | STT 0.1% **both** sides. Kills every overnight edge in the repo. §2, §3, and §1 of this document. |
| Cash intraday | **7.06 bps** — cheapest in India | Cost is fine; there is no intraday edge to spend it on (§1, §5a, §8, §9). And Ix strategies are overnight by construction. |
| Index options (NIFTY weekly) | STT 0.15% on **sell premium** (was 0.1%, eff. 2026-04-01) + 0.035% txn | Only I3 survives here, weakly (t 1.30, 2/6 years negative). §4 and §11 both died: statutory floor ~₹40/lot exceeded gross edge. I3's own figures are not re-run here (out of scope of the I6 re-pricing). |

### Available but untested in this repo

| vehicle | status |
|---|---|
| **Stock options** | Data exists (2,940 stock-option 1m parquets) but **no strategy has ever used it**. Wide spreads and thin books on single-stock options; index options are far more liquid and already failed twice. Low prior. |
| **Currency derivatives** (USDINR etc., NSE) | No data, no study. |
| **Commodities** (MCX: gold, silver, crude, natgas) | No data, no study. Different session hours, different microstructure. |
| **ETFs** | Cash-market rules — same 0.1% delivery STT problem as §1. No advantage over the underlying. |
| **Crypto perps** (Binance USDⓈ-M) | Data harvested, one study run (§13, multi-timeframe inside-candle breakout) — **DEAD**. Not an Ix strategy. |
| Non-trading instruments | G-secs/T-bills (RBI Retail Direct), REITs/InvITs, mutual/index funds, international via LRS or GIFT City. All allocation vehicles, not strategy vehicles. Out of scope. |

⚠ Contract specs move. NSE revises stock-futures lot sizes periodically, and SEBI's Oct-2024 index-derivatives framework changed index contract sizes and weekly-expiry counts.
`results/fut_lot_sizes.json` is a 2026-07-10 snapshot.
**Re-pull it before sizing anything live.**

---

## 5. Decision

1. **Vehicle: stock futures.** Settled. Cash equity loses by ~21 bps/trade even after the basis correction, and options have failed every test that was not I3.
2. **Sizing at ₹50L: 1 lot per name, concurrency cap k=6.** The published 0.26×-notional I6 sizing is unreachable below ~₹5cr and should be relabelled as such in the registry.
3. **I6's registered numbers need two corrections:** +3.3 bps up for the ₹1L convention overstating brokerage, and 3–7 bps down for the basis proxy. Net, I6's honest OOS is **+15.8 to +18.5 bps at t 2.9–3.4**, and the "positive in all five years" claim does not survive the pessimistic end of that range.
4. **The house ₹1L costing convention should be retired** for anything sized in futures. It charges a cost the strategy would not pay and it is not comparable across vehicles with different lot sizes.

**2026-08-23 re-verification (Budget 2026 STT hike):** decision 1 (stock futures as the route) still holds.
Futures round-trip is now 10.35 bps @ ₹1L vs cash's unchanged 27.36 bps, a narrower but still decisive ~17 bp/trade gap against a ~24 bp gross edge (§1).
Decision 3's range needs a third correction layered on.
Net of the STT hike as well, I6's honest OOS is **+12.8 to +14.6 bps at t 2.36–2.75**, and IS is now **+2.8 to +12.8 bps at t 0.67–3.27**, depending how much of the basis correction is applied.
Full numbers in `docs/STRATEGY-REGISTRY.md`'s 2026-08-23 note.
GK's decision: I6 stays at paper trading on the strength of the surviving OOS edge.

## 6. What is still unmeasured

- **Futures intraday prices.** The single largest open item. Dhan does not serve expired-futures 1m, but it does serve *current-month* futures — so this can be fixed **forward** by starting a futures 1m harvest now and validating in the paper phase. That closes the basis question properly instead of bounding it.
- **Real fills.** Unchanged from RESEARCH-LOG §14: the whole slippage schedule is a participation-rate model that has never met an actual fill.
- **Roll cost.** 24 OOS trades span an expiry roll and were excluded rather than estimated. With ~1-day holds the fix is operational — do not enter near expiry — but it has not been quantified.
- **Basis at entry as a filter.** The finding that I6 fires when futures are rich (+26.4 vs +21.2 bps) suggests an obvious test: **skip signals where the basis is in its top quartile**. That is a free, data-available experiment and it may recover part of the 5.4 bps excess decay. Not yet run.
