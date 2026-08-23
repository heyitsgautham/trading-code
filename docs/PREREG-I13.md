# Pre-registration — I13, liquidation-cascade reversal on Binance perps

**Locked: 2026-08-20, BEFORE any backtest of this family was run.**
**Author: research session "profitable I8".**
**Predecessors: `PREREG-I11.md` (families A, B rejected at IS gate), `PREREG-I12.md` (OOS read spent, DEAD for capital).**

Fresh pre-registration, not an amendment. Families not listed in a prior prereg's register may not be smuggled into it.

---

## 0. ID allocation

**I13.** `I12` is spent and registered (RESEARCH-LOG §23, DEAD for capital). `I10` and `I11` are consumed labels holding no row. IDs are permanent and never reused.

---

## 1. Motivation — the one mechanism that has ever worked here, never ported to crypto

Every crypto family tested in this repo has been a **trend or carry** bet:

| family | type | outcome |
|---|---|---|
| §13 IC breakout | trend | dead, indistinguishable from random entry |
| I7 structure break | trend | dead OOS, was BTC beta |
| I8 funding rank | carry + price | dead, illiquid-tail artifact |
| I9 basis carry | carry | dead, cost-bound |
| I10 cross-sectional momentum | trend | rejected at IS gate |
| I11 time-series momentum | trend | rejected at IS gate |
| §22 low-volatility | risk factor | rejected at IS gate |
| I12 selective carry | carry | OOS survived, magnitude-bound |

**Reversal has never been tested on crypto in this repo.** That is the gap.

It is also the mechanism with the only working precedent here. RESEARCH-LOG §8, the RSI2/RSI3 daily mean-reversion dip-buy that became I1, is recorded as a **NEAR-PASS**: on NSE equities, buying oversold names worked. Its weakness was breadth and an OOS t of 0.58 after honest re-costing, not a refuted mechanism.

**The structural case is stronger in crypto than in NSE, and this is the load-bearing argument.**
Binance perps carry **forced liquidations**; NSE cash equity does not. When price moves against crowded leverage, positions are closed by the exchange at market regardless of value, which mechanically pushes price past fair value. The overshoot is not a behavioural conjecture, it is a plumbing consequence of the venue. Crypto also runs 24/7 with no circuit breakers to interrupt a cascade.

This also satisfies cross-cutting lesson 11 (friction is the binding constraint) by construction rather than by hope: the strategy trades **only after extreme events**, so it is inherently selective, and the per-event move is large relative to a 16 bps round trip.

**Mechanism claim under test.** After an extreme adverse price move in a liquid crypto perp, price overshoots fair value and partially reverts over the following hours to days, by an amount exceeding round-trip friction.

---

## 2. The honest objection, stated before testing

This is the most-arbitraged effect in crypto. Every market maker on Binance runs inventory mean-reversion, and the effect may be fully priced at the horizons a retail taker can reach.

There is also a specific failure mode this repo has already seen twice: **§13 and §16b both showed that a fixed-RR bracket on a crypto signal produces a payoff distribution indistinguishable from random entry.** I13 therefore uses a fixed time exit, not a bracket, and P4 tests directly against a random-entry null.

Third, buying crashes is short volatility in disguise. It wins often and loses hugely when a crash keeps crashing. **Win rate is therefore explicitly NOT a success criterion**, and the drawdown gates in §6 exist to catch exactly this.

---

## 3. Strategy definition

Hourly bars, wide PIT-liquid perp universe.

- **Universe.** Point-in-time liquid-N by prior-year median quote volume (`i11_core.pit_universe()`), N = 50. Wide archive, 298 perp symbols available.
- **Event trigger.** At each hourly close, for each eligible symbol compute the return over the trailing `W` hours, standardised by that symbol's trailing 30-day hourly return volatility. An event fires when this z-score is at or beyond `-Z` (crash, long side) or `+Z` (spike, short side).
- **Entry.** Market at the next hourly open after the event bar. No repainting: the event uses only closed bars.
- **Exit.** Pure time exit after `H` hours. **No stop, no target** — deliberately, per §2, because brackets have twice produced random-entry-equivalent results in this repo.
- **Sizing.** Equal notional per position, at most `K` concurrent, gross capped at 1.0x. Unlevered.
- **Costs.** 8 bps per side (5 taker + 3 slip) = 16 bps round trip, plus real funding for the hours held.
- **Both sides tested separately and reported separately.** Repo history (hard rule 5, cross-cutting lesson 4) says every short-side variant has lost. That is a prior, not an exclusion.

