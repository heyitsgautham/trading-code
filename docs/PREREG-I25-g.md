# PREREG I25-g — crypto 15m long-only sweep fade

> **OUTCOME: DEAD. OOS read SPENT 2026-08-25. See §8.**

**LOCKED 2026-08-25, BEFORE any OOS row was computed.**
Parent record: `docs/PREREG-I25.md` · Research log: `docs/RESEARCH-LOG.md` §39.

This one IS a pre-registration, unlike `PREREG-I25.md` (a post-hoc spec record).
It is written and locked before the single OOS read it authorises. Everything
below — the cell, the selection reasoning, the pass criteria and the predictions
— is fixed now and is not to be edited after the read.

## 1. Honest provenance

This cell was found by IS search, not by prior theory. Roughly 250 IS cells were
evaluated across variants I25-a…f before this one. That multiple-testing burden is
real and is the reason the pass bar below includes a null control and a cost
stress rather than just a t-stat.

What is *not* fitted: the fade direction, the market-entry rule and the clock exit
were all selected on FX and NSE data before crypto 15m was run, and the
conditioning idea (deep sweep, vol expansion) came from FX 1m decile tables.
What *is* fitted to crypto IS: the timeframe (15m), the depth threshold (2.0 ATR),
the stop width (5 ATR), the hold (30 bars) and the long-only restriction.

## 2. The locked cell

`crypto | tf=15m | md2.0|ar1.0|long|time|stop5.0|hold30`

| Element | Value |
|---|---|
| Universe | 51 Binance USDⓈ-M perps, `backtest/data/crypto_1m` |
| Bars | 15m, aggregated from 1m within session (crypto is continuous) |
| Level | confirmed fractal swing low, `ict_core.swings(h, l, k=3)`, usable from bar `idx+3`, max age 120 bars |
| Trigger | first bar to pierce the level, whose **realized depth** ≥ 2.0 × ATR(14) |
| Regime | ATR(14) / ATR(240) ≥ 1.0 at the sweep bar (vol expanding) |
| Side | **LONG only** (fade of swept lows). See §3. |
| Entry | market, next bar's open |
| Stop | sweep extreme − 5.0 × ATR(14) |
| Exit | clock at 30 bars (7.5h). No take-profit. Stop wins intrabar ties. |
| Cost | 16.00 bps round trip (`crypto_costs` house model, 8 bps/leg) |
| Sizing | ₹1L-equivalent notional per trade, comparability only |

Selection rule that picked it, stated as applied: among long-only IS cells with
n ≥ 1000 that clear net>0, drop-top-10>0 and 1.5× cost stress>0, take the highest
t; break ties by fewer parameters, then larger n. That is this cell (t 5.46,
n 4,853, no trend gate).

## 3. Why long-only is not a rule violation

Hard rule 5 requires both sides **tested**, not both traded. They were: 40
short-side cells were run in the same grid and **zero were net-positive**, best
−1.48 bps. That is the tenth independent short-side failure in this repo. The
short side is excluded on evidence, and its exclusion is part of the locked spec.

## 4. IS numbers (2022-01-01 .. 2024-12-31), fixed at lock time

| Metric | Value |
|---|---|
| n | 4,853 (7.64 trades/day across 51 coins) |
| gross | +41.88 bps (t 8.83) |
| **net** | **+25.88 bps (t 5.46)** |
| net at 1.5× cost | +17.88 bps (t 3.77) |
| PF / win | 1.257 / 56.4% |
| exit mix | 0% TP / 12.5% SL / **87.5% time** |
| drop-top-10 of 51 coins | +15.11 bps (t 2.94) |
| 2022 / 2023 / 2024 | **−29.43** / +48.53 / +49.29 |
| vs random-entry null | null −16.93 [95% −23.84..−8.90], edge **+42.81**, z 10.68 |
| null by year | 2022 **−4.18 (z −0.50)** · 2023 +62.42 (z 12.82) · 2024 +61.99 (z 7.44) |

**Known IS failure, stated before the read:** it fails the every-year-positive
gate. 2022 is not merely negative, the signal has *no measurable edge* there
(z −0.50 vs null). A trend gate (SMA 96/192/480/960) was tried as a fix and made
2022 worse, not better. So the honest claim is a **regime-dependent alpha** that
works outside sustained crypto bear markets, not an all-weather edge.

## 5. Pass criteria for the single OOS read (2025-01-01 .. 2026-08-18)

ALL of the following must hold for I25-g to earn a registry row:

1. OOS net > 0 after 16 bps round trip.
2. OOS t ≥ 1.5 (the crypto house bar, per PREREG-I23 §7).
3. OOS mean sits **outside the random-entry null's 95% band**, same N0 construction
   as IS (`backtest/i25_core/i25_null.py`, 200 draws/coin, matched n and hold).
