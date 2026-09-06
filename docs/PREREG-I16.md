# Pre-registration - I16, NSE equity: cash-intraday cross-sectional reversal (Family A) and overnight cross-sectional selection (Family B)

**Locked: 2026-08-23, BEFORE any backtest of either family was run.**
**Author: research session "equity market re-entry".**
**Predecessors: `docs/PREREG-I13.md` (rejected at the IS gate, RESEARCH-LOG §24), `docs/PREREG-I14.md` (short-premium NIFTY structures, locked, not yet run), `docs/PREREG-I15.md` (crypto futures term-structure carry, locked, not yet run).**

This is a NEW pre-registration, not an amendment to any of the above.
Everything below - the mechanism claims, the strategy definitions, the grids, the falsifiable predictions, and the selection rules - is fixed now, before any I16 code runs.
The OOS split is not to be touched until a family passes or fails its IS gate in §7.

This document returns the repo to NSE equities after seven consecutive crypto arms (I7-I15), of which exactly one (I12) ever survived an OOS read and none earned capital.

---

## 0. ID allocation

This document proposes **I16** as the next integer, but does not allocate it.
Per `STRATEGY-REGISTRY.md`'s ID-convention section, that file is the only place an ID is allocated, and nothing is an `Ix` until it has a row in its table.

State of nearby IDs as of this writing:

- `I13` is a consumed label holding no row - rejected at the IS gate, OOS never read (RESEARCH-LOG §24).
- `I14` was allocated in `docs/PREREG-I14.md` but has never been run, so it is neither consumed nor registered.
- `I15` was allocated in `docs/PREREG-I15.md` but has never been run, so it is neither consumed nor registered.
- `STRATEGY-REGISTRY.md`'s "Next free ID: I13" pointer is stale and should be corrected to I17 when this document's row is written.

If both families survive, the one with the better OOS return / |maxDD| takes **I16** and the other takes **I17**.
If exactly one survives it takes **I16**.
If neither survives, **I16** becomes a consumed label with no row, recorded in RESEARCH-LOG.

---

## 1. Motivation - what question each family answers

The owner's standing question is twofold: whether the repo's winning strategy works in the **equity market**, and whether a strategy can be built that **clears every house gate**.
The first half is a vehicle question and is already largely settled against cash equity; this document tests the one cash route that settlement did not close.
The second half is a signal question, and this document attacks it at the one place the repo's own decomposition says the edge actually lives.

### Family A - the last untested cash-equity route

`docs/VEHICLE-DECISION.md` (2026-08-20) settled that cash **delivery** cannot carry any Ix strategy: STT is 0.10% on both sides, a 20 bps fixed toll, against a gross edge of roughly 24 bps.
That document also observed that cash **intraday** is the cheapest statutory route in India at 7.06 bps round trip, cheaper than stock futures at 10.35 bps, and dismissed it on the grounds that "there is no intraday edge to spend it on."

That dismissal is correct on the evidence but narrow in scope.
Every intraday test in this repo - twelve or more of them across §1, §5a, §5c, §8, §9a, §9b, §11, §12, §13 - was a **directional, single-name, trend-or-breakout** structure: 4-condition confluence, Supertrend flips, floor pivots, opening gap fade, inside-candle breakouts, tight-stop ICT stacks.
Not one was a **cross-sectional, market-neutral, relative-value** construction.
That is a different mechanism with a different economic source: it is paid for supplying liquidity to uninformed intraday order flow, not for forecasting direction.

Family A tests it once, properly, and then cash equity is closed for good either way.

### Family B - attacking the half of the edge that has never been optimised

RESEARCH-LOG §14i is the most consequential decomposition in this repo and it has never been acted on.
Measured on I6's own signals:

- A blanket overnight long on the same universe **loses 5.6 bps/night**. There is no free overnight beta in Indian equities.
- On the exact (symbol, date) pairs I6's CHoCH signal selects, even a naive 15:15-close entry earns **+8.9 bps at t 3.73**, roughly 58% of I6's headline edge.
- The incremental value of I6's actual intraday entry mechanics over that naive entry is **+4.5 bps IS (not significant) and +10.8 bps OOS (t 1.91, marginal)**.

