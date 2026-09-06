# I25 — ICT liquidity-sweep fade, 1m through 60m (multi-market)

**Status: variants a-f CONSUMED at the IS cost gate, no OOS read taken on any of them.**
**I25's single OOS read was later SPENT on variant I25-g** (`docs/PREREG-I25-g.md`,
a genuine locked pre-registration) and FAILED all five criteria. I25 is closed.
Date: 2026-08-25 · Source prompt: `prompts/ICT-sweep-fade-plan.md`
Full verdict and numbers: `docs/RESEARCH-LOG.md` §39.

## 0. What this document is, and is not

⚠ **This is NOT a pre-registration.** It was written after the in-sample study,
as a record of the specification that was run and the gate it was measured
against. The repo's convention is that a pre-registration is locked before any
code runs, and that did not happen here.

The consequence is binding: **this document never authorised an OOS read**, and
none was taken against variants a-f. That was acceptable only because every one
of them failed the in-sample cost gate by a margin no OOS read could change. It
is not a precedent.

The read was subsequently spent, properly: variant **I25-g** cleared five of six
IS gates, `docs/PREREG-I25-g.md` was written and locked *before* any OOS row was
computed, and exactly one read was taken against its pre-stated criteria. It
failed all five. See §39i of the research log.

## 1. Vehicle, universes, splits

| Market | Universe | Vehicle / cost route | Round trip |
|---|---|---|---|
| `nse_stock` | liquid-50, 1m, CA-adjusted, Muhurat-filtered | single-stock futures | 10.35 bps fees + 2 × 8 bp slip = **26.35 bps** |
| `nse_index` | NIFTY, BANKNIFTY, FINNIFTY 1m | index futures | 10.35 + 2 × 2 bp slip = **14.35 bps** |
| `crypto` | 51 Binance USDⓈ-M perps, 1m | perp, house model | 8.0 bps/leg = **16.00 bps** |
| `fx` | 10 G10 spot pairs, 1m | spot | PREREG-I24 locked pip table, **~1.2–2.5 bps** |

Splits: **IS 2022-01-01 .. 2024-12-31**, OOS 2025-01-01 .. 2026-08-18
(not read for variants a-f; read once for I25-g).
Sizing ₹1L-equivalent notional for comparability; capital sizing is a live-phase
question and is deferred.

NSE slippage is a flat mid-band screen (8 bp/side) rather than per-trade PIT
tiered ranks. That is a deliberate shortcut: the screen kills or clears every
cell by more than 10 bps, so exact tiering changes no verdict. Tiering via
`i6_costs.pit_ranks()` would be required before any cell could be registered.

## 2. Locked signal spec

Everything on closed bars of the chosen timeframe. Nothing repaints.

1. **Liquidity level** — confirmed fractal swing (`ict_core.swings(h, l, k)`),
   usable only from bar `idx + k`. Level must be from the same session and no
   older than `max_level_age` bars.
2. **Sweep** — the first bar to pierce the nearest still-unswept confirmed swing
   by `≥ sweep_buf × ATR(14)`. Lows swept ⇒ fade long; highs swept ⇒ fade short.
   Both sides always in scope (hard rule 5).
