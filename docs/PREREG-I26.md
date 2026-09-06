# PREREG I26 — regime-conditional sweep fade

> **OUTCOME: DEAD. OOS read SPENT 2026-08-25. See §8.**

**LOCKED 2026-08-25, BEFORE any OOS row was computed.**
ID allocated from `docs/STRATEGY-REGISTRY.md` ("Next free ID: I26", re-read at lock time).
Predecessor: `docs/PREREG-I25-g.md` (DEAD, its OOS read spent) · `docs/RESEARCH-LOG.md` §39i.

## 1. Why this is a new ID and not an eighth I25 letter

I25 spent its single OOS read and is closed. Its read produced one large, clean
result: the sweep signal carries alpha of **|z| 7–13 against a matched
random-entry null in BOTH directions**, and only its *sign* tracks the market
regime. Fading a swept low pays when the market mean-reverts and is actively
harmful when it trends down.

I25-g fixed the side (long-only) and was destroyed by that. **I26 conditions the
side on the regime instead of fixing it.** That is a different mechanism, so it
takes a new ID, a new pre-registration and its own single OOS read. Substituting
another cell into I25 would have been the re-parameterisation its own prereg
forbids.

## 2. Honest provenance

**Inherited from I25's IS fitting** (so, fitted): the 15m timeframe, the 2.0-ATR
realized-depth threshold, the vol-expansion filter (ATR14/ATR240 ≥ 1.0), the
5-ATR stop, the clock exit, the crypto venue.

**New, and derived from I25's OOS read rather than fitted to IS**: the regime
switch itself. The direction of the fix was decided by the OOS evidence before
any I26 cell was run.

**Fitted on I26's own IS grid** (36 cells): the regime lookback (960 bars) and the
hold (30 bars). Two free parameters over 36 cells.

I also tested the opposite reading in the same grid — trend-aligned
*continuation* rather than trend-aligned *fade* — and it is strongly negative
(−20 to −37 bps net). The grid therefore contains its own directional control.

## 3. The locked cell

`crypto | tf=15m | md2.0|ar1.0|fade|reg960|time|stop5.0|hold30`

| Element | Value |
|---|---|
| Universe | 51 Binance USDⓈ-M perps |
| Bars | 15m, aggregated from 1m |
| Level | confirmed fractal swing, `ict_core.swings(h, l, k=3)`, usable from bar `idx+3`, max age 120 bars |
| Trigger | first bar to pierce the level, realized depth ≥ 2.0 × ATR(14) |
| Vol filter | ATR(14)/ATR(240) ≥ 1.0 at the sweep bar |
| **Regime** | sign of the trailing **960-bar** (10-day) return at the sweep bar |
| **Side** | **fade the sweep, but only when the implied side agrees with the regime sign.** Uptrend ⇒ take swept-low fades (long). Downtrend ⇒ take swept-high fades (short). Disagreement ⇒ no trade. |
| Entry | market, next bar's open |
| Stop | sweep extreme ∓ 5.0 × ATR(14) |
| Exit | clock at 30 bars (7.5h). No take-profit. Stop wins intrabar ties. |
| Cost | 16.00 bps round trip (house model, 8 bps/leg) |

Everything is decided from bars ≤ the sweep bar. `test_i25.py`'s
truncation-based no-lookahead check covers this engine.

Selection rule as applied: among cells clearing all six house gates, take the
highest t; break ties by fewer parameters, then larger n. Two cells passed
(reg960/hold30 at t 5.01 and reg960/hold60 at t 4.45); this is the first.

## 4. IS numbers (2022-01-01 .. 2024-12-31), fixed at lock time

| Metric | Value |
|---|---|
| n | 3,085 (4.41 trades/day, 51 coins) |
| gross | +46.26 bps (t 7.66) |
| **net** | **+30.26 bps (t 5.01)** |
| net at 1.5× cost | +22.26 bps (t 3.69) |
| PF / win | 1.302 / 55.2% |
| exit mix | 0% TP / 12.3% SL / **87.7% time** |
| drop-top-10 of 51 coins | +14.49 bps (t 2.29) |
| 2022 / 2023 / 2024 | **+16.76** / +27.73 / +50.75 — all positive |
| long / short | +38.98 (t 5.22) / **+17.83 (t 1.77)** — both positive |

**All six house gates pass**, which no I25 cell managed. Note two things I25-g
could not do: 2022 is positive (it was −29.43), and **both sides are
net-positive**, satisfying hard rule 5 by result rather than by exclusion.

### Per-year null control — the check whose absence cost I25 its read

| Year | real | null | edge | z | outside 95% band |
|---|---|---|---|---|---|
| 2022 | +16.61 | −15.37 | +31.98 | **3.24** | yes |
| 2023 | +28.26 | −16.06 | +44.32 | **7.22** | yes |
| 2024 | +53.43 | −15.12 | +68.54 | **6.49** | yes |
| pooled | +29.99 | −17.45 | +47.44 | **9.74** | yes |

I25-g beat its null pooled at z 10.68 while hiding a zero-edge year (2022,
z −0.50) inside, and that pooling is what cost the read. **I26 beats its null in
every individual year**, bear year included.

## 5. Pass criteria for the single OOS read (2025-01-01 .. 2026-08-18)

ALL must hold for I26 to earn a registry row:

1. OOS net > 0 after 16 bps round trip.
2. OOS t ≥ 1.5 (crypto house bar, PREREG-I23 §7).
3. OOS mean outside the random-entry null's 95% band, same N0 construction
   (`i25_null.py`, 200 draws/coin, matched n, hold and long/short mix).
4. **Per-year null: BOTH 2025 and 2026 individually show edge-over-null z > 0.**
   This is the I25 lesson made a criterion. A single sign-flipped year fails it
   even if the pooled number is positive.
5. OOS net > 0 at 1.5× cost (24 bps).
6. OOS drop-top-10-coins net > 0.

Clears 1–6 ⇒ registry row, move to paper. Clears 1–4 but misses 5 or 6 ⇒
ALIVE-but-underpowered, paper-log only, no capital. Fails 1, 2, 3 or 4 ⇒ DEAD,
ID consumed.

**No second read. No re-parameterisation. No substituting another grid cell.**

## 6. Falsifiable predictions, fixed before the read

- **P1** OOS net lands in +10 to +50 bps/trade. Below +10 means the IS number was
  selection noise.
- **P2** OOS beats the pooled null with z > 3.
- **P3** *The central test.* **2025 is positive or at least null-beating.** I25-g
  lost −108.99 bps there at z −10.44. If the regime switch is the right mechanism,
  2025 is precisely where it must show up, because 2025 is the down-regime that
  destroyed the fixed-side version. If 2025 is still negative, the regime switch
  is cosmetic and I26 dies.
- **P4** Both sides stay net-positive OOS, or at worst neither side is
  significantly negative (t > −2).
- **P5** Win rate 50–58%, exit mix ≥ 80% clock.

## 7. What is being spent

I26's single OOS read. Verified before the read: every I26 result JSON contains
2022–2024 rows only.

## 8. OUTCOME — the single OOS read (spent 2026-08-25)

| Metric | IS | **OOS** |
|---|---|---|
| n | 3,085 | 1,264 (3.9/day, 50 coins) |
| gross | +46.26 (t 7.66) | **−1.67 (t −0.19)** |
| **net** | +30.26 (t 5.01) | **−17.67 (t −1.99)** |
| net @1.5× cost | +22.26 | −25.67 |
| PF / win | 1.302 / 55.2% | 0.857 / 47.4% |
| exit mix | 0/12.3/87.7 | 0/13.1/86.9 |
| drop-top-10 | +14.49 | −37.53 |
| long / short | +38.98 / +17.83 | **−43.21 (t −3.27)** / −0.96 |
| vs null (pooled) | +47.44 (z 9.74) | **−3.69 (z −0.51)** |
| vs null, 2025 | — | **−27.49 (z −2.74)** |
| vs null, 2026 | — | +26.89 (z +3.09) |

| # | Criterion | Result |
|---|---|---|
| 1 | OOS net > 0 | **FAIL** (−17.67) |
| 2 | OOS t ≥ 1.5 | **FAIL** (−1.99) |
| 3 | outside null 95% band | **FAIL** (z −0.51, inside the band) |
| 4 | both OOS years null-beating, z > 0 | **FAIL** (2025 z −2.74) |
| 5 | net > 0 at 1.5× cost | **FAIL** (−25.67) |
| 6 | drop-top-10 > 0 | **FAIL** (−37.53) |

**Verdict: DEAD.** Six of six failed. No row. ID consumed.

### Predictions scored

| # | Prediction | Result |
|---|---|---|
| P1 | OOS net +10..+50 | **REFUTED** (−17.67); by §6's wording, the IS number was selection noise |
| P2 | pooled null z > 3 | **REFUTED** (z −0.51) |
| P3 | **2025 positive or null-beating** — the central test | **REFUTED** (−40.84, z −2.74) |
| P4 | both sides positive, or neither significantly negative | **REFUTED** (long −43.21, t −3.27) |
| P5 | win 50–58%, exit ≥80% clock | **SPLIT**: win 47.4% refuted, exit 86.9% clock confirmed |

### What two spent reads jointly establish

| | IS net | OOS net | 2025 vs null | 2026 vs null |
|---|---|---|---|---|
| **I25-g** fixed side (long only) | +25.88 (t 5.46) | −47.50 (t −5.00) | z **−10.44** | z +7.47 |
| **I26** regime-conditional side | +30.26 (t 5.01) | −17.67 (t −1.99) | z **−2.74** | z +3.09 |

The regime switch **did** work in the direction predicted — it cut 2025's
anti-predictiveness from z −10.44 to z −2.74 and more than halved the OOS loss.
It was not enough, and 2025 stayed negative, so P3 fails and the mechanism dies.

The joint result across two independent, properly pre-registered reads is the
real finding: **whichever configuration is best in-sample, the out-of-sample
period systematically favours a different one.** Both times the OOS window's own
top cells were the arms IS selection had rejected — in this read the top three
OOS cells were all `cont` (continuation), the family the IS grid scored at −20 to
−37. The profitable configuration is identifiable only in hindsight, which is the
operational definition of a non-stationary signal.

### Closed

No second read, no re-parameterisation, no substituting the `cont` cells that
happened to work OOS — doing that is precisely the error this document exists to
prevent. **I26 is closed, and with it the ICT sweep-fade idea.** A third attempt
would need a genuinely new information source, not another way to slice this one.