The load-bearing question is therefore **which symbol to hold overnight on which day**, not when during the day to enter.
Years of work in this repo went into entry mechanics - retest versus market versus IFVG windows, pivot sizes, ADX thresholds - which §14i shows is the smaller half.

Family B holds entry timing fixed at the 15:15 close and puts all of the modelling into selection, using **features that have never been used as a signal anywhere in this repo**.

### Why this is the plausible route to clearing every gate

I6, re-priced under the Budget 2026 STT hike, is **OOS +14.6 bps at t 2.75**, below the house t≥3 bar, with 2022 at +0.5 bps (t 0.08).
Its weakness is statistical power, not sign: n=846 over the OOS period.
A daily cross-sectional selection taking M names per session generates 2,000-5,000 OOS trades against I6's 846.
At n=3,750 and a per-trade standard deviation near 200 bps, a net edge of only +12 bps/trade produces t≈3.7.
The gate I6 misses is exactly the gate that trade count buys, **provided the per-trade edge is real**.

---

## 2. Prior art - what this extends, and what is deliberately not repeated

| prior work | relation to I16 |
|---|---|
| RESEARCH-LOG §14i (naive-entry decomposition) | Family B's direct parent. §14i measured the naive 15:15 entry on I6's selection; Family B replaces the selection and keeps the naive entry. |
| RESEARCH-LOG §14 (I6, PIT-160 universe, equal-notional) | Family B reuses I6's universe construction (`i6_costs.pit_ranks`), tiered slippage (`i6_costs.TIERS`), and sizing convention verbatim, so results are directly comparable to I6. |
| `docs/VEHICLE-DECISION.md` §1 | Establishes cash delivery is unpayable and cash intraday is the cheapest route. Family A is the test that section explicitly declined to run. |
| RESEARCH-LOG §1, §5a, §5c, §8, §9, §12, §13 (intraday graveyard) | All directional single-name structures. Family A is not any of them and must not be confused with them; §8's gap fade is the nearest relative and was single-name, unhedged, and not residualised. |
| RESEARCH-LOG §12 (ICT cross-sectional alpha) | Found +5-7 bps of genuine cross-sectional alpha that could not pay two legs of futures cost (~14.8 bps). That is a direct warning to Family A about the two-leg cost bar and is priced into §7's gate. |
| RESEARCH-LOG §5d, §10, §12c (HTF / VWAP / EMA / 52wk "obvious trend" gates) | Seven independent failures. Family B uses no confirmation gate of this kind; its features are participation and dispersion measures, not trend-agreement filters. |
| RESEARCH-LOG §14h (mirrored SMC short) | Short overnight loses -36.4 bps IS / -21.9 OOS, negative in all five years. Family B is long-only by construction. Family A's short leg is a hedge inside a dollar-neutral book, not a directional overnight short, and is a different object. |

**Data never used as a signal anywhere in this repo, and used here for the first time:**

- `data/sec_bhavdata/{YYYYMMDD}.csv.gz` - `DELIV_PER`, the exchange-published delivery percentage, daily, all NSE series, 2021-07-08 onward. A direct proxy for the share of a day's volume that was real transfer of ownership rather than intraday churn.
- `data/idx_1m/INDIAVIX.parquet` - intraday VIX, used only as a pre-registered regime split in reporting, never as a selection feature.

**Data checked and confirmed absent, so not used:** sector/industry membership mapping, index membership history, fundamentals, shareholding, bulk/block deals, FII/DII history (live snapshot only, starts 2026-08-12).
Any sector-relative construction is therefore out of scope for I16 and is not to be added mid-study.

---

## 3. The honest objections, stated before testing

