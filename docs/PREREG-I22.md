# Pre-registration — I22, the options-market workstream (stock + index options)

**Locked: 2026-08-24, BEFORE any I22 backtest was run.**
**Author: research session "options-market Ix hunt" (owner-directed).**
**Mandate: OPTIONS MARKET ONLY. Owner instruction 2026-08-24 (twice, final): iterate
relentlessly until an options strategy clears the house gates; never increment past
I22 — all iterations use letter suffixes I22-a, I22-b, … instead of new integers.**

> **Concurrent-session note (lesson 46), full history.** Today's owner-allocated
> tracks: **I21** = NSE stock-futures momentum, **I22** = THIS options track,
> **I23** = crypto daily-bar families (its own header records the owner override),
> **I24** = forex (+amendments; its header notes the integer gap is owner-reserved).
> During this session's ID rename, an `mv` briefly clobbered the sibling crypto
> draft that had just landed at `PREREG-I22.md`; its bytes were restored verbatim to
> `docs/PREREG-I23.md` and this file reclaims I22 for options. No backtest, strategy
> file, or result ever existed under the I22 label before this lock (verified: no
> `i22*` strategies/runs/registry references). This document is the single canonical
> I22 protocol.

Everything below - mechanisms, grids, falsifiable predictions, selection rules - is fixed before any I22 code runs.
OOS (2025-01-01 onward) is not touched until each variant passes or fails its IS gate here.

---

## 0. ID allocation

Owner-directed allocation recorded above. Each surviving variant gets its own registry
row under its lettered ID. A failed variant consumes its letter permanently (recorded
in RESEARCH-LOG), never retried under another letter.

## 1. Question

Does any *options*-vehicle strategy clear the house bar (net of full Indian costs,
IS-selected, single OOS read, honest slippage)? Options have failed every prior test
that was not I3 (§4 CE momentum killed by entry IV; §11 ITM divergence killed by the
~₹77/lot friction floor; I3 itself survives weakly at t≈1.30). This workstream attacks
the cells the log has never tested, all enabled by data that now exists:

| variant | mechanism | why plausibly alive | engine status |
|---|---|---|---|
| **I22-a** | Stock-option **expiry-day** momentum buying (I3's only-living cell × 200-name breadth + trade-count power, lesson 24) | I3's edge is entirely expiry-day; never tested off-index; gamma makes premium momentum asymmetric on expiry day | ready today |
| **I22-b** | **Overnight gap capture via long ATM±1 stock options** on the repo's proven overnight-selection edge (§14i: naive 15:15 entry on selected names = +8.9bps t 3.73) | the only surviving edge family, never expressed through options; option ≈ leveraged delta on the gap, avoids delivery STT; real premiums price theta/IV honestly | needs sim extension |
| **I22-c** | Index (NIFTY/BANKNIFTY) **weekly/monthly expiry-day momentum** incl. post-Sep-2025 Tuesday regime | most liquid tape in India, tight spreads; I3 verified the Thursday→Tuesday switch didn't kill the effect | needs idx_1m spot adapter |
| **I22-d** | Intraday **option-OI × IV buildup continuation**: price↑ + call-OI↑ + call-IV↑ ⇒ long CE (mirrored put leg); the Dhan parquets carry per-minute `oi` and `iv` — RESEARCH-LOG's data section claims intraday OI was untestable; it no longer is | classic buildup folklore, never once backtested here; informed-flow hypothesis | needs signal over option files |

## 2. Prior art (not repeated)

- §4 CE-momentum on regular days: DEAD (event-day IV richening, iv_lift median 1.047 > breakeven ~1.02; real premiums −₹1,800/tr). I22-a differs: expiry-day only, both sides, real premiums throughout.
- §11 ITM divergence + step-trails: DEAD (friction floor). No trailing stops anywhere in I22 (refuted twice, §8b/§11).
- I3 (registered, WATCHLIST): NIFTY ITM expiry-day pm momentum, t≈1.30. I22-a/c are breadth/regime extensions, disclosed as such; if a variant reduces to "I3 again," it inherits I3's ID, not a new letter.
- PREREG-I14 short-premium structures: locked, unrun, stale STT assumption. Short-premium legs stay OUT of I22 scope (sell-premium STT 0.15% eff. 2026-04-01 reprices them; they are I14's to settle, not ours).
- §15 exit audit: exit mix reported up front for every variant. Owner style = TP/SL/trailing-SL; prem SL/TP exits preferred; clock exits allowed only if disclosed (I3 precedent).

## 3. Data, engine, cost conventions

- Premiums/IV/OI: `backtest/data/dhan_options_1m/{SYM}/{FLAG}/ATM±k_{CALL,PUT}.parquet`,
  2021-07→2026-07, real traded prints, rolling-series semantics (fixed-contract tracking
  via `strike==K` filter, `engine/options.py`). No synthetic pricing ever (house rule).
- Costs: route `options_premium_rt` only — brokerage ₹15×2, txn 0.03503% both sides,
  SEBI 1e-6, stamp 3e-6 buy, **STT 0.0015 sell-premium**, GST 18%. Fills currently take
  zero spread/slippage: **every headline number must also be quoted after a flat
  −25bps and −50bps-of-premium round-trip haircut** (post-hoc accounting). A candidate
  must survive the −50bps view at the IS gate.
- Sizing conventions named on every quote: engine default `lot_approx` (~₹17.5L notional)
  AND per-lot ₹ P&L. t-stats quoted on per-trade net series.
- IS = 2022-01-01→2025-01-01 only, `purpose: tune` so the OOS lockout is active.
  One OOS read per variant letter, pre-committed cell only, then DEAD-or-decide.

## 4. I22-a specification (locked)

- Universe: liquid-50 stocks with `dhan_options_1m/MONTH` coverage (runner skips rest).
- Day filter: **stock monthly expiry day** (calendar built from `bhav_full` distinct
  `XpryDt` for stock options; cached at `backtest/results/i22_stock_expiries.csv`).
- Signal window 12:30–14:00 IST on 15m closed bars; enter next 15m open (engine default).
  LONG_CE trigger: spot ≥ +thr vs prev daily close AND relvol(15m vol / same-time-of-day
  20-day median) ≥ rv. LONG_PE mirrored at ≤ −thr. Both sides in scope (hard rule 5).
  Instrument: `MONTH`, offset nearest available in {0,+1} for CE / {0,−1} for PE.
- Exits: `prem_sl_tp` SL/TP fractions below + EOD square-off 15:15. One trade/day/symbol.
- Grid (12 cells, complete — nothing else may be tried under I22-a):
  thr ∈ {2.0%, 3.0%} × rv ∈ {1.5, 2.0} × (sl,tp) ∈ {(0.25,0.75),(0.40,1.00)} × side ∈ {CE,PE,BOTH}
  → 16; drop the 4 single-side cells at thr=3/rv=2.0 (power) → **12 cells**.
- Diagnostics (non-gating, must be reported): same rules on non-expiry days (expiry-
  specificity check); random-entry null = deterministic seeded entries (seed 7) on the
  same eligible (symbol, expiry-day, window) slots, identical exits.

## 4b. I22-c specification (locked 2026-08-24 AFTER I22-a died at its IS gate, BEFORE any index run)

Motivation from the a-autopsy: event frequency was the binding failure (n≤73 on
monthly stock expiries); index WEEKLY expiries multiply events ~4×, and the
expiry-specificity prediction held (>2× ratio), so the cell is worth one shot.

- Underlyings: NIFTY, BANKNIFTY. Flags: `WEEK` where present (BANKNIFTY weekly ends
  ~Nov 2024 — run whatever the dirs cover), `MONTH` otherwise. `universe: [SYMs]`,
  `session_filter: true` (idx_1m carries off-session prints).
- Day filter: INDEX-option expiry dates from `bhav_full` IDO rows per underlying and
  cycle → cached `backtest/results/i22_index_expiries.csv` (sym,cycle,date).
- Trigger (15m closed bars, IST): window 12:30–14:00; LONG_CE when close ≥
  prev_day_close×(1+thr), LONG_PE mirrored; relvol ≥ 1.5 (same-time-of-day trailing
  20-session median). Index-scale thresholds: **thr ∈ {0.004, 0.007}**.
- Exits: `prem_sl_tp (0.25, 0.75)` + square-off 15:15. Offsets: CE {0,+1}, PE {0,−1}.
- `slippage_bp: 0` pinned primary; −25/−50bps-of-premium views reported (§3).
- Null: seed 7, 15% of eligible slots, identical exits. Diagnostics: inverted
  (non-expiry) filter per underlying.
- Grid: 2 underlyings × 2 thr × 2 sides = 8 legs + pooled views. Gates = §5 verbatim.

## 4c. I22-b specification (locked same moment)

- Stock options, liquid50, `flag: MONTH`, side CALL primary / PUT diagnostic,
  `exit: {type: next_open}` (overnight), entry next 15m open, `slippage_bp: 0` + views.
- Signal (fresh-BUY momentum, NO expiry filter): first 15m close crossing above
  day-open×(1+thr) with relvol ≥ 1.5, window 10:00–14:30; **thr ∈ {0.02, 0.03}** two cells.
- Mandatory diagnostic arm: identical entries with EOD 15:15 square-off — isolates the
  overnight theta/IV cost the vehicle pays vs the futures version of the same edge.
- Gates = §5. Prediction (§6): next_open arm must beat its own EOD arm; if overnight
  carry is negative, I22-b dies without an OOS read.

## 4d. I22-d specification (locked 2026-08-24 after a/b/c died at their gates; before any d code ran)

- Universe liquid50, `MONTH`, both sides, ATM offset 0, any session (no calendar filter).
- Window 09:45–14:30 IST, 15m closed bars. Fire (per side) when ALL hold at bar close:
  (i) flow: Δlog(option `oi`) > 0 over trailing 3 bars of THAT side's ATM file;
  (ii) aggression: Δ`iv` > 0 over same 3 bars;
  (iii) spot confirms direction (CE: closeₜ>closeₜ₋₃ AND closeₜ>day-open; PE mirrored).
- Enter next 15m open, exits `prem_sl_tp (0.25,0.75)` + square-off 15:15, one
  trade/day/symbol/side, `slippage_bp: 0` pinned + haircut views.
- Fills MUST reuse `engine/options.py` machinery (imported, not reimplemented).
- Intensity = (Δlog oi × Δiv) at fire, terciled IS-wide. Eligibility requires
  monotone net means T1<T2<T3 (lesson 30); the TOP tercile alone must clear §5 in
  full (incl. seed-7 null + day-bootstrap CI) to earn its single OOS read.
- Null: seed 7, 15% of same-side eligible slots, identical exits.

## 4e. I22-e specification (locked 2026-08-24 after a/b/c/d died; motivated solely by
the a-autopsy: the expiry-day CE effect is real but event-starved — fix the EVENT SET,
never the parameters). Single cell, single shot:

- Cell: stock-options expiry-day momentum, **CE side only**, thr 0.03, rv 2.0,
  `(sl,tp)=(0.25,0.75)`, square-off 15:15, window/entry mechanics identical to §4a,
  `flag: MONTH`, offset {0,+1}, `slippage_bp: 0` pinned.
- Universe: **every symbol with a `dhan_options_1m/MONTH` dir** (not just liquid50).
  PIT guard: symbols whose option history begins inside IS contribute only from their
  first covered date (engine skip behaviour already does this; verify no dir-existence
  lookahead is possible since coverage dates are static file properties).
- Honesty upgrade for illiquid underlyings: haircut views reported at −25/−50/−100/−150
  bps-of-premium RT; **the BINDING gate view is −100bp** (small-cap ATM spreads), with
  −150 disclosed beside it.
- Gates (all must hold, day-clustered throughout): n ≥ 100; day-clustered t ≥ 3.0;
  PF ≥ 1.10; ≥ 2/3 IS years +; beats seed-7 null by ≥ day-clustered null SE;
  bootstrap 95% CI low > 0; net mean > 0 at −100bp. Pass ⇒ ONE OOS read
  (2025-01-01→2026-07-08), bar per §5 with the −100bp view binding.
- Null: seed 7, 15% of eligible slots, identical exits. Diagnostic: the same cell on
  liquid50 only (already known: n≈34) reported for continuity, non-gating.

## 5. Gates (applied AT selection, lesson 17/25)

IS gate per cell: n ≥ 100 trades; net t ≥ 3.0 (per-trade, costs included, −0bps view);
PF ≥ 1.10; net mean > 0 in ≥ 2 of 3 IS years; beats random-entry null by ≥ its own
standard error; survives −50bps haircut with net mean > 0.
Selection among passing cells: highest t on the −50bps view. Tie-break: higher n.
If several variants pass their IS gates, each gets its own single OOS read (letters are
independent reads; ≤4 letters, disclosed now as pre-committed).
OOS pass: t ≥ 3.0 (or n<1000 → bootstrap 95% CI excl. 0 alongside t), sign-positive
majority of OOS years, PF ≥ 1.10, still positive at −50bps. Pass ⇒ registry row under
its lettered ID with exit mix + both sizing conventions. Fail ⇒ letter consumed, logged.

## 6. Falsifiable predictions

- I22-a: if expiry-day gamma asymmetry is real, expiry-day cells beat their own
  non-expiry-day diagnostics by ≥ 2× net mean. If not, variant dies quietly.
- I22-b: option vehicle earns ≥ futures-equivalent net on §14i-selected names; dies if
  overnight theta+IV decay eats the ~9bps selection edge (premium leverage can't fix a
  negative carry).
- I22-d: if OI/IV flow carries information, continuation cells show monotone net means
  across flow-intensity terciles (lesson 30). Tercile flatness kills it without an OOS read.

## 7. Discipline

No trailing stops. No short-premium legs. No growing-window re-reads (§37). Registry
re-read immediately before locking rows (lesson 46). Every result table carries: n,
net mean (₹/lot and bps-of-notional), t, PF, win rate, exit mix (SL/TP/EOD), per-year
signs, haircut views.
