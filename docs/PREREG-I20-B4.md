# Pre-registration — I20-d ("I20-B4"), overnight top-10 relative-volume cross-sectional selector, stock futures

**Locked: 2026-08-24, BEFORE any OOS (2025-26) scoring of this arm. No 2025-26
number appears anywhere in this document; every figure quoted is IS-only and was
published 2026-08-23 under `docs/PREREG-I16.md`'s lock.**
**Author: research session "I20-x" (owner-directed slot).**
**Predecessors: `docs/PREREG-I16.md` Family B (rejected at the IS gate,
RESEARCH-LOG §27a), `docs/PREREG-I20A.md` (labeling precedent), RESEARCH-LOG §27a
(B4 = the strongest near-miss), VEHICLE-DECISION.md (futures vehicle).**

---

## 0. ID / labeling note

**Label: I20-d** (file handle `PREREG-I20-B4.md`). The owner directed this
session's output into an **I20-x sub-slot**; this follows the precedent of
`PREREG-I20A.md`, where the owner explicitly re-assigned the consumed `I20`
integer for a session series with letter sub-variants (`I20-a` delivery-spike
continuation, `I20-b` PEAD-lite DEAD at its IS gate, `I20-c` announcement-pop
fade DEAD at its IS gate). **I20-d is the next sub-slot in that owner-mandated
series.** The registry's standing line lists `I20` among labels "never to be
reused"; both this document and PREREG-I20A proceed only under explicit owner
instruction recorded in-file, and the registry note must be updated when this
arm's outcome is recorded.

**B4 remains intellectually an I16-Family-B arm.** Its mechanism, grid position
(24-cell grid, cell B4/M=10/N=100), harness and IS numbers were all produced
under PREREG-I16's lock; nothing here re-selects, re-tunes or re-runs them. What
is new — and the only thing this document locks — is the decision rule for the
one OOS read the registry requires before B4 can earn any row.

Registry discipline per lesson 46 (concurrent writers): re-read
STRATEGY-REGISTRY's ID-convention section immediately before recording this
arm's outcome. If it passes §5, the registry row carries label **I20-d** with
lineage noted ("I16-Family-B arm B4"). If it fails, record DEAD/consumed in
RESEARCH-LOG with the honest OOS numbers.

## 1. Motivation and mechanism claim

Why this arm and not the I16 grid's higher-t cell: §27a's verdict was that B1
(momentum) had the highest t (4.84) but failed two conditions, while **B4 (top M
by relative volume, M=10, N=100) fails exactly one** — net +5.02 bps at t 3.52
(clears the house IS-gate bar t>=3), n=6,160, and it **passes drop-top-10 at
+0.18, the only arm in the entire 24-cell grid that does**. Its single failure is
2022 at −2.18 bps. The registry's 2026-08-23 note records the sanctioned path:
B4 "needs its own pre-registration and its own OOS read." That read has never
been spent. This document spends it exactly once, under a rule fixed here.

**Mechanism claim under test.** A stock that trades unusually heavy volume today
— cumulative session volume through 15:15 divided by its own trailing-20-session
median of the same measure — among the most liquid names in the market, is being
accumulated intraday, and that demand carries into the next session's open as a
positive gap. Long-only via single-stock futures (cash equity is closed as a
vehicle by measurement: §26, §27b, VEHICLE-DECISION).

**Exit mix, declared up front per house rule: 100% clock.** Entry at the 15:15
bar's open on day D, exit at the next session's first-bar open. No TP, no SL, no
trailing stop. This contradicts the owner's stated TL/SL/trailing style; per
CLAUDE.md, converting this book to price-level exits removes its P&L mechanism
and would be a NEW strategy needing full IS-only selection plus one fresh OOS
read — not a variant of this one. Trailing stops are already refuted twice
(§8b, §11).

## 2. The honest objections, stated before the read