1. **The intraday graveyard is twelve deep.** Family A's prior is poor and the base rate says it fails. Its purpose is to close the question, not to be believed in advance.
2. **Family A's cost bar is brutal and doubled by the second leg.** Each position pays roughly 7.06 bps statutory plus 5-20 bp/side of measured cash slippage by liquidity rank (RESEARCH-LOG §14b). A dollar-neutral pair must clear roughly 40 bps of gross spread. §12 already found +5-7 bps of real cross-sectional alpha dying on exactly this arithmetic.
3. **Family B's features may just be beta in disguise.** A "volume surge" or "big residual move" selector can load on high-beta names and harvest market drift rather than selection alpha. The blanket control (A6/B6) and the residualisation exist to catch this; if the winning arm's edge disappears once beta-neutralised in reporting, it is beta, not alpha.
4. **Delivery percentage is a lagged daily figure.** It is known only for D-1 at the moment of selection on D. If the effect is real but decays within a day, this construction cannot capture it and will show nothing. That is a genuine failure mode, not a bug.
5. **Both families are clock exits.** Neither is a TP/SL/trailing-SL strategy. This is stated up front per the house rule, and §6's exit-mix reporting is mandatory. The owner should read a positive result here as confirmation that this repo's edges keep being clock edges, not as a strategy matching his stated style.
6. **Twenty-plus cells invite multiple-testing bias.** §7's gate demands IS t≥3 rather than the usual t≥2, and applies the registration bar's constraints at the selection stage rather than after it, per cross-cutting lesson #17.
7. **Family B could beat I6 for a boring reason: more trades.** A higher t-stat on a lower per-trade edge is a real improvement in statistical confidence but not necessarily in tradeable return. §8's report must therefore lead with ₹50L CAGR and return/|maxDD| against I6, not with the t-stat.

---

## 4. Strategy definitions

### Shared conventions

- **Split:** IS 2022-01-01 to 2024-12-31. OOS 2025-01-01 to 2026-07-03 (the 1m archive ends 2026-07-03).
- **Universe:** point-in-time top-N by prior-calendar-year median daily traded value, via `i6_costs.pit_ranks()`. Never `results/liquid_universe.json`, which is full-period and leaks.
- **Bars:** `data/1m/{SYM}.csv.gz` loaded through `engine/data.py::load_1m(ca_adjust=True)`. Corporate-action adjustment is mandatory.
- **Closed candles only.** Every feature is computed from bars that have closed strictly before the decision timestamp. No feature reads the bar it trades on.
- **Slippage:** liquidity-rank-tiered, from `i6_costs.TIERS`, futures schedule for Family B and the measured cash schedule (5/8/9/12/16/20 bp/side by rank bucket, RESEARCH-LOG §14b) for Family A.
- **Costs:** `engine/costs.py` routes only. Family A uses `intraday_equity`. Family B uses `futures`.
- **No stops, no targets, in either family.** Exits are unconditional and time-based. This is deliberate: it makes the exit mix trivially 100% time and isolates selection as the only source of P&L.
- **Costing convention for the trade stream:** ₹1,00,000 notional per position, the house convention used for every figure in `STRATEGY-REGISTRY.md`, so I16's per-trade bps are directly comparable to I6's. Real-size effects (futures lot granularity, brokerage amortisation) enter only in §8's ₹50L capital curve, never in the IS gate.
- **Reporting unit.** Family B reports net bps per position. Family A reports net bps per leg **and** the spread figure `(r_long - r_short)/2` net of both legs' costs, because those two numbers differ and quoting only the friendlier one would be dishonest. The IS gate in §7 is applied to the per-leg figure.

- **F&O ban list.** A symbol in `data/fo_secban/` for a date is excluded from **both** families on that date. For Family A the reason is that the short leg would be unborrowable; for Family B the reason is that no new futures position can be opened in a banned name. The number of trades this removes must be reported.

**Clarification added 2026-08-23, before any I16 code ran:** the four bullets above fix measurement units and one tradeability constraint. No selection rule, grid, prediction, or gate was changed.

### Family A - cash-intraday cross-sectional residual reversal

Mechanism claim: within a session, a stock whose price moves sharply against its market beta on transient order-flow pressure over-extends, and part of that idiosyncratic move reverts before the close. The trade supplies liquidity to that flow and is paid the reversal.

Definition, evaluated once per trading day:

1. At formation time `T1`, for every symbol in the PIT top-N universe, compute the residual return
   `e_i = log(px_i(T1) / prevclose_i) - beta_i * log(nifty(T1) / nifty_prevclose)`.
2. `beta_i` is estimated on the 60 prior trading days of daily close-to-close returns against NIFTY, winsorised to [0.3, 2.5], re-estimated monthly, strictly point-in-time.
3. Cross-sectionally rank `e_i` over the eligible universe that day.
4. Enter at the first 1m bar at or after `T1`, at that bar's open.
5. Exit every position at 15:15 the same day, at that bar's open.
6. Symbols in the F&O ban list for that date (`data/fo_secban/`) are excluded, since a real book could not short them.