**Exit mix, declared up front: 100% time-based.** Against the owner's stated TP/SL/trailing-SL style. Declared, not hidden.

---

## 4. Grid — IS ONLY

| parameter | values | count |
|---|---|---|
| `W` event window (hours) | 4, 12, 24 | 3 |
| `Z` z-score threshold | 2.0, 3.0, 4.0 | 3 |
| `H` hold (hours) | 4, 12, 24, 72 | 4 |
| side | long-only, short-only | 2 |

**72 cells.** `K` fixed at 10 and N fixed at 50; neither is swept.

IS 2022-01-01 to 2024-12-31. OOS 2025-01-01 to 2026-07-31.

---

## 5. Falsifiable predictions — stated BEFORE the sweep

**P1 — MECHANISM: reversal must strengthen with event extremity.**
Mean net bps per trade must increase monotonically in `Z` across 2.0 → 3.0 → 4.0, for the winning `(W, H)` combination.
A bigger dislocation must produce a bigger bounce. If the edge is flat or decreasing in `Z`, the overshoot mechanism is refuted and any profitable cell is profitable for an unidentified reason. **This is a rejection condition, not a caveat.**

**P2 — the edge must decay with horizon.**
An overshoot correction is a fast effect. Net bps per HOUR held must be highest at short `H` and decline as `H` grows. If the edge instead grows with holding time, that is drift or beta, not reversal, and the strategy is mislabelled.

**P3 — positive in all three IS years, including 2022.**
2022 was a −65% BTC bear with the largest cascades in the sample. A genuine liquidation-reversal effect must be present there. This is the analogue of I11's P1 and it killed nothing there; here it is a direct test of the mechanism's own best environment.

**P4 — must beat both nulls**, `null_random` (random entry times, matched count and horizon) and `null_flip` (direction reversed). Given §13's history, a random-entry null that matches the real signal is the specific, expected failure mode.

**P5 — not merely short volatility.**
Report the worst single trade and the full loss tail. If the strategy's profit is a large number of small wins funded by a few catastrophic losses, that must be visible and stated, not hidden inside a mean.

---

## 6. Selection rule and the IS gate

Fixed in advance, applied in order:

1. Discard cells with fewer than 50 trades in-sample.
2. Discard cells with IS `|t| < 2`. Where holds overlap, use the **overlap-adjusted** t per RESEARCH-LOG §23d (`adj_t = t * sqrt(min(eff_n, n)/n)`), never the raw per-trade t.
3. Discard cells not positive in all three IS calendar years, per P3. **This filter is applied AT the selection stage, correcting the pre-registration defect found in I12 (§23c) where the rule selected a cell the registration bar then rejected.**
4. Among survivors, take the highest IS net bps per trade.
5. Check that cell against P1, P2, P4, P5.

**If no cell survives, or the surviving cell fails P1 or P2, the verdict is REJECTED AT THE IS GATE and the OOS split is NOT READ.**

---

## 7. If the IS gate is passed

One OOS read, both sides reported separately, with: both nulls; per-year and per-regime (equal-weight index, §20 gate); overlap-adjusted t; the full drawdown profile and **return divided by |maxDD|**; symbol concentration at the 15% limit; cost stress at 12 and 20 bps per side; and the worst-trade tail from P5.

**Registration bar to beat the Ix field — set explicitly, because I12 failed here.**
The comparison target is I6: **OOS CAGR 25.6%, return per unit of drawdown 9.90.**
Note that return-per-drawdown is invariant to leverage, so a strategy cannot lever its way to this ratio; it must earn it. I12's ratio was fixed at ~6.1 at every leverage and that is why it lost.
To count as beating the field, I13 must post **OOS return/|maxDD| above 9.90** AND an unlevered-or-plausibly-levered CAGR that is competitive with 25.6%, while clearing: OOS positive, overlap-adjusted t ≥ 3, positive in every calendar year, beats both nulls, and survives the cost stress.

---

## 8. Expected failure modes, recorded in advance

- **Most likely: the effect exists but is smaller than 16 bps round trip** at the horizons reachable by a taker, especially at Z = 2 where events are common. The Z = 4 cells may show the edge but with too few events to measure.
- **Second: the random-entry null matches the real signal**, as in §13. That would mean the z-score trigger carries no information and the apparent edge is bracket or horizon geometry.
- **Third: it works in 2022 and dies after**, as liquidation infrastructure matured and market-making capital grew. That would show as a failed P3-analogue out of sample rather than in sample.
- If P1 fails (no gradient in Z) the honest conclusion is that this is not a cascade-overshoot effect at all, and the family should be abandoned rather than re-parameterised.