1. **2022 is negative (−2.18 bps, t −0.96, n=1,660).** This is the arm's one
   recorded failure and the reason I16 was rejected. It is statistically
   indistinguishable from zero, not a real loss year — but it is also not
   explained away: the edge has never been shown to exist in a bad tape.
   Per §27a's explicit prohibition (lesson #17) it is NOT to be re-parameterised
   away — no longer N, looser M, universe trims, or a 2022-friendly filter.
   The spec in §3 is byte-faithful to what already ran.
2. **The concentration pass is nominal, not comfortable.** Drop-top-10 reads
   +0.18 bps at t 0.14 (PF 1.01). The ten dropped symbols — ADANIGREEN, VBL,
   YESBANK, ADANIENT, IRFC, ADANIENSOL, SUZLON, RVNL, HAL, ASHOKLEY — are again
   the high-beta Adani/PSU/retail-favourite cluster, and after dropping them
   2022 deepens to −4.52 (t −1.99). Two hundredths of slack over zero is not
   evidence of robustness; it is the absence of disproof. §5 keeps drop-top-10
   positive as a hard gate on the read.
3. **XS decay/regime pattern.** B4's per-year profile rises monotonically across
   IS: −2.18 → +6.26 → +9.39 (2022→2023→2024). An edge that strengthens toward
   the sample's end inside the 2023–24 midcap bull is the classic signature of a
   regime-flattered effect, not a stable anomaly; §27c already established that
   power cannot manufacture an edge concentration removes. The honest prior is
   therefore that OOS shows LESS than +5.02, not more — which is why the §5
   mean bar sits ABOVE the IS figure rather than below it.
4. **Overlap: not applicable, by construction.** Holds are non-overlapping (one
   night each: entry 15:15 D, exit first bar open D+1; the next day's selection
   happens after the prior exit), so plain per-trade t needs no overlap
   adjustment — the same condition PREREG-I16 §7 cond. 5 recorded.
5. **Futures basis drag is unmodelled.** Family-B pricing runs cash bars +
   futures costs. VEHICLE-DECISION measured futures richness (median +22.8 bps)
   decaying ≈ −7.2 bps/day on I6 entry days; applied corrections cost I6/I18
   about −7 bps/trade. A one-session hold should expect the same order. It is
   reported as context AFTER the read, never used to rescue a fail — and it is
   priced into the §5 magnitude bar instead.
6. **Win rate was never computed by the family-B harness** (PF 1.16 is
   recorded). WR will be computed and reported on the read.
7. **Selection-over-many-cells caveat.** B4 was one of 24 cells observed in IS.
   Mitigation, declared now: it is NOT the max-t cell (B1 was); it is promoted
   on a pre-stated structural axis (the only drop-top-10 survivor in the grid),
   and it pays for that look by facing the raised magnitude bar in §5.

## 3. Exact strategy definition (verbatim-faithful to `backtest/i16_famB_bt.py`)

Nothing below is paraphrased into something new. Source of truth:
`backtest/i16_famB_bt.py` (cell `arm="B4", M=10, N=100`), panel from
`backtest/i16_panel.py`.

- **Data:** `backtest/data/eq_panel.parquet` (CA-adjusted, one row per
  symbol-date, 210 symbols) + `nifty_panel.parquet`. IS filter enforced in ONE
  place: `load_panel()` drops every row with `date >= 2025-01-01` and asserts
  max date < 2025-01-01 immediately after load AND again after feature build.
- **Universe/eligibility mask** (`eligible_mask`, evaluated per symbol-day D):
  `pit_rank` non-NaN and `< N` (=100; PIT top-100 by PRIOR calendar-year median
  daily traded value, `i6_costs.pit_ranks()`); not F&O-banned (`fo_secban`);
  features F1..F5 all non-NaN; `px_1515` and `next_open` non-NaN. Ban filter
  removed 146 of 58,106 would-be-eligible rows at N=100 (0.251%).
