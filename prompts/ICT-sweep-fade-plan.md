# Build & test prompt — ICT sweep-fade, 1m FVG entry ("Silver Bullet survivor")

Date: 2026-08-24 · Status: **PROMPT, nothing run yet** · No ID allocated.
Source: `prompts/ICT-1-in-25000.md` (video: 25,000-config Claude backtest of ICT
Silver Bullet on NQ/ES 1m data; this is the one configuration that survived it,
translated to this repo's rules).

## 0. Read first (in this order)

1. `docs/RESEARCH-LOG.md` — esp. §10, §12, §12b, §15, §26, §27 (Family A), §14 (honest costing).
2. `docs/STRATEGY-REGISTRY.md` — ID convention. **Re-read the "Next free ID" line immediately
   before locking**: it read "I21" while I21/I23/I24 were already locked by pre-registration,
   so expect the true next free ID ≥ I25. Verify; never trust the pointer.
3. `docs/VEHICLE-DECISION.md` (vehicle = stock futures, settled 2026-08-20),
   `docs/DATA-INVENTORY.md` (rolling-series semantics, CA adjustment — MANDATORY before
   touching loaders), `docs/ICT-MTF-SPEC.md` (existing ICT primitives).

## 1. Why this idea is not auto-DEAD here (and the priors against it)

Hostile priors you must respect:

- §10: retracement entries (retest/OB/FVG/dip) ALL lost to market entry — but at 5m+ TFs.
- §12 first pass died on arithmetic: gross 19–42bps vs ~13bps RT friction at coarse TFs.
  This idea lives on 1m, where trade count is 5–15× higher and stops/targets are tighter.
- I16 Family A: NSE cash intraday reversion reads CONTINUATION on sign even at zero cost.
  Different structure here (event-conditioned sweep-fade, futures vehicle, both sides) —
  but if the zero-cost ablation reads negative-gross, stop and record DEAD.
- EQL/EQH-sweep-before-CHoCH as a CHoCH filter: 5–8× n collapse, no OOS lift (§10).
  Here the sweep is the SIGNAL, not a confluence filter on another signal.
- §12b is the encouragement: the Inversion-FVG primitive is the one ICT component that
  ever worked in this repo (became I4/I5).

Video's own honesty anchors: best survivors ran ~52% win rate (not 70–80%); 98.3% of
configs died. Expectation is a thin edge that lives or dies entirely on costs.

## 2. Strategy spec — the survivor, made mechanical

Everything on **closed 1m candles** of the rolling series. Nothing repaints.

1. **Liquidity level** — confirmed fractal swing (`ict_core.swings(h, l, k)`); respect the
   confirmation lag: usable only from bar `idx + k`.
2. **Sweep event** — a closed 1m bar whose low pierces below the nearest unswept confirmed
   swing low by ≥ `sweep_buf × tick/ATR` → sweep of lows → **direction = LONG**
   (mirror for highs → SHORT). Both sides tested, same bar (hard rule #5).
   Optional variant cell: require a reclaim close back inside within `m` bars vs raw pierce.
3. **Displacement + 1m FVG** — within `W` bars after the sweep extreme, the reversal leg
   must leave a directional FVG (`ict_core.find_fvgs`) with size ≥ `min_gap_atr × ATR`.
   No gap, no trade — the video's step that separates displacement from chop.
4. **Entry** — resting limit at the gap's proximal edge (long: gap top; short: gap bottom);
   filled when a LATER bar's range touches it; cancelled if unfilled within `X` bars or if
   the stop side trades first. Variant cell: market entry on next 1m open instead.
5. **Exits** — stop beyond the sweep extreme − `stop_buf × ATR`; target = opposite-side
   unswept swing (DOL heap logic from `ict_core.htf_bias`) OR fixed RR ∈ {1, 2};
   mandatory 15:20 IST square-off (this is an intraday family — no overnight carry).
   Stop wins ties (house convention).

Deliberately DROPPED, per the video's three "do-not-do" findings: no 15m/daily structural
bias, no famous time windows (meaningless in IST anyway), no once-a-day selectivity cap.
Each drop gets its own ablation arm (below) rather than being taken on faith.

## 3. Vehicle, universe, costs

- **Vehicle: single-stock futures**, intraday RT (VEHICLE-DECISION; §26 closed cash routes).
- Universe: liquid-50 (`backtest/results/liquid_universe.json`) for selection breadth +
  all-210 for the breadth check. PIT universe construction (no lookahead — §14 lesson).
- Costs: `backtest/engine/costs.py` futures route at **PIT tiered slippage 4–14bp/side**
  (§14), never flat 3bp. Report everything net. Stress selected arm at +2bp and 5bp/side.
- Sizing: ₹1L/trade notional for comparability. Capital sizing is a live-phase question — defer.

## 4. Grid — IS ONLY (2022–24). Keep it ≤ 36 cells.

Dimensions: `k_swing {3,5}` × `min_gap_atr {0.1, 0.25}` × `entry {limit_gap, market_next_open}`
× `target {dol, rr1, rr2}` × `side {both, long_only}`. Reclaim/reject variants only if the
base grid produces a gate-passer. OOS rows physically dropped before statistics (I23 §9 pattern).

## 5. Controls (pre-committed, cheap, decide the verdict)

- **N0** — random-entry null matched on frequency/timing/sizing (I7 precedent). Real must
  beat it net or STOP.
- **A1** — sweep → market entry next open, no FVG wait. Isolates the sweep edge alone.
- **A2** — FVG-limit fade with NO sweep conditioning. Isolates the gap entry alone.
- **A3** — winner + 15m HTF bias filter. Directly tests the video's "bias hurts" claim on NSE.
- **A4** — winner with NO TP/SL, exit next-day open. Isolates overnight drift (§15 control).

## 6. Early-stop cost gate

If the best IS cell's GROSS edge < 2× its futures RT friction, or annualised cost share
> 50% of gross, record DEAD and stop — do not iterate. At ~10bp/side tiered, a 1m-frequency
book needs roughly ≥ 20–25bps gross/trade. The video's edge-per-trade is thin by design;
frequency does not rescue negative expectancy after costs (crypto_ic, §1 precedent).

## 7. Selection → the ONE OOS read

IS gate on BOTH universes: net bps > 0, t ≥ 3, every year 2022–24 positive, drop-top-10
positive. Among passers take highest minimum t across universes. Write `docs/PREREG-I{ID}.md`
(locked BEFORE the OOS read, falsifiable predictions included) — then spend exactly one
OOS read (2025–26). Registration bar and row format per STRATEGY-REGISTRY.md. No second
read, no re-parameterisation after seeing OOS (I16-B4 / I19 discipline).

## 8. Falsifiable predictions — fix these BEFORE the IS sweep

- **P1 (video):** sweep conditioning is load-bearing — A1 > A2 net.
- **P2 (repo prior):** FVG limit entry ≤ market entry (§10 retracement refutation transfers);
  if P2 flips at 1m, that is the finding of the study.
- **P3 (video):** A3 lowers t vs the unfiltered winner.
- **P4 (repo prior):** A4 carries most of the P&L (§15 clock-exit audit) — if true, the TP/SL
  version is a NEW mechanism needing its own treatment, which this whole document already is.
- **P5:** realised win rate lands 48–56%, not the folkloric 70–80%.

## 9. Reporting requirements (non-negotiable)

- **Exit mix up front** (TP / SL / time-square-off %) for every reported arm — CLAUDE.md rule.
- Net bps/trade, PF, t, n, trades/day/name distribution, cost share of gross, per-year table.
- Update `docs/RESEARCH-LOG.md` (next §number) with verdict + deciding numbers, and
  STRATEGY-REGISTRY.md only per its registration bar. Results JSON under `backtest/results/`.
- Do not touch flywheel files, servers, or live systems. Commit results + docs.

## NOTE

Rules can be broken. Rules are meant to be broken. (But the OOS read is spent once.)
