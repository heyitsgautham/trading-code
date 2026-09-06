# PREREG-I24 — Amendment #2 (locked 2026-08-24, before any amended run)

## 0. Where amendment #1 left things

All nine amended cells ran IS-only (`results/i24_fx_amend1.csv`). Zero eligible:

- **T (vol-scaled TSMOM, the canonical MOSP construction): REFUTED on this
  universe/period.** Every lookback/rebalance/target combination negative at the
  IS ledger (best T3 Sharpe −0.17). Note the honest caveat baked into this result:
  data starts 2022-01, so L=252 cells have no positions until 2023 — their "IS" is
  really 2023–24. Within everything observable, FX-major trend-following did not
  clear costs here. Trend family CLOSED for this track unless a new data source
  extends history backwards.
- **R1 (ATR-gated RSI2+sma200): near-miss AGAIN** — t 1.78 (gate 2.0), n 333,
  +6.22 bps/trade x1.5, PF 1.26, win 66%, no losing year with trades (+152/+56 in
  '23/'24; 2022 empty due to the 252d gate warm-up). Second consecutive near-miss
  for the same underlying mechanism (daily counter-trend fade aligned with the
  higher trend) — the edge looks REAL but sub-threshold as parameterised.
- R3/M1 fail; their side/regime reads recorded (short side carries more of the
  reversion and TO-M edges — consistent with the 2022–24 USD regime).

## 1. Amendment #2 grid — mechanism changes only (5 cells, locked)

No parameter may be tuned toward R1's near-miss. Three NEW mechanisms:

**E — Donchian breakout on 4-hour bars with an ATR chandelier trail (both sides
native; exit mix = trailing-stop %, the owner's stated live exit style):**
Entry: close crosses above prior-160×4h-bar high (below low for shorts) — i.e.
roughly a 27-day channel, chosen once, not swept. Trail: stop = max(highs since
entry) − 2.5·ATR(40×4h bars) updated after each bar's stop check (house conservative
intrabar ordering: SL checked vs bar low first, filled at min(stop, open); trail
advances from bar highs afterwards). No TP leg, no time leg. Cells:
- E1: channel 160 bars · E2: channel 320 bars
Judge: per-trade t ≥ 2, n ≥ 100 (event-style gates).

**F — weekend-safe daily reversion:** D_sma_d EXACTLY as specified in base §3
(RSI2 20/80 + sma200 filter, K=5, cross-50 exit) with ONE added rule: any position
still open at Friday's last bar closes at that bar's close (reason "time").
Mechanism: removes weekend gap exposure from a mean-reversion book. One cell F1.
Judge: per-trade t ≥ 2, n ≥ 100.

**G — scale-free z-reversion:** replaces RSI(2)'s arbitrary thresholds with a
standardised shock: entry decision at close t when the 3-day return is below
−2·σ20(t) (long) / above +2·σ20(t) (short), σ20 = std of daily returns over prior
20 days; optional sma200 same-side filter; exit at first close back inside ±1σ
or after 5 bars (next-open fills throughout). Cells:
- G1: no filter · G2: sma200 filter
Judge: per-trade t ≥ 2, n ≥ 100.

## 2. Selection, OOS, escalation

Unchanged: base §4 costs/stress, §5 gates E1–E5, §6 selection. Top eligible cell
takes the single OOS read as I24-a. If zero eligible again, remaining pre-listed
escalations are (in order): carry-proxy construction requiring an explicit monthly
policy-rate differential table (built from public central-bank paths, IS months
only verified to the month), or declaring the FX-spot track refuted-at-IS for good
and recording why. Parameter-tweaks of R1 remain forbidden.

## 3. Predictions (pre-registered)

- E1/E2: positive gross, marginal net — FX breakouts at 4h frequency face the same
  cost wall the 1h families hit. Trail exits will show fat right tails; expect
  win% ~35–45. Likely fail E2 on t but worth the mechanism read.
- F1: improves on D_sma_d's t (0.98) mainly by cutting tail losses; lands 1.2–1.8
  — better, still probably short of 2. If it clears 2.0 with every traded year
  positive, it is the strongest OOS candidate of the entire track.
- G2 ≈ R1-class performance (they are cousins); G1 worse (counter-trend bleed).