3. **Entry** — one of: `market_sweep` (next 1m open, no gap wait),
   `market_gap` (next open after a qualifying FVG closes), `limit_gap`
   (resting limit at the gap's proximal edge, alive `X` bars).
4. **Exit** — stop beyond the sweep extreme (fade) or the swept level
   (continuation) by `stop_buf × ATR(n)`; target fixed RR, DOL heap, or a pure
   clock exit at `max_hold`; session flatten at 15:20 IST on NSE.
   **Stop wins intrabar ties.**

Variants, letter-suffixed on one ID per owner instruction:

- **I25-a** — the source plan verbatim: sweep → displacement FVG → limit at the
  proximal edge. Grid `k {3,5} × min_gap_atr {0.10,0.25} × entry {limit_gap,
  market_gap} × target {rr1, rr2, dol}` = 24 IS cells.
- **I25-b** — I25-a with the risk scale decoupled from the signal scale:
  `stop_atr_n {60,240} × stop_buf {0.5,1.0,2.0} × min_risk_bps {0,10}`.
- **I25-c** — sweep fade, market entry, no FVG, conditioned:
  `sweep_buf {0.5,1.0,1.5} × min_atr_ratio {0,1.0} ×` exits
  `{rr1, rr2, clock-60, clock-240}` = 24 IS cells.
- **I25-d** — I25-c re-run on 5m / 15m / 60m bars. Cost is fixed per trade while
  a bar's ATR grows with the timeframe, so cost/ATR falls and the edge has room.
  Bars are aggregated within a session, never across one.
- **I25-e** — I25-d with `min_sweep_depth {1.0, 1.5, 2.0, 3.0}`, a filter on the
  **realized depth** of the bar that fired, at first-touch detection
  (`sweep_buf = 0`). Distinct from `sweep_buf`, which is a detection threshold
  and changes which bar fires at all. Both are known at the sweep bar's close.

## 3. Gate that was applied

The plan's own §6 early-stop cost gate decides first:

> If the best IS cell's GROSS edge < 2× its round-trip friction, record DEAD and
> stop. Do not iterate.

Then, had anything survived, the house IS gate per market: net > 0; t ≥ 3 (NSE),
≥ 2 (FX), ≥ 1.5 (crypto); every IS year positive; drop-top-10 positive; net still
positive at 1.5× cost stress; n ≥ 100.

## 4. Outcome

**At 1m the cost gate fired in all four markets.** Best traded gross per trade
against the 2× friction bar:

| Market | best gross | needed | shortfall |
|---|---|---|---|
| fx | +0.47 bps | 3.22 | 6.8× |
| nse_index | +2.33 bps | 28.70 | 12.3× |
| nse_stock | +1.16 bps | 52.70 | 45.4× |
| crypto | +0.32 bps | 32.00 | 98.8× |

**At coarser bars the arithmetic improves and one cell finished net-positive.**
Each market at its best feasible timeframe:

| Market | tf | best cell | n | gross | net | t |
|---|---|---|---|---|---|---|
| **crypto** | 15m | `md2.0\|ar1.0\|time\|stop3.0\|hold30` | 7,757 | +23.68 | **+7.68** | 1.99 |
| fx | 60m | `md1.0\|ar0.0\|time\|stop3.0\|hold30` | 2,114 | +2.82 | +1.25 | 0.94 |
| nse_stock | 15m | `md3.0\|ar1.0\|time\|stop3.0\|hold8` | 124 | +27.71 | +1.36 | 0.09 |
| nse_index | 15m | — | 7 | — | ~0 | 0.00 |

The crypto cell clears `net > 0` and the crypto `t ≥ 1.5` bar and **fails the
other four conditions**: 2022 −4.91 bps, drop-top-10 −1.64, net at 1.5× cost
−0.32, short side −7.36. The edge sits in 2023, in 10 of 51 coins, on the long
side. Four independent robustness failures, not one gate technicality.

**No variant a-f cell passed. No registry row. The OOS read was not spent here**
(it went to I25-g, which then failed it).

NSE at 15m/60m is **untested rather than refuted**: an NSE session holds 25 bars
at 15m and 7 at 60m, a k=3 fractal needs 7 bars plus a 3-bar confirmation lag, and
this engine will not sweep a previous session's level — so almost nothing fires
(n=21 at 60m across 50 names over 3 years). NSE is genuinely refuted at 1m and 5m.

Two findings outlived the strategy. The ICT displacement-FVG step is not a neutral
filter, it is **edge-destroying** (FX fwd15 +0.108 with market entry, −0.025 after
waiting for the gap, −0.081 with a limit at its proximal edge). And the
controlling quantity is **round-trip cost ÷ bar ATR**: the signal is worth roughly
9% of one bar's ATR, so any vehicle whose round trip exceeds ~9% of its bar range
cannot pay, whatever the timeframe.

## 5. Artifacts

- Harness: `backtest/i25_core/{i25_data,i25_engine,i25_run,i25_probe}.py`
- Self-checks: `backtest/i25_core/test_i25.py` (8 checks, includes a
  truncation-based no-lookahead test)
- Results: `backtest/results/i25_*.json`