4. OOS net > 0 at 1.5× cost (24 bps round trip).
5. OOS drop-top-10-coins net > 0.

If it clears 1–5 it earns a row and moves to paper. If it clears 1–3 but misses
4 or 5, it is recorded as ALIVE-but-underpowered, no capital, paper-log only.
If it fails 1, 2 or 3 it is DEAD and the ID is consumed.

**No second read. No re-parameterisation after the read.** If the cell fails,
the failure is recorded and the idea is closed; a different cell from the same IS
grid may not be substituted (I16-B4 / I19 discipline).

## 6. Falsifiable predictions, fixed before the read

- **P1** OOS net lands in +5 to +45 bps/trade. Below +5 means the IS number was
  selection noise.
- **P2** OOS beats the random-entry null with z > 3.
- **P3** OOS win rate lands 52–58% (IS 56.4%), and the exit mix stays ≥80% clock.
- **P4** The short side stays net-negative OOS, making it eleven for eleven.
- **P5** The regime dependence persists: any sustained OOS drawdown stretch in
  crypto shows near-zero edge versus null, as 2022 did, rather than a smooth
  positive. If OOS is uniformly positive across sub-periods, my regime story is
  wrong even if the P&L is right.

## 7. What is being spent

I25's single OOS read. It has not been touched: every result JSON produced so far
contains only 2022–2024 rows, verified programmatically.

## 8. OUTCOME — the single OOS read (spent 2026-08-25)

Window 2025-01-01 .. 2026-08-18. Read once, against the criteria locked in §5.

| Metric | IS | **OOS** |
|---|---|---|
| n | 4,853 | 1,845 (5.93/day, 50 coins) |
| gross | +41.88 (t 8.83) | **−31.50 (t −3.32)** |
| **net** | +25.88 (t 5.46) | **−47.50 (t −5.00)** |
| net @1.5× cost | +17.88 | −55.50 |
| PF / win | 1.257 / 56.4% | 0.715 / 46.7% |
| exit mix | 0/12.5/87.5 | 0/18.4/81.6 |
| drop-top-10 | +15.11 | −62.67 |
| vs random null | +42.81 (z 10.68) | **−26.12 (z −4.46)** |

| # | Criterion | Result |
|---|---|---|
| 1 | OOS net > 0 | **FAIL** (−47.50) |
| 2 | OOS t ≥ 1.5 | **FAIL** (−5.00) |
| 3 | outside null 95% band | **FAIL** — and on the wrong side |
| 4 | net > 0 at 1.5× cost | **FAIL** (−55.50) |
| 5 | drop-top-10 > 0 | **FAIL** (−62.67) |

**Verdict: DEAD.** Five of five criteria failed. Even *gross* is negative OOS, so
this is not a cost problem, it is a sign problem. No row. ID consumed.

### The finding that justifies the spent read

Alpha over the matched random-entry null, per year, across the full five years:

| Year | edge over null | z | crypto tape |
|---|---|---|---|
| 2022 | −4.18 | −0.50 | bear |
| 2023 | +62.42 | +12.82 | recovery |
| 2024 | +61.99 | +7.44 | bull |
| **2025** | **−89.25** | **−10.44** | drawdown |
| 2026 | +55.58 | +7.47 | up |

The signal has **large, genuine predictive power whose sign flips with the
regime** — |z| between 7 and 13 in *both* directions. It is not a weak edge and it
is not noise. Fading a swept low works when the market mean-reverts and is
actively harmful when it trends down, because the swept low keeps going. 2022 and
2025 are the two down-regimes and they are the two failures; 2023, 2024 and 2026
are the up-regimes and all three are strongly positive.

This also explains the P4 miss below: 3 of 40 OOS short cells were net-positive
(best +17.53), the first time short cells have paid anywhere in this repo — in
precisely the window where the long side collapsed.

### Predictions scored

| # | Prediction | Result |
|---|---|---|
| P1 | OOS net in +5..+45 bps | **REFUTED** (−47.50). By §6's own wording, the IS number was selection noise |
| P2 | beats null with z > 3 | **REFUTED** (z −4.46, wrong side) |
| P3 | win 52–58%, exit ≥80% clock | **SPLIT**: win 46.7% refuted; exit mix 81.6% clock confirmed |
| P4 | short side stays negative OOS | **REFUTED** — 3 of 40 short cells positive, best +17.53 |
| P5 | regime dependence persists | **CONFIRMED emphatically** — the most useful result here |

### What must NOT happen next

No second read. No substituting another cell from the same grid. The obvious
follow-up — a regime detector that flips the *side* rather than gating entry
(fade in mean-reverting regimes, go with the sweep in trending ones) — is a
different mechanism and needs its own ID, its own pre-registration and its own
OOS read. I25 is closed.
