# Pre-registration — I14, short-premium NIFTY structures (defined-risk first)

**Locked: 2026-08-20, BEFORE any backtest of this family was run.**
**Author: research session "profitable I8".**
**Predecessors this session: PREREG-I11 (families A, B rejected), PREREG-I12 (I12 registered, DEAD for capital), PREREG-I13 (rejected).**

---

## 0. ID allocation

**I14.** `I12` is registered (§23). `I13` is spent on the rejected cascade-reversal family (§24). `I10`, `I11`, `I13` are consumed labels holding no registry row. IDs are permanent and never reused.

---

## 1. Motivation — the largest untested asset in the repo

Two facts justify this family over another crypto attempt.

**First, short premium has never been tested here.** Searching 2,900 lines of `RESEARCH-LOG.md` returns **zero** mentions of straddle, strangle, short premium, or iron condor. Both prior options studies were option *buying*: §4 (CE-only momentum, DEAD) and §11 (ITM divergence, DEAD/watchlist). Option selling is the structurally opposite trade — positive expectancy from theta and variance risk premium rather than from direction — and it is the dominant strategy class in Indian retail algo trading, which the owner already knows well.

**Second, §4's killer is already solved.** §4 died because entry implied volatility was unmodelled, making the +703% replay fiction (cross-cutting lesson 9). `dhan_options_1m` holds **actual traded 1-minute OHLC** for NIFTY and BANKNIFTY, WEEK and MONTH expiries, strikes ATM-10 to ATM+10, both sides, 2021-07-08 to 2026-07-08, with `spot`, `iv`, `oi` per bar. Every price in this backtest is a price that traded. No IV model is used anywhere.

**Third, and this is why it is worth the effort: it matches the owner's stated exit style.** Every winner in this repo exits on the clock (I2/I4/I5/I6 take 94-96% next-day-open time exits) which directly contradicts how the owner actually trades (TL / SL / trailing-SL, RESEARCH-LOG §15). A short-premium structure with a stop-loss is the first family tested here whose native exit mechanism is a stop, not a clock. If it works, it is usable as-is rather than requiring a style compromise.

**Fourth, the class's canonical property is exactly the axis this session needs.** I6 is beaten on **return per unit of drawdown** (9.90), not on absolute return. Defined-risk short premium is characterised by high win rate and capped loss, which is the shape that produces a high ratio.

**Mechanism claim under test.** NIFTY index options carry a variance risk premium: implied volatility systematically exceeds subsequent realised volatility, so a delta-neutral short-premium structure held into expiry earns a positive return net of Indian costs, and a defined-risk version of it earns a better return per unit of drawdown than an undefined-risk version.

---

## 2. The honest objections, stated before testing

**Objection 1 — short premium is picking up pennies in front of a steamroller.** It shows a high win rate and a smooth equity curve until one gap destroys months of gains. This is the single most common way a short-vol backtest lies. §5 of this document therefore makes tail behaviour a *rejection condition*, not a footnote, and §6 requires the worst single day to be reported before any headline number.

**Objection 2 — this is a crowded retail trade in India.** AlgoTest and its peers have productised exactly these structures. If an edge survives, the honest expectation is that it is thin and concentrated in specific times of day, not large and general.

**Objection 3 — the repo has refuted trailing stops twice** (§8b chandelier, §11 options step-trails). This family therefore uses a **fixed** stop as a percentage of premium collected, never a trailing stop. Any trailing variant would be a separate strategy needing its own ID.

**Objection 4 — 2024-06-04 (election day) and similar gaps are in-sample.** That is a feature, not a problem, but it means a strategy that survives only by having avoided such days by luck must be caught. §5's P3 tests this directly.

---

## 3. Strategy definition

Underlying **NIFTY** only for selection (BANKNIFTY held back as an out-of-family confirmation set, never used for selection).

- **Structure, two variants, both tested:**
  - `naked`: sell ATM call + ATM put (short straddle).
  - `ironfly`: sell ATM call + ATM put, **buy** protective wings `WING` strikes out on each side. Defined risk. This is the primary variant per §1.
- **ATM definition:** the strike closest to `spot` at the entry minute, using the `spot` column, evaluated on the entry bar only. No lookahead.
- **Entry:** at a fixed clock time `ENTRY` on a day with `DTE` days to expiry. Fills at the entry bar's close, both legs simultaneously.
- **Exit, whichever comes first:**
  - **stop-loss** when combined premium of the short legs rises to `SL` x premium collected;
  - **target** when combined premium falls to `(1 - TP)` x premium collected;
  - **square-off at 15:15 IST** on the entry day (intraday only, no overnight carry).
- **Costs:** per-leg brokerage and slippage on the options premium route already used by I3 (`options_premium_rt`, Rs 0.25/side, validated to survive Rs 1/side). A naked straddle is 2 legs in + 2 out; an iron fly is 4 legs in + 4 out. STT on the sell side is charged per the existing model. **Costs are charged on every leg, including wings.**
- **Sizing:** 1 lot per signal for the trade-stream study. Capital curves are reported separately at **Rs 5L and Rs 50L** using real margin (see §7), never assumed.

**Exit mix, declared up front: SL / target / 15:15 square-off.** This is the first family in the repo whose primary exit is a price level rather than a clock, and it is therefore the first that is stylistically native to the owner.

---

## 4. Grid — IS ONLY

