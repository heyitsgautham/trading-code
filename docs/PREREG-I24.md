# Pre-registration — I24, forex track: trend / session / calendar / reversion families

**Locked: 2026-08-24, BEFORE any code ran.**

> **ID allocation — explicit owner override.** `STRATEGY-REGISTRY.md`'s convention says
> "next free ID: I21, take the next integer, never fill a gap." On 2026-08-24 the owner
> directed that the forex track be labelled **I24**, with every future iteration or new
> idea taking a LETTER suffix (**I24-a, I24-b, …**) instead of ever incrementing the
> integer. This file records that owner allocation. The integer gap I21–I23 is deliberate,
> reserved by the owner, and not to be silently reused by other sessions.

## 1. Scope

FOREX ONLY. Universe: the 10 pairs already archived in `backtest/data/fx_1m/`
(EURUSD, GBPUSD, USDJPY, USDCHF, AUDUSD, USDCAD, NZDUSD, EURJPY, EURGBP, GBPJPY;
Dukascopy bid-side 1-minute bars, UTC-naive, 2022-01-02 → 2026-08-20, DATA-INVENTORY §19).
No INR crosses exist on this source. All results net of FX costs (§4). No repainting:
every decision uses information from closed bars only. Both sides in scope: every family
below either trades long AND short symmetrically or is run in separate long/short arms.

This is greenfield — RESEARCH-LOG contains zero prior FX experiments. NSE-specific
refutations (trailing stops §8b/§11, SMC time-exits §15) are recorded but do NOT
transfer automatically; exit mixes will be reported per cell so the mechanism is visible.

## 2. Splits (locked)

- **IS (selection only):** entries strictly inside 2022-01-01 .. 2024-12-31 (UTC).
- **OOS:** 2025-01-01 .. 2026-08-20. Read ONCE per variant letter, only for the cell(s)
  selected by §6. Sweep mode in code physically drops OOS rows before any statistic.

Note (MULTI-MARKET-PLAN caveat): the 22-24/25-26 split was derived on NSE regimes, not
FX. It is kept anyway for cross-track comparability and because it still separates
"selection data" from "untouched data", which is the property that matters.

## 3. Families and cell grid (locked — 33 cells total)

Bar labels below are bar-OPEN times, UTC. Hourly bars from 1m resample; daily bars
grouped by UTC date. ATR(h) = 14-bar ATR on hourly, ATR(d) = 14-day ATR.

**Family A — daily trend (portfolio, always-in-market, both sides native).**
- A-SMA{L}: position_t = sign(close_t − SMA_L(close)_t), L ∈ {30, 60, 120, 200}.
- A-DON{D}: long while close > prior-D-day high (excl. today); flat/exit when
  close < prior-⌈D/2⌉-day low; mirrored short. D ∈ {20, 55}.
Positions act on the NEXT day's close-to-close return. Cost charged per unit turnover
(|Δposition| × half-RT). Judged on daily portfolio Sharpe (equal-notional across pairs);
a "trade" = maximal constant-sign segment.

**Family B — intraday sessions (hourly bars, intraday only, time exits).**
- B1 london-open momentum: predictor P ∈ {p1: bars 06–07, p2: bars 04–07}; return
  open(first)→close(last). Enter next bar open (bar 08). Direction ∈ {continue, fade}.
  Exit at close of O ∈ {la: bar 12, ny: bar 20, full: bar 20 same as ny for p1/p2 →
  dedup: la = bar 12 close, ny = bar 20 close}. Cells: 2 P × 2 dir × 2 O = 8.
- B2 asian-range breakout: range = high/low over W ∈ {w1: bars 00–05, w2: prev-day
  bar 23 – bar 05}. Watch bars 08–15: first CLOSE beyond level ± 0.1·ATR(h) → enter
  next bar open (max one trade/pair/day; first trigger wins). Time exit at bar 20 close.
  Cells: 2 W = 2.
All B cells: no overnight holds, no SL leg (declared up front: exit mix = 100% time),
zero-predictor days skipped.

**Family C — turn-of-month (daily, time exits).**
Enter at close of the 2nd-to-last trading day of each month; exit at close of the 4th
trading day of the next month. Direction arms: {long, short, mom: sign(20d return)}.
Cells: 3.

