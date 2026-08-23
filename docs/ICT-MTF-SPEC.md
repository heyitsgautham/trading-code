# ICT 3-timeframe confluence — formal spec

Status: **tested, DEAD for capital** (see `docs/RESEARCH-LOG.md` §12). Kept because the
primitives in `backtest/ict_core.py` are reusable and the IFVG trigger is on the watchlist.

Code: `backtest/ict_core.py` (primitives) · `backtest/ict_mtf_bt.py` (harness)
Everything evaluated on closed candles only. Nothing repaints.

---

## Primitives (`ict_core.py`)

All previously missing from the repo — `smc_core.py` had plain FVG detection only, with no
state tracking, no inversion, no CISD, no rejection wick, no standalone swing API.

### FVG — 3-candle imbalance
- Bullish at `i`: `low[i] > high[i-2]` → zone `[high[i-2], low[i]]`
- Bearish at `i`: `high[i] < low[i-2]` → zone `[high[i], low[i-2]]`
- Noise gate: `size >= min_gap_atr * ATR(i)`

### FVG state machine
`UNTESTED` → `TAPPED` (range enters zone) → `MITIGATED` (traded fully through) or
`INVERTED` (a candle **body** closes past the far edge; the zone flips polarity and becomes
support/resistance). `body_mode`: `close_through` (close beyond edge) or `full_body`
(`min(open,close)` beyond edge).

### Swings
Fractal, window `2k+1`. A swing at `i` is **only known at `i+k`** — callers must use the
confirmed-at index. Enforced in `htf_bias`.

### Draw on liquidity (DOL)
Nearest **unswept** confirmed swing high above price (long). Maintained as a min-heap;
a swing is swept and popped once any later bar's high exceeds it. Because every surviving
entry is above the current bar's high, `DOL = min(unswept)`.

### Rejection wick
`lower_wick / range >= wick_frac` → POI zone `[low, body_bot]`. Mirrored for supply.

### CISD — change in state of delivery
Bullish at `i`: let `S` be the maximal run of consecutive down-close bars ending at `i-1`.
Fires if `len(S) >= cisd_min_run` and `close[i] > open[first bar of S]`. Level = that open.

### Timeframe alignment
`closed_tf_index()` maps each LTF bar to the last HTF bar **fully closed** at the LTF close.
`resample()` is `label="left"`, so bar `T` spans `[T, T+tf)` and completes at `T+tf`;
the condition is `T + htf <= L + ltf`. This is the only lookahead-safe mapping.

---

## Entry — the three aligned conditions

**C1 · HTF bias.** Long iff the most recent HTF bullish FVG is un-invalidated (no HTF
*close* below `zone_bot`) and price sits above it, AND an unswept swing high exists above
price at `>= min_dol_atr * ATR`. Short mirrored. Ambiguous (both/neither) → no bias.

**C2 · MTF POI tap.** Price pulls back and taps an untested POI of the bias direction —
FVG, rejection wick, or CISD opens-line. POI consumed on first tap, killed on a close
through its far edge, expired after `poi_max_age` bars.

**C3 · LTF Inversion-FVG trigger.** An *opposing* LTF FVG gets its far edge closed through
by a candle body. Constrained to the leg that tapped the POI:
`tap - leg_lookback <= gap_formation_idx <= tap + leg_slack`, and inversion within
`trigger_window` bars of the tap.

Entry: first 1m bar's open at/after the trigger bar's close (+ slippage).

## Exit
Stop = `min(IFVG bottom, POI zone bottom) - stop_buf_atr * ATR`.
Target ∈ `none` (winner) | `dol_cap` (DOL, capped at `rr_cap`R) | `dol` | `rr`.
Exit mode ∈ `next_open` (winner) | `eod`. Stop/target walked on **1m** bars; stop wins ties.

## Winning configuration
`30m / 60m / Daily`, all three POI types, `min_dol_atr 0.5`, no take-profit, exit next-day
open, **long only**, entry window 10:00–14:30, 3bp/side slip, futures cost route, ₹1L.

---

## Controls (why the ablation matters)

`RESEARCH-LOG` §10 already refuted retracement entries (retest −10.4bps OOS vs market
+14.0bps). This spec *is* a retracement entry, so it is only meaningful measured against
its own components. `use_htf` / `use_mtf` / `use_trig` toggle each condition; `ab000`
(all off) enters every bar with an ATR stop and isolates plain overnight drift.

Result: the IFVG trigger is load-bearing (every arm with it positive, every arm without it
negative), the stack is monotone 4.11 → 8.68 → 12.09 bps IS, and `ab110` reproduces §10's
retest refutation independently. Full numbers in RESEARCH-LOG §12.

## Why it still fails
Negative on liquid-50 OOS (−3.53 full spec, −2.28 best variant) and dies at 5bp slip
(−0.08). Time-matched cross-sectional alpha is real (+4.7 to +7.1bps gross OOS) but cannot
pay two legs of futures cost in a market-neutral build (~14.8bps).

---

## Verdict per condition (RESEARCH-LOG §12b/§12c)

Re-tested on the I2 base with each condition on its **proper** timeframe — C1 Daily,
C2 60m, C3 15m. The first pass put C2 on 15m (same TF as the trigger), which was invalid.

| condition | verdict | evidence |
|---|---|---|
| **C3** LTF 15m inversion-FVG | **CONFIRMED — load-bearing** | liquid-50 OOS +53.1 (t 3.61), all-210 +27.4 (t 3.78), all years positive |
| **C2** MTF 60m POI tap | **CONFIRMED — additive** | beats baseline alone (+36.1 / +25.2 vs +32.6 / +22.9); C2+C3 lifts IS to +41.9 / +36.3 |
| **C1** HTF draw-on-liquidity | **CONFIRMED — the DOL half only** | unswept daily 5-fractal swing high ≥1.0×ATR above price. Survives breadth; the FVG-respect half does not, at any parameterisation |

`ict_core.htf_components()` splits C1 so its two halves can be tested separately. That
split is what rescued the system: "respecting price gaps in your direction" fails breadth
in every construction (§12c), while "heading toward an obvious major swing high" holds on
both universes once `k_swing` and the ATR threshold are fitted in-sample (§12d).

## Delivered systems

- **`I5` — the full three-condition system.** C1 (Daily DOL) + C2 (60m POI tap) + C3
  (15m IFVG) on the I2 base. liquid-50 OOS **+53.5** (PF 2.59, t 2.90); all-210 OOS
  **+27.5** (PF 1.58, t 3.20); +49.5 at 5bp; every year positive on both universes.
- **`I4` — single-condition alternative.** I2 + C3 only. Same OOS net, higher t
  (3.61 / 3.78), 51% more trades, better drop-top-10 — but much weaker in-sample.

Selection for I5 was IS-only by construction: 39 C1 parameterisations swept on both
universes with OOS untouched, then one confirmation read. See RESEARCH-LOG §12d and
STRATEGY-REGISTRY.

## Reproduce
```sh
cd backtest
python3.11 ict_core.py                                    # primitive self-check
python3.11 ict_mtf_bt.py --grid ablate --universe liquid50 --split is --side long \
  --set ltf=30 mtf=60 htf=1440 target=none exit_mode=next_open min_dol_atr=0.5
```
Grids: `ablate` `sweep` `discover` `tf` `poi` `exit` `rr` `strict` `gap` `wide` `pair`.
