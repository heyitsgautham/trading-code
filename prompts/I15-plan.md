# I15 plan - crypto strategy proposal + cost-model verification

Date: 2026-08-23
Status: PROPOSAL, nothing run yet. No ID allocated in STRATEGY-REGISTRY.md.
Source: three doc/code audits (research log, backtest results, data inventory) plus one cost-model verification pass.

## 1. Diagnosis - what nine crypto attempts actually showed

Every directional signal died. The only survivor was carry.

Directional, refuted:

- I7 CHoCH port: IS +102.49bps t 6.48, OOS -25.29bps t -1.35, PF 0.908. Both nulls beat real OOS.
- I8 funding-rank: full-51 Sharpe 1.295 IS / 2.145 OOS, but liquid-25/35 IS Sharpe -0.233 / 0.054. Edge was the price leg (IS price 14.0bps vs funding 7.8bps), contradicting its own thesis.
- I10 xmom: best cell Sharpe 1.143 but t=1.96, below the t>=2 bar. OOS never read.
- I11 tsmom: 0/30 cells reach |t|>=2, max 1.648. Realised vol 33.2% vs 25% target.
- I11b lowvol: 0/72 cells |t|>=2. Effect runs backwards versus the equity low-vol anomaly.
- I13 reversal: 23/72 cells clear |adj t|>=2 and ALL are negative, down to -48bps.
- crypto_ic: IS -11.96bps t -3.62, OOS -14.19bps t -4.09. Random-entry null reproduces it within ~1bp.

Carry, survived:

- I9 basis: mechanism validated, refuted at taker cost. OOS -6.19bps t -8.41. Breaks even only at <=4.9bps/leg.
- I12 carry: OOS +18.41bps, PF 2.931, maxDD -0.543%, CAGR 2.07%. Overlap-adjusted t 1.328, below bar. Dead for capital, not dead as a mechanism.

## 2. Cost model verification (corrections to earlier claims)

### 2.1 The 8bps is crypto, not Indian

Disjoint file sets, no cross-application.

| | Crypto | NSE |
|---|---|---|
| Where | `i8_funding_bt.py:35`, `i9_basis_bt.py:45`, `i11_core.py:261`, `i12_carry_bt.py:75`, `i13_reversal_bt.py:116` | `engine/costs.py:18-23`, `i6_costs.py:43` |
| Value | 8.0 bps per side / per leg (5bp taker + 3bp slip) | STT/GST/stamp/brokerage routes; tiers 4-14bps by liquidity rank |
| Convention | per side | round trip |

Only crossover: `crypto_ic_capital.py:26` imports `ict_capital.py:23` which imports the NSE `futures_rt` route.
It always runs `cost_mode="scale"`, so the NSE route is never invoked on the crypto path.
Dead import, not a bug.

### 2.2 Leverage IS used in some crypto backtests

Correction to an earlier blanket claim of "no leverage anywhere".

- `i11_tsmom_bt.py:71,200-208` and `i11b_lowvol_bt.py:73-74`: explicit `TARGET_VOL=0.25`, `MAX_LEVERAGE=3.0`. Cost is charged on the levered weights, so leverage DOES inflate fee drag here.
- `crypto_ic_capital.py`: realized `max_notional_x` 1.55 to 1.75, gross cap 4.0.
- `i13_reversal_bt.py:19`: "gross capped at 1.0x, unlevered".
- I12 headline numbers ARE genuinely unlevered. Its `LEVERAGE_GRID=[2,3,5]` (`i12_validate.py:57,258-267`) is a mechanical side-diagnostic, never folded into net_bps/CAGR/Sharpe, and does not touch `cost_frac`.

### 2.3 Denominator - the round trip is 16bps of gross, not 32bps

`i9_basis_bt.py:136` and `i12_carry_bt.py:296` compute `4 legs * 8bps / 2`.
The /2 expresses return per unit of GROSS (spot 1.0 long + perp 1.0 short = 2.0 gross units).
Since 1 capital unit finances 2 gross units (perp on margin only), 16bps of gross is also ~16bps of capital.
The 32bps figure was against one leg's notional, which is the wrong denominator.

### 2.4 Verified Binance VIP0 fee table - the perp taker was 5bp all along, not 4bp

Verified VIP0, with and without the BNB discount:

| | Spot maker | Spot taker | Perp maker | Perp taker |
|---|---|---|---|---|
| Raw VIP0 | 10.0bp | 10.0bp | 2.0bp | 5.0bp |
| BNB-discounted | 7.5bp | 7.5bp | 1.8bp | (not separately re-verified) |

**Correction to the earlier draft of this section.** Perp taker is 5bp, not the 4bp claimed
before. The house crypto convention (`i8_funding_bt.py` etc: 5bp taker + 3bp slip = 8bp/leg)
had this right the whole time - the 4bp figure was the error, not the house model.
Spot carries no maker rebate at VIP0: maker and taker are both 10.0bp raw / 7.5bp with BNB.

I12 CELL-B OOS, gross = 34.41 bps/trade, all four fee models now reported:

| Fee model | Cost (bps of gross) | Net bps/trade | CAGR |
|---|---|---|---|
| House flat 8bp/leg (as coded) | 16.0 | 18.41 | 2.07% |
| Real VIP0 taker (10 spot / 5 perp) | 15.0 | 19.41 | - |
| Maker, no BNB (10 spot / 2 perp) | 12.0 | 22.41 | - |
| Maker + BNB (7.5 spot / 1.8 perp) | 9.3 | 25.11 | 2.82% |

Maker+BNB buys +6.7bps over the house convention (18.41 -> 25.11 bps/trade, CAGR 2.07% ->
2.82%) - a real improvement, never a sign flip, and the capital-efficiency ceiling in §2.6
below survives every fee model tested.

### 2.5 Maker+BNB rescue check across every crypto arm - only I9 flips, and it's noise

Applying the maker+BNB fee row to every crypto arm's own gross bps, not just I12's:

| Arm | Gross | Net at house 8bp | Net at maker+BNB | Verdict |
|---|---|---|---|---|
| I9 basis | +9.81bp | -6.19bp (t -8.41) | **+0.51bp** | Flips sign, but noise-level - not a rescue |
| I12 carry (CELL-B) | +34.41bp | +18.41bp | +25.11bp | Already positive, gets better |
| I7 CHoCH | -9.29bp gross | -25.29bp | still negative | Unsavable - gross itself is negative |
| crypto_ic | +1.80bp gross OOS | negative | still negative | Gross too thin to survive any fee row |
| I10 xmom | net-positive at taker already | - | - | Died on t (1.96 < 2 bar), not cost |
| I11 tsmom | net-positive at taker already | - | - | Died on t (max 1.648), not cost |
| I11b lowvol | net-positive at taker already | - | - | Died on t (max 0.636), not cost |

**Only I9 flips sign under maker+BNB, and +0.51bp is indistinguishable from zero at any trade
count measured in this repo** - a rounding error, not a rescue. I7 and crypto_ic have gross
edges too negative for any fee model, maker or taker, to save. I10/I11/I11b were never
fee-bound to begin with: their net bps were already positive at taker cost, and they died on
statistical significance, a signal problem no fee correction touches.

**Restated finding: "fees kill everything" was wrong for two different reasons on two
different arm shapes** - negative-gross directional arms can't be saved by any fee model, and
the momentum arms that failed were never fee-killed in the first place.

### 2.6 Revised failure taxonomy

"Fees kill everything" was too broad. There are two distinct failure modes:

1. High-turnover directional: genuinely killed by fees. crypto_ic ran ~1950 trades/yr, which at 16bps RT is ~312% of capital per year in costs. I7 and I13 share this shape.
2. Low-turnover carry: fees are survivable. I12 clears costs comfortably (fees 46% of gross) and still only makes 2.07% CAGR unlevered, because 34.41bps of gross is spread over holds up to 4320h.

I12's problem is not enough return per unit time, not too much friction.

## 3. Data on disk (what is buildable)

| Dir | Symbols | Range | Schema |
|---|---|---|---|
| `crypto_perp_1h/` | 297 | 2022-01-01 to 2026-08-19 | OHLCV + quote_volume, 1h |
| `crypto_spot_1h_wide/` | 239 | 2022-01-01 to 2026-08-19 | close + quote_volume |
| `crypto_funding_wide/` | 297 | 2022-01-01 to 2026-07-31 | rate, 8h grid |
| `crypto_1m/` | 51 curated | 2022-01-01 to 2026-08-18 | 1m perp klines, 5.2G |

Key facts:

- Binance only. Spot and USDS-M perp. No other venue.
- Delisted symbols deliberately included in the 297-wide store. Survivorship handled.
- Point-in-time universe via `i11_core.pit_universe()`, top-N by prior-year median quote volume.
- NO open interest, NO order book, NO liquidation feed, NO options. `quote_volume` is the only liquidity proxy.
- Fetch scripts hit `data.binance.vision` public dumps. No API key, no auth, resumable.
- `docs/DATA-INVENTORY.md` does not yet document the wide universe. Docs are stale relative to disk.

## 4. Recommendation, ranked

### Rank 1 - I15: quarterly-futures term-structure carry, FUTURES-ONLY

**Headline change from the original sketch below: FUTURES-ONLY, not spot-vs-quarterly.**
Short the richer leg / long the cheaper leg between a Binance USDS-M quarterly delivery
contract and the perp on the same underlying. Both legs are futures in the same margin
account - no spot leg. Harvest the annualized basis to expiry; funding accrues on the perp
leg for the whole hold as a first-order P&L term, not a footnote.

The spot leg was always the expensive leg (§2.4). Dropping it is a genuine cost-structure
change, not a re-parameterization:

| Structure | Legs (round trip) | Cost/unit gross, maker+BNB | Cost/unit gross, real taker | Cost/unit gross, house 8bp/leg |
|---|---|---|---|---|
| Spot-vs-perp (I9/I12's structure) | 2 spot + 2 perp | 9.3bp | 15.0bp | 16.0bp |
| Futures-only (I15's structure) | 4 perp/futures | **3.6bp** | **10.0bp** | 16.0bp (identical - the house row is instrument-blind, see below) |

Note the house-convention row shows **no** advantage for either structure - 4 legs x 8bp/2 =
16bp/unit gross either way, because that flat convention doesn't distinguish instrument type.
The entire cost case for futures-only lives in the maker+BNB and real-taker rows, not the
house row kept for I9/I12 comparability.

Why it fits what the repo learned:

- Convergence at expiry is mechanical, not statistical. The quarterly must cash-settle against the index. No other strategy in the repo has a hard contractual anchor - I9/I12's "convergence" was a soft signal (funding turning negative, or a hold cap), not a settlement date.
- 2 to 4 rolls per year amortises round-trip cost (3.6-16bp/unit gross depending on fee model, see table above) to a small annual drag under any of the three fee models.
- It extends the one family that survived OOS rather than re-litigating a dead one.
- If the real problem is "carry works but the annualized number is too small", a bigger carry source is the direct fix. Quarterly basis historically runs well above perp funding carry in bull regimes.
- Data is free and unauthenticated through the same pipeline already in use.

Honest downside: quarterly basis is regime-dependent, rich in bull and flat or inverted in bear.
RESEARCH-LOG section 20 establishes that OOS 2025-26 is the bearish window.
Expect this to look weak OOS. That is the correct, harsh test, not a reason to redraw the split.

**Full pre-registration:** `docs/PREREG-I15.md`, locked 2026-08-23, before any I15 code runs.
It is authoritative on every design detail - the falsifiable predictions, the 64-cell grid,
the selection rule, and the registration bar - none of which fit in this plan file's summary.

### Rank 2 - levered I12

Leverage, not maker fees, is the real lever. `i12_validate.py` already has the 2/3/5x grid computed.
At 5x mechanical it is roughly 10% CAGR on roughly -2.7% DD.
That number explicitly ignores margin calls, funding on the larger notional, and borrow cost (`i12_validate.py:416-423`).

Blocker: I12's single OOS read is spent.
Re-reading at maker fees or with leverage is p-hacking.
The only honest validation left is forward paper trading, which is the phase the repo is in.

### Rank 3 - a proper I6 port to crypto (not I7's flawed one)

I7 ported I2's CHoCH signal (I2 honest OOS t 2.14), not I6's corrected form (I6 honest OOS
t 3.32) - and even that port dropped the two corrections that mattered on the NSE side
(§14a/§14b): I6's point-in-time top-160 universe, and equal-notional sizing. I7 ran on neither.

I6's own beta-control study (RESEARCH-LOG §14i) found its edge is **day-and-symbol selection
realized through the hold, not the overnight gap**: blanket overnight on I6's universe LOSES
5.6bps a night (t -19.7), and buying the same names on random days loses just as much (-5.3bps,
t -10.2). Only I6's specific (symbol, date) selection is positive. That is exactly the
correction I7 never carried over when it ported I2 instead of I6.

A proper port would rebuild I7 with I6's PIT universe construction and equal-notional sizing,
to test whether the day-and-symbol selection mechanism - not the CHoCH entry mechanics, which
§14i's own decomposition shows carries the smaller, less significant half of I6's edge -
transfers to crypto perps. Not attempted yet. Ranked third because it needs a new universe
construction pass before any backtest, not just a parameter change, and Rank 1 above already
has a locked pre-registration ready to run.

### Rank 4 - OI / taker-flow data unlock

`data.binance.vision/data/futures/um/daily/metrics/` carries `sumOpenInterest`, taker long/short volume ratio, and top-trader long/short ratio.
The repo currently has zero OI and zero liquidation data.
This is the one dataset that reopens the RESEARCH-LOG open thread "reversal conditioned on a real liquidation feed".
Not a strategy yet. Roughly 1h to fetch. Can run in parallel with rank 1.

## 5. I15 pre-registration sketch - finalized in `docs/PREREG-I15.md`

The sketch below is the original proposal; its fields are updated in place to match what was
actually locked, so this table stays accurate instead of drifting into a second, stale copy of
the design. `docs/PREREG-I15.md` is authoritative on every detail that doesn't fit a one-row
sketch - the falsifiable predictions, the full 64-cell grid, the selection rule, and the
registration bar.

| Field | Value |
|---|---|
| Signal | Annualized basis `(F_quarterly/P_perp - 1) * 365/days_to_expiry`, enter when \|basis\| > threshold T |
| Legs | **FUTURES-ONLY, no spot leg.** Short the richer leg / long the cheaper leg between a quarterly delivery future and the perp, dollar-neutral. Both directions tested (Hard Rule 5) |
| Exit | Hold to expiry (mechanical convergence), or a basis-collapse exit back inside +/-T_exit, or roll into the next quarter (ROLL on/off swept) |
| Universe | BTC + ETH first (quarterly kline availability CONFIRMED for both, 2026-08-23 - see §6), then any symbol with >=2yr quarterly history |
| Costs | Three rows, all reported: house 8bp/leg (16bp/unit gross - identical for both structures, instrument-blind), maker+BNB 1.8bp/leg (3.6bp/unit gross - where the futures-only advantage actually lives), real-taker 5bp/leg (10bp/unit gross) |
| Holdout | IS 2022-01-01 to 2024-12-31, OOS 2025-01-01 to 2026-12-31. House convention. Never redraw |
| Gate | IS only. Overlap-adjusted t >= 2, every-year positivity, BULL/BEAR/FLAT split reported on the equal-weight universe index |
| Controls | `null_random` and `null_flip`, same as I11-I13 |
| Multiple testing | Benjamini-Hochberg q=0.05 across the 64-cell grid, applied at the selection stage |
| Kill rule | If the IS gate fails, no OOS read. ID consumed, done |

## 6. Immediate next actions

1. ~~Verify quarterly klines exist on the archive~~ **DONE, CONFIRMED 2026-08-23:**

```
curl -sI "https://data.binance.vision/data/futures/um/monthly/klines/BTCUSDT_240329/1h/BTCUSDT_240329-1h-2024-01.zip" | head -1
curl -sI "https://data.binance.vision/data/futures/um/monthly/klines/ETHUSDT_240329/1h/ETHUSDT_240329-1h-2024-01.zip" | head -1
```

Both returned **HTTP/2 200** for 2024-01. I15 is live on both BTCUSDT and ETHUSDT. Note this
confirms the *remote* archive exists - the local quarterly-kline store still needs to be
fetched onto disk before any backtest runs; it is not yet one of the directories in §3's table.

2. Read the existing leverage diagnostic before deciding rank 1 vs rank 2:

```
python -c "import json;d=json.load(open('backtest/results/i12_oos_read.json'));print(json.dumps(d['cells']['CELL-B']['leverage'],indent=2))"
```

3. ~~Write `docs/PREREG-I15.md` from the section 5 sketch and commit it BEFORE writing any backtest code.~~ **DONE, 2026-08-23** - `docs/PREREG-I15.md` is locked, before any I15 code runs, with the futures-only pivot as the headline design change from the sketch this section started from.