Book construction, by cell:

- `LS` - long the bottom decile of `e_i`, short the top decile, equal notional per name, dollar-neutral.
- `LONLY` - long the bottom decile only, no short leg.

### Family B - overnight cross-sectional selection, stock futures

Mechanism claim: the overnight session in Indian equities is not uniformly profitable (blanket is -5.6 bps/night) but is strongly conditional, and the conditioning information is same-day participation and dispersion, observable at 15:15.

Definition, evaluated once per trading day:

1. At 15:15 on day D, for every symbol in the PIT top-N universe, compute the five features below, all from data closed strictly before 15:15 on D.
2. Rank by the arm's selector, take the top M names.
3. Enter long at the 15:15 bar's open, equal notional per name.
4. Exit at the next session's first bar open (`engine/sim.py::simulate_next_open` semantics).
5. Long-only. Hard rule 5's short-side test is satisfied by arm B7 below, which is run and reported but is not eligible for selection.

Features, all point-in-time at 15:15 on D:

| id | feature | definition |
|---|---|---|
| F1 | `resid_ret` | `log(px(15:15)/prevclose) - beta * log(nifty(15:15)/nifty_prevclose)`, beta as in Family A |
| F2 | `deliv_pct` | `DELIV_PER` for day D-1 from `sec_bhavdata`, expressed as that symbol's own trailing-60-session percentile |
| F3 | `rvol` | cumulative volume 09:15-15:15 on D divided by the trailing 20-session median of the same measure |
| F4 | `atr_pct` | daily ATR(14) through D-1, divided by the D-1 close |
| F5 | `dist_hi` | `(20-session high through D-1 - px(15:15)) / (atr_pct * px(15:15))` |

`F4` and `F5` are **diagnostic only** and are not selectors in their own right.
`F4` appears as a restriction in arm B6; `F5` is computed and reported so the winning arm can be described (are these breakout names or pullback names?), but no arm ranks on it.
This is deliberate: proximity-to-high is exactly the "obvious established uptrend" gate that has failed seven independent times in this repo (§5d, §10, §12c), and adding it as a selector would be re-running a dead end.

---

## 5. Grids - IS ONLY

Every cell below is run on IS only. The OOS split is not touched until §7 resolves.

### Family A grid - 8 cells

| axis | values |
|---|---|
| `T1` formation time | 11:15, 12:15 |
| book | `LS`, `LONLY` |
| delivery conditioner | off; or restrict candidates to the bottom half of `F2` (low-delivery = churn-driven moves) |
| universe width N | 100 (fixed) |

### Family B grid - 24 cells, plus 2 controls

| axis | values |
|---|---|
| selector arm | B1 = top M by F1 (momentum) · B2 = bottom M by F1 (reversal) · B3 = top M by F2 (delivery) · B4 = top M by F3 (volume surge) · B5 = top M by `z(F1)+z(F2)+z(F3)` equal-weight composite · B6 = top M by F1 restricted to `F4` below its universe median (low-vol) |
| M | 10, 20 |
| universe width N | 100, 160 |

Controls, not eligible for selection:

- **B0 (blanket)** - long every eligible name every night, N=160. Must reproduce RESEARCH-LOG §14i's -5.6 bps/night.
- **B7 (mirrored short)** - the winning arm's selector, sign-flipped, short-side. Run to satisfy hard rule 5. Expected to lose per §14h.

No weight is fitted anywhere. B5's composite is equal-weight by construction and is not to be re-weighted after seeing results.

---

## 6. Falsifiable predictions - stated BEFORE anything runs

Recorded so the mechanism can be wrong in a way that is visible, not merely unprofitable.

**Harness validity (both families):**

- **P0.** Control B0 lands in the interval [-12, 0] bps net per night on IS. If it does not reproduce §14i's -5.6 bps, the harness disagrees with a published repo result and the study stops until that is reconciled. A profitable B0 would mean the harness is broken, not that blanket overnight works.

**Family A:**