**Family D — RSI(2) mean reversion (signal + time exits).**
Entry decision at close t: long if RSI(2)_t < 20 (short if > 80), optional trend filter
TF ∈ {none, sma200-same-side}. Enter next bar open. Exit at first close where RSI(2)
crosses 50 against the position or after K=5 bars, whichever first; exit fills next bar
open. Thresholds are FIXED at (20, 80) and K at 5 — one parameterisation, no threshold
grid (house simplicity preference). Timeframes ∈ {1d, 1h}. Cells: 2 filter
× 2 timeframes = **4**.
> Correction, pre-run (2026-08-24): a draft of this section wrote "2 TF × 2 filter
> × 2 timeframes = 8"; with thresholds fixed the D grid is 4 cells. Nothing had been
> executed when this was corrected.

Total: 6 (A) + 10 (B) + 3 (C) + 4 (D) = **23 cells**. Any cell found broken mid-run is
fixed and re-run ONCE with a note in RESEARCH-LOG; no cells may be added after first
sweep output without a new locked amendment.

## 4. Costs (net, locked)

Fixed round-trip pips per pair (spread + commission + slippage allowance, conservative
ECN-grade): EURUSD 1.2 · GBPUSD 1.5 · USDJPY 1.2 · USDCHF 1.4 · AUDUSD 1.5 ·
USDCAD 1.6 · NZDUSD 2.0 · EURJPY 2.0 · EURGBP 1.8 · GBPJPY 2.5.
Pip = 0.01 on JPY quotes else 0.0001; cost fraction = pips·pip/price at entry.
Every cell also reported at **×1.5 stress**; eligibility uses the stressed number.
Bid-side data means long entries/short entries are taken at the bid — the fixed RT
charge absorbs the half-spread asymmetry conservatively (overstates cost, never
understates: charges assume full spread paid twice-equivalent).

## 5. Eligibility gates (IS only, mechanical)

- **E1** portfolio net edge > 0 at ×1.5 cost stress.
- **E2** IS statistics: family A cells — daily portfolio Sharpe ≥ 1.0; families B/C/D —
  per-trade net-bps t-stat ≥ 2.0 AND n_IS ≥ 100 trades (aggregate across pairs).
- **E3** every IS calendar year (2022, 2023, 2024) net-positive at portfolio level.
- **E4** drop-top-pair: removing the single largest net contributor leaves the
  aggregate net edge positive.
- **E5** side decomposition reported; if one side (long/short) is the entire edge, the
  cell is flagged `side-dependent` and must also pass that side alone at E2 thresholds.

## 6. Selection and the OOS read

Rank eligible cells by their §E2 judging metric (Sharpe for A, per-trade t for B/C/D)
computed on IS only. Cross-family ties broken by (i) fewer grid parameters, (ii) larger n.
THE top-ranked eligible cell gets the single OOS read as variant **I24-a**.

**OOS pass bar (locked):** OOS aggregate net > 0; OOS judging metric ≥ max(0.5·IS value,
floor of Sharpe 0.5 / t 1.0 as applicable); no OOS calendar year ≤ −(half its IS best
year) — i.e. OOS may be weaker but not inverted. Pass ⇒ register I24-a row in
STRATEGY-REGISTRY with full numbers + exit mix. Fail ⇒ I24-a CONSUMED (no row), and the
next-ranked eligible cell becomes I24-b with its own fresh OOS read, and so on.

If NO cell is eligible, the strongest near-miss family informs the NEXT locked amendment
(new letter, new small grid) — never a silent re-parameterisation of a failed cell.

## 7. Predictions (pre-registered, falsifiable)

- A: works, modestly; best L in 60–120; 2022–2024 favourable (big USD trends), so E3 is
  the binding gate, and OOS decay ≥ 40% is expected.
- B1: continue > fade at London open; effect concentrated in p1; small per-trade edge
  (≈ 1–3 bps) that ×1.5 costs may kill — E1 is the binding gate.
- B2: breakout arm positive pre-cost, marginal post-cost; w1 ≈ w2.
- C: long/mom arms weakly positive, short arm negative; n large enough to pass E2 but
  edge < costs is likely — E1 binding.
- D: hourly ≫ daily (reversion lives intraday in FX); sma200 filter helps by avoiding
  counter-trend fades; (20,80) threshold trades little enough to survive costs.

Prediction check goes in the RESEARCH-LOG entry regardless of outcome.
