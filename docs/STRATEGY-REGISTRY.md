# Strategy Registry

Named candidates that survived research (see RESEARCH-LOG.md for the full
graveyard). IDs are stable handles for the paper/orchestrator phases.
None has earned capital yet.

## ID convention — "Ix"

`Ix` is the namespace for every registered strategy in this repo: I1, I2, I3, ...
"Ix strats", "the Ix family", "the Ix series" all mean the registered set as a whole; a bare `I4` means that one strategy.

- **This file is the only place an ID is allocated.** Nothing is an `Ix` until it has a row in the table below.
- **Next free ID: I27.** Take the next integer, never fill a gap. *(I21 allocated 2026-08-24 per owner instruction — futures-momentum session, sub-labels I21-a…e; I22 reserved-gap: never used, I23 = crypto daily-bar track. I24 allocated 2026-08-24 per owner instruction — G10 spot-FX track, letter suffixes forever (I24-a…), recorded in `PREREG-I24.md`'s header.)*
  Labels I10, I11, I13, I16, I17, I19, I20 and I24 are CONSUMED but hold no row: rejected at the IS gate with the OOS read unspent, so none met the registration bar (RESEARCH-LOG §19, §21, §24, §27, §28, §32, §33, §36). **I25 is CONSUMED with its OOS read SPENT and failed** (RESEARCH-LOG §39, §39i). They are never to be reused.
  **Workstream-label note (2026-08-24):** I21 was allocated by `PREREG-I21.md` (futures track); I22 letters a–d were consumed by the options workstream (RESEARCH-LOG §38) and hold no rows; I23 crypto track and I24 forex track are owner-allocated workstream labels (see their PREREG headers). Supersedes the earlier "I22 reserved-gap: never used" remark above.
  **I20 letter-series detail (2026-08-24):** per explicit owner instruction, session "profitable Ix" re-used the consumed **I20** label as a letter-series slot (`I20-a…k`, `docs/PREREG-I20A.md` header records the reassignment). Eleven equity-only families were tested; none earned a row: I20-a delivery%-spike continuation (OOS read SPENT, failed locked rule) · I20-b results-drift PEAD-lite (IS-gate) · I20-c announcement-pop fade (IS-gate) · I20-d B4 rel-volume selector (OOS read SPENT via `PREREG-I20-B4.md`, sign-flip fail on all four gates) · I20-e rebalance drift (dead descriptively) · I20-f I6 entry-execution variant (deprioritized, paper-phase fills question) · I20-g 52wH basket (beta-null kill) · I20-h block-print continuation (beta-null kill) · I20-i buyback tender run-up (thin/n, PDF data blocker) · I20-j delivery%-veto on I6 stream (inverse/non-monotone, fails null) · I20-k market-neutral pairs reversion (anti-predictive). RESEARCH-LOG §37. The letters are consumed; any future idea takes the next free integer or an owner-assigned track label.
  **I27 note (2026-08-25):** walk-forward configuration switching on the same sweep signal (re-select fade vs continuation every 60 days from trailing 180-day performance, decided only from already-closed trades). **NOT REGISTRABLE and no OOS read taken** -- there was no clean holdout left, the 2025-26 window having been read by I25-g and I26. Best track +5.87 bps t 1.64 (vs always-fade -0.73, always-cont -34.09): adaptive switching genuinely helps and still fails the every-year gate (2022 -50, 2026 -6), because the lag at regime turns costs more than the switch saves. **I27 is NOT consumed** -- the label remains free, since no read was spent and no gate was cleared; next free ID stays I27. **The decisive test came last (§41c): measured cross-sectionally (each trade net of the equal-weight universe move over its own holding window, i.e. what a balanced long/short book earns), the edge is -0.30 bps at t -0.08 (IS), **-7.55 t -2.44 over the full 2022-26**, and -24.07 t -5.24 OOS, at the same setting where the directional book earns +12.36 at t 3.07 IS. 100% of this signal is market beta and its actual coin-selection content is NEGATIVE -- the names it picks underperform the universe**, which explains the regime sign-flips, both OOS failures, and why no cost model or timeframe could rescue it. **Methodology lesson: a random-entry null does NOT establish alpha for a directional book** -- it controls entry timing, not market exposure. The beta-neutral test costs one column of arithmetic and would have killed this before either OOS read was spent. Run it first on any directional strategy. RESEARCH-LOG §41.
  **I26 detail (2026-08-25):** regime-conditional sweep fade, the successor mechanism I25's OOS read pointed at (side switched on the sign of a trailing 960-bar return: uptrend take swept-low fades long, downtrend take swept-high fades short). CONSUMED, **OOS read SPENT and FAILED** via `docs/PREREG-I26.md`. This is the cautionary row of the whole registry: it is the ONLY cell in this line of work to pass **all six house gates in-sample** (net +30.26 bps t 5.01, 2022/23/24 all positive, drop-top-10 +14.49, 1.5x stress +22.26, and BOTH sides net-positive) **and** to beat a matched random-entry null in every individual year (z 3.24 / 7.22 / 6.49) -- and it still died OOS at -17.67 bps (t -1.99), inside the null band at z -0.51, failing 6 of 6 pre-registered criteria. Zero gate-passers across 180 cells on the other three markets. **Lesson: maxing out the IS bar, per-year null control included, is not predictive of OOS survival**; and across both I25 and I26 the OOS window's top cells were always the family IS selection had rejected, which is the signature of a non-stationary signal. RESEARCH-LOG §40. The ICT sweep-fade idea is closed; a third attempt needs a new information source, not another slice.
  **I25 detail (2026-08-25):** ICT liquidity-sweep fade on **1m through 60m** bars, run across all four markets the repo holds (NSE stock futures, NSE index, Binance perps, G10 spot FX), letter-suffixed `I25-a/b/c/d/e` on the one ID. CONSUMED. The 1m work died at the plan's own early-stop cost gate. A 15m long-only variant (**I25-g**) cleared five of six IS gates and beat a random-entry null by z 10.68, so `docs/PREREG-I25-g.md` was locked and **I25's single OOS read was SPENT on it 2026-08-25. It failed all five pre-registered criteria**: OOS net -47.50 bps (t -5.00) against IS +25.88 (t 5.46), gross also negative, and worse than random at z -4.46. (`docs/PREREG-I25.md` is a post-hoc spec record for variants a-f and never authorised a read.) At 1m nothing came within 6.8x of its cost. Raising the bar timeframe does lift edge-per-trade (cost is fixed per trade while bar ATR grows), and exactly one cell finished net-positive in-sample: **crypto 15m, +7.68 bps/trade, t 1.99, n 7,757** -- recorded as the best variant found, NOT a candidate, because it fails four independent robustness checks (2022 -4.91, drop-top-10 -1.64, 1.5x cost stress -0.32, short side -7.36); the edge sits in 2023, in 10 of 51 coins, long-only. Crypto is the clear answer to "which market pays most" here. NSE at 15m/60m is untested rather than refuted: a session holds 25 bars at 15m and 7 at 60m, and a k=3 fractal needs 7 plus a 3-bar lag, so almost nothing fires. Two results outlived the strategy: the ICT displacement-FVG step is **edge-destroying**, not a neutral filter (FX fwd15 +0.108 bps with market entry, -0.025 after waiting for the gap, -0.081 with a limit at its proximal edge, confirming §10's retracement refutation transfers from 15m to 1m); the signal is worth roughly **9% of one bar's ATR** at 1m, so any vehicle whose round trip exceeds that cannot pay it; and above all, **the edge's SIGN flips with the market regime** -- versus a matched random-entry null it scores z +12.8 (2023), +7.4 (2024), +7.5 (2026) but z -0.5 (2022) and **-10.4 (2025)**. A large effect pointing both ways is untradeable as a fixed-side rule. Corroboration: 3 of 40 OOS short cells paid (best +17.53), the first short-side cells to pay anywhere in this repo, in exactly the window the long side collapsed. **Methodology lesson: run the null per regime, not pooled** -- pooled over 2022-24 this cell beat its null at z 10.68 while containing a zero-edge year, and that pooling is what cost the OOS read. RESEARCH-LOG §39. Reusable: `backtest/i25_core/i25_data.py`, one loader giving identical numpy structs for all four markets at any timeframe, with a session-id field carrying NSE's 15:20 square-off, the FX weekend stop and crypto's 24/7 continuity.
  **I24 detail:** forex track closed after six locked amendments and 57 cells across every documented FX premium family (trend TSMOM, cross-sectional momentum, carry ×4 constructions, sessions, reversion ×5, TO M, Donchian-trail); carry was real-but-uncertifiable (positive 6 of 7 IS years, killed by the 2020 unwind). Letter variant **I24-a** (USDINR managed-float, FRED DEXINUS 2000–2026, RESEARCH-LOG §36b) likewise CONSUMED with no row: the 25-year drift premium is real (always-long roll Sharpe 1.02; vol-managed U0v 1.14) but fails the every-year-positive gate in both forms; spike-fade reversion refuted hard (t −4.21). Any return to FX needs either a vehicle change (NSE currency derivatives data beyond daily fixings / FX options) — both blocked on data sourcing.
  ⚠ **I19 was allocated by a CONCURRENT session while another session was drafting a different `PREREG-I19.md`** (RESEARCH-LOG §33, lesson 46). That document was renumbered to I20 before any result was recorded. Re-read this line immediately before locking a pre-registration and again before recording its outcome; the registry is not locked against concurrent writers.
  **I18 HAS a row** (below): it passed its IS gate and spent an OOS read, which is what earns an ID, then failed the registration bar on OOS t.
  **I23 HAS a row** (below), same reason: owner-allocated in session 2026-08-24 to the crypto track (letter suffixes forever, I23-a, I23-b, ... — recorded in `PREREG-I23.md`'s header); it spent fifteen OOS-equivalent reads across its v1 + letter variants and failed the registration bar everywhere (RESEARCH-LOG §34).
  **I14 is now CONSUMED and holds no row (2026-10-08):** `docs/PREREG-I14.md` (short-premium NIFTY weekly straddle and iron fly, 216 cells) was run IS-only and REJECTED AT THE IS GATE at both STT 0.10% and 0.15%, with the OOS read NEVER SPENT and BANKNIFTY never read. The cascade ends at zero cells (best IS t 1.31; the 81 cells that clear BH all have negative means). Iron fly -Rs 256 per lot per trade, not one of 108 cells positive; naked -Rs 60. ⚠ The committed `backtest/i14_shortprem_bt.py` is WRONG and must not be reused: it prices exits off the rolling ATM file (the DATA-INVENTORY §3 trap), charges no slippage and uses wrong lot sizes, and as written it "passes" all 216 cells at a median 91% win rate. The corrected copy is `put-ur-answers-here/work/search/i14/i14_fixed.py`. RESEARCH-LOG §44.
  **I15 is now CONSUMED and holds no row (2026-09-21):** its locked 64-cell grid was run IS-only and REJECTED AT THE IS GATE, killed at step 1 on trade count (best cell n=22 against a floor of 30), with the OOS read NEVER SPENT. A separate descriptive measurement over 36 BTC/ETH quarterly contracts agrees: a futures-only carry book held to settlement earns realised funding minus basis at entry, and the net median is negative at every entry horizon (-0.93% at 90 DTE, -1.40% at 60, -0.98% at 30). RESEARCH-LOG §42.
  *(Corrected 2026-08-23. This pointer had read "Next free ID: I13" since before I13 was run; PREREG-I15 §0 flagged it as stale.)*

  **⚠ 2026-10-10 — course follow-ups (RESEARCH-LOG §47): SMC A+ exit, stop, filter and vehicle variants, NASDAQ port, batch-142 ORB and a YouTube ICT channel. No survivor, no ID; next free ID is STILL I27.** The only both-splits-positive line, her marked style v7, is t 0.47 IS / 0.30 on the already-spent 2025-26 window, so it is a watch item, not a candidate.
  **⚠ 2026-10-08 — course-strategy search (owner's mother's SMC course, batches 139 and 142): seven families, ZERO survivors, two holdouts now SPENT. No ID allocated; next free ID is STILL I27.** RESEARCH-LOG §45. Spent and failed: (1) her six SMC setups as ATM option buys on NIFTY/BANKNIFTY/SENSEX (four versions, PREREG in `put-ur-answers-here/work/bt/PREREG.md`), OOS 2025-26 read once, all negative; (2) the NIFTY weekly ATR-band iron condor held to expiry (`put-ur-answers-here/work/search/condor/PREREG.md`), IS +Rs 248/lot t 1.96 then OOS +Rs 24/lot t 0.07. Do not re-read 2025-26 for either. Rejected at the IS gate with OOS unspent: expiry-day mean reversion, opening-range sweep reversal, and the I2/I6 CHoCH signal ported to NIFTY/BANKNIFTY overnight (2 signals in 3 years as registered). Not a holdout test: the VWAP 3rd-SD fade on NIFTY1! (TradingView, Oct 2023 to Oct 2026, negative before costs).
  **⚠ 2026-09-21 — `ksi-plans/` sweep: seven plans, four markets, ZERO survivors, and one holdout is now BURNED. No ID allocated; next free ID is STILL I27.** RESEARCH-LOG §43.
  Per the owner's standing instruction for that session ("only put the profitable iterations as Ix"), nothing earned a row, because nothing was profitable. Plans tested: `fvg.md`, `ifvg.md`, `opening-range-bracket.md`, `vwap-mean-reversion.md`, `vix-mean-reversion.md`, `pead.md`, `combinations.md` (`arbitrage-binance.md` is §42).
  **The one thing a future session MUST NOT repeat: the 2025-26 holdout for the STANDALONE IFVG signal (long-only, multi-session hold, no CHoCH, no MTF tap) HAS BEEN READ AND FAILED** — liquid-50 n 4,506, net **-7.61 bps t -1.50**, both OOS years negative (2025 -0.07, 2026 -22.22), drop-top-10 -18.64 at t -3.67; full-210 -5.24 at t -1.88. It had already failed its IS gate on the overlap-adjusted t (0.6-1.0 against the 2.0 bar), so by I25's precedent it consumes no label and holds no row, but **the read is spent and the window is not reusable for this signal.** ⚠ Process note: that read was dispatched by a subagent while a "hold the read" instruction was in transit and completed before it arrived. The overlap check and the OOS read agree, so no conclusion depends on the ordering.
  **Whether to consume I27 to mark that burned holdout is an OWNER DECISION and has been left open deliberately** — consuming an ID is irreversible under this file's own "IDs are permanent" rule, so the session recorded the fact rather than spending the label.
  The result worth carrying forward: standalone IFVG's OOS beta-neutral alpha is **+35.30 bps at naive t 7.15** (≈1.44 overlap-adjusted) while the same trades net -7.61, because gross directional return of +18.74 cannot cover a 26.35 bps round trip. **Real, out-of-sample, universe-relative alpha that is smaller than the toll is not an edge.**

> **2026-08-23 - I16 consumed, no row.** `docs/PREREG-I16.md` locked two NSE-equity families and **both were rejected at the IS gate; the OOS split was never read** (RESEARCH-LOG §27).
> Family A (cash-intraday cross-sectional residual reversal) is refuted **on sign**: at zero cost and zero slippage the book still reads -3.84 bps/leg (t -3.03), because the effect is intraday CONTINUATION, not reversion.
> Family B (overnight cross-sectional selection) produced its best cell at +6.48 bps t 4.84 (n=6,160) and it **failed drop-top-10 (-1.45) and 2022 (-7.97)** - an Adani-and-PSU 2022-24 artifact.
> The near-miss worth remembering is **B4, top-10 by relative volume**: +5.02 bps, t 3.52, and the only arm in the grid that PASSES drop-top-10 (+0.18). It fails one condition only, 2022 at -2.18 bps.
> B4 must not be re-parameterised to clear 2022; that is exactly the post-hoc rule editing pre-registration prevents. It needs its own pre-registration and its own OOS read.
> Reusable output: `backtest/i16_panel.py` builds `data/eq_panel.parquet`, a CA-adjusted 223k-row NSE symbol-date panel with PIT ranks, delivery percentage and ban flags, which is the cheap entry point for any future cross-sectional equity study.

> **2026-08-23 - I17 consumed, no row.** `docs/PREREG-I17.md` attacked the single gate I6 misses (OOS t 2.75 against the t>=3 bar) by overlaying §27a's delivery-percentage conditioner onto I6's fixed trade stream. **REJECTED AT THE IS GATE, OOS never read** (RESEARCH-LOG §28).
> The decisive result is P4: the weight-tilt arms beat a **seeded permutation of their own weight vector** by 0.155 bps, and one tilt arm was worse than its null. The tilt carries no information; its apparent +0.3 to +0.9 bps over I6 is weight dispersion, not conditioning.
> Two veto cells missed by margins fixed in advance and were NOT rescued: A_0.2 by **0.047 bps** on the null margin, A_0.4 by **0.07** on the t bar.
> What is real and worth knowing: vetoing the top 40% of I6's trades by delivery percentage lifts IS net **+12.82 to +17.74 bps** and beats its null by 4.1 bps, but costs 35% of the sample so t stalls at 3.23. That is the third confirmation that **filters raise bps and not t on this signal family** (I4, I5, and now this).
> **I6's status is unchanged by this work: still OOS t 2.75, still the repo's best candidate, still at paper.**

> **2026-08-23 - I19 consumed, no row.** Tested day-N-open exit variants N in {2, 3, 5} of the I6 signal on cash-delivery costing - the last untested equity-route structural adaptation of the winning family. **Rejected at the IS gate; the OOS read was never spent** (RESEARCH-LOG §32).
> Decisive numbers: gross rises sublinearly 16.8 → 28.1 bps against a hold-length-invariant ~27.4 bps delivery toll; best cell o5 nets +0.67 bps at t 0.08; every cell fails 2022 and 2024; drop-top-10 -15.9 is the worst in the family's record; TP/SL exits grow to 22.5%/29.3%, dragging P&L toward the cancelling TP/SL mix (§15).
> Control check passed vs §26: o1 n 1884, -10.57 bps, t -2.70 vs n 1886, -10.6, -2.72.
> No re-parameterisation - same discipline as I16-B4: chasing 2023 (+37.0 at o5) with longer N or looser brackets is post-hoc rule editing needing its own IS selection and OOS read.
> Closes the SMC family's equity-market route on all structural variants: o1 on delivery §26, cash intraday §26/§27b, extended-hold §32. Reusable output: `backtest/i19_stage1_is.py` + `backtest/results/i19_stage1_is.json`.
- **IDs are permanent.** Never reuse, never renumber, never recycle a retired one.
  A refuted strategy keeps its ID with status `DEAD` so old sessions and chat logs stay readable.
- **Registration bar:** an idea earns an ID only once it has an OOS read on the house convention (IS 2022-24 / OOS 2025-26, net of costs, liquid universe).
  Backtest arms, sweeps, and refuted variants live in `RESEARCH-LOG.md` without an ID.
- **A changed exit mechanism or vehicle is a NEW ID, not a variant of the old one.**
  Converting a time-exit strategy to TL/SL/trailing-SL removes its P&L mechanism (RESEARCH-LOG §15), so it needs its own ID and its own full IS-only selection plus one OOS read.
- Corrections to an existing strategy's *numbers* keep the ID (I2's honest re-measure is still I2); a corrected *strategy* gets a new one (I6 is I2's corrected form, not a new I2).

> **⚠ 2026-08-19 — I1–I5 numbers in their own sections below are as-published and
> OPTIMISTIC. They have now been re-measured; see "Cross-strategy comparison" just
> under the table.** Two corrections (RESEARCH-LOG §14a/§14b): (1) the universe was
> `results/liquid_universe.json`, a *full-period* liquidity ranking, so later IPOs
> get credited with liquidity they had not yet earned; (2) slippage was a flat
> 3bp/side against a measured 4–14 bp/side on the futures route. Effect on OOS
> net bps / t: **I1 +50.5/1.59 → +20.9/0.58 · I2 +32.6/3.34 → +21.1/2.14 ·
> I4 +53.1/3.61 → +32.7/2.11 · I5 +53.5/2.90 → +24.8/1.38.** I4 and I5 also lose
> the "positive every year" property their sections claim (both fail 2024).
> Only I6 is computed the honest way throughout.

| ID | name | vehicle | horizon | OOS net (as pub.) | OOS t (as pub.) | **OOS net / t (HONEST)** | all 5 yrs +ve (honest) | status |
|---|---|---|---|---|---|---|---|---|
| I1 | RSI-F4 dip-buy | stock futures | 1–8d swing | +50.5 bps | 1.59 | **+20.9 / 0.58** | NO (2026 −16.1) | DOWNGRADE — edge was mostly universe lookahead |
| I2 | SMC s25 CHoCH long | stock futures | overnight | +32.6 bps | 3.34 | **+21.1 / 2.14** | yes (2022 +0.2) | paper-log; I6 is its corrected form |
| I3 | ITM expiry-day pm momentum | NIFTY ITM weekly options | intraday (expiry pm) | +₹550/lot | 1.06 | n/a — not comparable | no (2022, 2023 −ve) | WATCHLIST (weak) |
| I4 | SMC s25 CHoCH + IFVG confluence | stock futures | overnight | +53.1 bps | 3.61 | **+32.7 / 2.11** | **NO** (2024 −0.3) | paper-log; every-year claim does not survive |
| I5 | SMC s25 CHoCH + 3-condition | stock futures | overnight | +53.5 bps | 2.90 | **+24.8 / 1.38** | **NO** (2024 −13.3) | paper-log; t < 2 honest |
| **I6** | **SMC s25 CHoCH long, PIT top-160 universe, equal-notional** | stock futures | overnight | - | - | **+17.6 / 3.32** (pre-2026-04-01 STT; now **+14.6 / 2.75**, see note below) | **yes** (min +3.6; now min +0.5) | **clears every house gate** as-published; ⚠ 2026-08-23 STT hike drops OOS t below 3 - GK decision: **stays at paper**, not demoted |
| I7 | SMC CHoCH signal (I2's), Binance USDⓈ-M perps, 60m/size-96, dollar-neutral | crypto perpetual futures | 48h clock | -25.3 bps | -1.35 | same (measured honest throughout, no correction applies) | **NO** (both OOS yrs -ve) | **DEAD** - IS edge t 6.48 survived 5 categories of adversarial attack, failed the single OOS read; never earned capital |
| I8 | cross-sectional funding-rate positioning, dollar-neutral perp ranking | crypto perpetual futures | 72h rebalance | +42.0% CAGR (Sharpe 2.14, full-51) | 2.73 | liquid-35 OOS +19.0% CAGR / t 1.68, but liquid-35 IS **-0.6% CAGR / t 0.09** (sign flip) | **NO** (IS liquid-25 2022 -6.8%, 2024 -9.36%) | **DEAD** - full-51 headline is an illiquid-tail artifact; liquid-universe result flips sign IS vs OOS (RESEARCH-LOG §17e) |
| I9 | cash-and-carry basis, long spot / short perp | crypto spot + perpetual futures | carry (funding-flip or 720h cap) | -6.19 bps | -8.41 | same (measured honest throughout; positive only at maker fees, breakeven ~4.9bps/leg) | **NO** (both OOS yrs -ve at taker cost) | **DEAD for capital** - signal real (beats both nulls, funding leg +8.93bps) but unlevered ceiling 2.52% CAGR at zero cost, below cash; never earned capital |
| I12 | selective long-horizon funding carry, long spot / short perp | crypto spot + perpetual futures | 720-4320h carry | +18.41 bps | 4.11 nominal | **overlap-adjusted t 1.328** - the honest figure; overlapping multi-week holds inflate the raw per-trade t | **yes** (2025 +16.73, 2026 +21.09) | **DEAD for capital** - first crypto arm in this repo to SURVIVE an OOS read (positive, beats both nulls, positive in all 3 regimes), but unlevered CAGR 2.07% and return/drawdown 6.07 vs I6's 9.90 (§23) |
| I18 | SMC s25 CHoCH long, **ADX gate removed**, vol-ratio >=1.5 kept, PIT-160, equal-notional | stock futures | overnight | +12.96 bps | 2.79 | **+12.96 / 2.79** (measured honest throughout) | **yes** (min 2022 +1.16) | **DEAD** - passed IS at t 3.76, OOS t 2.79 misses the t>=3 bar; beats both nulls hugely (-68.7 flip, -16.7 random), so it fails significance, not validity (RESEARCH-LOG §29) |
| I23 | crypto track: daily-bar families on BTC/ETH majors — Donchian / SMA / RSI / weekly-TSMOM long-only, two-sided mirrors, XS mega-cap rotation, dual-major consensus gate, BTC/ETH pair reversion, QQQ→BTC lead-lag (letters a-g under one ID per owner allocation 2026-08-24) | Binance USDⓈ-M perps (daily bars; majors + fixed pre-2022 top-10 mega-caps) | daily bars, signal-exit (+ MAXH time caps on I23-e) | best cell: SMA-always-in ETH l100 **+48.9%/yr** net | 1.17 | **+48.9 / 1.17** (best of 15 reads; all others ≤ +5.4%/yr or negative) | **no** (OOS regime bear/chop: BTC B&H −11.2%/yr, ETH −17.9%/yr) | **DEAD** - zero survivors in 8 families / ~60 IS cells / 15 OOS reads; every cell fails §7 jointly (t≥1.5 ∧ outside ±40–100%/yr null bands ∧ fee-robust), because the 2025–26 holdout cannot certify any edge this small (RESEARCH-LOG §34) |
| **I21** | **expiry-week drift, next-month STF series** — enter close(E−1), exit close(E+1) around each month's single-stock-futures expiry E, all eligible PIT-160 names (I21-b). Variants under the same owner-mandated ID: I21-a XS momentum (DEAD, read spent), I21-c PEAD-lite + I21-d basis sorts + dividend-fade scrap refuted at IS/unregistered (RESEARCH-LOG §35) | stock futures (**next-month contract**, no roll; priced on real bhav_full STF closes) | 2-session hold through expiry, monthly | − | − | **+48.0 bps / 1.51 month-clustered t** (n=2,762 OOS trades; per-trade t meaningless at ~150-name cross-section) | **yes** (IS +122/+88/+104 cash-proxy & +137/+129/+156 contract-level; OOS +40.8/+61.9) | **WATCHLIST / paper-log** — OOS-profitable in both years and drop-top-10-positive (+35.3), but edge halved vs IS (+140.9) and 18-month holdout cannot reach mc-t≥3 at this effect size (boot CI [−13.8,+105.7] straddles 0); pre-committed SINGLE re-read when archive reaches 2026-12-31 (RL §30 protocol). Exit mix 100% clock — owner TL/SL-style conflict declared; bracket conversion refuted at IS everywhere. Nulls: random mid-month windows −30bps (gap ≈ +170 IS), flip strongly negative. Basis context: near-vs-next gross parity (+170.4 vs +166.8) means no roll cost; close-auction fill realism = paper-phase question |

> **⚠ 2026-08-20 — I6's figures above are SPOT-PROXIED and the ₹1L convention mis-costs them.
> See `docs/VEHICLE-DECISION.md`.** Two corrections, opposite signs: (1) at a real futures lot
> (~₹6.4L) the flat ₹20/order brokerage amortises, worth **+3.3 bps/trade** — I6 is +21.1/3.97 OOS,
> not +17.6/3.32; (2) the backtest runs on CASH 1m bars, and stock futures trade rich (median basis
> +22.8 bps) and decay **−7.2 bps/day on I6 entry days** vs −1.7 control, worth **−3 to −7 bps/trade**.
> Applied, I6 is **OOS +15.8 bps t 2.91, IS +5.8 t 1.41, and 2022 turns −7.0** — it fails the t≥3 and
> all-5-years gates. The basis measurement is close-to-close, a longer window than the trade, so it is
> an UPPER bound on the drag; honest OOS is **+15.8 to +18.5 at t 2.9–3.4**. Also: the 0.26×-notional
> sizing needs ~₹5cr — at ₹50L run 1 lot/name capped at 6 concurrent (OOS +17.9%, DD −3.3%).
> Script `backtest/vehicle_bt.py`.

> **⚠ 2026-08-23 - Budget 2026 STT hike, I6 re-priced.**
> This is a straight re-pricing of a fixed, already-selected strategy, not a re-selection.
> Same PIT-160 universe, same tiered-slippage schedule, same 3bp embedded base slip, same equal-notional / dd-match convention as everywhere above.
> Effective 2026-04-01, futures STT (sell side) rose 0.02% → 0.05%, and options sell-premium STT rose 0.10% → 0.15%.
> Constants changed: `engine/costs.py:37` (`futures_rt`), `engine/costs.py:47` (`futures_flat15_rt`), `engine/costs.py:64` (`options_premium_rt`), `overnight_bt.py:46` (`fut_costs`), `opt_engine.py:87` (`opt_charges`).
> New result files: `results/i6_events_all210_slip3_stt2026.json.gz`, `results/i6_pit160_trades_stt2026.json.gz`, `results/i6_stt2026_summary.json`.
> **Trade stream, PIT-160, ₹1L convention - supersedes the +17.6/3.32 figure quoted throughout this file:** IS n=1886 +12.8 bps t **3.27** PF 1.25 (was +15.8 t 4.04 PF 1.32) · OOS n=846 +14.6 bps t **2.75** PF 1.30 (was +17.6 t 3.32 PF 1.38).
> **The OOS t-stat now falls below the house t≥3 gate.**
> Per-year: 2022 +0.5 (t 0.08, was +3.6/0.50 - now statistically indistinguishable from zero, not just weak) · 2023 +23.3 (t 3.82, was +26.3/4.31) · 2024 +12.5 (t 1.75, was +15.5/2.17) · 2025 +9.3 (t 1.57, was +12.3/2.08) · 2026 +26.9 (t 2.45, was +29.9/2.73).
> All five years stay nominally positive, so the every-year gate is met on sign only, by a narrower margin than before.
> Break-even slippage, PIT-160, recomputed both periods for consistency: IS 15.09 bp/side (was 16.63) · OOS 15.91 bp/side (was 17.43) - still above the 4–14 bp schedule used, with less headroom.
> ₹50L, I6's own registered convention (risk% dd-matched on IS to 7.5%, held fixed OOS): IS +74.5% CAGR 21.1% DD −7.5% (was +101.8%/27.3%/−7.5%) · OOS +31.8% **CAGR 20.3%** DD −4.0% (was +40.9%/25.7%/−3.9%) · **return/|maxDD| 7.95** (was ~10.5) · risk_used 0.60% (was 0.64%).
> ₹50L realistic config, 1 lot/name, k=6 concurrency (VEHICLE-DECISION §2): OOS **+14.8% / DD −3.6%** (was +17.9% / −3.3%), same 779/846 signals taken, same 0.94× peak notional - cost, not admission, drives the gap.
> Cash-tier stress schedule, OOS: net **+8.2 bps t 1.54** (was +11.2 t 2.11); 2022 now **−6.0 bps (t −0.85)**, already negative pre-hike, worse now.
> **2026-08-23, later the same day - the t-gap is now characterised, and it is a calendar question as much as an edge question (RESEARCH-LOG §30).**
> I6's per-trade edge did NOT decay out of sample, it improved: **+12.83 bps IS against +14.62 OOS**, with dispersion slightly lower OOS too.
> Its FULL-sample t is **4.23**; only the holdout-alone t is 2.76, because the OOS window holds 846 trades against IS's 1,886.
> At the edge already measured, I6 needs **1.18x its current holdout (about 1,002 trades, roughly a 1.8-year OOS window)** to reach t 3.0 - three to four more months of archive.
> Three separate attempts to close the gap by construction have now failed (I16, I17, I18), and §29 establishes the gap is unreachable by admission tuning from either direction.
> **This does not loosen the bar and does not change I6's status.** The recommended next step in §30 is to pre-commit NOW to a single re-read when the archive reaches 2026-12-31, and to read once - never to re-examine the holdout each time it grows.

> **2026-08-23, end of session - the t-gate outcome is CONVENTION-DEPENDENT (RESEARCH-LOG §31). Read this before quoting any I6 t-stat.**
> I6's OOS t is **2.76 at the Rs1L house convention** (the registered figure), **3.41 at a real futures lot** (where the flat Rs20/order brokerage correctly amortises), and **2.36 at real lot with the measured basis drag applied**.
> The honest band is **2.36 to 3.41** and the t>=3 gate sits inside it.
> At real lot size on the spot proxy, I6 clears **every** house gate: OOS +18.1 bps t 3.41, all five years positive (2022 **+4.6**, not +0.5), drop-top-10 +9.00.
> With the basis correction it clears none of the marginal ones.
> **Neither figure is being adopted as the headline.** The Rs1L number stays registered; selecting the favourable convention after the fact is precisely what pre-registration prevents.
> The deciding measurement - the true intraday basis drag - cannot be made with data available to Indian retail, because no expired-futures 1m source exists (DATA-INVENTORY §3). The close-to-close basis is an upper bound by construction.
> **Closing measurement (RESEARCH-LOG §31b-ter):** applied to I18 as well, the basis drag is **-6.92 bps** against I6's **-7.12** - essentially identical.
> Basis-corrected OOS at real lot, covered trades: **I6 +12.29 t 2.26 · I18 +11.35 t 2.37.** Both positive in both OOS years; neither clears t>=3.
> The drag is a PER-TRADE cost, so more trades cannot dilute it. **Every variant tested this session lands in the same place**, which is why admission tuning (I18), overlays (I17), and basis filtering (I20) all failed to reach the gate.
> **Caveat on the basis figure itself (RESEARCH-LOG §31b-bis):** the basis correction covers only **72% of IS trades**, and the 525 it drops average **+39.57 bps against the kept trades' +7.32**.
> Two thirds of the apparent IS collapse is a coverage artifact, not basis. The IS basis row must NOT be quoted as evidence about the basis.
> The OOS reading (89% coverage) is trustworthy: on the same 752 trades, spot proxy +19.98 t 3.65 against basis-corrected +12.8 t 2.36, a genuine ~7.2 bps drag.
> **This confirms `VEHICLE-DECISION.md` §3's standing recommendation under the new STT schedule: the binding open item is a basis-corrected read from a real fill, not the t-statistic.** The paper phase settles the slippage model and the basis simultaneously and is the highest-value next action.

> **GK's decision (2026-08-23): I6 STAYS AT PAPER TRADING, not demoted to watchlist, despite OOS t falling to 2.75.**
> Rationale: the edge is real and positive in every OOS year even under the new schedule.
> It is weaker than previously registered but not gone.
> The paper phase - measuring real fills against the participation-rate slippage model that was already this strategy's single biggest open risk - is exactly where a weakened-but-still-positive edge like this gets resolved, not another backtest re-cut.
> Three legacy scripts are NOT on I6's cost route and still carry the OLD 0.02% STT hardcoded: `st_overnight_bt.py:48`, `st_overnight_liquid.py:40`, `st_clean_bt.py:46` - each defines its own `charges_futures()` with `stt = 0.0002 * sell_val`, and none of them import `engine.costs`.
> They were not touched by this re-pricing and are stale for anything costed today.
> `docs/PREREG-I14.md` (short-premium options, not yet backtested) prices its `options_premium_rt` route at the STT that applied when it was written, 0.10% on sell premium.
> That route is now 0.15%, and the sell-premium leg is the OPENING leg of every structure PREREG-I14 proposes, so its cost assumptions are stale and should be re-checked before I14 is ever run.
> `docs/PREREG-I14.md` itself is unedited by this pass.
> Update 2026-10-08: I14 was run at both 0.10% and 0.15% STT and rejected at the IS gate either way; the STT change moves it by only Rs 2 to 4 per lot per trade (RESEARCH-LOG §44).

Honest = point-in-time universe + liquidity-tiered futures slippage, at each
strategy's own native width (liquid-50 for I1–I5, top-160 for I6). ₹50L capital
curves are in the comparison section below, on both sizing conventions.

---

## Cross-strategy comparison, all on ONE honest basis (2026-08-19, RESEARCH-LOG §14l)

The per-strategy sections above each quote numbers computed under the convention
that was current when that strategy was built. They are not comparable to each
other, and §14a/§14b showed they are all optimistic. This table re-measures
everything under **one treatment**: point-in-time universe
(`i6_costs.pit_ranks()`), liquidity-tiered futures slippage (`i6_costs.TIERS`),
costs recomputed at real position size (`i6_alloc.py`).

Scripts: `backtest/i6_compare.py` (I2/I4/I5), `backtest/i6_compare_i1i3.py` (I1/I3).
Data: `results/i6_compare_i2i4i5.json`, `results/i6_compare_i1i3.json`.

### A. Trade stream — as published vs honest

| strategy | universe | AS PUBLISHED OOS net / t | HONEST OOS net / t | honest OOS n | all 5 yrs +ve |
|---|---|---|---|---|---|
| I1 RSI-F4 | liquid-50 (static) | +50.5 / 1.59 | **+20.9 / 0.58** | 53 | **NO** (2026 −16.1) |
| I2 CHoCH | liquid-50 → PIT-50 | +32.6 / 3.34 | +21.1 / 2.14 | 263 | yes (2022 +0.2) |
| I4 = I2+IFVG | liquid-50 → PIT-50 | +53.1 / 3.61 | +32.7 / 2.11 | 147 | **NO** (2024 −0.3) |
| I5 = 3-condition | liquid-50 → PIT-50 | +53.5 / 2.90 | +24.8 / 1.38 | 96 | **NO** (2024 −13.3) |
| I3 ITM options | n/a — single instrument | +₹550/lot / 1.06 | not comparable, see note | 93 | no (2022, 2023 −ve) |

### B. The same signals on I6's width (point-in-time top-160)

| signal @ PIT-160 | IS n | IS net / t | OOS n | OOS net / t | per-year min | drop-top-10 | OOS @ cash tiers |
|---|---|---|---|---|---|---|---|
| **I2 signal = I6** | 1,886 | +15.8 / **4.04** | 846 | +17.6 / **3.32** | +3.6 | **+8.6** | +11.2 |
| I4 signal (+IFVG) | 890 | +20.2 / 3.61 | 442 | +20.1 / 2.44 | +11.9 | +3.5 | +13.7 |
| I5 signal (3-cond) | 549 | +23.2 / 3.28 | 299 | +21.3 / 2.15 | +19.9 | +2.2 | +14.8 |

**Widening fixes what filtering could not.** Every arm's drop-top-10 goes from
negative at native width (I2 −5.3, I4 −13.3, I5 −27.1) to positive at PIT-160
(+8.6, +3.5, +2.2), and I4/I5 recover the "all five years positive" property they
lose at liquid-50. The filters raise net bps/trade and lower the t-stat, because
they cut n by 50–70%; on one honest basis the unfiltered signal has the best
OOS t-stat of the three at both widths.

### C. ₹50L portfolio, honest treatment, compounding

Two sizing conventions: **legacy** = fixed 2% risk off the stop (what I1–I5
published); **I6** = equal-notional with risk% binary-searched on IS to a 7.5% IS
drawdown, then held fixed through OOS.

| signal @ width | sizing | risk | OOS ret | OOS CAGR | OOS maxDD | peak notional | OOS ret ÷ |DD| |
|---|---|---|---|---|---|---|---|
| I2 @ PIT-50 | legacy | 2.00% | +29.7% | 18.9% | −7.2% | 1.32× | 4.12 |
| I2 @ PIT-50 | I6 | 1.28% | +30.2% | 19.2% | −4.9% | 0.53× | 6.16 |
| **I6 (I2 @ PIT-160)** | **I6** | **0.64%** | **+40.6%** | **25.6%** | **−4.1%** | **0.26×** | **9.90** |
| I2 @ PIT-160 | legacy | 2.00% | +83.5% | 50.0% | −15.1% | 1.85× | 5.53 |
| I4 @ PIT-160 | I6 | 0.86% | +33.0% | 21.0% | −5.0% | 0.36× | 6.60 |
| I5 @ PIT-160 | I6 | 1.64% | +44.9% | 28.2% | −6.2% | 0.72× | 7.24 |
| I1 @ PIT-50 | legacy | 2.00% | +5.2% | — | — | — | — |

**I6 has the best risk-adjusted capital curve (9.90).** I5 @ PIT-160 earns more in
absolute terms (+44.9%) but at 1.5× the drawdown and a much weaker OOS t (2.15 vs
3.32).

⚠ **The legacy 2%-risk convention does not transfer to a wide book.** At PIT-160
it runs a −15% to −20% drawdown and 1.9–6.0× peak notional; on the full period at
2% risk I6 compounds to +932% at **10.4× peak notional**, which is unfundable and
is the same fiction §12e flagged for all-210 compounding. The convention was
implicitly calibrated for ~50-symbol books, where signal scarcity caps
concurrency. For a wide book, drawdown-matched sizing is the only honest basis.

### Exit mix — read this before choosing what to trade (RESEARCH-LOG §15)

| strategy | TP | SL | time / EOD | % of net from time exit |
|---|---|---|---|---|
| I6 | 1.5% | 2.2% | **96.3%** | **+101.5%** |
| I2 | 1.7% | 2.2% | **96.1%** | +96.8% |
| I4 | 2.4% | 3.3% | **94.3%** | +95.0% |
| I5 | 2.5% | 2.5% | **94.9%** | +90.2% |
| I1 | **75.2%** | 12.8% | 12.0% | −13.1% |
| I3 | 3.4% | **33.4%** | 63.1% | +388.4% |

**The owner trades TL / SL / trailing-SL, not clock exits.** On that criterion only
**I1** is stylistically compatible — and I1 is the weakest arm on honest numbers
(OOS t 0.58). The whole SMC family, I6 included, is a clock-exit strategy whose
bracket is decorative: its TP and SL legs cancel, and removing the next-day-open
exit removes the edge. A trailing-stop variant of I6 is a NEW strategy requiring
full validation, not a setting change — and trailing stops have already been
refuted in two other families (§8b, §11).

### Note on I3

I3 is excluded from the bps axis rather than estimated. It trades one instrument,
so there is no cross-section to rank point-in-time; and `TIERS` is derived from
stock cash/futures participation and has no meaning for an option-premium fill
(I3 already uses the correct model: `options_premium_rt`, ₹0.25/side, survives
₹1/side). Expressed as bps of premium controlled it reads OOS +292 bps (t 1.01) —
but ITM premium at ₹200–300 swings hundreds of bps on ordinary spot noise, a
structurally different variance regime from futures notional bps, so ranking it
against the others on that axis would be false precision.

### Note on I7

I7 sits outside this comparison section entirely, not just off the bps axis.
The re-measurement methodology above (`i6_costs.pit_ranks()`, the liquidity-tiered `TIERS`, `i6_alloc.py`) is built for NSE stock futures and has no equivalent on Binance USDⓈ-M perps - there is no point-in-time NSE-liquidity rank, no stock-cash-vs-futures participation ratio, and no ₹ notional to re-cost.
I7 was measured honestly from the outset on its own vehicle (real historical funding rate, real Binance taker fee, a flat modelled slippage) rather than published-then-corrected like I1-I5, so there is no as-published-vs-honest gap to report.
Its numbers are comparable to the others only insofar as both are "net bps/trade" - see RESEARCH-LOG section 16 for the full account, including why the tradeable book's OOS failure and the raw signal-information reading are two different questions.

### Note on I8

I8 also sits outside this comparison section - same reason as I7, no NSE-vehicle equivalent methodology applies to a Binance perp cross-section.
Unlike I7, I8's own headline number is itself the trap: the full-51-symbol result (+42.0% CAGR OOS) is optimistic in the same shape §14a/§14b describe for I1-I5, except the correction here is liquid-universe restriction rather than PIT-universe/slippage.
liquid-25 and liquid-35 IS results are negative or flat (Sharpe -0.233 / 0.054); OOS liquid results are positive but weak (t 1.38 / 1.68).
A sign flip across splits on the tradeable universe is the kill, not the OOS number in isolation - see RESEARCH-LOG §17e.

### Note on I9

I9 also sits outside this comparison section, for the same vehicle-equivalence reason.
Its OOS net/t figure IS directly comparable to I1-I7 on the bps/trade axis (both are per-trade bps), but the number that matters most is the fee-sensitivity table (RESEARCH-LOG §18d): the strategy is real and positive at maker fees (t 7.88) and fails only at Binance taker rates.
Even at zero cost the unlevered CAGR ceiling is 2.52%/year - a capital-efficiency ceiling, not a signal failure - see RESEARCH-LOG §18e.

### Bottom line

On one honest basis the ordering is **I6 > I5 ≈ I4 > I2 > I1**, and only I6 clears
every house gate. The two corrections cost I1 its edge entirely (OOS t 1.59 → 0.58)
and cost I4/I5 the "positive every year" claim their entries above still make at
liquid-50 width.
I7, I8, and I9 (crypto strategies, a different vehicle entirely) are all DEAD and
do not enter this ordering - see their own sections below.

---

## I1 — RSI-F4 dip-buy (`F4_refined_alt`, RESEARCH-LOG §8)

- **Entry (daily):** RSI(3, Wilder) < 10 AND close > SMA200 AND VIX > SMA10(VIX);
  limit fill next day at prior close −0.5% (no touch → no trade; gap-through → open).
- **Exit:** target entry +0.75×ATR14 (touch) · stop −5% · time-stop 8 trading
  days at close · stop-first on same-day ambiguity.
- **Universe/vehicle:** liquid-50, futures-listing-gated; stock futures ₹1L
  notional, 3bp/side slip.
- **Numbers:** IS n=171 PF 2.20 +95.5bps t 4.25 · OOS n=71 PF 1.59 +50.5bps
  t 1.59 · pooled n=242 PF 2.01 +82.2bps t 4.46 · every year net>0, WR≥60%.
- **Fragility:** OOS t<2, n small; drop-top-3-symbols → +32bps t 0.98;
  5bp slip → +47.7bps t 1.51.
- **All-210 breadth (2026-07-15): does NOT generalize** — other-160 OOS
  +3.8bps t 0.15 (n=229, slip optimistic there); pooled all-210 OOS +14.9bps
  t 0.76. Entire OOS edge is liquid-50. `results/mr_rsi2_f4_all210.md`.
- **₹50L @ 2% risk/trade** (₹20L notional/trade, fixed 5% stop):
  non-compounding +₹39.8L (79.7%, CAGR 18.1%, maxDD −8.8%); compounding
  +₹57.6L (115.2%, CAGR 24.3%, maxDD −12.3%); 4×-gross cap skips only 2
  trades (≈ same P&L) but peak margin 110–192% of ₹50L — funding is the
  binding constraint. Worst trade −₹2.9L (ADANIENT gap).
  `results/mr_rsi2_f4_portfolio_50L_risk2.md`. (1% risk replay:
  `results/mr_rsi2_f4_portfolio_50L.md` — non-comp +₹19.9L, comp +₹23.9L,
  CAGR 11.7%.)
- **Files:** `backtest/mr_rsi2_final_bt.py` (+ v2/verify/portfolio scripts),
  `results/mr_rsi2_final_report.json`, `results/mr_rsi2_f4_portfolio_50L.md`,
  Pine `indicators/mr-rsi3-f4.pine`.

## I2 — SMC s25 CHoCH long (`s25_CHoCH_L_mkt_swing_rr1.5_o1_vr1.5_adx20`, RESEARCH-LOG §10)

- **Entry (15m, liquid-50):** CHoCH bullish break of size-25 structure
  (pivot confirmed 25 bars, no repaint) · break-bar volume ≥1.5× 20-bar SMA ·
  ADX(14) ≥ 20 · entry window 10:00–14:30 · market at next bar open.
- **Exit:** stop at opposite swing pivot · target 1.5R · else next day's open
  (overnight hold).
- **Numbers:** IS n=509 PF 1.81 +31.6bps t 4.34 · OOS n=234 PF 1.90 +32.6bps
  t 3.34 · all 5 years positive. Futures costs, 3bp/side slip.
- **Breadth (all-210 run, 2026-07-14):** n=3,551; OOS +22.9bps t 4.8 (n=1,115);
  every year positive on every subset — strongest breadth evidence in repo.
  Exits: 96% next-day-open time-exits; bracket nearly decorative.
- **₹50L @ 2% risk/trade** (notional = risk ÷ stop-dist, median stop 3.55%,
  caps 1× position / 4× gross): liquid-50 fixed-base +₹69.2L (138%);
  **compounding +₹1.43Cr (285%, 35.7%/yr, maxDD 8.4%, worst trade −2.7%)** —
  realistic OOS run-rate 22–29%/yr. All-210 compounding (+₹48.3Cr) is
  economically fictional (slippage/capacity). Fixed-slice alternatives and
  per-year tables in the chat log. Capital: ₹50L comfortable (lot size binds,
  not margin; risk-consistent minimum ~₹35–40L).
- **Files:** `backtest/smc_bt.py`, `backtest/smc_core.py`,
  `results/smc_phase{3,4}_liquid50_15m.json`; all-210 + ₹50L sizing session:
  `docs/chats/2026-07-14-smc-all210-50L-sizing.md`.

## I3 — ITM expiry-day pm momentum (RESEARCH-LOG §11b)

- **Entry (1m, NIFTY weekly options, expiry day only — Thu ≤2025-08, Tue
  ≥2025-09):** window 13:00–14:30 · buy ITM CE/PE with LTP 200–300 whose
  %-move from day open beats index %-move by ≥8pp (no own-move floor) ·
  CE precedence, one position, re-entry allowed.
- **Exit:** SL −25% premium · TP +75% · square-off 15:15.
- **Numbers (₹0.25/side slip, lot 75):** IS n=227 +₹276/lot PF 1.15 t 0.86 ·
  OOS n=93 +₹550/lot PF 1.32 t 1.06 · ALL n=320 +₹356/lot PF 1.20 t 1.30 ·
  survives ₹1/side slip (+₹243, PF 1.13). Years: 2022 −9.8k, 2023 −2.4k
  negative; other four strongly positive.
- **₹50L @ 2% risk/trade (~22 lots):** non-compounding +₹21.6L (+43.2%,
  CAGR 7.4%, maxDD −29.1%); compounding +₹21.9L (+43.7%, CAGR 7.5%,
  maxDD −30.8%). Compounding adds nothing (2022–23 DD shrinks size into the
  recovery). Slippage at 22 lots untested — upper bound.
- **Fragility:** t 1.3 < house bar; found via ~340-config search (plateau-
  robust, IS-selected/OOS-confirmed, but multiple-testing risk stays).
- **All-210: N/A** — single-index strategy (NIFTY weekly options only); a
  cross-index test (BANKNIFTY/FINNIFTY/SENSEX, data on disk) would be the
  breadth analogue, not run yet.
- **Files:** `backtest/itm_divergence.py` (logic), `itm_divergence_bt.py`
  (harness), `itm_divergence_sweep.py` (engine), `itm_div_capital.py` (sizing),
  `results/itm_div_expiry_results.md`, `results/itm_div_final_trades.csv`;
  ₹50L @ 2% risk tables: `results/itm_div_capital_50L.csv` (+`_trades.csv`).

## I4 — SMC s25 CHoCH + IFVG confluence (RESEARCH-LOG §12b)

- **Entry (15m, liquid-50):** I2's base conditions — CHoCH bullish break of
  size-25 structure, break-bar volume ≥1.5× SMA20, ADX(14) ≥ 20, entry
  window 10:00–14:30, market entry at next 15m open — PLUS a bullish
  Inversion-FVG trigger on 15m within the 8 bars ending at the break bar
  (bearish FVG ≥0.10× ATR14, formed ≤30 bars prior, top closed through by a
  candle body).
- **Exit:** stop at opposite swing pivot · target 1.5R · else next day's
  open (overnight hold).
- **Numbers:** IS n=252 PF 1.90 +34.7bps t 3.52 · OOS n=127 PF 2.60
  +53.1bps t 3.61 WR 59.8%. Futures costs, 3bp/side slip, ₹1L notional.
- **All five years positive:** 2022 +25.6, 2023 +48.0, 2024 +26.7, 2025
  +46.4, 2026 +64.0.
- **Robustness:** 5bp slip OOS +49.1bps PF 2.41 t 3.33; all-210 breadth OOS
  n=580 +27.4bps PF 1.56 t 3.78.
- **₹50L @ 2% risk/trade** (liquid-50, futures route, 3bp/side): full 2022–26
  compounding +₹75.6L (151.2%), CAGR 23.4%, maxDD −6.2%, worst trade −2.71%
  of capital (−5.81% of notional), peak exposure 2.29× capital, 378 trades
  (1 skipped on the gross cap); full non-compounding +₹47.0L (94.0%), CAGR
  16.3%, maxDD −5.9%; OOS 2025–26 compounding +₹25.0L (50.0%), CAGR 31.2%,
  maxDD −5.5%, peak exposure 1.37×; OOS non-compounding +₹20.5L (41.1%),
  CAGR 26.0%, maxDD −4.6%. Return per risk unit (avg R): 0.124 full / 0.162
  OOS.
- **Status:** paper-log candidate (not capital) — halved trade count vs I2,
  inherits I2's drop-top10 concentration fragility, same
  overnight-continuation decay precedent as §2/§5e/§10. Single-condition
  alternative to I5: higher OOS t-stat and ~51% more trades, but weaker
  in-sample (+34.7/+31.7 vs I5's +42.8/+38.0). At ₹50L/2% risk, neither I4
  nor I5 beats plain I2 on capital growth (I2 full compounding +₹145.0L)
  because the filters cut trade count 49%/68%; they win on per-trade
  quality (avg R 0.162/0.155 OOS vs I2's 0.099) and run materially less
  exposure (peak 2.29×/1.80× vs I2's 3.85×).
- **Files:** `backtest/ict_i2_bt.py`, `backtest/ict_core.py`; results
  `backtest/results/ict_i2_conf*.json`; detail in RESEARCH-LOG §12b.

## I5 — ICT three-condition (HTF draw-on-liquidity + MTF 60m POI tap + LTF 15m IFVG) on SMC s25 CHoCH (RESEARCH-LOG §12d)

- **Entry (15m, long):** I2 base — pivot-size-25 bullish CHoCH, break-bar
  volume ≥1.5× SMA20, ADX(14) ≥20, window 10:00–14:30, market entry at next
  15m open — AND all three of:
  - C1 (HTF, Daily): an unswept confirmed 5-bar-fractal daily swing high
    ≥1.0×ATR(daily) above price, evaluated on the previous day only (no
    lookahead)
  - C2 (MTF, 60m): within the last 24 15m-bars, price tapped an untested 60m
    POI — unmitigated FVG ≥0.10×ATR, rejection wick ≥0.5 of range, or CISD
    opens-line (min run 2); POI consumed on first tap, killed on a close
    through its far edge, expires after 60 bars
  - C3 (LTF, 15m): within the 8 bars ending at the break bar, a bullish
    inversion FVG — a bearish FVG ≥0.10×ATR14 formed ≤30 bars prior whose top
    is closed through by a candle body
- **Exit:** stop at opposite swing pivot · target 1.5R · else next day's open.
- **Universe/costs:** liquid-50 and all-210 both validated; futures route,
  3bp/side, ₹1L notional.
- **Numbers:** liquid-50 IS n=157 +42.8bps PF 2.33 t 3.70 · OOS n=84 +53.5bps
  PF 2.59 t 2.90 WR 57.1%. all-210 IS n=710 +38.0 PF 1.82 t 5.47 · OOS n=390
  +27.5 PF 1.58 t 3.20 WR 54.9%. 5bp slip liquid-50 OOS +49.5 PF 2.40 t 2.68.
- **All five years positive on both universes:** liq-50 2022 +84 / 2023 +47 /
  2024 +18 / 2025 +58 / 2026 +48; all-210 2022 +43 / 2023 +40 / 2024 +32 /
  2025 +28 / 2026 +26.
- **₹50L @ 2% risk/trade** (liquid-50, futures route, 3bp/side): full 2022–26
  compounding +₹48.3L (96.5%), CAGR 17.1%, maxDD −5.2%, worst trade −2.04%
  of capital (−3.86% of notional), peak exposure 1.80× capital, 241 trades
  (0 skipped); full non-compounding +₹34.2L (68.5%), CAGR 13.0%, maxDD
  −3.6%; OOS 2025–26 compounding +₹14.6L (29.2%), CAGR 19.5%, maxDD −5.2%,
  peak exposure 1.18×; OOS non-compounding +₹13.0L (26.0%), CAGR 17.4%,
  maxDD −4.5%. Return per risk unit (avg R): 0.142 full / 0.155 OOS.
- **Status:** paper-log candidate (not capital) — 84 OOS trades on liquid-50
  is thin, drop-top-10 goes negative (−4.3), overnight-continuation decay
  precedent. At ₹50L/2% risk, neither I4 nor I5 beats plain I2 on capital
  growth (I2 full compounding +₹145.0L) because the filters cut trade count
  49%/68%; they win on per-trade quality (avg R 0.162/0.155 OOS vs I2's
  0.099) and run materially less exposure (peak 2.29×/1.80× vs I2's 3.85×).
- **Files:** `backtest/ict_three_opt.py`, `backtest/ict_core.py`; results
  `backtest/results/ict_3opt_*.json`; detail RESEARCH-LOG §12d.

## I6 — SMC s25 CHoCH long, point-in-time top-160 universe, equal-notional sizing (RESEARCH-LOG §14)

I6 is I2's signal, unchanged, with two non-signal changes. Neither introduces a
fitted parameter, and both apply just as well to I1–I5.

- **Entry (15m, long):** identical to I2 — bullish CHoCH break of size-25
  structure (pivot confirmed 25 bars, no repaint) · break-bar volume ≥1.5×
  SMA20 · ADX(14) ≥ 20 · window 10:00–14:30 · market entry at the next 15m
  open. **No confluence filter** (see below).
- **Exit:** identical to I2 — stop at the opposite swing pivot · target 1.5R ·
  else next day's open. 96% of exits are the next-day-open time exit.
- **CHANGE 1 — universe:** point-in-time top-160 by the PRIOR calendar year's
  median daily traded value, requiring ≥40 sessions that year
  (`results/liquidity_by_year.json`, `i6_costs.pit_ranks()`). This replaces the
  static `liquid_universe.json` slice, which is a full-period ranking and
  therefore leaks the future — it changes membership ~25%/yr at N=50 and is
  worth ~7–8 bps/trade.
- **CHANGE 2 — sizing:** equal notional per trade, replacing
  `notional = base × risk% / stop_pct`. The stop almost never fires, and
  realised dispersion grows sublinearly in stop distance, so risk-parity
  over-shrinks wide-stop trades. Per-trade Sharpe improves monotonically as the
  sizing exponent goes 1 → 0, identically IS and OOS.
- **Costing:** futures route, per-side slippage tiered by liquidity rank
  (4 / 6 / 7 / 9 / 11 / 14 bp for ranks 1-25 / 26-50 / 51-75 / 76-100 /
  101-150 / 151+), floored at a half-tick. Derived from measured participation
  rates corrected for stock-futures depth being 1.44–1.93× cash.
  N=160 was selected by a rule fixed in advance and using IS ONLY: *among N whose
  every in-sample year (2022/23/24) is net-positive, take the highest IS t-stat.*
  ("Positive every year" is partly an IS criterion, so it belongs in selection.)
  N=140/150 are disqualified on IS 2022; IS t peaks at N=160 (4.04). Every N from
  160 to 180 satisfies both gates — a plateau, not a spike.
- **Numbers (trade stream):** IS n=1,886 +15.8bps t 4.04 · OOS n=846 +17.6bps
  **t 3.32**. Per-year, **all five positive**: 2022 +3.6 (t +0.50) · 2023 +26.3
  (t 4.31) · 2024 +15.5 (t 2.17) · 2025 +12.3 (t 2.08) · 2026 +29.9 (t 2.73).
- **By market regime (NIFTY 50d SMA + 21d slope) — all six cells positive,
  strongest in BEAR:** IS BULL +14.9 / FLAT +15.2 / BEAR +53.3 · OOS BULL +19.8 /
  FLAT +16.1 / BEAR +23.9 · pooled BULL +15.6 (t 2.78) / FLAT +15.5 (t 3.93) /
  BEAR +33.2 (t 2.30). Best when beta is negative (2026: NIFTY −8.6%, I6 +29.9) —
  the opposite of the §3 swing-trap signature.
- **Concentration:** OOS drop-top-3 +14.1 (t 2.75) · top-5 +12.5 (t 2.44) ·
  top-10 **+8.6** (t 1.69) · top-20 +2.2. 179 distinct symbols traded OOS.
- **₹50L, risk calibrated on IS to a 7.5% IS drawdown (0.64%) then held fixed
  through OOS:** IS +₹50.9L (101.8%, CAGR 27.3%, DD −7.5%) · OOS +₹20.5L (40.9%,
  CAGR 25.7%, DD −3.9%, worst trade −1.16%) · full +₹92.7L (185.3%, CAGR 26.8%).
  OOS non-compounding +34.6% (CAGR 21.9%). One trade skipped by the caps.
  Peak notional **0.26× capital** (I2: 1.14×) — margin nowhere near binding, which
  makes it a good citizen in a multi-strategy book.
  Against the same-treatment I2 (PIT-50, risk-parity, identical costing):
  **OOS +40.9% vs +21.6% (1.89×)**, and on return per unit of realised OOS
  drawdown **10.5 vs 3.8**. The ordering holds at every IS drawdown budget from
  4% to 12.5% and non-compounding.
- **Why no filter:** the I4 IFVG filter still cuts total OOS return (16,835 →
  11,447 bps-units at top-150) and worsens drop-top-10 (t 2.15 → 1.29). Every
  §12b–§12d arm failed drop-top-10 because 50 symbols is too few to diversify,
  not because the signal was weak. Width fixes it; filtering makes it worse.
- **Fragility — read before trusting this:**
  - **2022 is the weak year, and it is only just positive: +3.6 bps at t +0.50.**
    The every-year gate is met in sign, on a plateau (N 160–180 all pass) rather
    than at a knife edge, but +3.6 with t 0.50 is statistically indistinguishable
    from zero — do not read it as a real 2022 edge. 2022's damage is concentrated
    in whipsaw months (Feb −42, Apr −43, May −25, Dec −26 against Mar +98): high
    dispersion, not high volatility (2022 entry ATR 0.52% vs 2026's 0.53%).
  - **⚠ The every-year gate is cost-schedule-dependent.** Under the pessimistic
    cash-derived schedule (`--tiers cash`) the strategy stays clearly profitable
    and still beats I2 (OOS +11.2 bps t 2.11; portfolio OOS +23.4% vs I2's
    +15.6%), but **2022 turns −3.0 and the gate fails**. Met on the correct
    (futures) cost model, lost on the stress model. This is the single reason a
    measured real fill, not another backtest, is the gating item before capital.
  - Neighbouring N are the same strategy: N=150 has OOS t 3.28 but 2022 −1.2;
    N=100 is all-years-positive but OOS t 2.36. N=160 is the IS-selected cell that
    satisfies both.
  - The best 10 OOS entry-days carry ~108% of total OOS net. After dropping the
    best 5 days I6 keeps +2,306 bps against I2's +1,638 — less fragile, not
    robust.
  - Break-even slippage is 16.0 bp/side IS and 17.4 OOS — comfortably above the
    4–14 bp schedule used, but not above a bad-execution scenario.
  - Slippage is a participation-rate model, never calibrated against a real
    fill. This is the single biggest open risk and the paper phase should
    measure it.
  - **Entry timing carries the smaller half of the edge.** On the same
    (symbol, date) pairs, a naive 15:15-close entry earns +8.9 bps (t 3.73)
    against I6's +15.3; the paired increment from the actual CHoCH entry is
    +4.5 bps IS (t 1.17) and +10.8 OOS (t 1.91). I6 is NOT overnight beta —
    blanket overnight on this universe loses 5.6 bps/night and random-day
    entries lose 5.3 — but the alpha lives in day/symbol selection, not in the
    intraday trigger. See RESEARCH-LOG §14i.
  - The one threshold I6 introduces — the ≥40-session PIT eligibility floor —
    is insensitive: sweeping it 20→60 moves IS +14.5…+16.1 and OOS +14.5…+18.0,
    with the top-150 OOS t between 3.17 and 3.28 throughout. (It cannot exceed
    60: 2021 data is H2-only, so a higher floor voids the 2022 universe.)
- **Status: clears every house gate — the first arm in this repo to do so — and is
  therefore a capital CANDIDATE, gated on one empirical item, not on more
  backtesting.** Gate by gate: beats I2 at matched drawdown ✓ (1.89×, and 10.5 vs
  3.8 on return per unit of drawdown) · OOS t 3.32 ≥ 3 ✓ · positive in all five
  calendar years ✓ (min +3.6) · positive in all three market regimes, IS and OOS,
  strongest in BEAR ✓ · drop-top-10 positive ✓ (first arm to fix that rather than
  inherit it) · survives a pessimistic cost schedule on aggregate ✓.
  **The gating item:** every number here rests on a participation-rate slippage
  model that has never been checked against a real fill, and the weakest gate
  (2022) flips sign between the two cost schedules. Measure actual fills in the
  paper phase; if they land at or better than the futures-corrected schedule, this
  is capital-grade. Sizing then starts small — the ₹50L/0.64%-risk configuration
  above runs peak notional 0.26× capital, so it can be scaled into rather than
  switched on.
- **Rolling universe screen tested, not adopted** (RESEARCH-LOG §14j): a trailing
  12-month screen is neutral (OOS +17.9 t 3.15 vs the prior-year screen's +18.0
  t 3.28); the 6-month variant posts the best IS t of any arm (4.96) purely by
  making Jan–Jun 2022 unrankable and deleting the sample's worst half-year. Kept
  in the repo as `i6_costs.rolling_ranks()` for mid-year decisions.
- **Files:** `backtest/i6_bt.py` (event stream + metadata; self-check
  reproduces I2's registry figures and matches I4's filter 379/379),
  `backtest/i6_costs.py` (PIT universe + tiered slippage; self-check),
  `backtest/i6_alloc.py` (portfolio sim; `--check` reproduces `ict_capital.py`'s
  published I2 figure to 0.02%). Results `backtest/results/i6_*`,
  `liquidity_by_year.json`, `fut_lot_sizes.json`, `fut_turnover_oos_cr.json`.
- **2026-08-23 - re-priced under the Budget 2026 STT hike** (futures sell-side
  STT 0.02% → 0.05%, effective 2026-04-01; full detail in the ⚠ 2026-08-23 note
  above the summary table).
  This is a re-pricing of the strategy above, not a re-selection - same PIT-160
  universe, same tiers, same sizing convention, only the cost constant changed.
  IS n=1886 +12.8bps t **3.27** PF 1.25 (was +15.8 t4.04 PF1.32) · OOS n=846
  +14.6bps **t 2.75** PF 1.30 (was +17.6 t3.32 PF1.38).
  **OOS t 2.75 is now below the house t≥3 gate.**
  Per-year: 2022 +0.5 (**t 0.08 - statistically zero**, was +3.6/0.50) · 2023
  +23.3 (3.82) · 2024 +12.5 (1.75) · 2025 +9.3 (1.57) · 2026 +26.9 (2.45); all
  five stay nominally positive.
  Break-even slippage: IS 15.09bp/side (was 16.63) · OOS 15.91 (was 17.43).
  ₹50L registered convention: OOS +31.8%, **CAGR 20.3%** (was 25.7%), DD −4.0%,
  **return/|maxDD| 7.95** (was ~10.5).
  ₹50L realistic k=6 config (VEHICLE-DECISION §2): OOS **+14.8%**, DD **−3.6%**
  (was +17.9%/−3.3%), same 779/67 taken/skipped - cost, not admission, moved.
  **GK's decision (2026-08-23): I6 stays at paper trading, not demoted,
  despite the gate miss** - rationale in the note above the table.

## I7 - SMC CHoCH signal, Binance USDⓈ-M perps, 60m/size-96, dollar-neutral 48h clock (RESEARCH-LOG §16) - DEAD

I7 is I2's SMC CHoCH signal, ported to Binance USDⓈ-M perpetual futures and
independently re-selected at a crypto-native structure lookback after the
literal size-25 port turned out to carry a units bug (§16c).
It is registered here because it completed an OOS read on the house
convention, which is the registration bar - not because it survived.
**It never earned capital, holds no candidate or paper-log status, and is
not on any watchlist. Status: DEAD.**

- **Entry (60m bars, 51-symbol Binance USDⓈ-M perp universe, long AND
  short):** CHoCH or BOS break of size-96 structure (~4 wall-clock days of
  pivot confirmation - the crypto-native re-derivation of I2's NSE
  structure lookback; the literal size-25 port carries zero information on
  24/7 bars, RESEARCH-LOG §16c) · break-bar volume ≥1.5× 20-bar SMA ·
  ADX(14) ≥ 20 · market entry at next 60m open.
- **Exit:** pure 48h time exit. No stop, no target - mirrors I2's own ~96%
  clock-exit reality (RESEARCH-LOG §15) rather than reintroducing a
  bracket, after the 1.5R-bracket first attempt (§16b) was refuted on a
  different, unrelated signal shape.
- **Costs:** Binance taker 5bp/side + 3bp/side slip + REAL historical
  funding rate (`crypto_funding.py`), not a flat approximation. $1M book,
  $100k notional/trade, 3× gross-exposure cap.
- **Selection:** the (tf, size, tag, filter, horizon) cell was chosen on a
  270-cell IS-only sweep (`i7_signal_study_full.json`) and locked in
  `i7_v2_bt.py` BEFORE any OOS data was touched. It then passed five
  categories of adversarial IS robustness testing - HAC/Newey-West, block
  bootstrap, day- and symbol-clustering, survivorship add-back, a
  12-quarter jackknife, independent recomputation, and Benjamini-Hochberg
  FDR at q=0.05 across all 270 cells (RESEARCH-LOG §16e).
- **Numbers (trade stream):** IS n=2678 +102.49bps **t 6.48** PF 1.443,
  43/51 symbols positive · OOS n=1626 **-25.29bps** **t -1.35** PF 0.908,
  23/50 symbols positive. Both OOS null controls beat the real signal
  (random-entry -12.05bps, direction-flip -6.75bps, vs real's -25.29bps).
- **$1M book (unhedged):** IS +292.7% (CAGR 58.0%, Sharpe 1.53, maxDD
  -14.5%, 2.99yrs) · OOS **-20.6%** (CAGR -13.2%, Sharpe -0.01, maxDD
  -48.1%, 1.63yrs). A BTC beta-hedge variant is worse in both splits, not
  better (Sharpe 1.53→0.55 IS; hedge itself costs $829,920 IS / $497,280
  OOS in turnover) - do not re-add (RESEARCH-LOG §16f/§16g).
- **Why it failed despite passing every IS test:** a large share of the
  unhedged IS return was time-varying crypto beta, not stock-selection
  alpha (hedging collapses IS Sharpe 1.53→0.55); the IS edge concentrated
  in the short side (long +76.4bps / short +123.6bps) during 2022's
  crypto-wide bear market, and OOS the short side is what died (long
  +0.9bps flat / short -43.7bps) while that regime did not recur. Full
  causal account: RESEARCH-LOG §16f-§16j.
- **A same-session diagnostic** re-measured the study's own primary metric
  (cross-sectional demeaned edge, never the tradeable book's raw P&L) on
  OOS: it stayed positive at every horizon (+6.5 to +22.2bps, 4h-72h) but
  lost essentially all statistical significance (t 1.2-1.7, down from IS's
  3.3-3.8) and roughly halved in size - a decayed signal, not a harvesting
  failure, and per pre-registration this does NOT change the DEAD verdict
  (RESEARCH-LOG §16h).
- **Exit mix: 100% time exit.** No TP, no SL - every one of 2678 IS and
  1626 OOS trades exits on the 48h clock. Same clock-dependent mechanism as
  the rest of the SMC family (I2/I4/I5/I6), directly against the owner's
  stated TP/SL/trailing-SL trading style (RESEARCH-LOG §15).
- **Reusable regardless of verdict:** the 51-symbol Binance USDⓈ-M
  1-minute archive (2022-01-01 to 2026-08-18, `backtest/data/crypto_1m/`,
  `docs/DATA-INVENTORY.md` §14), the matching real funding-rate history
  (`backtest/data/crypto_funding/`, §14b), and the bracket-free demeaned
  signal-information harness (`i7_signal_study.py`) - the last of these is
  a cheap, reusable screening tool for testing ANY future crypto signal's
  raw information content before building a tradeable book around it.
- **Files:** `backtest/i7_core.py`, `i7_bt.py` (first port),
  `i7_signal_study.py` (information study + opt-in OOS diagnostic),
  `i7_robustness.py` (adversarial attack), `i7_v2_bt.py` (locked
  portfolio). Results `backtest/results/i7_*.json`,
  `i7_signal_study_full.json`, `i7_signal_study_oos_headline.json`,
  `i7_robustness.json`, `i7_v2_{is,oos}_*.json`. Detail: RESEARCH-LOG §16.

## I8 - cross-sectional funding-rate positioning, dollar-neutral perp ranking (RESEARCH-LOG §17) - DEAD

I8 ranks Binance USDⓈ-M perps on trailing mean funding rate and takes a
dollar-neutral book: short the most-crowded-long names, long the
most-crowded-short names.
It is registered here because it completed an OOS read on the house
convention, which is the registration bar - not because it survived.
**It never earned capital, holds no candidate or paper-log status, and is
not on any watchlist. Status: DEAD.**

- **Signal (51-symbol Binance USDⓈ-M perp universe):** trailing mean
  funding rate over the last L=63 settlements strictly before the
  rebalance.
  Rank all 51 symbols; short the top N=10 (highest funding), long the
  bottom N=10 (lowest funding); equal notional, gross 1x.
- **Rebalance:** every 72h, on the clock - not a price trigger.
- **Exit mix: 100% time-based.** Positions are simply re-ranked and
  resized every 72h; there is no stop, target, or price-based exit of any
  kind.
- **Costs:** 8bp one-way turnover cost (5bp taker + 3bp slip), charged on
  turnover only.
- **Selection:** the (L, N, R) cell was chosen on a 45-cell IS-only sweep
  (`i8_funding_sweep_is.json`) and locked BEFORE any OOS data was touched.
  Sharpe rose monotonically in both L and N across the sweep - the robust
  direction (more averaging, more diversification), not the overfit one.
- **Numbers, full 51-symbol universe:** IS (2022-24) Sharpe 1.295, CAGR
  +24.27%, maxDD -24.78%, t 2.22, decomposition price +14.01bps / funding
  +7.83bps / cost 2.65bps.
  OOS (2025-26, read once) Sharpe 2.145, CAGR +42.02%, maxDD -10.86%, t
  2.73, decomposition price +25.17bps / funding +8.35bps / cost 3.49bps.
  Both nulls (random-entry, direction-flip) are negative in both splits,
  and null_flip is an exact mirror of real on both legs in each split.
- **Why it is DEAD despite this: it fails hard rule 4.** Restricted to
  liquid-25/liquid-35 by median USD volume, IS turns negative (Sharpe
  -0.233 / 0.054, CAGR -5.62% / -0.62%, price leg -6.16 / -2.70bps) while
  OOS stays positive but weak (Sharpe 1.085 / 1.318, t 1.38 / 1.68).
  A sign flip across splits on the tradeable universe is noise, not an
  edge - the full-51 headline is an illiquid-tail artifact, exactly the
  failure mode hard rule 4 exists to catch.
- **What is real:** the funding-carry leg alone was positive in all 6
  cuts tested (IS/OOS x 3 universe widths): +7.83 / +4.75 / +5.68bps IS,
  +8.35 / +2.59 / +3.85bps OOS.
  The price leg is what flips sign - this observation motivated I9
  (delete the price leg entirely).
- **Files:** `backtest/i8_funding_bt.py`.
  Results `backtest/results/i8_funding_{sweep_is,is,oos}.json`,
  `i8_oos_cost{8,12,20}.json`, `i8_{is,oos}_liq{25,35}.json`. Detail:
  RESEARCH-LOG §17.

## I9 - cash-and-carry basis, long spot / short perp (RESEARCH-LOG §18) - DEAD for capital, mechanism validated

I9 deletes the price leg that killed I8: hold the same asset long on spot
and short on the perp, netting out directional exposure and collecting the
funding stream the short perp receives plus a small basis spread.
It is a carry trade, not a directional signal - a different animal from
every other entry in this registry.
It is registered here because it completed an OOS read on the house
convention, not because it earned capital.
**It never earned capital, holds no candidate or paper-log status, and is
not on any watchlist. Status: DEAD for capital, but the mechanism is
validated at maker fees.**

- **Signal (49 symbols with spot + perp + funding all present):** enter
  when trailing mean funding over L=21 settlements >= 0.5bps; exit when
  trailing mean funding goes negative, or after MAXH=720h, whichever
  first.
  Equal notional per pair, at most N=10 concurrent pairs, evaluated on
  the 8h funding cadence.
- **Exit mix: 100% carry-logic exit.** Every position exits on a
  funding-sign flip or the 720h cap - no stop-loss, no take-profit, no
  price-based exit of any kind.
- **Costs:** a pair is 2 legs in + 2 legs out = 4 legs/round trip; at
  8bp/leg (taker) that is 16bps per unit of gross exposure.
- **Selection:** the (L, threshold, MAXH) cell was chosen on a 36-cell
  IS-only sweep (`i9_basis_sweep_is.json`) and locked BEFORE any OOS data
  was touched.
  The hold-length gradient matched the friction-vs-carry arithmetic
  exactly: every MAXH=72h cell is negative, MAXH=240h is mixed, and
  MAXH=720h at threshold >=0.5bps is positive in 5 of 6 (L, threshold)
  cells tested (the exception: L=3/threshold=0.5, still negative at
  -1.14bps).
  Locked: **L=21, threshold 0.5bps, MAXH=720h, N=10** (best IS simple
  CAGR 2.83%, n=443, t 9.78, avg hold 559.8h).
- **Numbers (OOS, read once, 8bp/leg taker):** n=406, net
  **-6.19bps/trade**, t -8.41, PF 0.376, CAGR -1.59%, avg hold 308.0h.
  Decomposition: funding leg **+8.93bps**, basis leg +0.88bps -
  delta-neutrality worked (price risk really vanished), but 16bps of
  four-leg taker friction ate a gross +9.81bps.
  Real beats both null controls (-14.22bps random, -17.30bps flip), so
  the signal carries information; it is negative only net of taker
  costs.
- **Fee sensitivity, OOS, same locked cell (breakeven ~4.9bps/leg):** 8bp
  -6.19bps (t -8.41, PF 0.376) · 4bp +1.81bps (t 2.45, PF 1.385) ·
  2bp/maker +5.81bps (t 7.88, PF 3.255) · 0bp/ceiling +9.81bps (t 13.31,
  PF 9.416).
- **Why DEAD for capital despite a real, positive-expectancy edge at
  maker fees:** the unlevered CAGR ceiling is 2.52%/year even at ZERO
  fees - below the return on cash.
  It only becomes interesting at 3-5x leverage (roughly 4.5%-7.5%/year),
  which reintroduces liquidation risk on a strategy whose entire appeal
  was being riskless.
  This is a capital-efficiency kill, not a signal kill.
- **Reusable regardless of verdict:** the 49-symbol Binance SPOT 1h
  archive (2022-01-01 to 2026-07-31, `backtest/data/crypto_spot_1h/`,
  `docs/DATA-INVENTORY.md` §18).
- **Files:** `backtest/i9_basis_bt.py`, `backtest/scripts/fetch_binance_spot.py`.
  Results `backtest/results/i9_basis_{sweep_is,oos}.json`,
  `i9_oos_c{0,2,4,8}.json`. Detail: RESEARCH-LOG §18.

## I12 - selective long-horizon funding carry, long spot / short perp (RESEARCH-LOG §23) - DEAD for capital, mechanism validated OOS

I12 is I9's cash-and-carry at much longer holds on a 5x wider universe (241 symbols).
It is the **first crypto strategy in this repo to survive an out-of-sample read**, and it is
still not good enough to earn capital.
Pre-registration `docs/PREREG-I12.md`, locked before any backtest of the family ran.

- **Signal:** enter a delta-neutral pair (long spot, short perp, equal notional) when trailing
  mean funding over L=63 settlements is >= 0.5 bps per 8h. Rank candidates by trailing funding,
  hold at most N=10 concurrent pairs, richest first. Point-in-time liquid universe.
- **Exit:** trailing mean funding turns negative, or the hold reaches MAXH=4320h (180 days),
  whichever first. **Exit mix: 100% carry-logic. No stop, no target, no price-based exit** -
  against the owner's stated TP/SL/trailing-SL style.
- **Costs:** 8 bps/leg, 4 legs per round trip, plus real historical funding on the short perp leg.
- **Numbers (OOS 2025-01-01 to 2026-07-31, read once):** n=179, **+18.41 bps/trade**, PF 2.931,
  CAGR 2.073%, maxDD **-0.543%**, Sharpe 2.314, return/|maxDD| **6.069**, capital utilisation 95.5%.
  Positive in both OOS years and in **all three market regimes**, including BEAR (+13.16) which
  covers 51.9% of OOS days. Beats both nulls (+18.41 vs -4.48 random, -24.50 flip).
  Concentration within limits (top symbol 13.77%).
- **Why DEAD for capital:** two registration gates fail. The overlap-adjusted t is **1.328**
  against a bar of 3 (the nominal 4.11 is not interpretable - holds are 600-3300h and roughly
  9.6 positions run concurrently, giving ~19 effectively independent observations, not 179).
  And unlevered CAGR is **2.073%, below cash**. Against I6 it loses on CAGR (2.07 vs 25.6) and on
  return per unit of drawdown (**6.069 vs 9.90**), winning only on absolute drawdown
  (-0.54% vs -4.1%).
- **What is real:** friction amortisation via hold length is confirmed and is the whole gain over
  I9 - breakeven cost rises to **17.2 bps/leg against the 8 charged**, where I9 broke even at 4.9.
  The selectivity lever is refuted: every cell with threshold >= 2 bps has **zero trades in 2022**,
  and realised forward funding is only 6-36% of the trailing rate at entry (funding mean-reverts).
- **Why it shrank OOS:** RESEARCH-LOG §20 measured it in advance - OOS mean funding across the
  universe is **-0.81% annualised against +5.39% in-sample**. A funding-harvesting strategy shrinks
  when the funding pool drains. IS +145.85 -> OOS +18.41 bps/trade.
- **Same ending as I9: a capital-efficiency kill, not a signal kill.** Only interesting at maker
  fees or with a levered, actively margin-managed book - execution infrastructure, not research.
- **Files:** `backtest/i12_carry_bt.py`, `i12_validate.py`, `i12_oos_read.py`.
  Results `backtest/results/i12_{carry_sweep_is,p1_forward_funding,validation,oos_read}.json`,
  decision trail `i12_IS_GATE_STATE.md`. Detail: RESEARCH-LOG §23.

---

## I18 - SMC s25 CHoCH long with the ADX gate removed (RESEARCH-LOG §29) - DEAD, fails OOS t only

**Pre-registration:** `docs/PREREG-I18.md`, locked before any code ran. The first idea in its session to pass an IS gate and reach an OOS read.

- **What changed from I6, and only this:** I6's event stream is hard-filtered at ADX(14) >= 20 and break-bar volume ratio >= 1.5 (`smc_bt.py:229-232`). I18 removes the ADX gate entirely and keeps the volume gate. Signal, vehicle, universe (PIT-160), exit (next-day open), rr 1.5, costs, tiered slippage and equal-notional sizing are I6's exactly.
- **Why it was worth testing:** cross-cutting lesson 29, confirmed three times, says filters on this family raise net bps and never raise t. The reverse had never been run, and t >= 3 is the only gate I6 fails. **This is the rare change that makes a strategy simpler rather than more fitted.**
- **The gates I6 carries discard 2,660 positive-edge trades to keep 1,886.** The ADX-only exclusions earn **+11.59 bps**, against I6's own +12.83. The ADX gate was discarding trades nearly as good as the ones it kept.
- **IS:** n=2,446, +12.54 bps, **t 3.76** against I6's 3.27. All 11 relaxed cells in the 12-cell grid beat I6's IS t; **I6's own configuration is the global minimum of t within its own parameter grid.**
- **The two gates do different jobs.** Every cell with the volume gate relaxed fails on a negative 2022; ADX relaxation never flips 2022's sign. The volume gate is load-bearing, the ADX gate is vestigial (at vr >= 1.5, removing ADX versus setting it to 10 changes the book by **3 trades**).
- **OOS (read once, 2025-01-01 to 2026-07-03):** n=1,073, **+12.96 bps, t 2.79**, PF 1.27.
  Per-year all five positive: 2022 +1.16 · 2023 +20.40 · 2024 +14.28 · 2025 +9.30 · 2026 +21.09.
  Per-regime all positive: BULL +24.97, BEAR +31.26, FLAT +7.63.
  Drop-top-10 **+4.39**.
- **Break-even slippage is WORSE than I6's**: 11.45 bp/side IS and 11.66 OOS, against I6's registered 15.09 / 15.91. Both clear the 4-14 schedule charged, but I18 surrenders ~4 bp/side of margin against this family's single largest unmeasured risk. The marginal trades the relaxed gate admits are thinner-edged and more fragile to a slippage model never checked against a real fill.
- **Why the t stays under 3:** FLAT regime is **74% of the OOS sample** and earns +7.63 (t 1.43) against BULL +24.97 and BEAR +31.26. The relaxation admits trades disproportionately into the regime where this signal pays least.
- **Beats both nulls by an enormous margin**: +12.96 against **-68.68** direction-flipped and **-16.71** randomised-entry. The signal is unambiguously real; I18 fails a significance bar, not a validity test.
- **Why DEAD:** OOS t **2.79** against the house t >= 3. Every other registration condition passes.
- **The tradeable comparison is genuinely split.** On I6's registered equal-notional convention I18 raises t and **lowers** return per unit of drawdown (**7.77** against I6's 7.95). On the configuration actually reachable at Rs50L (1 lot/name, k=6, `VEHICLE-DECISION.md` §2) I18 returns **+17.0% against I6's +14.8%** for 0.2 points more drawdown. Concurrency median 2 / p90 6 matches I6, but 57 of 354 OOS days breach k=6 and 116 signals are skipped.
- **Exit mix:** 96.6% time exits carrying 91.4% of net P&L; TP and SL are 1.7% each and cancel. **Unchanged from the family norm and still contrary to the owner's stated TP/SL/trailing-SL style** (§15).
- **The load-bearing conclusion:** the gap to t >= 3 is now closed from both directions and remains open. Adding a filter (I17, +17.74 bps at IS t 3.23) and removing one (I18, IS t 3.76, OOS 2.79) both fail the same gate. **t >= 3 is not reachable by admission tuning on this signal** - it needs a different signal or a longer OOS window.
- **Files:** `backtest/i18_relax_bt.py`, `i18_relax_run.py`, results `i18_relax_is.json`, `i18_oos_read.json`, `i18_events_all210_slip3.json.gz`. Detail: RESEARCH-LOG §29.

## I23 — crypto track: daily-bar families on BTC/ETH majors (RESEARCH-LOG §34) - DEAD

**ID allocation:** owner-reserved gap I21–I23 (`PREREG-I24.md` header) allocated in session 2026-08-24 to the crypto track, with **letter suffixes forever** for iterations (I23-a … I23-g ran under this single ID; a future idea takes the next letter, never an integer). Pre-registration: `docs/PREREG-I23.md` + Appendices A–D, each locked before its code.

- **Entry/Signal (per family, all signals on closed daily bars, fills next UTC-daily open):**
  - v1 long-only: Donchian N-day-high breakout / M-day-low exit; SMA-regime long above SMA(L); RSI(W)>θ regime; weekly TSMOM (hold week t+1 iff last Lw weeks positive).
  - I23-a: exact two-sided mirrors of the same four (short arms pre-motivated by hard rule 5); SOL added.
  - I23-c: weekly cross-sectional rotation, equal-weight top-K of the 10 fixed pre-2022 mega-cap perps by trailing F-week return, cash slot if return ≤0.
  - I23-d: consensus gate — long a major only while BOTH majors close above their SMA(L).
  - I23-e: BTC/ETH log-spread z-reversion (entry |z|≥Z, exit |z|≤Z/2 or MAXH days), $1-long/$1-short book.
  - I23-g: QQQ (NASDAQ-100 proxy) daily-return sign → BTCUSDT long/cash next day.
  - (I23-b funding-z contrarian died at the IS gate — structurally empty on majors post-2022; no read spent.)
- **Exit:** v1/a = 100% signal-exit (channel/regime flip), zero TP/SL/time legs. I23-e = signal-exit plus MAXH time caps (time-exit share in `results/i23/is_sweep_e.csv`).
- **Costs:** flat 16 bp RT (8 bp/leg) + real funding per settlement (long pays positive funding); I23-e 32 bp/pair RT; fee robustness at 24/48 bp charged on every read.
- **Selection:** PRIMARY canonical cell first under the appendix rules (IS-only, strict 2022+ window), else best qualifying cell by CAGR/MAR; one OOS read per locked cell.
- **Numbers (honest, as published):** OOS window 2025-01-01..2026-08-22 is bear/chop — BTC B&H −11.2%/yr (maxDD −53%), ETH −17.9%/yr (maxDD −68%). Best cell across all letters: **SMA-always-in ETH l=100, OOS +48.9%/yr net, MAR 1.15, fee-robust — fails on nominal t 1.17 < 1.5 and inside the ±1 random-null band (q95 +106.9%)**. Every other cell: net CAGR −35.9% to +5.4%/yr with t ≤ 0.41 or negative. Random-timing nulls carry ±40–100%/yr 90% bands on this window.
- **Why DEAD:** zero survivors in 8 mechanism families, ~60 IS cells, 15 OOS-equivalent reads under the joint registration bar. The holdout cannot certify any edge this small; combined with §13/§16–§25 this closes every mechanism family reachable with the repo's existing crypto data.
- **What is real / reusable regardless of verdict:** standalone daily-bar crypto harness `backtest/i23_core/` (long/cash + two-sided engines, nulls, metrics, one-shot OOS readers); fresh archives `backtest/data/crypto_daily_majors/` and `nas100_1h.csv.gz`; a negative-space map showing remaining crypto paths are execution-engineering (maker-fill carry per §23g), another session's I15 term structure, or options vol premium (new data required). Letter-suffix discipline: any new idea = I23-h with its own IS-only sweep + single OOS read, never a re-parameterisation of the grids above.
- **Files:** `backtest/i23_core/*.py`, `backtest/results/i23/*.{csv,json}`, data `backtest/data/crypto_daily_majors/`, `backtest/data/nas100_1h.csv.gz`. Detail: RESEARCH-LOG §34.

## I23-h — weekly cross-sectional momentum, market-neutral, top-100 liquid perps (RESEARCH-LOG §34 App. E) - ALIVE by outcome (owner bar), paper-forward

- **Entry/Signal:** every Monday 00:00 UTC rank the top-100 liquid Binance USDⓈ-M perps by trailing 4-week return; long the strongest 20 / short the weakest 20, equal-weight (±5% slots, book gross 1.0×).
- **Exit:** weekly rebalance to new ranks (100% signal/time exits, no TP/SL legs).
- **Costs:** 1.8 bp/side charged on turnover; funding NOT credited (conservative — shorts collect positive funding ≈ +80pts cumulative if included).
- **Outcome 2022..2026:** +9.9 / +66.0 / +1.3 / +124.8 / −31.3 % — cum **+185%**, maxDD −43%, profitable 4 of 5 years. Neighbour cells F∈{3,4,5}×N∈{15,20,25} all positive (+81..+302%); survives 20 bp RT (+67%).
- **Selection honesty:** cell chosen POST-HOC from a 72-cell grid under the owner's outcome-only directive (2026-08-24); no clean OOS read — PREREG-I23 Appendix E records this explicitly. Weak spot: 2026-style momentum chop.
- **Status rationale:** ALIVE by outcome per owner's relaxed bar; next step is paper-forward fill logging before capital. Files: `backtest/i23_core/i23_multicoin.py`, `backtest/results/i23/multicoin_*.csv`.

## I23-i — capitulation dip-buy, 4h-downtrend gated, 1-minute execution (RESEARCH-LOG §34 App. F) - ALIVE by outcome (owner bar), all-regime positive, paper-forward

- **Entry:** a coin's own 4h trend DOWN (EMA30<EMA120 on 4h closes) AND its 30-min return ≤ −3σ (trailing 6h σ of 30-min returns) → BUY at next 1m open. Long-only by evidence: true short mirrors tested and die (squeeze rallies; median coin −89%).
- **Exit:** z recovers to ≥ +0.5σ, or the 4h trend flips. No TP/SL legs.
- **Costs:** 1.8 bp/side on every fill (~1.2 trades/day/coin); funding excluded (conservative).
- **Outcome 2022..Aug-2026 (51-coin equal-weight book):** +9.9 / +35.3 / +47.5 / +7.9 / −3.9 % — cum **+127%**. Regimes: **bull +88.8 / bear +1.9 / flat +18.2 — positive in all three**. 92% of coins profitable individually.
- **Selection honesty:** post-hoc 15-cell grid under owner's outcome-only directive (2026-08-24); initial run's mislabeled short cells disclosed and decoded (App. F). Weak spots: 2026 grind slightly negative; alt microliquidity at 1m unmodelled beyond flat bps.
- **Status rationale:** ALIVE by outcome per owner bar; satisfies the all-regime requirement. Paper-forward fill logging before capital. Files: `backtest/i23_core/i23_dipbuy.py`, `backtest/results/i23/dipbuy_cells.csv`.