- **Features (point-in-time):**
  - **F3 — THE RANKING FEATURE:** relative volume =
    `vol_1515(D)` divided by the trailing 20-session median of `vol_1515`
    through D−1 (`rolling(20, min_periods=20).median().shift(1)` per symbol),
    where `vol_1515(D)` is the cumulative volume of all bars strictly BEFORE
    the 15:15 bar — PIT by panel construction.
  - F1 residual return vs NIFTY (panel `beta60`); F2 delivery-percentile
    (same-day CROSS-SECTIONAL percentile, lagged one session; documented
    data-plumbing deviation from the prereg literal — 45% NaN own-history form
    replaced, economic content unchanged); F4 `atr_pct` through D−1;
    F5 distance-to-20d-high. All five must be present but only F3 ranks.
    F4/F5 are diagnostic-only.
- **Signal/ranking:** within the eligible set each day, rank by F3 DESCENDING,
  take the top **M=10** names. No weights, no filters beyond eligibility.
- **Entry:** long at day D's `px_1515` — the OPEN of the first 1m bar at/after
  15:15 (`i16_panel._session_frame`: `rec["px_1515"] = o[first bar >= 15:15]`).
  Equal notional ₹1,00,000 per name (`qty = NOTIONAL / entry`).
- **Exit:** next session's first-bar open (`next_open = open_0915.shift(-1)`).
  One-night hold. Exit mix 100% time.
- **Costing** (mirrors `vehicle_bt.py::priced()`):
  - per-side slippage from the liquidity-tier schedule
    `i6_costs.slip_bps(pit_rank, entry_price, TIERS)`,
    TIERS = [(25,4.0),(50,6.0),(75,7.0),(100,9.0),(150,11.0),(inf,14.0)] bps;
  - entry paid = `entry*(1+slip)`, exit received = `exit*(1-slip)`;
  - statutory cost `engine.costs.futures_rt(buy_val, sell_val)` at ₹1L:
    brokerage min(20, 0.03%) per order + STT 0.05% sell-side (Budget 2026) +
    txn 0.00173% + SEBI 0.0001% + stamp 0.002% buy-side + 18% GST on
    (brokerage+txn+SEBI) ≈ **10.35 bps RT at zero return**, before slip;
  - `net_bps = (gross − cost)/NOTIONAL × 1e4`.
- **Stats conventions:** t = mean/(sd/sqrt(n)); PF = sum(wins)/|sum(losses)|;
  drop-top-10 removes the 10 symbols with highest summed net_bps contribution
  and recomputes.
- **Long only.** Short side settled: mirrored short B7 ran at −55.41 bps
  (t −41.22) — the ninth consecutive short-side failure. Not retried.

## 4. Recorded IS evidence (run once under PREREG-I16's lock, 2026-08-23)

Reproduction verified this session: the script re-run in-memory reproduces the
stored results EXACTLY (byte-identical result dict vs
`results/i16_famB_is.json`; runtime ~2s; OOS lockout asserted effective —
max date seen 2024-12-31). Stored files untouched.

**Cell B4 / M=10 / N=100:**

| metric | value |
|---|---|
| n | 6,160 |
| net mean | **+5.02 bps/trade** |
| per-trade t | **3.52** (house IS gate t>=3: PASS) |
| PF | 1.16 (WR not computed by harness) |
| 2022 | n 1,660 · **−2.18** · t −0.96 |
| 2023 | n 2,450 · +6.26 · t 2.56 |
| 2024 | n 2,050 · +9.39 · t 3.69 |
| drop-top-10 | n 5,522 · **+0.18** · t 0.14 · PF 1.01 (only positive in grid) |

Eligibility flags as computed: net>0 x · t>=3 x · all-years − · drop+ x ⇒ NOT
eligible (fails years_pos alone). Context: P0 harness control passed (B0 blanket
−9.52, band [−12,0]); P4 selectivity passed (+5.02 at M=10 vs +0.35 at M=20);
N=160 twin is weaker (+3.11, t 2.25, drop-top-10 −0.87) and is NOT this
registration.

## 5. The single OOS read — locked protocol and decision rule