| parameter | values | count |
|---|---|---|
| `ENTRY` entry time IST | 09:30, 10:15, 11:00, 12:15 | 4 |
| `DTE` days to expiry | 0 (expiry day), 1, 2 | 3 |
| `SL` stop, x premium collected | 1.3, 1.6, 2.0 | 3 |
| `TP` target, fraction of premium captured | 0.35, 0.60, none | 3 |
| structure | `ironfly` (WING=5), `naked` | 2 |

**216 cells.** `WING` is fixed at 5 strikes and is NOT swept. Underlying fixed to NIFTY, weekly expiry.

IS 2022-01-01 to 2024-12-31. OOS 2025-01-01 to 2026-07-08 (capped at the archive's end).

**Multiple-testing control:** with 216 cells, Benjamini-Hochberg at q=0.05 across all cells actually run is applied to IS t-statistics before any cell is called significant, as §16e did for I7's 270 cells. A cell that does not survive BH is not eligible for selection.

---

## 5. Falsifiable predictions — stated BEFORE the sweep

**P1 — the stop must earn its place.** Cells with a tighter `SL` must post a better return per unit of drawdown than otherwise-identical cells with a looser `SL`. If the ratio is flat or improves as the stop loosens, then the stop is decorative and the strategy is simply short volatility being paid for bearing tail risk. That would make it a fundamentally different (and worse) proposition than advertised, and is grounds for rejection.

**P2 — defined risk must beat undefined risk on the ratio.** `ironfly` must post a better return per unit of maximum drawdown than `naked` at matched (ENTRY, DTE, SL, TP), even though its absolute return will be lower because the wings cost premium. If wings do not improve the ratio, the entire §1 rationale for preferring defined risk collapses.

**P3 — TAIL TEST, the primary kill condition.** The strategy must survive its worst days without ruin. Specifically: after removing the **best 5 trading days**, the strategy must remain net positive in-sample; and the **worst single day** must not exceed **25% of peak equity** at the Rs 5L sizing. A short-premium book that fails either test is not tradeable regardless of its mean, and is rejected outright.

**P4 — must beat a matched null.** `null_random_day`: enter the same structure at the same clock time on randomly chosen eligible days, matched trade count. This tests whether `DTE` selection carries information or whether the return is simply the variance risk premium available on any day. **A null that matches the real result does not necessarily kill the family** — harvesting an unconditional risk premium is a legitimate strategy — but it must be reported honestly as "unconditional premium capture" rather than as a timing edge.

**P5 — positive in every calendar year, including 2024.** 2024 contains the 2024-06-04 election gap, the largest single-day index move in the sample. A short-premium strategy that is negative in 2024 has failed its most important stress in-sample.

---

## 6. Selection rule and the IS gate

Fixed in advance, applied in order. **The registration bar's constraints are applied AT the selection stage**, correcting the defect found in I12 (§23c).

1. Discard cells with fewer than 50 trades in-sample.
2. Discard cells failing **P3** (the tail test).
3. Discard cells not positive in all three IS calendar years (P5).
4. Discard cells not surviving Benjamini-Hochberg at q=0.05 across the 216 IS t-statistics.
5. Among survivors, take the highest **IS return per unit of maximum drawdown** — not the highest return. This is the axis the family is being proposed on, so it is the axis selection uses.
6. Check the chosen cell against P1, P2, P4.

**If no cell survives steps 1-4, the verdict is REJECTED AT THE IS GATE and the OOS split is NOT READ.**

Reporting requirement regardless of outcome: the worst single day, the 5th-percentile day, and the full loss tail must appear in the write-up **before** any headline return figure.

---

## 7. If the IS gate is passed

One OOS read, with: both variants reported separately; per-year and per-regime; the full tail profile from P3; the P4 null; cost stress at Rs 1/side; **BANKNIFTY as an out-of-family confirmation set** (never used in selection); and capital curves at **Rs 5L and Rs 50L using real SPAN+exposure margin**, not notional assumptions.

Margin must be computed, not guessed: an iron fly's margin benefit versus a naked straddle is the difference between roughly Rs 50-80k and Rs 1.8-2.2L per lot at current index levels, which changes lot counts by 3x and therefore changes the capital curve materially. If a margin model cannot be built from data on hand, the capital curve must be reported as a range with the assumption stated, not presented as precise.

**Registration bar to beat the Ix field.** The comparison target is I6 measured **day-by-day**, which is **10.903**, not the published trade-sequence 9.90 (§25b — using the wrong baseline would manufacture a false win). To count as beating the field, I14 must post:
- OOS return per unit of maximum drawdown **above 10.903**, measured day-by-day on the same convention;
- positive in every calendar year;
- survival of the P3 tail test out of sample;
- a fundable capital curve at Rs 5L.

Note that return-per-drawdown is invariant to leverage, so this ratio cannot be manufactured by sizing (§25).

---

## 8. Expected failure modes, recorded in advance

- **Most likely: the edge is real but thin and the tail is fat.** Short premium in a crowded market should yield a modest positive mean with occasional large losses. P3 exists to decide whether that tail is survivable rather than to hide it.
- **Second: the null matches.** If random-day entry earns the same as DTE-selected entry, this is unconditional variance-risk-premium capture. That is still potentially useful but it is a different claim, and must be labelled as such.
- **Third: it works in-sample and dies in 2025-26** as more retail capital crowded the same structures. That would show as an OOS failure after a clean IS.
- **Fourth: margin makes it unfundable at Rs 5L.** A strategy that needs 8 lots to be meaningful and can only fund 1 is not a Rs 5L strategy, however good its bps.