- **P1.** The gross reversal must be monotone in the extremity of the residual: the top-5% bucket of `|e_i|` reverts more, in gross bps, than the top-10% bucket, which reverts more than the top-20%. A flat or inverted gradient means there is no liquidity-provision effect and any positive cell is noise.
- **P2.** The later formation time (12:15) must show a smaller gross reversal than 11:15, because less of the session remains for reversion. An inverted result means the effect is a close-of-day artifact, not reversal.
- **P3.** Family A's gross spread must exceed 40 bps for the `LS` book to have any chance of clearing two legs of cash cost. If the best cell's gross spread is under 40 bps, Family A is dead on arithmetic regardless of its t-statistic.

**Family B:**

- **P4.** Selectivity must pay: for the winning arm, M=10 must beat M=20 in net bps per trade. If a wider selection earns more per trade, the ranking carries no information and the result is a universe effect.
- **P5.** If F2 (delivery) carries information, the effect must be monotone across delivery quintiles, not confined to the top bucket. A single-bucket effect with a flat middle is a small-sample artifact.
- **P6.** The winning arm must beat B0 by at least 15 bps per night on IS. Anything less is not selection, it is the overnight session.
- **P7.** The winning arm's IS edge must survive dropping its ten highest-contributing symbols and stay positive.

---

## 7. Selection rule and the IS gate

Applied per family, independently. Constraints from the registration bar are applied **at** the selection stage, not after it, per cross-cutting lesson #17.

A cell is **eligible** only if, on IS, all of the following hold:

1. Net bps per trade > 0 after full costs and tiered slippage.
2. Per-trade t-statistic **≥ 3** (raised from the usual 2 because the grid has 8 and 24 cells respectively).
3. Positive in **all three** IS calendar years (2022, 2023, 2024).
4. Positive after dropping the ten highest-net-contribution symbols.
5. Overlap-adjusted t is not required for Family B (holds are non-overlapping by construction, one night each) but **is** required for Family A if any cell holds positions across the formation-to-exit window of another - report `count_overlaps()` regardless.

**The family's IS gate is passed** if at least one cell is eligible AND P0 holds AND the family's own mechanism predictions hold: P1 and P3 for Family A, P4 and P6 for Family B.