**Protocol.** ONE read. Identical pipeline (same panel, same features, same
mask, same selection, same costing), entries with date >= 2025-01-01 through the
archive's end, executed in a single programmatic pass. No partial windows
("through March"), no interim looks, no parameter moves regardless of outcome.
Reported BEFORE the verdict: n, net mean, per-trade t, PF, WR, per-year means
(2025, 2026 — 2026 is a partial year, label it), drop-top-10 recomputed on OOS,
liquid-50 subset stats, TIERS_CASH stress, break-even slippage, basis-drag
context (reported, never gating).

**REGISTER (as I20-d, lineage "I16-B arm B4") iff ALL FOUR hold:**

1. OOS net mean > **+8 bps/trade**;
2. per-trade t ≥ **2.0**;
3. liquid-50 subset net mean > 0 when re-priced at flat **3 bp/side** slip
   (subset = trades whose symbol is in the first 50 of
   `backtest/results/liquid_universe.json`; statutory cost unchanged);
4. drop-top-10 net stays **> 0** on OOS.

If ANY fails ⇒ record DEAD/consumed in RESEARCH-LOG + registry note, OOS spent,
no variant retries against this holdout, no re-parameterisation ever.

**All-year positivity is deliberately NOT required, and why that is honest
rather than bar-weakening.** This is pre-declared BEFORE the read, using only
already-published IS facts:

- *The screen already did its job.* The every-IS-year-positive condition exists
  as an IN-SAMPLE selection guard against regime-concentrated cells — and it
  fired: B4 was rejected once on exactly this axis, the I16 label was consumed,
  and this separate registration is the consequence. Re-applying the identical
  screen to the OOS window would spend the read re-asking the question whose
  answer IS knowledge already conditioned on: with ~2,000 trades/year and this
  book's dispersion (implied sd ≈ 112 bps), a year's mean carries se ≈ 2.7 bps,
  so even a genuinely positive strategy shows a noise-negative year roughly one
  time in four-to-five, and −2.18 sits well inside one sigma of a zero-effect
  year. Gating registration on both OOS years' signs would mostly test luck.
- *What replaces it is stricter, not looser, on the axes that remain.*
  Condition 1 demands the OOS edge EXCEED the strategy's own IS estimate
  (+8 > +5.02): replication at full magnitude after its worst shown year, not
  mere sign survival. Conditions 3–4 are the two structural guards that killed
  this family's siblings (B1 died of concentration; I1/I8-style edges die of
  illiquid-universe inflation), applied on the untouched holdout.
- *The magnitude floor is economically motivated.* Statutory futures RT alone is
  ≈10.35 bps at ₹1L before tiered slip, and the known unmodelled drag (futures
  basis, ≈ −7 bps/trade class, VEHICLE-DECISION) must fit inside the margin. An
  OOS mean above +8 bps plausibly survives both corrections; +2–3 bps would be
  fiction the moment either is applied. This mirrors why I18's OOS +12.96
  remained informative while smaller margins did not.
- *The asymmetry is signed in advance.* Trading breadth-of-years for
  depth-of-edge is a deliberate, declared exchange made with zero OOS
  information on the table. What pre-registration forbids is choosing thresholds
  AFTER seeing the read — not declaring, beforehand, a rule shaped by facts the
  whole repo has already published.

## 6. Expected failure modes, recorded in advance

- **Most likely: regime decay.** OOS mean lands +2…+5 bps — positive, real-looking,
  below the +8 bar ⇒ DEAD. Say so plainly if it happens; do not argue the bar down.
- **Dispersion widens** in the 2025–26 vol regime and t falls under 2.0 despite a
  passing mean ⇒ DEAD on condition 2.
- **Liquid-50 subset flips negative** ⇒ the edge lives where retail cannot trade
  size ⇒ DEAD per hard rule 4, regardless of the headline.
- **Everything passes but basis eats most of it** ⇒ register anyway (rule-based),
  annotate the row with the reported basis context; the paper phase exists to
  settle exactly this measurement on a real fill.