**Selection among eligible cells:** the highest IS per-trade t-statistic. Ties broken by higher net bps, then by wider N (preferring the more diversified book, per §14's finding that width, not filtering, is what fixed I2).

**If no cell is eligible, or the mechanism predictions fail, the verdict is REJECTED AT THE IS GATE and that family's OOS split is NOT read.**
A family can fail while the other passes; they are scored separately.

---

## 8. If an IS gate is passed

The single selected cell per surviving family is run **exactly once** on OOS, with no parameter free to move.

Mandatory reporting, in this order:

1. **₹50L capital curve** - CAGR, max drawdown, return / |maxDD|, against I6's registered 7.95 on the same drawdown methodology. This leads the report, not the t-statistic (objection 7).
2. Per-trade net bps, t-statistic, n, PF.
3. Per-calendar-year breakdown, all five years 2022-2026.
4. Per-regime breakdown, BULL/BEAR/FLAT per `scripts/regime_analysis.py`.
5. Drop-top-10 symbols, recomputed net and t.
6. Both null controls - direction-flipped and randomised-entry, per the `i7_core.py` pattern - which the real result must beat.
7. **Exit mix**, stated explicitly. Both families are 100% time exits by construction; this must be written plainly rather than implied.
8. Break-even slippage per side, against the schedule actually charged.
9. Family A only: the cash-versus-futures route comparison on the same trades, since Family A is the repo's first cash-native strategy.
10. Family B only: the same trades re-priced on cash delivery, closing the "equity market" question for the new signal as well as the old one.

**The registration bar for a row in `STRATEGY-REGISTRY.md` is unchanged:** OOS t ≥ 3, all five years positive, positive on the liquid/PIT universe at the measured slippage schedule, and drop-top-10 positive.
A family that passes its IS gate but misses this bar gets a `DEAD` row with its honest numbers, exactly as I12 did.

---

## 9. Known risks

- Family A shorts single-name cash intraday. Real-world availability, MIS margin, and the F&O ban list all constrain this; the ban-list exclusion is modelled, availability is not. Treat Family A's short leg as optimistic.
- Family B's B3 arm depends on `sec_bhavdata` parsing being correct for symbol-name changes over 2022-2026. A silent join failure would show as missing data, not as a wrong number, and the trade count per day must be logged to catch it.
- The 1m archive ends 2026-07-03, so OOS 2026 is a half year. Per-year 2026 figures carry roughly half the usual power and must be labelled as such.
- Both families trade daily and generate high turnover. Family B at M=20 and N=160 places 20 orders a night; the participation-rate slippage model is the single largest unmeasured risk, exactly as it is for I6.

## 10. What would make this fail, expected in advance

- Family A fails P3 on arithmetic - the gross spread is real but under 40 bps - and dies exactly where §12's cross-sectional alpha died. This is the single most likely outcome in this document.
- Family B's arms all reduce to F1 momentum, F2 and F3 add nothing, and the result is a slightly better-powered restatement of I6 rather than a new edge.
- Family B passes IS on a 2022-24 midcap-bull artifact and dies OOS, which is the canonical failure in this repo (§3, and I7's five-attack IS survival followed by an OOS death).
- Delivery percentage turns out to be mechanically collinear with liquidity rank, so F2 is a universe-width proxy rather than a participation signal.

---

## 11. OUTCOME (recorded 2026-08-23, after execution)

**Both families REJECTED AT THE IS GATE. The OOS split was never read.**
`I16` is a consumed label holding no row in `STRATEGY-REGISTRY.md`.
Full numbers: RESEARCH-LOG §27. Results: `backtest/results/i16_fam{A,B}_is.{json,md}`.

| family | verdict | decisive failure |
|---|---|---|
| A - cash-intraday cross-sectional residual reversal | REJECTED | P3 failed on **sign**: best gross spread -41.8 bps (continuation), not the +40 required. Zero-cost diagnostic still -3.84 bps/leg (t -3.03), so the mechanism claim is wrong in direction, not merely unpayable. |
| B - overnight cross-sectional selection | REJECTED | No eligible cell. Best cell (B1, momentum, M=10 N=100) reached +6.48 bps t 4.84 but failed drop-top-10 (-1.45) and 2022 (-7.97). |

**Scoring this document's own predictions, honestly:**

| prediction | outcome |
|---|---|
| P0 harness validity | **PASS** - B0 blanket read -9.52 bps/night, inside the [-12, 0] band, consistent with §14i's -5.6. |
| P1 reversal monotone in extremity | **FAIL as written.** Magnitude is monotone but the sign is inverted; it is continuation that scales with extremity. |
| P2 later formation reverts less | **FAIL as written**, for the same sign reason. In magnitude the continuation does decay from 11:15 to 12:15, as a decaying-continuation story predicts. |
| P3 gross spread >= 40 bps | **FAIL** - the arithmetic kill-switch fired, exactly as §10 predicted it would. |
| P4 selectivity pays (M=10 > M=20) | **PASS** - +6.48 versus -0.11. The ranking does carry information. |
| P5 delivery monotone across quintiles | **PASS on monotonicity, INVERTED on sign.** High delivery predicts worse overnight returns, cleanly, at t -7.2 to -22.6. |
| P6 best arm beats blanket by >= 15 bps | **PASS** - +16.0 bps. |
| P7 best arm survives drop-top-10 | **FAIL** - +6.48 becomes -1.45 (t -1.17). |

**§10 predicted this outcome.** Two of the four failure modes written down in advance are what actually happened: Family A "dies exactly where §12's cross-sectional alpha died", and Family B "passes IS on a 2022-24 midcap-bull artifact".

**What this pre-registration got right structurally.**
§7 applied the registration bar's constraints at the selection stage rather than after it, per cross-cutting lesson #17.
That is what killed B1, whose t of 4.84 would have passed a naive t>=3 gate.
The design saved an OOS read on a concentrated Adani-and-PSU book.

**One motivating premise of this document was itself wrong.**
§1's Family A rationale cited a post-breakout intraday drag of 11-14 bps from RESEARCH-LOG §26.
That figure was slippage-inclusive; the raw drift is **positive** (+7.6 IS / +10.4 OOS bps).
§26 has been corrected.
Family A was run on the locked specification regardless, and independently found continuation - the same sign as the corrected figure.
The pre-registration was executed faithfully despite resting partly on a mismeasurement, which is the intended behaviour: the fix belongs in the next document, not in this one.
