# Research Log — every strategy tested, with verdicts

> **Read this before proposing, building, or backtesting ANY strategy idea.**
> Most "obvious" ideas below have already been tested on 4.5 years of 1-minute
> data (210 F&O stocks, 82.9M candles, 2022-01 → 2026-07) and refuted. Re-running
> them wastes hours of compute and repeats known dead ends. All numbers are
> **net of realistic Indian transaction costs** unless marked *gross*.

Conventions used everywhere:
- **IS** = in-sample 2022–2024, **OOS** = out-of-sample 2025–2026 (holdout).
- ₹1L/trade notional unless stated. bps = basis points (0.01%).
- "Full-210" = all F&O stocks; "liquid-50" = top-50 by futures turnover
  (`backtest/results/liquid_universe.json`) — the names actually tradeable.
- Costs: intraday equity ≈ 8–11bps round trip; cash delivery adds ~20bps STT;
  stock futures ≈ STT 0.02% sell-side + 2–3bp/side slippage.

## TL;DR — verdict table

| # | Strategy family | Verdict | Key OOS number |
|---|---|---|---|
| 1 | 4-cond confluence, intraday cash | **DEAD** — negative even gross | PF 0.83, −₹95/trade, loses every year |
| 2 | 4-cond fresh BUY → overnight (futures) | Was real, **decayed**; paper-log only | +9.1bps/trade OOS, +ve every year, but see ST liquid caveat |
| 3 | 4-cond on daily bars (swing) | **DEAD** — walk-forward trap | IS PF 1.61 → OOS PF 0.86 |
| 4 | CE-only options momentum buying | **DEAD** — killed by real entry IV | −₹1,800/trade with real premiums |
| 5a | Supertrend 15m intraday (flip→EOD) | **DEAD** — negative gross | PF 0.85, −0.08%/trade |
| 5b | Supertrend flip-to-flip long-only | Edge 2022–25, **flat/dead in 2026** | PF 1.12, +0.10%/trade (all-yrs) |
| 5c | ST BUY flip → overnight, cleaned | Best discovery, **but flat on liquid names 2025–26** | full-210 +7.9bps OOS; liquid-50 2026 negative |
| 6 | No-brain index overnight (nobrain.py) | Results not persisted — rerun if needed | — |
| 7 | News/filings drift (NSE announcements) | **DEAD as trigger** — LLM pass: edge persists OOS but only in illiquid tail; liquid-50 flat; latency irrelevant | LLM labels, in-session pooled OOS: all-names +14.7 (t 3.4) but liquid-50 **−3.0 (t −0.5)** |
| 8 | Daily mean-reversion dip-buy (RSI2/RSI3 family) | **NEAR-PASS** — best arm survives audit+gates, WR>60% every year, but n small, t 1.6; paper-log candidate | F4: OOS +50.5bps (t 1.59, PF 1.59, n=71), WR≥60% every year every slice |
| 10 | SMC BOS/CHoCH (LuxAlgo port), 15m → overnight | Core family best-OOS-t in repo; WR60/RR1.5 goal arm hit **with heavy caveats**; paper-log | s25 CHoCH conf.: OOS +27bps t 3.1 (n=299); goal arm OOS 64.1%/RR 1.85 (n=39, 3-symbol concentration) |
| 14 | **I6** = I2 signal on a point-in-time top-160 universe + equal-notional sizing | **FIRST arm to clear every house gate** (t≥3, all 5 yrs +ve, all 3 regimes +ve, drop-top-10 +ve) — capital candidate gated on a measured fill. Also CORRECTS I2/I4/I5 (universe lookahead + slippage) | OOS +17.6 bps t **3.32**; ₹50L OOS +40.9% vs I2's +21.6% (1.89×), return/DD 10.5 vs 3.8 |
| 16 | I7 = I2's CHoCH signal ported to Binance USDⓈ-M perps (60m/size-96, dollar-neutral) | **DEAD** - IS edge (t 6.48) survived five categories of adversarial attack (HAC, bootstrap, clustering, jackknife, FDR) and still failed the single OOS read. Construction-independent: even a perfect zero-cost beta-neutral book nets at most +6.2bps at t 0.36 (§16h) | OOS net -25.3 bps (t -1.35), PF 0.908; both null controls beat real |
| 17 | I8 = cross-sectional funding-rate ranking, dollar-neutral Binance perp book | **DEAD** - full-51 universe is positive in both splits, but the liquid-25/35 universe flips sign IS (negative) vs OOS (weak positive) - hard rule 4's failure mode exactly | full-51 OOS Sharpe 2.145, CAGR +42.02% (t 2.73); liquid-35 IS Sharpe 0.054, CAGR -0.62% |
| 18 | I9 = cash-and-carry basis, long spot / short Binance perp, funding-flip or 720h exit | **DEAD for capital** - signal real and beats both nulls, but 4-leg taker friction (16bps) exceeds the gross edge (+9.81bps); positive only at maker fees, and even at zero cost the unlevered ceiling is below cash | OOS net -6.19 bps/trade (t -8.41) at taker; +5.81bps (t 7.88) at maker; CAGR ceiling 2.52% at 0bps |
| 34 | I23 crypto track = daily-bar families on BTC/ETH majors (Donchian / SMA / RSI / weekly-TSMOM, two-sided mirrors, XS rotation, consensus gate, pair reversion, QQQ lead-lag) | **ALL DEAD** - 8 families, ~60 IS cells, 15 OOS reads, zero survivors under the house bar | OOS regime: BTC B&H -11.2%/yr, ETH -17.9%/yr; best cell (SMA-always-in ETH l100) +48.9%/yr but t 1.17 and inside null band |
| 39 | **I25** = ICT liquidity-sweep fade, 1m-60m bars, all four markets (NSE stock / NSE index / crypto perps / G10 spot FX) | **DEAD, no row, OOS read SPENT** - the signal has large predictive power whose **sign flips with the regime** (\|z\| 7-13 both ways vs null), so no fixed-side rule survives. Also: the ICT displacement-FVG step is **edge-destroying**, not a neutral filter | Locked cell IS +25.88 bps t 5.46 (beat null z 10.68) -> **OOS -47.50 bps t -5.00, worse than random at z -4.46**; failed all 5 prereg criteria |
| 40 | **I26** = regime-conditional sweep fade (side switched on trailing-return sign), crypto 15m | **DEAD, no row, OOS read SPENT** - the only cell in this line of work to pass ALL six house gates IS *and* beat its random-entry null in every individual year (z 3.2-7.2), and it still failed OOS. Proves passing every IS gate is not predictive of OOS survival | IS +30.26 bps t 5.01 -> **OOS -17.67 bps t -1.99**, inside the null band (z -0.51); failed 6 of 6 criteria |
| 41 | **I27** = walk-forward config switching, then the cross-sectional (beta-neutral) test | **IDEA CLOSED, no OOS read taken.** The decisive result: measured net of the equal-weight universe move over each trade's own window, the edge is **-0.30 bps at t -0.08 (exactly zero)** where the directional book earns +12.36 at t 3.07. **100% beta, 0% alpha.** Explains the regime sign-flips and both OOS failures | Lesson: **a random-entry null does NOT establish alpha for a directional book** - it controls entry timing, not market exposure. Run the beta-neutral test FIRST |
| 44 | **I14** = short-premium NIFTY weekly options (naked straddle, iron fly), intraday, PREREG-I14 | **DEAD, CONSUMED at the IS gate, OOS read NOT spent.** The committed script was fiction (rolling-ATM exit pricing, no slippage, wrong lots) and showed a 91% win rate; the corrected run passes zero cells | Iron fly -Rs 256/lot/trade (0 of 108 cells positive); naked -Rs 60; best IS t 1.31 |
| 45 | Course-strategy search (owner's mother's SMC course): her 6 SMC setups as ATM option buys, VWAP 3rd-SD fade, expiry-day mean reversion, opening-range sweep reversal, hedged ATR-band iron condor to expiry | **ALL DEAD, no ID.** Intraday direction signals had no gross edge (gross about zero, costs Rs 190-900/trade); the condor passed IS narrowly and went flat OOS. Two holdouts SPENT (SMC setups, condor) | SMC V1 N+BN OOS -Rs 2.03L (n 779); condor IS +Rs 248/lot t 1.96 -> OOS +Rs 24 t 0.07 |
| 46 | Owner's weekly NIFTY iron fly: day after expiry 09:30, sell ATM CE+PE, wings at ATM +- straddle premium, held to expiry (plus a daily-entry reading) | **DEAD, no ID.** Zero free parameters, so 2022-24 and 2025-26 were read together. Loses in every year but 2025; gross edge Rs 153/lot/week is below Rs 191 of costs | All 236 weeks -Rs 37/lot/week; IS -Rs 435 t -1.30, OOS +Rs 738 t 0.74; max DD about Rs 1.1L per lot |
| 47 | Course follow-ups for the owner's mother (2026-10-10): SMC A+ exit/stop/filter variants (V5-V7), index futures holds, NASDAQ port, batch-142 ORB, YouTube @Mellow_Unfiltered ICT models (Silver Bullet, OTE) | **ALL DEAD or unproven, no ID.** Every exit changes only how a gross-zero entry loses. Only her own marked style (v7: next-swing target, >=2R, <=3/day) is positive in both splits, at t 0.47 / 0.30 | v7 NB IS +Rs 468/trade (n 329) -> 2025-26 +Rs 349 (n 214); a look-ahead in the first Silver Bullet run faked t 3.5 |

Surviving candidates → `docs/STRATEGY-REGISTRY.md` (I1–I6). I7, I8, and I9 are also registered there (all DEAD).

**Bottom line (as of 2026-08-19).** §14 did two things. It removed a universe
lookahead and a too-generous slippage assumption, which **lowered the honest bar
for the whole SMC family** (I2's honest IS figure is +9.0 bps t 1.49, not +31.6
t 4.34). And on that honest footing it built **I6, the first strategy in this repo
to clear every house gate**: OOS +17.6 bps t 3.32, positive in all five calendar
years, positive in all three market regimes both IS and OOS (strongest in BEAR),
drop-top-10 still positive, and ₹50L OOS +40.9% against I2's +21.6% at matched
drawdown — 10.5 vs 3.8 on return per unit of drawdown.

**It is a capital CANDIDATE, not yet capital, and what remains is empirical rather
than analytical.** Every figure rests on a participation-rate slippage model that
has never been checked against a real fill, and the weakest gate (2022, +3.6 bps
at t 0.50) flips sign under the pessimistic cost schedule. So the next step is to
measure actual fills in the paper phase — not to run another backtest. If fills
land at or better than the futures-corrected schedule, I6 is capital-grade and can
be scaled into (it runs peak notional 0.26× capital).

The durable finding remains a long-side overnight-continuation edge that was
real 2022–24 and decayed to ~flat on tradeable names in 2025–26; §14 shows the
decay was always steeper than the numbers said, because those numbers were
computed on a lookahead-contaminated universe at 3bp/side. Current mode:
**monitor + paper-log** (`signals_history.jsonl` data flywheel) to detect
if/when the edge returns.

---

## 1. The 4-condition confluence, intraday cash equity — DEAD

The alert-system's live signal: close>VWAP + close>MAC channel + MACD>signal +
volume rising (SELL = mirror). Backtested as-is (`backtest/backtest.py`,
signal-on-close → enter next 15m open, 15:15 square-off, full cost model).

- Baseline (eod exit): 204k trades, **PF 0.83, −₹95/trade net, −₹1.94cr total**,
  loses EVERY year 2022–2026, t-stat −29.
- **Gross edge before costs ≈ −₹25/trade** — the signal buys 15m exhaustion.
  This is not a cost problem; the signal itself is anti-predictive intraday.
- Walk-forward grids (`research.py`: 36 entry × 11 exit combos at 15m;
  selectivity/1-per-day/direction/fade grids at 15m/30m/60m): **ALL net-negative
  in-sample.** Best shaped config (60m, fresh, 1.5×vol, 1/day, shorts-only,
  0.8/1.6 stops) reaches only +₹33/trade gross vs ~₹70 costs. Still negative at
  zero brokerage and at ₹5L notional. Edge cap ≈ 3bps vs 8–11bps cost hurdle.
- **Conclusion: the signal family is unfixable intraday. Do NOT trade the alert
  board mechanically, and do NOT re-grid it.**

Useful scraps that generalized:
- 10:00–14:30 entry window always beats full day; 9:15–10:00 signals are the worst.
- Asymmetric SL/TP (−0.8%/+1.6%) is the only gross-positive intraday exit shape.

Files: `backtest/{backtest,research}.py`, `results/summary*_15m.json`,
`results/research_report*.json`, `results/oos_*.csv.gz`, `results/trades*_15m.csv.gz`.

## 2. Overnight continuation of the fresh BUY — the one real (but decaying) edge

Diagnostic (`diag_overnight.py`, 357,936 fresh signals, no costs): BUY
confluence signals gap **+23bps overnight**, peaking +26.6bps at next-day OPEN
(n=102,742); fade if held to next close. SELL signals lose to overnight drift
(−11.3bps). **The edge is long-side overnight continuation ONLY.**

Strategy backtest (`overnight_bt.py`, 68,720 trades: fresh BUY 15m, vol≥1.5×,
10:00–14:30 → enter next bar open → exit next-day open, 1/stock/day):
- Raw gross +26.3bps, win 56.4%.
- **Cash BTST is NET NEGATIVE** (−5bps full, −11.9 OOS) — delivery STT kills it.
- **Futures route (2bp slip): +16bps full (t+22), +9.1bps OOS (t+8.5), positive
  every year** (11.6/22.3/23.5/9.0/9.3 bps 2022→26).
- 10-slot × ₹1L replay (`portfolio.py`, `project_20L.py`): +27.6%/yr, maxDD −26.6%.
- Regime-robust vs everything else: positive every single year, OOS t +24, win 64%.

Caveats (unresolved): futures proxied on spot (no basis/rollover), edge decaying
(23→9bps), config mildly selected, real lot sizes ₹15–30L not ₹1L. **The ST
liquid-50 pressure test (§5e) strongly suggests this full-210 result is also
partly an illiquidity mirage — validate on liquid names before believing it.**

Agreed next step: **live paper logger** (record fresh BUYs at 15:15, check next
open) before any capital.

Files: `backtest/{diag_overnight,overnight_bt,portfolio,project_20L}.py`,
`results/overnight_{summary.json,trades.csv.gz}`.

## 3. Daily swing version — textbook walk-forward trap

`swing.py`: same 4-cond confluence on 1D bars, long-only, delivery costs.
- IS 2022–24: flip exit **PF 1.61, +₹1,710/trade, +₹62L**. Looks great.
- OOS 2025–26: SAME configs **PF 0.86, −₹495/trade**.
- The IS profit was the 2022–24 midcap bull regime (beta), not edge.
- **Lesson: never trust this signal family on daily bars without a holdout.**

Files: `backtest/swing.py`, `results/swing_*.csv.gz`, `results/swing_report_long_open.json`.

## 4. Options: CE-only momentum buying — DEAD (killed by real-world entry IV)

Pipeline: `opt_stage_a.py` (trigger discovery) → `opt_engine.py` (Black-Scholes
P&L model, no historical chains exist) → `opt_stage_b.py` (sim + ₹5L replay) →
`opt_sensitivity.py` (IV stress) → `iv_calibration2.py` (real-premium check).

Best strategy found (top-60 turnover, IS-tuned): stock up ≥2.5% from prev close
by 10:15/11:15 checkpoint + rel-volume ≥1.5× → buy 1 lot ATM CE next 15m open →
exit premium −40%/+100% or 15:15. CE-only (**PE side dies OOS**: −1.2%/premium,
t −2.4 — same long-bias as everything else). Spot continuation after trigger:
+24bps to 15:15.

- At constant IV: IS +2.6%/premium/trade, OOS +1.4% (t 2.5, n=1,036); ₹5L replay
  +703% over 4.4y, maxDD −79%. **Spectacular-looking and WRONG.**
- IV stress: pay 1.2× IV at entry, exit at base IV → **−15%/trade OOS (t −24)**.
  At 1.4×: −26%. Deep-ITM doesn't fix it; 1% half-spread alone halves the edge.
- **Real-data resolution (2026-07-04, `iv_calibration2.py`)**: fetched real NSE
  premiums from F&O bhavcopy UDiFF archives for 228 OOS trigger events at actual
  strike/expiry. Event-day IV richening (iv_lift) **median 1.047, p75 1.172** vs
  breakeven ~1.02. Entry markup ≥ close-to-close lift ⇒ **≈ −₹1,800/trade with
  real premiums. FINAL: do not trade it.**
- The spot-side edge is real; the option vehicle eats it via panic premium +
  IV crush. Would need live chain capture (entry IV observation) to ever revisit.
- **Real-premium confirmation (2026-07-11, engine Phase 3)**: same triggers
  re-run against ACTUAL dhan_options_1m prints (liquid-60, ATM CE, entry at the
  real 1m open, premiums <₹0.5 refused): eod −₹71/trade all-years, OOS
  −₹172/trade; sl40/tp100 PF 0.999, t −0.01. Median premium return −4%. The
  constant-IV model's +2.6%/premium was entirely model artifact — verdict
  unchanged, now on market data. Runs: `p3_ce_momentum_real_*` in the registry.

Files: `backtest/opt_*.py`, `backtest/iv_calibration*.py`,
`results/opt_*.csv.gz`, `results/oos_ce_triggers.csv`, `results/iv_calibration.csv`.

## 5. Supertrend family — 15m ST(10, 3, hl2)

### 5a. Intraday (enter on flip, square off EOD) — DEAD
270k trades: PF 0.85, −0.08%/trade, **negative gross**, loses every year, both
sides, every entry hour (9am worst). (`supertrend_backtest.py`)

### 5b. Flip-to-flip, long-only — edge 2022–25, dead in 2026
- Long-only flip-to-flip: **PF 1.12, +0.103%/trade, +₹74L**, positive 2022–25,
  2026 H1 flat. Avg hold ~1.5 days.
- **SHORT flips lose badly (PF 0.86, −₹94L) — never short this signal.**
- Edge dies under cash-delivery STT; survives only via stock futures.

### 5c. VWAP+volume "confluence" BUY filter — REFUTED (anti-predictive)
The intuitive gate (flip + aboveVWAP + vol≥1.5×) was built into the live board,
then backtested (`supertrend_confluence_bt.py`, 2026 entries): **confirmed arm
gross −0.066%/trade vs raw gross +0.018%** — the filter *removes the better
flips*. A high-volume push above VWAP at the flip is often the blow-off top.
**Removed from the live board. Do not resurrect.**

### 5d. Signal cleaning that WORKS (and the filters that don't)
`st_clean_bt.py` + full study `st_study.py` (+ `st_oi_test.py`), flip-to-flip
long-only, futures costs, ranked by robustness (+ve OOS 2025 AND 2026):

**WINNER: ADX(14) ≥ 20 at flip + 2-bar persistence confirmation (+ volume≥1.5×).**
- clean: OOS +4.4 → **+7.1bps/trade**, 35% fewer trades, 2026 −5.7 → +0.2bps.
- clean+vol (15m): full-210 OOS **+7.9bps, the ONLY arm positive in both 2025
  and 2026.** Volume helps ONLY on top of cleaning (raw+vol hurts: 2026 −8.9).
- 15m is the most robust timeframe: 30m/60m look bigger IS but ALL arms blow up
  in 2026 (−22 to −52bps).

**REFUTED filters — tested and they HURT OOS, do not use or re-test:**
| Filter | OOS effect |
|---|---|
| 52-week-high proximity gate | **Catastrophic**: −13 to −22bps (buying extended) |
| Daily higher-TF trend agreement | Hurts (−2.2 clean / −6.4 raw) — kills bounce-from-below flips |
| EMA-200 "trend-only" gate | Hurts (−3.9bps), same trap |
| MACD agreement | Mildly hurts, −ve 2026 |
| VWAP position | Mildly hurts, −ve 2026 |
| Daily OI-rising (2024+ data) | Lifts 2025 but 2026 → −0.1 and halves signals; fails robustness |

Pattern: **any filter that gates entries to the "obvious" established uptrend
discards the profitable bounce-from-below flips.** Win-rate is the wrong
metric — cleaning can lower win% while raising net/trade.

### 5e. ST BUY flip → hold one overnight — best discovery, then the reality check
`st_overnight_bt.py`: flip → enter next 15m open → exit NEXT-DAY OPEN, futures
costs. The volume filter that hurt flip-to-flip **helps overnight** (high-vol
mid-day breakout continues overnight, mean-reverts over 2 days):
- Arm C (10:00–14:30 window + vol≥1.5×): **NET +11.4bps/trade, t+6.8, positive
  every year** on full-210.
- **Pressure test `st_overnight_liquid.py` (liquid-50, 3bp slip): the
  "positive every year" was largely an ILLIQUIDITY MIRAGE.** Per-year net:
  2022 +6.2 / 2023 +18.9 / 2024 +13.2 / **2025 −6.5 / 2026 +0.2**. Gross
  collapses in the recent regime. The most-liquid names arb it away fastest.
- Slippage sensitivity (all-yrs): 2bp +9.0 / 3bp +7.0 / 4bp +5.0 / 5bp +3.0 bps.

**VERDICT (2026-07-05): edge was real 2022–24, decayed to flat/negative on
tradeable names 2025–26. NOT currently tradeable. Keep the live board as
monitor + paper-log arm-C signals; commit no capital on current numbers.**

Live board state: `alert-system` /supertrend (raw monitor) and /supertrend/clean
(ADX+2-bar cleaned, long-only; SELL = bare-flip exit only) mirror
`indicators/tsm_s3_supertrend_labels.pine`. Every settled flip is appended to
`alert-system/signals_history.jsonl` (the data flywheel).

Files: `backtest/st_*.py`, `backtest/supertrend_*.py`,
`results/st_*.csv.gz|json`, `results/supertrend_*`.

## 6. No-brain index overnight (`nobrain.py`)
Buy NIFTY/BANKNIFTY at close, sell next open, every day, futures costs, ₹20L
deployment model. Results print to console and were **not persisted** — rerun
the script if the numbers are needed (index 1m cache in `backtest/data/idx/`).

## 7. News/filings drift study (2026-07-10) — DEAD as a trade trigger

Question: do NSE corporate filings move prices at retail-observable latency
(seconds→minutes), and which event classes have residual drift? Motivated by
news-alert vendors (NewStockAI etc.) selling <2s "news-to-signal" latency.

Data: full NSE corporate-announcements archive 2022-01 → 2026-07 (~750k
filings, second-precision dissemination timestamps, `an_dt`), universe-filtered
+ boilerplate-dropped → 59.5k events, classified by deterministic
category+keyword rules (`news_classify.py --rules`; LLM mode written but
blocked — GCP billing closed). Joined to 1m archive: entry = first 1m open ≥
announcement+lag (after-hours → next session open), horizons +30m/EOD/t+1/t+3,
flat 9.5bps RT, CA-windows and Muhurat glitch dropped, burst-deduped.
Scripts: `scripts/backfill_announcements.py`, `news_classify.py`,
`news_drift_bt.py`; outputs `results/news_drift_{report.json,trades.csv.gz}`.

**Findings (signed = long good-news / short-perspective bad-news):**
1. **Latency is irrelevant.** Decay curve (in-session events, exit next open):
   net +20.4 at lag 1m → +25.6 at lag 30m → +25.3 at lag 60m (all-years).
   Whatever survives the first minute is still there an hour later. The
   sub-second race is for the untouchable co-location spike only — paying for
   2s alert latency buys nothing a 90s poller doesn't.
2. **Intraday news-chasing loses.** h30/EOD horizons net −10 to −30bps across
   almost every class (order_win EOD −24.9, t −2.4). Same-day buying of good
   news is systematically bad — matches lesson #5 (no intraday edge, ever).
3. **The overnight news-drift edge existed and died.** In-session directional
   events pooled, exit next open: **IS 2022-24 +29.8 net (t 5.9) → OOS
   2025-26 +4.0 net (t 1.9)** — same decay pattern as ST/4-cond overnight
   (§2, §5e). Per class OOS: order_win −6.0, regulatory_approval +1.1,
   capex +8.0 (t 1.3) — all noise. Liquid-50 OOS: nothing positive.
4. **After-hours filings (the majority) have NO next-open edge** (−12.3 net
   all-years, t −0.5). The opening auction prices overnight news completely.
5. **Scrap worth a future look:** in-session dividend/buyback/bonus
   announcements FADE consistently — EOD gross −22.4 all-years (t −3.1),
   OOS liquid-50 −71 gross (t −4.3, n=153). A short-side fade candidate,
   but violates lesson #4 (shorts always lose) and n is small — study
   properly before believing.
6. mgmt_change|h30 OOS +54.8 (t 2.4) is a mirage: n=41, 2023 was −57 — fails
   per-year robustness.

**Caveats:** rules classifier can't sign earnings direction (6.9k earnings +
31.8k "other" events measured only via classes that keyword-sign) — resolved
by the LLM pass in 7b below, which partially overturns finding 3. Costs flat
9.5bps.

**VERDICT: news alerts are NOT a trade trigger in the current regime — same
conclusion as every other family: the anomaly decayed by 2025.** Value of the
news system is: (a) veto/context (don't enter ST longs against fresh adverse
filings; results-calendar awareness), (b) the capture flywheel
(`news-alerts/news_history.jsonl`) to detect if the edge returns, (c) event
awareness with ~20s latency via the exchange fast lane. Vendors selling
sub-second news signals are selling the race this study shows is already lost.

**7b. LLM re-classification pass (2026-07-11)** — the caveat above resolved.
All 59.5k filings re-labelled with Gemini 2.5 Flash via Vertex AI
(`news_classify.py`, `VERTEX_PROJECT=gkthegod`, ~25 min, ~$8); 7.9k signed
events (6.9k up / 1.0k down) vs rules' keyword-signed set. Outputs
`results/news_classified.jsonl.gz`, `news_drift_{report,trades}_llm.*`.
Findings vs the rules pass:
- Decay curve still flat (lag 1m +18.7 → 60m +20.2 net) — latency verdict
  unchanged.
- Better labels STRENGTHEN the pooled in-session→next-open edge: IS +18.7
  (t 5.6) and now **OOS +14.7 net (t 3.4), positive every year 2022–26**
  (+9.7/+30.9/+13.6/+10.2/+23.3). The edge did NOT fully decay — it was
  mislabelled noise diluting it.
- **But it lives entirely in the illiquid tail.** OOS by liquidity rank:
  top-50 **−3.0 net (t −0.5)**, 50–100 +10.1 (t 1.1), 100–150 +51.9 (t 4.0),
  150–210 +18.3 (t 2.1). Monotone gradient into names where the flat 9.5bps
  cost is a fantasy (cash-only, wide spreads, no futures depth) — the same
  illiquidity mirage as §5d. Lesson #4 does its job; verdict unchanged.
- Dividend/buyback fade scrap (finding 5) CONFIRMED with independent labels:
  OOS liquid-50 EOD −74.8 net (t −3.4, n=138). Two classifiers, same fade.
- rating_action|t3_close OOS +178 (t 2.4) is a mirage: n=41, driven by
  9-trade 2023 (+673) and 19-trade 2026 — fails per-year robustness.

## 8. Daily mean-reversion dip-buy — RSI2/RSI3 family (2026-07-14) — NEAR-PASS, paper-log candidate

Origin: "can any strategy hold WR>60% over the 4y archive AND stay net-positive?"
First mean-reversion family tested in the repo (everything above is
momentum/continuation). 3 waves, sonnet subagents, ~1,400 arms total.

**Refuted along the way (do not re-test):**
- Pullback/N-day-low bounce (`mr_pullback_bt.py`, 504 arms): every IS WR≥60%
  arm goes net-negative OOS. IS edge was 2022-only. DEAD.
- Opening gap-fade intraday (`gap_fade_bt.py`, 384 arms): all WR≥60% arms are
  PF<1 payoff artifacts; costs eat everything (lesson #5 again). DEAD.
- Index overnight dip-conditioned (`idx_overnight_bt.py`): gross drift +6–8bps
  < ~11bps futures RT. Zero net-positive arms, any config. DEAD.
  (Side find: `data/idx/INDIAVIX_daily.csv.gz` has date-shifted rows — derive
  index dailies from `idx_1m/*.parquet` instead.)

**WINNER — F4 "refined-alt" (`mr_rsi2_final_bt.py`), long-only, stock futures:**
entry: daily RSI(3)<10 + close>SMA200(stock) + INDIAVIX>SMA10(VIX), limit
next-day at signal-close −0.5% (no fill = no trade); exit: target +0.75×ATR(14)
touch / stop −2×ATR…−5% touch / time-stop 8d; stop-first, gap-through-at-open
fills, F&O-listing-gated, liquid-50, 3bp/side slip.
- Liquid-50 gated: IS +95.5bps (t 4.25, WR 79.5%); **OOS +50.5bps, t 1.59,
  PF 1.59, WR 73.2% (n=71)**. Net>0 AND WR≥60% **every year 2022–26**
  (WR 70.4–92.3; net +46.3/+47.1 in 2025/2026).
- Survives: audit (independent recompute matched exactly), futures-listing
  gate, drop-top-3 OOS symbols (+32.1, t 0.98), 5bp slip (+47.7), 09:30 entry
  (improves to +74.4). Capital load light (p95 concurrent positions = 4).
- Fails: strict liquid-30 per-year sweep — 2026 n=15 −15.9bps (pooled
  liquid-30 OOS still positive, WR≥60% every year incl. 60.0% 2026).
- Audit findings that reshaped wave 1 (`mr_rsi2_verify.py`): (a) ungated runs
  counted pre-listing futures trades — 36% of base-arm IS profit was
  unexecutable (MAZDOCK/BSE/PAYTM/JIOFIN/ETERNAL); ALWAYS gate future futures
  backtests by `fut_oi.csv` first-listing; (b) 09:15-auction entry sensitivity
  ~2x on market-at-open arms — limit-entry arms immune.

**Honesty caveats:** 648-arm wave-2 grid + family chosen after seeing wave-1
OOS = residual selection bias despite IS-only maximin protocol; OOS n=71 and
t 1.59 < 2 ⇒ not statistically conclusive; VIX+limit-entry combo concentrates
in ranks 31–50 of liquid-50 (F3 died on this; F4 survived drop-top-3 but
watch it). Base arms (market-at-open, fixed target) FAIL per-year net
(2023/2026 negative) — the VIX regime + limit entry + ATR exits are
load-bearing, not decoration.

**Answer to the origin question: YES —** WR>60%-every-year with positive net
expectancy is achievable (F4), because WR is a payoff-geometry knob (tight
ATR target vs wide stop) and the *edge* comes from the entry (panic dip in an
uptrend + elevated VIX + limit fill demanding further intraday capitulation).
But per lesson #7 the WR itself is cosmetic; what matters is F4's net/trade
robustness — and at n=71 OOS that is promising, not proven.

**VERDICT: strongest OOS candidate in the repo, but below the capital bar
(small n, t<2, regime-decay history everywhere else). Action: paper-log F4
signals alongside arm-C/4-cond (extend the flywheel), revisit at n≥150 OOS
trades.** Registered as **I1** in `docs/STRATEGY-REGISTRY.md`.

**8c. All-210 breadth + 2%-risk sizing (2026-07-15)** — F4 does NOT
generalize beyond liquid-50 (opposite of SMC §10): other-160 OOS +3.8bps
t 0.15 (n=229, and 3bp slip is optimistic there); pooled all-210 OOS
+14.9bps t 0.76. The entire OOS edge is liquid-50. ₹50L @ 2% risk/trade
(₹20L notional/trade, 5% stop): non-comp +₹39.8L (CAGR 18.1%, DD −8.8%);
comp +₹57.6L (CAGR 24.3%, DD −12.3%); 4×-gross cap skips only 2 trades but
peak margin still 110–192% of capital — funding, not signal, is the binding
constraint at 2%. Files: `results/mr_rsi2_f4_all210.md`,
`results/mr_rsi2_f4_portfolio_50L_risk2.md` (+`.json`, scripts
`mr_rsi2_f4_all210.py`, `mr_rsi2_f4_portfolio_risk2.py`).

Files: `backtest/mr_{rsi2,pullback}_bt.py`, `backtest/mr_rsi2_{v2,final}_bt.py`,
`backtest/mr_rsi2_verify.py`, `backtest/mr_rsi2_pathdiag.py`,
`backtest/mr_rsi2_rr_bt.py`,
`backtest/mr_rsi2_f4_portfolio.py`, `backtest/{gap_fade,idx_overnight}_bt.py`,
`results/mr_*_report.json`, `results/{gap_fade,idx_overnight}_report.json`,
`backtest/data/fut_oi.csv`. Pine mirror: `indicators/mr-rsi3-f4.pine` (daily
charts; keep in sync with `mr_rsi2_final_bt.py` F4 arm if params change).

**8b. RR-flip exit study (2026-07-14)** — can F4's inverted RR (stop 5% vs
target ~1.9%) be re-engineered to RR≥1.5–2, entries frozen? Path diagnostics
(`mr_rsi2_pathdiag.py`): 1×ATR stops fire on 34–48% of trades and half of
those recover — too tight; 2×ATR brackets p90 MAE of eventual winners;
post-target run-up only ~0.4–0.7×ATR median. Exit grid (`mr_rsi2_rr_bt.py`,
360 arms, IS-only selection):
- **Chandelier trails + breakeven ladders REFUTED** (realized RR stuck
  0.86–1.3 — winners trail out before wide stops pay; do not re-test).
- Best RR arm: **stop 0.75×ATR / tgt 1.5×ATR / maxhold 15d / cut day-3
  losers** → realized RR 1.96 OOS, WR 38.8%, net>0 every year
  (2026 +10bps thin), OOS +26bps t 0.85, PF 1.25.
- Alt: stop 2×ATR / tgt 3×ATR / ts8 → OOS +45bps t 0.94, WR 53.5%, but
  2026 +1.7bps ≈ zero.
- Cost of the flip: OOS net/trade halves vs F4 (+50.5→+26), t 1.59→0.85;
  worst single trade IDENTICAL across all stop widths (−1467bps IS) — gap
  events blow through any stop, tail risk is not stop-width-dependent.
**Verdict: RR≥1.5 + all-years-positive achievable but strictly weaker than
F4 on expectancy and confidence — a psychological preference, not an edge
improvement. Same paper-log standing.**

## 9. Floor-pivot intraday signals — DEAD

**9a. Classic 5m pivot cross** (`pivot_bt.py`, 2026-07-14): prev-day floor
pivot P, cross above/below → target R1/S1, 1 trade/direction/day, 15:15
squareoff.
- **Liquid-50 long:** 24,161 trades, PF 0.61, −16.6bps/trade net, loses every
  year 2022–26, t-stat −29.5.
- **Nifty/BankNifty long:** 1,062 trades, PF 0.366, −13.1bps, t −12.3.
- **Verdict: DEAD.** No option vehicle needed; the spot-proxy signal itself
  is unfixable.

**9b. 1m entries + 5m S&R combo arms** (`pivot_1m_bt.py`): same P/R1/S1, plus
intraday 5m swing high/low fractal (K=2 bars) confirmed at fractal bar close.
6 long arms tested: P→R1, P→R2, P→1m-swing-high target, R1→R2, S1 bounce to P,
swing breakout. 6 short arms (mirrored).
- **Liquid-50 best arm (S_p_s2, short P down to S2):** 29,555 trades, PF 0.833,
  −7.6bps/trade, all years negative, t −12.
- **Nifty/BankNifty best arm (L_s1_bnc, bounce S1 to P):** 878 trades, PF 0.567,
  −8.3bps, t −6.8.
- **Verdict: DEAD.** Tighter stops (1m entry vs 5m) and S/R layers do not fix
  pivot-cross anti-predictability. Do NOT re-grid.

Files: `backtest/{pivot,pivot_1m}_bt.py`,
`backtest/results/pivot_{cross,1m_combos}_{liquid50,nifty_banknifty}.json`,
`indicators/smart-money-concepts.pine`.

## 10. Smart-Money-Concepts BOS/CHoCH study (2026-07-14) — best OOS t-stat family found; goal arm hit with caveats

Origin: goal "any SMC variant with WR≥60% AND realized RR≥1.5, net" (implies
PF≥2.25 — above anything previously found). Port of LuxAlgo
`indicators/smart-money-concepts.pine`: `backtest/smc_core.py` (leg/pivot
structure, swing+internal BOS/CHoCH, order blocks, FVGs, EQH/EQL, trailing
premium/discount; pivot confirmed `size` bars late — no repaint; self-check in
`__main__`). Sweep harness `backtest/smc_bt.py`: 10 phases, ~24k arms,
15m/30m/60m/daily, liquid-50, futures costs, 3bp/side slip, IS-select →
OOS-once per phase (but see selection-bias caveat below).

**Structure findings (mean OOS net across arms):**
- **CHoCH ≫ BOS** (+12.6bps): reversal-confirmation breaks carry the edge,
  continuation breaks don't. Long ≫ short (shorts −12bps — lesson #4 again).
- **Market entry > retest/OB-edge/FVG/dip-limit entries** — every retracement
  entry style tested WORSE than taking next open. The break that doesn't pull
  back is the good one (same physics as §5d: filters selecting "comfortable"
  entries discard the winners).
- Horizon: exit-next-day-open (o1) best; intraday EOD arms dead (lesson #5,
  4th confirmation); flip-to-flip and o3/o5 bleed.
- TF: 15m > 30m/60m > daily. 60m OOS-dead, daily worst (−14.6bps mean).
- vol≥1.5×SMA20 at the break helps (+9bps OOS mean); ADX≥20 mildly helps.

**Core robust family — the real discovery:** 15m, pivot-25 bullish CHoCH,
close>broken level, vol≥1.5×, ADX≥20 (± swing-bias alignment) → buy next 15m
open → exit next-day open, stop at last swing low: OOS 2025–26 **+24–33bps/trade,
t 2.9–3.3, n 234–300, WR 55–56, positive both OOS years**, IS positive every
year. Strongest liquid-50 OOS t-stat of any family in the repo. Same
overnight-continuation physics as §2/§5e but structure-triggered — and those
edges decayed after discovery, so treat identically: paper-log, no capital.
Registered as **I2** in `docs/STRATEGY-REGISTRY.md`.

**Displacement is a monotone WR dial:** requiring break strength ≥k×ATR14
beyond the broken level raises WR 56→61 as k goes 0.25→0.85 (n falls ~3x).

**Goal arm (formal hit, heavy caveats):** s25 CHoCH-long, swing-aligned,
vr≥1.5, ADX≥22, brk≥0.85×ATR, mkt entry, swing-low stop, no TP, exit next
open: IS n=95 **WR 61.1 / RR 1.55 / +55bps t 2.5**; OOS n=39 **WR 64.1 /
RR 1.85 / +72bps t 2.4**. Survives 5bp slip (60.0/1.52 IS, 61.5/1.92 OOS);
sits on a parameter plateau (adx25/brk0.8 neighbors also clear or nearly).
**Caveats that keep it off capital:** pooled n=134 only; 2024 ≈ flat
(+1bps, WR 55.3); OOS net concentrated in IDEA/WAAREEENER/POWERGRID —
drop-top-3 → +24bps t 1.0, WR 59.4, RR 1.14 (below bar); IDEA at ₹7–15 makes
3bp slip optimistic (tick ≈ 35–70bps); 10 iterative phases with repeated OOS
reads = material residual selection bias. **Verdict: goal metric achieved on
paper; treat as paper-log candidate beside F4/arm-C, revisit at n≥100 OOS.**

**Refuted along the way (do not re-test):** retest/OB/FVG/dip entries (all ≤
mkt); EQL-sweep-before-CHoCH filter (5–8x n collapse, no OOS lift);
conditional holds c3/c5 (RR×2 but WR→20–37%, weaker t — same conclusion as
§8b: geometry knob, not edge); EQH liquidity-pool targets (no lift); VIX>SMA10
gate (harmful OOS — unlike F4's daily-MR context); NIFTY>SMA20 gate
(inconsistent); pm-window stacks (IS/OOS contradictory); daily-TF SMC;
short side (every variant).

Files: `backtest/smc_core.py`, `backtest/smc_bt.py`,
`results/smc_phase{1..10}_*.json` (+ `_trades.json.gz` dumps for phases
5/6/8/9/10).

## 11. NIFTY ITM option divergence (2026-07-15) — DEAD

Idea (user-specced): buy ITM NIFTY CE/PE (LTP ₹200–300) when the option's
%-move (vs day-open) beats the index %-move by ≥1.5pp AND the option's own
move ≥10%; windows 09:20–11:30 & 13:00–14:30; step-trailing SL (init −20
ticks, each +20-tick milestone locks SL at milestone−5); 15:15 squareoff; one
position at a time, CE precedence, re-entry allowed. Real 1m premiums
(`dhan_options_1m/NIFTY/WEEK`, 2021-07→2026-07; rolling series regrouped by
per-row strike — labels re-anchor INTRA-day, a new data gotcha), costs
options_premium_rt + ₹0.05/side slip, lot 75.

- **Variant A (literal ticks, ₹0.05 → SL ₹1):** 95,097 trades, win 21.1%,
  **PF 0.609, −₹48.2/lot/trade, t −53.6**, avg hold 1.3min, 100% SL exits.
  IS PF 0.621 / OOS PF 0.584. Negative every year.
- **Variant B (ticks-as-points, ₹1 → SL ₹20):** 13,699 trades, win 49.3%,
  **PF 0.926, −₹58.8/lot/trade, t −4.1**, avg hold 19min, 99% SL exits.
  IS PF 0.938 / OOS 0.903. Negative every year.
- **Kill reason:** gross +₹28.5/lot (A) / +₹18/lot (B) vs ~₹77/lot round-trip
  friction — statutory floor alone (~₹40/lot) exceeds gross. Same conclusion
  as §4 (options momentum-chase) and lesson #5 (no intraday edge).

**VERDICT: DEAD, both tick-size readings.**

Files: `backtest/itm_divergence.py` (logic), `backtest/itm_divergence_bt.py`
(harness), `results/itm_divergence_results.md`.

**11b. Re-engineered: expiry-day pm momentum (2026-07-15) — WATCHLIST (weak)**
Re-engineering search after the DEAD verdict above: ~340 configs
(`itm_divergence_sweep.py`, validated vs `itm_divergence_bt.py`; walk_fixed
reviewed clean), all selection IS 2021–24, OOS 2025–26 touched only to
confirm.
- **Findings along the way:** div-threshold ≤ own-move floor is non-binding
  (gearing ~77x — 1% spot move ≈ 77% on a ₹250 ITM premium, so the divergence
  trigger never binds before the move-floor does); all trailing-stop exits
  churn to death (echoes §8b); profit lives ONLY in EOD-hold exits, not TP
  hits; the edge is ENTIRELY expiry-day (verified from ATM premium decay
  around the Sep-2025 Thu→Tue expiry-day switch — non-expiry days ≈
  0/negative); VIX filters are noise.
- **Final config:** expiry day only, 13:00–14:30 entries, ITM CE/PE LTP
  ₹200–300, option %-move (vs day open) beats index %-move by ≥8pp (no own-
  move floor), SL −25%, TP +75%, square-off 15:15.
- **Numbers @ ₹0.25/side slip:** 320 trades — IS +₹276/lot (PF 1.152), OOS
  +₹550/lot (PF 1.321), ALL +₹356/lot (PF 1.199, t 1.30); survives ₹1/side
  slip (ALL +₹243/lot, PF 1.13). Per-year: 2021 +26.8k, 2022 −9.8k, 2023
  −2.4k, 2024 +48.2k, 2025 +10.8k, 2026 +40.4k. Both legs positive (CE +84k,
  PE +30k).
- **VERDICT: backtest-profitable but below the capital bar** — t≈1.3 < house
  t>2 threshold, 2/6 years negative, and the ~340-config search carries real
  multiple-testing risk despite the whole neighborhood (not one cell) being
  OOS-positive. **WATCHLIST / paper-trade candidate, not capital-worthy.**
  Registered as **I3** in `docs/STRATEGY-REGISTRY.md`.
- **Capital-scaling test (2026-07-15):** ₹50L capital, 2% risk/trade sized vs
  the −25% SL (~22 lots/trade): non-compounding +₹21.6L (+43.2%, CAGR 7.4%,
  maxDD −29.1%); compounding +₹21.9L (+43.7%, CAGR 7.5%, maxDD −30.8%) —
  compounding adds ~nothing (2022–23 DD shrinks size into the 2024+
  recovery); 2022–24 ≈ 20-month −₹9.7L underwater stretch; slippage at 22
  lots untested → upper bound.

Files: `backtest/itm_divergence_sweep.py`,
`backtest/itm_div_{deep,round3,decompose}.py`,
`results/itm_div_expiry_results.md`, `backtest/itm_div_capital.py`,
`results/itm_div_capital_50L.csv` (+ `_trades.csv`).

## 12. ICT 3-timeframe confluence — HTF FVG-respect bias / MTF POI tap / LTF Inversion-FVG trigger (2026-07-26) — DEAD for capital; IFVG trigger primitive → WATCHLIST

Origin: test the ICT (Inner Circle Trader) framework as a 3-timeframe
confluence stack rather than a single signal. New primitives
(`backtest/ict_core.py`) + harness (`backtest/ict_mtf_bt.py`), results
`backtest/results/ict_*.json`.

**Spec:** HTF bias = most recent HTF bullish FVG un-invalidated (no HTF close
below zone_bot) + price above it + an unswept confirmed fractal swing high
above price at ≥ min_dol_atr × ATR (draw on liquidity). MTF level = pullback
taps an UNTESTED point of interest — unmitigated FVG, rejection wick
(wick/range≥0.5), or CISD (close beyond the open of the first bar of the last
consecutive opposing-close run, min run 2); POI consumed on first tap, killed
on close through far edge. LTF trigger = candle BODY closes completely
through an opposing FVG (Inversion FVG / IFVG) that formed inside the
pullback leg which tapped the POI, within trigger_window bars of the tap.
**Winning config:** LTF/MTF/HTF = 30m/60m/Daily, all 3 POI types,
min_dol_atr 0.5, no take-profit, exit next-day open, long only, entry window
10:00–14:30, stop = min(IFVG bottom, POI zone bottom) − 0.25×ATR(LTF),
3bp/side slip, futures costs, ₹1L notional.

**Ablation (the central result).** liquid-50, IS 2022-24, long only, config
above. abcXYZ notation = use_htf/use_mtf/use_trig:

| arm | n | net bps | PF | t |
|---|---|---|---|---|
| ab111 full 3-condition | 1591 | +12.09 | 1.33 | 3.92 |
| ab011 MTF+trigger, no HTF bias | 5705 | +8.68 | 1.215 | 5.00 |
| ab101 HTF+trigger, no MTF POI | 2851 | +4.63 | 1.126 | 2.18 |
| ab001 IFVG trigger alone | 10585 | +4.11 | 1.107 | 3.61 |
| ab110 HTF+MTF, no trigger (= plain retest entry) | 7364 | −2.79 | 0.928 | −2.18 |
| ab100 HTF bias alone | 14485 | −4.81 | 0.899 | −4.58 |
| ab000 NULL baseline (enter every bar, same exit) | 54155 | −4.59 | 0.907 | −8.16 |

Key structural reads:
- Every arm containing the IFVG trigger is positive; every arm without it is
  negative. The trigger is the load-bearing component.
- ab110 (tap, no trigger) at −2.79bps independently REPRODUCES §10's
  refutation of retest entries — good harness cross-validation.
- Stack is monotone +4.11 → +8.68 → +12.09 as MTF then HTF are added. The
  MTF POI tap is worthless as an entry but valuable as CONTEXT for the
  trigger.
- Edge is NOT overnight drift: the null baseline is negative.

**Breadth (IS all-210):** ab111 n=6586 +11.98bps (PF 1.284, t 6.90); ab011
n=23458 +11.36bps (PF 1.264, t 12.28); ab000 n=228133 −3.21bps.

**OOS liquid-50:** ab111 n=734 **−3.53bps** (PF 0.915, t −0.87; 2025 −6.0,
2026 +1.8); ab011 n=3314 **−2.28bps** (PF 0.949, t −1.07; 2025 −7.6, 2026
+7.7); ab000 −9.75bps.

**OOS all-210:** ab111 n=3257 +1.24bps (PF 1.033, t 0.58); ab011 n=14040
+3.92bps (PF 1.091, t 3.51); ab000 n=122423 −7.44bps.

**Exit physics:** intraday EOD exit instead of next-day-open is much worse
everywhere — liquid-50 IS ab111 −4.02 / ab011 −6.74bps; OOS ab111 −15.62 /
ab011 −13.12bps. The edge is realised overnight, same as §2/§5e/§10 (o1
horizon).

**Timeframe/friction (why the first attempt failed):** at 5m/15m/60m
intraday-EOD every arm ran −13 to −19bps net, but median stop distance was
only 19–42bps against ~13bps round-trip friction (6bp slippage + ~7.4bp
futures cost at ₹1L notional, where the flat ₹20/order brokerage
dominates). Backing slippage out, avg_R was −0.03 to −0.05 = a coin flip.
Only the 30m/60m/Daily ladder (median risk ~115bps) produced positive
gross. **Lesson: tight-stop intraday structures are structurally unviable
at this cost base regardless of signal quality** (lesson #5 again).

**Cross-sectional alpha** (matched on date × entry-bar, cells with ≥20
baseline trades, GROSS bps): IS ab111 +9.96bps t 2.62 (n=1422); ab011
+5.03bps t 2.43 (n=4961). OOS ab111 +7.14bps t 1.49 (n=807); ab011
+4.72bps t 2.05 (n=3167), positive both years (2025 +4.6, 2026 +4.9). The
setup does select genuinely better-than-market longs, and it persists OOS.
But market-neutral implementation is NOT viable: +5–7bps of alpha cannot
pay two legs of futures cost (~14.8bps).

**Robustness, OOS all-210:** ab011 drop-top1 +3.67 (t 3.29) / top3 +3.25
(t 2.91) / top5 +2.86 (t 2.56) / top10 +1.98 (t 1.76) — top contributors
WAAREEENER, SUZLON, KALYANKJIL, TVSMOTOR, MOTHERSON. ab111 drop-top1 +0.63
/ top3 −0.51 / top5 −1.46 / top10 −3.17 — concentrated (HINDPETRO, IDEA,
360ONE, YESBANK, HYUNDAI). 5bp slip, OOS all-210: ab011 −0.08 (t −0.07);
ab111 −2.76 (t −1.29).

**VERDICT: DEAD for capital.** Fails hard rule #4 (negative liquid-50 OOS:
−3.53bps full spec, −2.28bps best variant) and fails 5bp-slip robustness
(best arm −0.08bps). Nowhere near the I2 bar (+32.6bps, t 3.34, liquid-50
OOS).

**WATCHLIST (research thread, not capital):** the Inversion-FVG trigger is
the first primitive in this repo with standalone positive expectancy that
is independent of BOS/CHoCH structure (ab001: IS +4.11bps t 3.61;
time-matched OOS alpha +4.72bps t 2.05). Worth testing as a confluence
filter on top of I2 (the s25 CHoCH arm, §10) — the log already flags
FVG-in-leg as never re-tested on the winning arm.

**HTF FVG-respect + draw-on-liquidity bias:** helps IS (+3.4bps over
ab011) but HURTS OOS on both universes. Consistent with every prior
HTF-gate failure (§5d, §10). Do not re-add.

**Methodology notes (traps worth recording):**
1. **Bug found:** `resample()` uses `label="left"`, so a bar's `datetime`
   is its START, not its close. Naively searching the 1m array from that
   label makes the exit walk traverse the signal candle itself —
   guaranteeing phantom stop-outs plus lookahead. Entry index must be the
   first 1m bar at/after `label + tf_minutes`. Any future MTF work must
   handle this.
2. Comparing per-trade means across arms with different trade counts and
   different time-of-day mixes is misleading. Cross-sectional alpha claims
   must match on (date, entry bar); an unmatched day-pooled comparison gave
   the OPPOSITE (wrong) sign here.
3. OOS was read 5 times across this study (liquid-50 ablate, all-210
   ablate, EOD-exit, all-210 pair-dump, 5bp slip). Residual selection bias
   is material; treat the all-210 +3.92bps/t3.51 figure as an upper bound.

Files: `backtest/ict_core.py`, `backtest/ict_mtf_bt.py`,
`backtest/results/ict_*.json`.

## 12b. IFVG confluence filter on I2 (2026-07-26) — BEATS I2, best OOS in repo

Origin: §12 isolated the Inversion-FVG trigger as the one ICT primitive with
standalone positive expectancy. §10 flagged FVG-in-leg as "tested once on the
s10 family, never re-tested on the eventual s25 winner". This closes that
gap. File: `backtest/ict_i2_bt.py`, results `backtest/results/ict_i2_conf*.json`.

Method: filter I2's EVENT LIST, never its internals — every variant is a
strict subset of baseline trades (matched-pair, same design as §10). The I2
arm dict was recovered programmatically from `make_grid(3,"15")` by matching
`arm_key(a) == "s25_CHoCH_L_mkt_swing_rr1.5_o1_vr1.5_adx20"`, so there is no
transcription risk. **Baseline reproduces the registry exactly: IS n=509
+31.6bps PF 1.81 t 4.34; OOS n=234 +32.6bps PF 1.90 t 3.34 WR 55.1** —
harness validated.

THE FILTER (winner, `ifvg15_w8`): require a bullish Inversion-FVG trigger on
the 15m frame within the 8 bars ending at the CHoCH break bar. IFVG = a
bearish FVG (size ≥ 0.10× ATR14, formed ≤ 30 bars prior) whose top is closed
through by a candle BODY. Keeps 49.5% of I2's trades.

Liquid-50, 3bp/side, futures costs:

| arm | keepIS% | IS n | IS net | IS PF | IS t | OOS n | OOS net | OOS PF | OOS t | OOS WR |
|---|---|---|---|---|---|---|---|---|---|---|
| baseline I2 | 100.0 | 509 | +31.6 | 1.81 | 4.34 | 234 | +32.6 | 1.90 | 3.34 | 55.1 |
| ifvg15_w8 | 49.5 | 252 | +34.7 | 1.90 | 3.52 | 127 | +53.1 | 2.60 | 3.61 | 59.8 |
| ifvg15_w4 | 27.3 | 139 | +44.0 | 2.21 | 3.31 | 78 | +56.6 | 2.64 | 2.84 | 59.0 |
| ifvg15_w16 | 74.3 | 378 | +27.5 | 1.71 | 3.61 | 184 | +40.6 | 2.21 | 3.64 | 56.0 |
| seq_w16 (POI tap then IFVG) | 60.1 | 306 | +27.2 | 1.69 | 3.15 | 153 | +45.2 | 2.32 | 3.51 | 56.9 |
| poi15_w8 (tap only, no trigger) | 82.9 | 422 | +30.7 | 1.78 | 3.75 | 191 | +30.1 | 1.79 | 2.72 | 51.8 |
| ifvg5_w8 (5m trigger) | 64.8 | 330 | +32.3 | 1.87 | 3.93 | 180 | +36.1 | 2.00 | 3.11 | 55.6 |

Per-year net bps (liquid-50): baseline 2022 +13.5 / 2023 +51.9 / 2024 +22.2 /
2025 +24.2 / 2026 +49.2. ifvg15_w8: 2022 +25.6 / 2023 +48.0 / 2024 +26.7 /
2025 +46.4 / 2026 +64.0 — **all five years positive, beats baseline in 4 of
5** (only 2023 slightly lower).

Robustness:
- 5bp slip, liquid-50 OOS: baseline +28.6 PF 1.75 t 2.93 → ifvg15_w8 **+49.1
  PF 2.41 t 3.33**.
- all-210 breadth OOS: baseline n=1115 +22.9 PF 1.51 t 4.82 → ifvg15_w8
  n=580 **+27.4 PF 1.56 t 3.78**.
- Excluding IDEA (penny-stock, 3bp slip optimistic): baseline n=227 +26.3
  t 2.86 → ifvg15_w8 n=122 **+41.4 t 3.08**.
- Breadth of improvement: filter beats baseline on **28 of 47** symbols,
  median per-symbol delta **+10.7bps**.
- Drop-top-N, liquid-50 OOS: baseline top1 +26.3/t2.86, top3 +20.5/t2.23,
  top5 +15.0/t1.65, top10 +3.8/t0.46. ifvg15_w8 top1 +41.4/t3.08, top3
  +30.8/t2.39, top5 +21.9/t1.78, top10 +3.6/t0.31. **Filter dominates at
  every level but converges at drop-top10 — it improves on I2 without
  fixing I2's concentration fragility.** Top-5 contributors: baseline
  IDEA/BAJFINANCE/POWERGRID/SHRIRAMFIN/WAAREEENER; filtered
  IDEA/BAJFINANCE/BAJAJ-AUTO/MAZDOCK/WAAREEENER.

Key reads:
- Unlike §10's one-shot FVG filter (raised bps but t never cleared 2.0 and n
  halved), this filter RAISES the t-stat (3.34 → 3.61) while halving n. That
  is the signature of a real filter rather than a variance artifact.
- `poi15_*` (POI tap without the trigger) stays neutral-to-harmful — the
  third time this repo has shown a pullback/retest level is worthless as a
  standalone gate (§10 retest arms, §12 ab110, here).
- 5m trigger (`ifvg5_w8`, +36.1) is weaker than the 15m trigger — the
  inversion wants to be on the signal timeframe, not below it.
- `ifvg15_w4` looks best on liquid-50 (+56.6) but COLLAPSES on all-210
  (+17.9, t 1.81) — rejected as universe-specific. w8 is the only window
  that improves on both universes and at both slippage levels.

Caveats: 12 filter variants tested; w8 selected as the only one robust
across both universes and both slip levels — residual selection bias
remains. Trade count halves (234 → 127 OOS on liquid-50), so capacity drops.
Inherits I2's concentration fragility (drop-top10 → +3.6). Same
decay-precedent caution as §2/§5e/§10 applies: this is an
overnight-continuation-family edge.

VERDICT: **Clears the house bar on every axis tested and is the best OOS
strategy in the repo.** Promote to the registry as a paper-trade candidate
alongside I2, not above it, until forward results exist.

## 12c. The three conditions re-tested on their PROPER timeframes (2026-07-26) — C2 rehabilitated, C1 dead on breadth, I4 unchanged

Origin: §12 tested the 3-condition ICT spec standalone (DEAD) and §12b kept only the LTF trigger (I4). Both had a **methodological flaw**: the MTF "point of interest" tap was computed on 15m — the SAME timeframe as the LTF trigger — so the spec's HTF>MTF>LTF ladder was never actually tested. Re-run with each condition on its proper timeframe, on the I2 base:
- **C1 HTF = Daily** FVG-respect + draw-on-liquidity, lagged one day (no lookahead)
- **C2 MTF = 60m** POI tap (untested FVG / rejection wick / CISD)
- **C3 LTF = 15m** inversion-FVG trigger (the §12b winner)
Windows: trigger w=8 15m bars; MTF tap w=24 15m bars (~6h). File `backtest/ict_i2_bt.py --mode three`; new primitive `ict_core.htf_components()` splits the HTF condition into its two halves. Results `backtest/results/ict_i2_three*.json`.

Liquid-50, 3bp/side:

| arm | keepIS% | IS n | IS net | IS PF | IS t | OOS n | OOS net | OOS PF | OOS t | OOS WR |
|---|---|---|---|---|---|---|---|---|---|---|
| baseline I2 | 100.0 | 509 | +31.6 | 1.81 | 4.34 | 234 | +32.6 | 1.90 | 3.34 | 55.1 |
| C3 only (=I4) | 49.5 | 252 | +34.7 | 1.90 | 3.52 | 127 | +53.1 | 2.60 | 3.61 | 59.8 |
| C2+C3 | 38.5 | 196 | +41.9 | 2.14 | 3.61 | 94 | +51.0 | 2.53 | 3.01 | 57.4 |
| C1fvg+C2+C3 (all three) | 26.7 | 136 | +40.3 | 2.03 | 2.74 | 60 | +57.4 | 3.16 | 3.00 | 63.3 |
| C1+C2+C3 (all three) | 24.0 | 122 | +33.2 | 1.80 | 2.23 | 58 | +55.9 | 3.03 | 2.83 | 62.1 |
| C1+C3 | 30.8 | 157 | +23.9 | 1.54 | 1.89 | 78 | +58.2 | 3.14 | 3.32 | 65.4 |
| C2 only | 78.4 | 399 | +39.1 | 2.05 | 4.56 | 171 | +36.1 | 2.03 | 3.14 | 55.0 |
| C1 only (loose) | 62.1 | 316 | +29.5 | 1.73 | 3.10 | 136 | +36.9 | 2.18 | 3.13 | 59.6 |
| C1 only (strict, ambiguity-excluded) | 24.2 | 123 | +42.2 | 2.03 | 2.51 | 58 | +20.0 | 1.56 | 1.24 | 50.0 |

**all-210 breadth OOS (the decisive test)** — baseline I2 n=1115 +22.9 t 4.82:
C3 only n=580 **+27.4 t 3.78** · C2+C3 n=431 **+27.3 t 3.27** · C2 only n=830 +25.2 t 4.68 · C1dol+C3 n=561 +27.1 t 3.74 · C1fvg+C2+C3 n=284 **+20.4 t 2.01** · C1+C2+C3 n=270 **+16.6 t 1.65** · C1fvgonly n=722 +15.2 t 2.64 · C1only n=691 +14.3 t 2.46 · C1strictonly n=295 +4.5 t 0.50 · C1strict+C2+C3 n=115 +1.5 t 0.10.

5bp slip, liquid-50 OOS: baseline +28.6 t 2.93 · C3only +49.1 t 3.33 · C2+C3 +46.9 t 2.77 · C1fvg+C2+C3 +53.4 t 2.79.

Per-year net bps (liquid-50 / all-210):
- C3 only: 2022 +26/+29 · 2023 +48/+36 · 2024 +27/+29 · 2025 +46/+21 · 2026 +64/+40
- C2+C3: 2022 +37/+36 · 2023 +55/+40 · 2024 +30/+33 · 2025 +49/+22 · 2026 +54/+38 — **highest per-year floor of any arm, never below +22 on either universe**
- C1fvg+C2+C3: 2022 +5/+30 · 2023 +69/+33 · 2024 +29/+36 · 2025 +48/+13 · 2026 +72/+36

Concentration, 5bp liquid-50 OOS drop-top-N: baseline top3 +16.4/t1.79, top5 +11.0/t1.21, top10 −0.2/t−0.02 · C3only top3 +26.8/t2.08, top5 +17.9/t1.46, top10 −0.4/t−0.04 · C2+C3 top3 +27.0/t1.81, top5 +17.4/t1.22, top10 −3.2/t−0.24 · C1fvg+C2+C3 top3 +34.0/t2.00, top5 +21.8/t1.27, top10 −5.7/t−0.37. All arms converge to ~0 at drop-top10.

**Verdicts per condition:**
- **C3 (LTF 15m inversion-FVG) — CONFIRMED, load-bearing.** Best all-round: highest OOS t on both universes, most trades, positive every year. I4 stands unchanged.
- **C2 (MTF 60m POI tap) — REAL but REDUNDANT. CORRECTS §12/§12b.** The earlier finding that "the MTF tap is worthless" was an artifact of computing it on 15m, the same timeframe as the trigger. On its proper mid timeframe it beats the baseline standalone (+36.1 liquid-50 / +25.2 all-210 vs +32.6/+22.9) and gives the best IS of any arm (+41.9, t 3.61) and the highest per-year floor. But C2+C3 only ties C3-alone OOS (+51.0/+27.3 vs +53.1/+27.4) using 26% fewer trades, so it does not earn a place in the final system.
- **C1 (HTF Daily FVG-respect + draw-on-liquidity) — DEAD ON BREADTH.** Five constructions tested: strict (ambiguity-excluded), loose (fvg AND dol), fvg-only, dol-only, and the §12 standalone version. **Every C1-containing arm underperforms the plain I2 baseline on all-210** (+20.4, +16.6, +15.2, +14.3, +4.5, +1.5 vs +22.9). Its liquid-50 gains (up to +58.2) are universe-specific. This is the sixth independent HTF-gate failure in this repo (§5d ×4, §10, §12, now §12c) — **stop testing HTF directional gates on this family.**

Net effect on the registry: **no change. I4 (I2 + C3) remains the delivered system.** The three-condition spec, tested fairly with each condition on its correct timeframe and with multiple constructions of each, does not beat the single-condition version out-of-sample once breadth is required.

Caveat: including this round, ~29 filter variants have now been evaluated against OOS across §12b/§12c. Selection bias is material; the all-210 breadth requirement is the main guard applied.

## 12d. Three-condition system optimised — C1 rescued by parameter sweep, registered as I5

Origin: §12c rejected the full three-condition stack because it failed all-210 breadth (+20.4 vs baseline +22.9) — but that used a SINGLE C1 parameterisation (k_swing=3, fvg_lookback=40, min_dol_atr=0.5, both halves required). This sweeps C1 to test whether the breadth failure was a parameter artefact. It was. File `backtest/ict_three_opt.py`; results `backtest/results/ict_3opt_*.json`.

Method (strict): `--stage sweep` computes **IS only** — OOS is never touched during selection. 39 deduplicated C1 parameterisations (kind ∈ {fvg-half, dol-half, both} × k_swing {2,3,5} × fvg_lookback {20,40,60} × min_dol_atr {0.0,0.5,1.0}), C2 and C3 held fixed at their §12c settings (C2 = 60m POI tap within 24 15m-bars; C3 = 15m IFVG within 8 bars). Sweep run on BOTH universes. Selection rule fixed in advance: **among arms beating C2+C3 in-sample on both universes, take the highest minimum t-stat across universes.** Only **3 of 39** qualified — all three from the `C1dol` family. Winner `C1dol_k5_d1.0` (min t 3.70). Then ONE OOS read.

**KEY FINDING: only the "heading toward a major swing high" half of C1 survives.** The "respecting price gaps in your direction" half (`C1fvg`, and every `C1both` combination) fails breadth at every parameterisation tested. C1 reduces to a pure draw-on-liquidity gate: an unswept confirmed 5-bar-fractal DAILY swing high at least 1.0×ATR(daily) above price, evaluated on the previous day only.

Final system (registered I5), liquid-50 and all-210, 3bp/side, futures costs:

| universe | IS n | IS net | IS PF | IS t | OOS n | OOS net | OOS PF | OOS t | OOS WR |
|---|---|---|---|---|---|---|---|---|---|
| liquid-50 | 157 | +42.8 | 2.33 | 3.70 | 84 | +53.5 | 2.59 | 2.90 | 57.1 |
| all-210 | 710 | +38.0 | 1.82 | 5.47 | 390 | +27.5 | 1.58 | 3.20 | 54.9 |

Keeps 30.8% of I2's trades. 5bp slip liquid-50 OOS: **+49.5 PF 2.40 t 2.68**.

Comparison at 3bp (OOS):

| arm | liq-50 net / t | all-210 net / t | IS liq-50 | IS all-210 |
|---|---|---|---|---|
| baseline I2 | +32.6 / 3.34 | +22.9 / 4.82 | +31.6 | +26.9 |
| C3 only (I4) | +53.1 / 3.61 | +27.4 / 3.78 | +34.7 | +31.7 |
| C2+C3 | +51.0 / 3.01 | +27.3 / 3.27 | +41.9 | +36.3 |
| **C1dol_k5_d1.0+C2+C3 (I5)** | **+53.5 / 2.90** | **+27.5 / 3.20** | **+42.8** | **+38.0** |

Sensitivity — the other two qualifying arms (liq-50 OOS / all-210 OOS): `C1dol_k5_d0.5` +53.5 t3.05 / +25.8 t3.11; `C1dol_k2_d1.0` +49.6 t2.48 / +29.7 t3.07. All three positive on both universes.

Per-year net bps (liquid-50 / all-210), I5: 2022 +84/+43 · 2023 +47/+40 · 2024 +18/+32 · 2025 +58/+28 · 2026 +48/+26. **All five years positive on both universes**; the all-210 floor (+26) is higher than I4's (+21) and I5 beats I4 in 4 of 5 all-210 years.

Concentration, liquid-50 OOS 3bp drop-top-N: baseline top3 +20.5/t2.23, top5 +15.0/t1.65, top10 +3.8/t0.46 · I4 top3 +30.8/t2.39, top5 +21.9/t1.78, top10 +3.6/t0.31 · **I5 top3 +31.2/t1.92, top5 +19.6/t1.30, top10 −4.3/t−0.28**. I5's one weakness vs I4 — with 84 OOS trades vs 127 it is more concentration-sensitive.

**Verdict: I5 is the delivered three-condition system.** It beats baseline I2 on both universes at both slippage levels, is positive every year on both universes, passes breadth (the §12c blocker), and is materially stronger in-sample than I4 (+42.8/+38.0 vs +34.7/+31.7). I4 remains the higher-t, higher-capacity single-condition alternative (OOS t 3.61/3.78 vs 2.90/3.20; 51% more trades; better drop-top-10). Both stay paper-log, not capital.

Corrections to earlier sections: §12c's "C1 dead on breadth" holds only for the FVG-respect half and for the specific parameterisation tested there; the draw-on-liquidity half does generalise once k_swing and the ATR threshold are set on IS. §12c's "stop testing HTF directional gates" should be read as **stop testing HTF gap-respect / trend gates** — a liquidity-draw gate is a different object and it works.

Caveats: ~45 arms have now been evaluated against OOS across §12b–§12d, though §12d's selection was IS-only by construction. n=84 on liquid-50 OOS is thin. Same overnight-continuation decay precedent as §2/§5e/§10.

## 12e. ₹50L @ 2%-risk capital sizing for I4 / I5 (2026-07-26) — filters lose to plain I2 at portfolio level

File `backtest/ict_capital.py`. Sizes each trade off its own stop distance: `notional = (basis × 2%) / risk_pct`, basis = running equity (compounding) or fixed ₹50L (non-compounding). FCFS by entry time.

**Cap semantics (reconstructed, because the SMC sizing scripts were never committed):** the 4× gross-exposure cap SKIPS a breaching trade entirely — that is literal committed house code (`mr_rsi2_f4_portfolio_risk2.py`: `skipped.append(idx); continue`). The 1×-per-symbol cap CLIPS the position instead; no committed code exists for it, but clipping reproduces I2's published figure while skipping misses it by 36% (skip → +₹0.91Cr vs published +₹1.43Cr, because any trade with a stop tighter than 2% implies notional >1× capital and gets dropped — a quarter of the book).

**Costs are recomputed at the ACTUAL position size** via `futures_rt` (brokerage `min(₹20, 0.03%×value)` per order, so costs are sub-linear in notional). The committed I1/I3 sizing scripts instead scale the ₹1L-notional `net_bps` linearly; `--cost-mode scale` reproduces that older convention.

**Validation:** reproduces I2's registry figure to within 1.5% — reproduced +₹1.45Cr / 290.0% / CAGR 36.1% / maxDD −8.4% / worst trade −2.71%, vs published +₹1.43Cr / 285% / 35.7% / 8.4% / −2.7%.

Liquid-50, ₹50L @ 2% risk/trade:

| strat | mode | split | P&L | return | CAGR | maxDD | peak exposure | avg R |
|---|---|---|---|---|---|---|---|---|
| I2 | compound | full | +₹145.0L | 290.0% | 36.1% | −8.4% | 3.85× | 0.094 |
| I4 | compound | full | +₹75.6L | 151.2% | 23.4% | −6.2% | 2.29× | 0.124 |
| I5 | compound | full | +₹48.3L | 96.5% | 17.1% | −5.2% | 1.80× | 0.142 |
| I2 | fixed | full | +₹69.5L | 139.0% | 21.8% | −8.6% | 1.00× | 0.094 |
| I4 | fixed | full | +₹47.0L | 94.0% | 16.3% | −5.9% | 1.00× | 0.125 |
| I5 | fixed | full | +₹34.2L | 68.5% | 13.0% | −3.6% | 1.00× | 0.142 |
| I2 | compound | OOS | +₹28.7L | 57.4% | 35.4% | −4.5% | 1.55× | 0.099 |
| I4 | compound | OOS | +₹25.0L | 50.0% | 31.2% | −5.5% | 1.37× | 0.162 |
| I5 | compound | OOS | +₹14.6L | 29.2% | 19.5% | −5.2% | 1.18× | 0.155 |
| I2 | fixed | OOS | +₹23.1L | 46.1% | 28.8% | −4.5% | 1.00× | 0.099 |
| I4 | fixed | OOS | +₹20.5L | 41.1% | 26.0% | −4.6% | 1.00× | 0.162 |
| I5 | fixed | OOS | +₹13.0L | 26.0% | 17.4% | −4.5% | 1.00× | 0.155 |

**Drawdown-matched (liquid-50 OOS, compounding), P&L in ₹L (maxDD%):**

| risk/trade | 2% | 3% | 4% | 5% | 6% | 8% |
|---|---|---|---|---|---|---|
| I2 | 29 (4.5) | 43 (6.7) | 53 (7.5) | 58 (7.7) | 61 (7.7) | 64 (7.7) |
| I4 | 25 (5.5) | 37 (6.5) | 45 (7.0) | 48 (7.5) | 49 (7.6) | 50 (7.5) |
| I5 | 15 (5.2) | 21 (6.3) | 27 (6.9) | 28 (7.4) | 29 (7.6) | 30 (7.5) |

At a matched ~7.5% drawdown OOS: I2 +106%, I4 +89%, I5 +53%. **I2 dominates at every risk level.**

all-210, NON-compounding only (compounding is unusable there — the 4×-of-current-equity cap compounds to 108× starting capital and 190% CAGR, a fantasy):

| strat | split | P&L | return | CAGR | maxDD |
|---|---|---|---|---|---|
| I2 | full | +₹238.2L | 476.4% | 48.8% | −20.8% |
| I4 | full | +₹143.4L | 286.7% | 35.9% | −10.6% |
| I5 | full | +₹114.1L | 228.3% | 31.3% | −5.3% |
| I2 | OOS | +₹62.8L | 125.5% | 72.1% | −10.0% |
| I4 | OOS | +₹39.6L | 79.3% | 47.8% | −9.9% |
| I5 | OOS | +₹30.8L | 61.6% | 37.9% | −6.3% |

**VERDICT — the per-trade framing was misleading at portfolio level.** I4/I5 beat I2 handily on net bps/trade (+53.1/+53.5 vs +32.6 liquid-50 OOS) and on return per risk unit (avg R 0.162/0.155 vs 0.099), but they LOSE on capital growth at every matched drawdown, because filtering cuts trade count by 49% (I4) and 68% (I5). Compounding rewards frequency; a better trade you don't take earns nothing. What I4/I5 do buy: materially lower drawdown at the same risk setting (−5.5%/−5.2% vs I2's... comparable, but at far lower exposure: peak 1.37×/1.18× vs 1.55× OOS and 2.29×/1.80× vs 3.85× full). In a margin-constrained multi-strategy book that spare capacity has value; standalone on ₹50L it does not.

**Lesson for the registry:** net bps/trade is necessary but not sufficient — always pair it with trade count and a drawdown-matched capital curve before preferring a filtered variant to its parent.

## 13. Multi-timeframe Inside Candle (IC) breakout, crypto perps (2026-08-09) - DEAD

Idea (user-specced, `indicators/crypto-ic-strat.md`): 30m inside bar (full range inside prior bar's range, wicks included) → latch Mother Candle high/low → 5m candle closes outside the MC → Heikin-Ashi color confirm → Supertrend(10,3) confirm → enter at the 5m close, stop just beyond the opposite MC boundary, fixed 1:1.5 RR.

**VERDICT: DEAD.**
Not merely unprofitable - it carries zero directional information.

**Universe/data:** Binance USDⓈ-M perpetuals BTCUSDT, ETHUSDT, SOLUSDT, DOGEUSDT.
1m klines 2022-01-01 to 2026-08-07, 2.42M bars/symbol.
IS 2022-24, OOS 2025-26.

**Costs:** 5bp/side taker commission (Binance USDⓈ-M VIP0) + 3bp/side slippage = ~16bps round trip.
Funding rate not modelled.

**Baseline IS**: n=5848, gross -1.96bps/trade, commission 10.0bps, net -11.96bps/trade, PF 0.88, TP rate 36.1%, SL 52.5%, time 11.4%, avg R -0.104, t=-3.62.
**Baseline OOS**: n=3300, gross -4.19, net -14.19bps/trade, PF 0.84, t=-4.09, avg R -0.124.

**12-arm one-at-a-time IS ablation, every arm negative and significant** (net bps/trade, t): baseline -12.0 (-3.62); breakout_close -13.2 (-4.49); breakout_full -8.8 (-2.48); ha_strict -12.3 (-3.68); st_tf30 -12.4 (-3.12); arm_bars4 -11.7 (-3.49); arm_bars16 -14.1 (-4.18); be_at_1r -13.8 (-4.52); mc_filter_off -13.7 (-5.09); long_only -12.7 (-3.30); short_only -14.1 (-3.35); ema200_gate -10.9 (-2.81).
The 30m EMA-200 trend gate failed again here, consistent with its prior refutations elsewhere in this log.

`breakout_full` was the least-bad arm and was the single variant carried to OOS: n=2965, net -11.3bps, PF 0.88, t=-3.00.
Still dead.
OOS was read once.

**The decisive evidence - null control.**
A random-entry control was run through identical machinery (same trade count per symbol, same risk_pct and direction distributions, same 1.5R bracket geometry, same 1m exit walk, same costs) with entry timestamps drawn uniformly at random, seed 7:
- Real baseline: IS gross -1.96 / net -11.96; OOS gross -4.19 / net -14.19
- Random entry: IS gross -2.68 / net -12.67; OOS gross -3.83 / net -13.83
- Direction flip: IS gross -6.34 / net -16.34; OOS gross -6.03 / net -16.03

Random entry reproduces the real strategy within ~1bp in both splits.
The IC / Heikin-Ashi / Supertrend confluence therefore adds no measurable directional edge over a coin flip with the same bracket.

**Friction is NOT the failure mode** (this was checked explicitly and the hypothesis was refuted): median stop distance is 140.2bps (p10 64.5, p90 311.8) against ~16bps round-trip friction, clearing it 4-20x.
Gross edge is itself negative.

**Per-cut breakdown, uniformly negative:** IS by year 2022 -10.2, 2023 -16.2, 2024 -9.8bps.
OOS 2025 -15.7, 2026 -11.5.
By symbol IS: BTC -15.2, ETH -15.6, DOGE -12.7, SOL -4.8.
OOS: BTC -15.3, ETH -9.9, DOGE -20.5, SOL -11.0.

**Capital sizing** (₹50L, 2% risk, per-sym cap 1x, gross cap 4x, via `ict_capital.run()/metrics()` unmodified, cost_mode="scale"): C1 full compound ret -100.0%, CAGR -91.8%, maxDD -100%, final ₹51 on 8965 trades.
Fixed-sizing mode drives final equity through zero to -₹4.94Cr, which is a mechanical artifact of sizing every one of 9148 trades off the original ₹50L rather than depleted equity - compound mode is the honest read.
USDT prices are treated as a pure scalar onto a ₹50L book; FX is not modelled.

**Validation performed:** R-bucket identity reconciles exactly (0.361×(+1.447) + 0.525×(-1.053) + 0.114×(+0.090) = -0.0206 = actual mean gross R); TP realizes +1.447R and SL -1.053R, both explained by embedded 2×3bp slippage, SL std 0.038 with no gap-through tail; 200/200 timing and lookahead spot-checks passed on real 1m/5m data including the label="left" entry-index rule; zero overlapping trade windows across 9148 trades; 30m inside-bar rate 17.0-18.6%, arm→trade conversion 25.6%, ~1.35 trades/symbol/day.

**Files:** `backtest/crypto_ic_bt.py`, `backtest/crypto_ic_capital.py`, `backtest/scripts/fetch_binance_klines.py`, `indicators/crypto_ic_mtf.pine` (Pine v6 indicator, reviewed, not yet chart-validated).
Results: `backtest/results/crypto_ic_trades.json.gz`, `crypto_ic_capital.json`, `crypto_ic_null_flip.json`, `crypto_ic_null_random.json`.

**Do not re-run:** inside-bar / narrow-range compression breakouts with fixed-RR brackets on crypto perps, and Heikin-Ashi as a momentum confirmation layer (first test of both in this repo; both contributed nothing).
Any future crypto work should reuse the 1m data store rather than re-fetching.

---

## 14. I6 — the SMC family re-universed and re-costed (2026-08-19) — REGISTERED, and it corrects I2/I4/I5

Origin: goal "make a profitable I6".
§12b–§12d spent ~45 arms filtering I2's event list, and §12e concluded the filters lose at portfolio level because "compounding rewards frequency".
Every one of those arms pulled the same lever — which trades to *drop*.
This section pulls three levers none of them touched: which names are in the universe, what a fill actually costs, and how capital is spread across the trades you keep.
Two of the three turn out to be corrections to the existing registry rather than new ideas.

Files: `backtest/i6_bt.py` (I2 event stream + per-trade metadata), `backtest/i6_costs.py` (point-in-time universe + liquidity-tiered slippage), `backtest/i6_alloc.py` (portfolio sim with pluggable sizing/ranking/caps).
Results `backtest/results/i6_*`, `liquidity_by_year.json`, `fut_lot_sizes.json`, `fut_turnover_oos_cr.json`.
Each script carries a self-check: `i6_bt.py` reproduces I2's registry figures exactly (IS n=509 +31.6, OOS n=234 +32.6) and matches the committed I4 filter 379/379 on `(sym, entry_time)`; `i6_alloc.py --check` reproduces `ict_capital.py`'s published ₹50L I2 figure to 0.02%.

### 14a. CORRECTION 1 — `liquid_universe.json` leaks the future, and it was worth ~8 bps/trade

`results/liquid_universe.json` is a **full-period** liquidity ranking.
Using it to decide what was tradeable in 2022 credits later IPOs (SWIGGY, HYUNDAI, VMM, WAAREEENER) with liquidity they had not yet earned.
A point-in-time screen — top-N by the PRIOR calendar year's median daily traded value, ≥40 sessions, from the new `results/liquidity_by_year.json` — differs from the static slice by **15–25% of membership every year** (~13 names/yr at N=50, ~14–18 at N=100).

Cost of removing the leak, holding slippage at the old flat 3bp:

| universe | IS static → PIT | OOS static → PIT |
|---|---|---|
| top-50  | +29.8 → **+12.9** (t 4.11 → 2.14) | +31.2 → +25.1 (t 3.25 → 2.55) |
| top-150 | +31.0 → +25.0 (t 7.19 → 6.15) | +26.2 → **+28.1** (t 4.65 → 5.11) |

**The narrow book is the inflated one.**
IPO names sit high in a full-period ranking, so they crowd the top-50; the wide book barely moves and its OOS t-stat improves.
§10 and §12b both name WAAREEENER among I2's top OOS contributors, so this lands directly on the incumbent.
The leak is worth a uniform ~7–8 bps/trade in every year.

### 14b. CORRECTION 2 — 3bp/side is not what these fills cost, but the futures route rescues it

Measured participation (₹20L order against median 1-minute traded value in the 10:00–14:30 entry window, cross-checked against a square-root impact law on daily turnover) gives per-side slippage by liquidity rank of **5 / 8 / 9 / 12 / 16 / 20 bp** for buckets 1-25 / 26-50 / 51-75 / 76-100 / 101-150 / 151-210.
On that cash-derived schedule the whole family nearly dies (PIT-150 IS +9.0, t 2.20).

But the strategy trades stock **futures**, not cash.
Measured from NSE bhavcopy — `TtlTradgVol` is in LOTS, not shares (confirmed: RELIANCE futures ₹1,290 cr/day, HDFCBANK ₹2,938 cr/day; read as shares it would be ₹2.6 cr) — times lot sizes recovered from `dhan_scrip_master.csv`, **futures turnover is 1.44×–1.93× cash, and the ratio RISES with rank** (1.44 at ranks 1-25, 1.88 at 101-150).
Under square-root impact that divides the estimate by √(fut/cash), giving the schedule actually used: **4 / 6 / 7 / 9 / 11 / 14 bp per side**, floored at a half-tick (the IDEA problem).
`i6_costs.py --tiers cash` keeps the pessimistic schedule one flag away; §14f reports that case.

### 14c. THE FINDING — width, not filtering, is what this family needed

Point-in-time universe, futures-corrected slippage, trade stream:

| universe | IS n | IS net | IS t | OOS n | OOS net | OOS t | OOS drop-top-10 |
|---|---|---|---|---|---|---|---|
| PIT-50 (= honest I2) | 536 | +9.0 | 1.49 | 263 | +21.1 | 2.14 | **−5.3** |
| PIT-100 | 1141 | +15.1 | 3.04 | 515 | +15.8 | 2.36 | +0.9 |
| PIT-150 | 1763 | +15.0 | 3.69 | 796 | +18.0 | 3.28 | +8.7 |
| **PIT-160 (= I6, IS-selected)** | 1886 | **+15.8** | **4.04** | 846 | **+17.6** | **3.32** | **+8.6** |

Every arm in §12b–§12d collapsed at drop-top-10 (I2 +3.8, I4 +3.6, I5 −4.3), and §12b explicitly noted the IFVG filter "improves on I2 without fixing I2's concentration fragility".
The cause was never signal quality — **50 symbols is too few to diversify**.
Widening fixes it, and no filter is needed or wanted: at top-150 the C3/IFVG filter cuts total OOS return from 16,835 to 11,447 bps-units and drops drop-top-10 from t 2.15 to 1.29.
I6 therefore applies **no confluence filter at all**.
N is selected on IS in §14j, which picks 160.

### 14d. Equal-notional beats risk-parity sizing, with no fitted parameter

`ict_capital.py` sizes `notional = base × 2% / stop_pct`.
But 96% of exits are next-day-open time exits — the stop almost never fires — and realised dispersion grows **sublinearly** in stop distance (std/stop falls 56.7 → 38.7 across stop quintiles), so risk-parity systematically over-shrinks wide-stop trades.
Sweeping `notional ~ 1/stop^a` at equal median leverage, per-trade Sharpe and t-stat improve monotonically as a → 0, identically in IS and OOS:

| a | IS Sharpe | IS t | OOS Sharpe | OOS t |
|---|---|---|---|---|
| 0.00 (equal notional) | +0.193 | 4.35 | +0.219 | 3.35 |
| 0.50 | +0.186 | 4.20 | +0.215 | 3.29 |
| 1.00 (incumbent) | +0.171 | 3.87 | +0.199 | 3.05 |

a = 0 has no free parameter, so there is nothing to overfit, and it applies to I2/I4/I5 as readily as to I6.

### 14e. I6 at ₹50L — risk calibrated on IS, applied unchanged to OOS

Risk% is binary-searched on IS to a 7.5% IS drawdown, then held fixed through OOS.
That is how it would actually be traded.
The more familiar "match the OOS drawdown" comparison is unusable here: a 1.5-year realised maxDD is far too noisy, and matching on it simply lets whichever book got the luckier OOS window lever up (it hands I2 a 4.0% risk setting against I6's 1.3%).

| config | risk | IS ret | OOS ret | OOS CAGR | OOS maxDD |
|---|---|---|---|---|---|
| I2, PIT-50, risk-parity | 1.48% | +43.2% | +21.6% | 13.9% | −5.7% |
| PIT-100, equal-notional | 1.10% | +104.1% | +39.8% | 25.1% | −5.6% |
| PIT-150, equal-notional | 0.60% | +80.3% | +36.1% | 22.9% | −3.6% |
| **I6 = PIT-160, equal-notional** | **0.64%** | **+101.8%** | **+40.9%** | **25.7%** | **−3.9%** |

**I6 returns 1.89× I2 out-of-sample and 2.36× in-sample**, and on return per
unit of realised OOS drawdown — the fairer comparison, since the IS-calibrated
risk leaves I6 well under budget OOS — it is **10.5 vs I2's 3.8**, with peak
notional 0.26× capital against I2's 1.14×. (The top-100 variant returns more in
absolute terms, +39.8%, at 7.1 return/DD; top-150 is the IS-selected arm and the
better risk-adjusted one.)
The ordering holds at every drawdown budget tested (ratio 1.62–1.99 across 4% / 5% / 7.5% / 10% / 12.5%) and non-compounding as well (+34.1% vs +20.1%).

### 14f. Robustness, and where it breaks

- **Slippage**: under the pessimistic cash-derived schedule — i.e. assuming the futures-depth correction in §14b is entirely wrong — I6 still beats I2, OOS +26.1% vs +15.6% at a similar drawdown. The *level* depends on the slippage assumption; the *advantage* does not, because both books pay it.
- **Break-even slippage** (PIT-150, uniform): 16.0 bp/side IS, 17.4 bp/side OOS.
- **2022 is flat** (+1.4 bps at PIT-100, −1.2 at PIT-150). This is not a PIT artefact: PIT runs ~7–8 bps below static in *every* year, and 2022 is simply the worst year. It breaks the "positive every year" house bar.
- **PIT-100's OOS t is 2.36**, below the t ≥ 3 bar. PIT-150 clears it (3.28) and has a far better drop-top-10 (+8.7 vs +0.9), but a weaker capital curve. Both are the same strategy at a different N; report both, register on PIT-100.
- **Day concentration**: the best 10 OOS entry-days carry ~100–108% of total OOS net, for I2 and I6 alike. After dropping the best 5 days I6 retains +2,306 bps against I2's +1,638, so I6 is less fragile, but neither is robust to losing its best fortnight.

### 14g. Why width stops paying past ~100 names

Gross- and concurrency-caps never bind (0 skipped trades, peak notional 0.32–0.69× capital), yet PIT-150 still calibrates down to 0.60% risk against PIT-100's 1.10%.
The binding risk is **correlated overnight beta**: 150 simultaneous long overnight holds in Indian equities gap together, so past ~100 names you add exposure without adding diversification.
This is the ceiling on the width lever, and it is economic rather than mechanical.

### 14h. Refuted along the way (do not re-test)

- **Longer horizons, re-tested on purpose.** §10 chose o1 over o3/o5 under a 3bp cost assumption now known to be wrong, so the optimal hold should in principle lengthen once costs are real. It does not. Median hold rises 1d → 7d (7×) while mean gross rises only 33 → 63 bps (1.9×) — sublinear, so there is no extra gross to amortise the fixed cost against. At PIT-50, o2/o3/o5 all post negative or ~zero IS t-stats; o5 is the textbook overfit signature (IS t up to 3.66, OOS t as low as −0.15).
- **rr 2.5 instead of 1.5.** Beats rr1.5 in all 8 IS/OOS × universe × cost comparisons, but by only ~1 bps, and at portfolio level it buys +1.5pp of return for +2.1pp of drawdown (OOS 41.3% / −7.7% vs 39.8% / −5.6%). Not adopted — not worth a new parameter.
- **Conviction-tiered risk** (size C3-present trades up instead of dropping the rest). The +53.1 vs +8.3 bps gap between C3-present and C3-absent buckets is an **OOS-only** fact; in-sample the same split is +34.7 vs +28.6, a 1.21× ratio. Weights must be set on IS, so there is nothing to tilt. This is the idea the whole section started from, and it died on the first check.
- **Daily best-first allocation** ranked by displacement (brk/ATR), ADX, or C3 presence. Helps OOS (+99.9% → +119.7%) and does nothing IS — the signature of noise.
- **Concentration caps**: per-symbol rolling-window cap, max-concurrent positions, tighter per-symbol cap. All within noise; the caps never bind (see §14g).
- **A price floor** (skip trades under ₹50 / ₹100) as a tick-size guard. It deletes good trades in perfectly liquid sub-₹100 PSUs (BEL, PFC, IOC, TATASTEEL, SAIL, PNB) to catch a handful of genuine sub-₹25 traps. The right instrument is a half-tick floor inside the slippage model, which `i6_costs.py` applies.
- **The mirrored SHORT side, and a long+short book — REFUTED, decisively.**
  Tested because house rule 5 keeps both sides in scope and 2022 is the one year
  with a real H1 decline, so a short leg was the natural candidate to rescue the
  weak year. It is a pure mirror of the long arm (bearish CHoCH, stop at the
  opposite swing high, every other field identical; no borrow cost applies on the
  futures route). Same PIT-150 universe and futures costing as the long leg.
  **It loses every single year, 2022 included:** IS n=953 **−36.4 bps t −6.64**,
  OOS n=389 **−21.9 t −2.42**; per-year 2022 −34.4 · 2023 −31.5 · 2024 −44.1 ·
  2025 −13.7 · 2026 −40.4; and it loses in every regime bar a meaningless OOS-BULL
  sliver (n=59, t 0.50). Pooling it with the long leg into one book is actively
  destructive: OOS return collapses +36.1% → +4.6%, OOS t 4.82 → 1.03, 2022 goes
  from flat to a booked −3.80% loss, **and 2024 flips from the strategy's
  second-best year (+26.7%) to −0.17%** because the short leg's worst IS year was
  2024. Drop-top-10 on the combined book is −4.3 (t −0.93).
  Lesson #4 survives its seventh test. Do not re-test the short side on this
  family. (Side benefit: adding `--dir` exposed a latent bug in `i6_bt.py` — the
  metadata join keyed events on `I2["dir"]`, so any non-long arm's `vr`/`brk_atr`
  would have come back `None`. Fixed; the long-side self-check is unchanged.)
- **all-210**: dies under the measured schedule (OOS +13.7, t 2.89, drop-top-10 +6.2). House rule 4 is vindicated rather than broken — its target was the untradeable tail, not ranks 51–150.

### 14i. Beta control — it is selection alpha, but the entry timing is only marginal

I6 is long-only overnight, and this repo has twice found overnight-continuation
edges (§2, §5e), so the obvious null is "I6 just harvests overnight drift".
Tested with `backtest/i6_beta_control.py`: buy at the day's last complete 15m
bar's close (15:15), exit at the next session's 09:15 open, same PIT-top-100
universe, same futures costs and tiered slippage.

| arm | n | net bps | t |
|---|---|---|---|
| NAIVE-ALL — every top-100 name, every night | 109,063 | **−5.6** | −19.7 |
| NAIVE-RANDOM-DAY — same names, random days (20 resamples, seed 42) | 1,656×20 | **−5.3** | −10.2 |
| NAIVE-MATCHED — same (symbol, date) pairs I6 fires on, naive 15:15 entry | 1,656 | **+8.9** | 3.73 |
| I6 itself | 1,656 | **+15.3** | 3.82 |

**There is no free overnight beta to harvest here.** Net of realistic futures
costs, blanket overnight on this universe LOSES 5.6 bps a night, and buying the
same names on random days loses just as much. So I6's edge is not drift.

But the decomposition is uncomfortable: on the specific (symbol, date) pairs I6
selects, even a dumb 15:15 close entry earns +8.9 bps at t 3.73 — roughly 58%
of I6's headline. The incremental value of the actual CHoCH intraday entry over
that naive same-day entry is **+4.5 bps IS (t 1.17, not significant)** and
**+10.8 bps OOS (t 1.91, marginal)**.

Read: **the load-bearing part of this signal is day-and-symbol selection, not
entry timing.** That reframes what §10–§12d were actually optimising — a long
run of work tuning entry mechanics (retest vs market vs OB-edge vs FVG,
displacement thresholds, IFVG windows) was tuning the component that carries
the smaller and less significant half of the edge. It also suggests a cheaper
execution variant worth testing in the paper phase: take the same signal but
fill at the 15:15 close, which is a far more liquid and forgiving fill than a
mid-session 15m open and would materially cut the slippage that §14b shows is
this family's binding constraint.

### 14j. Closing the house bar — N selected on IS, and the regime test

The first pass registered I6 at top-100 because that was the arm whose capital
curve I happened to look at, and the second pass switched to top-150 on IS t-stat
alone.
Neither was a complete selection rule, because **"positive in every year" is
partly an IN-SAMPLE criterion** — 2022, 2023 and 2024 are all inside IS, so it can
and should be used for selection rather than discovered afterwards on OOS.

Rule, fixed in advance: **among N whose every IS year is net-positive, take the
highest IS t-stat.** Sweeping N = 90…180: N = 140 and 150 are disqualified (2022
IS-negative), and among the rest IS t peaks at **N = 160 (IS t 4.04, 2022 +5.6…
+3.6 depending on N)**.

One OOS read at N=160: **OOS +17.6 bps, t 3.32, n=846, and all five calendar
years positive** — 2022 +3.6 · 2023 +26.3 · 2024 +15.5 · 2025 +12.3 · 2026 +29.9.

It is a plateau, not a spike — every N from 160 to 180 satisfies both gates:

| N | IS t | 2022 | OOS t | all 5 years +ve |
|---|---|---|---|---|
| 150 | 3.69 | −1.2 | 3.28 | no |
| 155 | 3.67 | −0.3 | 3.21 | no |
| **160** | **4.04** | **+3.6** | **3.32** | **YES** |
| 165 | 4.10 | +3.6 | 3.41 | YES |
| 170 | 4.06 | +4.1 | 3.26 | YES |
| 175 | 3.68 | +0.8 | 3.13 | YES |
| 180 | 3.70 | +2.7 | 3.00 | YES |

**Honest reading of 2022.** At N=160 it is +3.6 bps with t +0.50 — positive in
sign, but statistically indistinguishable from zero. The gate is met, and it is
met on a plateau rather than at a knife edge, but 2022 remains the weak year and
nobody should read +3.6 as a real 2022 edge.
Two things were tried first and refuted: **inverse-ATR volatility targeting**
(2022 gets *worse*, −1.2 → −3.6, and t degrades monotonically as the exponent
rises; 2022's entry ATR is not even elevated, 0.52% vs 2026's 0.53%), and the
rolling universe screen below.
2022's damage is concentrated in a few whipsaw months (Feb −42, Apr −43, May −25,
Dec −26, against Mar +98) — high dispersion, not high volatility.

**The regime test — a second, stronger robustness axis, and it also passes.**
`backtest/scripts/regime_analysis.py` classifies each day BULL/FLAT/BEAR off
NIFTY's 50d SMA and its 21d slope, and DATA-INVENTORY §10 calls OOS 2025–26 "the
honest regime test" (one long flat plus one sharp bear).
I6 (N=160) net bps by regime:

| split | BULL | FLAT | BEAR |
|---|---|---|---|
| IS | +14.9 (t 2.36, n=658) | +15.2 (t 2.96, n=1,130) | +53.3 (t 2.71, n=49) |
| OOS | +19.8 (t 1.80, n=115) | +16.1 (t 2.65, n=624) | +23.9 (t 1.27, n=107) |
| pooled | +15.6 (t 2.78) | +15.5 (t 3.93) | **+33.2 (t 2.30)** |

**All six IS/OOS × regime cells positive, and BEAR is the strongest regime.**
On five calendar samples this is more informative than the every-year test, and
it is the direct answer to the §3 swing-trap worry: this curve is not a long-beta
artefact, because it is at its best when beta is negative (2026: NIFTY −8.6%,
30% bear days, I6 +29.9 bps).

**⚠ The every-year gate is cost-schedule-dependent — the one caveat that matters.**
Under the evidence-based futures-corrected schedule (§14b, the base case, because
the strategy trades futures and the 1.44–1.93× depth ratio is measured) all five
years are positive. Under the deliberately pessimistic *cash*-derived schedule the
strategy stays clearly profitable and still beats I2 (OOS +11.2 bps t 2.11;
portfolio OOS +23.4% vs I2's +15.6%) but **2022 turns −3.0 and the every-year gate
fails.** So the gate is met on the correct cost model and lost on the stress model.
That is precisely why a measured real fill — not another backtest — is the gating
item before capital.

**A NIFTY beta hedge was tested and refuted.** The beta control's negative
NAIVE-ALL (−5.6 bps) looked like a drag worth hedging, but it is mostly
round-trip cost; hedging β×NIFTY over the hold degrades everything monotonically
in β (PIT-150 OOS t 3.28 → 2.65 → 1.81 at β 0 → 0.5 → 1.0) and makes 2022 worse,
not better. The market move over the hold is a winning component of this trade.

**A rolling trailing-window screen was tested and is NOT adopted.**
Prior-calendar-year ranking uses information up to 12 months stale, so a rolling
trailing window is in principle strictly more point-in-time-honest, and it should
also sidestep 2022's thin-history problem. Built as
`i6_costs.rolling_ranks(window_months, min_days, lag_months)` off a new monthly
table (`backtest/i6_liquidity.py` → `results/liquidity_by_month.json`), with a
1-month lag so month M never ranks on its own data (asserted in the self-check).

Grid at `min_days=100, lag 1`, futures costing:

| N | window | IS net / t | OOS net / t | 2022 |
|---|---|---|---|---|
| 100 | 6m | +21.1 / **4.39** | +14.9 / 2.01 | +5.3 |
| 100 | 12m | +14.0 / 3.08 | +17.8 / 2.48 | −0.3 |
| 150 | 6m | +20.9 / **4.96** | +15.9 / 2.79 | +0.5 |
| 150 | 12m | +15.4 / 3.78 | +17.9 / 3.15 | −3.2 |
| 150 | 24m | +14.7 / 3.60 | +17.0 / 3.07 | −4.1 |

IS t-stat would select **N=150, window 6m (IS t 4.96)** — and that cell is a
**trap, rejected on inspection.** A 6-month trailing window anchored in early
2022 has no history to rank on (the Q3-2021 stub above), so `min_days=100` makes
*all of Jan–Jun 2022 unrankable* and the universe is literally empty there. The
arm's superior IS t comes from silently deleting the worst half-year in the
sample, not from a better screen: trade count drops 511 → 313 in 2022 and every
survivor is H2. Its OOS t (2.79) is also *worse* than the prior-year screen's
3.28. **A selection rule that maximises IS t would have picked this; it is only
caught by asking what the arm actually did.** Recorded here as a warning: with
~60 arms read against OOS in this section, IS-maximisation is not by itself a
safe rule.

Like-for-like on the trades both screens can price (H2-2022 only), rolling buys
about **+1 bp** — real but small (N=150: −0.71 → +0.48; N=100: +4.44 → +5.27).
At window 12m, which *can* price Apr–Jun 2022, that partial H1 slice is −12.4 bps
at N=150 under a live non-empty universe.
**Conclusion: 2022 is genuinely a weak year for this edge, not a screen artefact,
and the extra machinery buys ~1 bp. I6 keeps the simpler prior-calendar-year
screen.** `rolling_ranks()` and the monthly table stay in the repo as the honest
tool for anyone who needs a mid-year universe decision.

**Multiple-testing honesty — read this before trusting the headline.**
Counting this section, roughly 70 arms across §12b–§14 have now been read against
OOS, and I looked at OOS for N=100 and N=150 earlier in this session before
arriving at the N=160 rule. That is a real residual selection risk and it is not
fully removable after the fact. What guards it: the final rule
(*max IS t subject to every IS year positive*) uses **no OOS information**; it
lands on a **plateau** — every N from 160 to 180 clears both the t≥3 and
every-year gates, so the result does not hinge on the exact cut; equal-notional
sizing has **no free parameter**; the PIT session floor is insensitive from 20 to
60; and every alternative in §14h/§14j was rejected **on IS**, including one
(rolling/6-month) whose IS t was the highest of the entire project.
The regime test in this section is deliberately a *second, independent* robustness
axis rather than another slice of the same one.
The correct next evidence is forward, not another arm.

### 14k. What this means for I1–I5 — now measured, not just flagged

The two corrections are measurement fixes, not strategy changes, so they apply to
everything already in the registry. §14l re-ran I1/I2/I4/I5 on one honest basis
(full tables in `docs/STRATEGY-REGISTRY.md`, "Cross-strategy comparison"). Results:

| strategy | published OOS net / t | honest OOS net / t | verdict change |
|---|---|---|---|
| I1 RSI-F4 | +50.5 / 1.59 | **+20.9 / 0.58** | edge essentially gone; 2026 turns −16.1 |
| I2 CHoCH | +32.6 / 3.34 | +21.1 / 2.14 | survives, weaker |
| I4 I2+IFVG | +53.1 / 3.61 | +32.7 / 2.11 | **loses "all 5 years positive"** (2024 −0.3) |
| I5 3-condition | +53.5 / 2.90 | +24.8 / 1.38 | **loses "all 5 years positive"** (2024 −13.3); t < 2 |

I1 is hit hardest and the cause is specifically the universe, not the costs: 53 of
its 242 trades sit on names that were not actually top-50 by liquidity at the time
(they only rank there in the full-period list). Charging PIT costs alone takes OOS
+51.0 → +45.2; applying the PIT *membership* takes it to +20.9. Its limit-order
entry arguably should not pay full market-impact slippage — the bound with the
entry leg left un-reslipped is +23.2 (t 0.64), still insignificant, still
2026-negative. So the slippage-model choice does not rescue it.

**I4 and I5 lose the every-year claim their registry entries make.** Both fail on
2024 at their native liquid-50 width. Both recover it at PIT-160, which is the
§14c finding again: the filters were never what made those arms robust — the
narrow universe was what made them fragile.

I3 is excluded from this comparison rather than estimated: single instrument, no
cross-section to rank, and an option-premium fill has nothing to do with the
equity participation schedule. Details in the registry note.

Equal-notional sizing (§14d) is free and applies to all of them.

### 14l. The comparison table itself

Lives in `docs/STRATEGY-REGISTRY.md` under "Cross-strategy comparison, all on ONE
honest basis", because that is where someone choosing what to paper-trade will
look. Scripts `backtest/i6_compare.py` and `backtest/i6_compare_i1i3.py`; data
`results/i6_compare_i2i4i5.json`, `results/i6_compare_i1i3.json`.

One methodological result from building it, worth keeping: **the legacy
"₹50L @ 2% risk per trade" convention does not transfer to a wide book.** At
PIT-160 it produces −15% to −20% drawdowns and 1.9–6.0× peak notional, and on the
full period I6 at 2% risk compounds to +932% at 10.4× peak notional — unfundable,
and the same fiction §12e flagged for all-210 compounding. The convention was
implicitly calibrated for ~50-symbol books where signal scarcity caps concurrency.
Any future wide-universe work must be sized by drawdown, not by a fixed risk-%.

---

## 15. Exit-mechanism audit across I1–I6 (2026-08-20) — the repo's winners exit on the CLOCK, which is not how the owner trades

Origin: owner asked how many SL and TP exits each registered strategy actually
takes, and stated a personal constraint — **he trades target-level / stop-loss /
trailing-stop exits, not time-based exits.**
That constraint had never been checked against the strategies. It turns out to be
the largest structural mismatch in the repo.

Method: read the `reason` field off each committed trade dump. I1 records no
`reason`, so it was reconstructed by mirroring `mr_rsi2_final_bt.run_arm`'s exit
branch order, and **verified by asserting the trade count (242) and total P&L
(₹199,014) reproduce the unmodified engine exactly** — the attribution is only
trustworthy because that assertion passes.

### Exit counts

| strategy | n | TP | SL | time / EOD |
|---|---|---|---|---|
| **I6** (PIT-160) | 2,732 | 42 (1.5%) | 59 (2.2%) | **2,631 (96.3%)** |
| I2 (all-210) | 3,551 | 60 (1.7%) | 79 (2.2%) | **3,412 (96.1%)** |
| I4 (all-210) | 1,731 | 42 (2.4%) | 57 (3.3%) | **1,632 (94.3%)** |
| I5 (all-210) | 1,100 | 28 (2.5%) | 28 (2.5%) | **1,044 (94.9%)** |
| I1 (RSI-F4) | 242 | **182 (75.2%)** | 31 (12.8%) | 29 (12.0%) |
| I3 (ITM options) | 320 | 11 (3.4%) | **107 (33.4%)** | 202 (63.1%) |

### Share of total net P&L by exit type

| strategy | TP | SL | time / EOD |
|---|---|---|---|
| I6 | +37.3% | −38.9% | **+101.5%** |
| I2 | +28.2% | −25.0% | **+96.8%** |
| I4 | +35.3% | −30.3% | **+95.0%** |
| I5 | +31.0% | −21.2% | **+90.2%** |
| I1 | **+198.2%** | −85.1% | −13.1% |
| I3 | +133.9% | −422.3% | **+388.4%** |

I1/I3 are ₹-per-trade, not bps — read the percentages across a row, not the rupee
magnitudes across strategies.

### Findings

1. **For the entire SMC family — I2, I4, I5 and I6 — the bracket is decorative.**
   94–96% of exits are the next-day open, and the TP and SL legs very nearly cancel
   (I6: +37.3% vs −38.9%). **Effectively 100% of the net comes from the time exit.**
   §10 noted this for I2 ("bracket nearly decorative"); it holds for every
   descendant including the registered I6. For I6 the stop does not even earn its
   keep as a sizing input, because I6 sizes equal-notional.
2. **I1 is the only strategy shaped the way the owner trades** — 75% TP exits, the
   target leg carrying ~198% of net against an −85% stop drag. But note the OOS
   drift: TP hit-rate falls 78.4% → 67.6% and time exits double 9.4% → 18.3%; the
   bounce arrives less reliably out-of-sample. Consistent with I1's honest OOS
   t of 0.58 (§14k).
3. **I3 is structurally fragile:** a third of trades hit the −25% premium stop and
   those cost 4.2× the total net; it survives only because the EOD leg carries
   +388%. Any decay in that leg wipes it out.

### ⚠ Style mismatch, and the trailing-stop record

The owner's exit style is TL / SL / trailing-SL. The repo's evidence runs against
it twice, independently, and both results predate this audit:

- **§8b (I1 family, daily mean-reversion):** "Chandelier trails + breakeven ladders
  REFUTED — realized RR stuck 0.86–1.3; winners trail out before wide stops pay;
  **do not re-test**."
- **§11 (I3 family, ITM options):** "all trailing-stop exits churn to death (echoes
  §8b); **profit lives ONLY in EOD-hold exits, not TP hits**."

Two unrelated families, same verdict, and the best strategies in the repo take
~all of their edge from a clock exit.

**Honest implication: bolting a TL/SL/trailing-SL exit onto I6 is not a cosmetic
change — it removes the mechanism that produces 100% of its P&L.** Any such variant
must be validated from scratch (IS-only selection, one OOS read) and treated as a
NEW strategy, not a re-parameterisation of I6. It is legitimate to test — a
trailing stop has never been tried on the SMC/CHoCH family specifically, only on
§8b's mean-reversion and §11's options — but the prior is poor and the burden of
proof sits with the variant.

**Free simplification worth one test:** because I6's bracket is decorative, the
reverse direction is free to check — delete the 1.5R target and swing stop entirely
and hold unconditionally to the next open. If P&L is unchanged, the live
implementation loses its intrabar-monitoring requirement.

---

## 16. I7 - SMC CHoCH signal ported to Binance USDⓈ-M perps (2026-08-20) - DEAD, an IS edge that survived every robustness attack and still died OOS

Origin (`prompts/I7-plan.md`): test whether I2's SMC CHoCH long signal - the
best-OOS-t-stat family in this repo on NSE stock futures (section 10) -
transfers to Binance USDⓈ-M perpetual futures.
Two-sided as specified (long AND short, no NSE-style long-only assumption),
IS 2022-24 / OOS 2025-26 convention held throughout.

**VERDICT: DEAD.**
An in-sample edge that survived five separate categories of adversarial
statistical attack did not survive the single OOS read.
The methodological lesson (16j) matters more than the strategy did.

Files: `backtest/i7_core.py`, `i7_bt.py` (first port), `i7_signal_study.py`
(bracket-free information study, plus this session's opt-in OOS diagnostic
flag), `i7_robustness.py` (adversarial attack), `i7_v2_bt.py` (locked
tradeable portfolio), `crypto_funding.py` + `scripts/fetch_binance_funding.py`
(real funding-rate history).
Results: `backtest/results/i7_{real,null_random,null_flip}.json` (first
port), `i7_signal_study_full.json` (270-cell IS sweep),
`i7_signal_study_oos_headline.json` (this session's OOS diagnostic, 16h),
`i7_robustness.json` (5-section attack),
`i7_v2_{is,oos}_{real,null_random,null_flip}.json` (locked portfolio, both
splits).

### 16a. Universe and data - reusable regardless of verdict

The mandate called for expanding the crypto universe beyond the 4 symbols
harvested for the earlier IC-breakout study (section 13).
It now stands at 51 Binance USDⓈ-M perpetual symbols, 1-minute klines
2022-01-01 to 2026-08-18 (`backtest/data/crypto_1m/`, `docs/DATA-INVENTORY.md`
section 14).
Real funding-rate history for the same 51 symbols was also harvested
(`backtest/data/crypto_funding/`, `docs/DATA-INVENTORY.md` section 14b) and
is loaded via `crypto_funding.funding_bps()`, not a flat approximation.
Both stores are reusable for any future crypto work regardless of this
verdict.

### 16b. First port failed (`i7_bt.py` / `i7_real.json`)

Direct port of I2's mechanics: 15m bars, structure size 25, break-bar volume
>= 1.5x SMA20, ADX(14) >= 20, market entry at next 15m open, stop at
opposite swing pivot, target 1.5R, else a 24h clock exit (crypto has no
"next session open" to exit into).
11 symbols, 5bp taker + 3bp slip + 1bp/8h flat funding.

- IS: n=3962, gross -6.32bps, net **-16.1bps/trade**, PF 0.885, t **-3.01**.
- OOS: n=1811, gross -11.0bps, net **-20.76bps/trade**, PF 0.84, t **-2.91**.
- OOS null_random: net -5.06bps - beats the real signal (less negative).
- Gross is negative in both splits: not a cost problem, the signal itself
  carries no edge in this shape.

### 16c. Root cause: a units bug worth recording prominently

Structure size 25 means "wait for 25 confirmed pivot bars."
On NSE 15m bars that spans roughly one trading session (25 x 15min inside a
~6.25h session).
On 24/7 crypto 15m bars, 25 bars is also 6.25 wall-clock hours, but crypto
never closes, so the same bar count means something completely different: a
signal that on NSE encodes "structure that held for a full session" encodes
on crypto only "structure that held through one European lunch break."
A bracket-free forward-return study (`i7_signal_study.py`: no stop, no
target, no clock - just `dir * fwd_return` at horizons 1h-168h) shows this
config carries no reliable information at any horizon: across all
tag/filter combinations at tf=15/size=25, the demeaned edge stays within
-4.8 to +11.2bps with |t| < 2.4 in every one of 36 (tag x filter x horizon)
cells, sign flipping inconsistently across horizons.
The bracket-and-clock arithmetic in 16b (19% TP / 30% SL / 51% time, close
to a coin flip before costs) was masking this, not causing it.

### 16d. A real IS edge appeared at approximately 4-day structure lookback

Widening the structure-size parameter to where the bar count times the
timeframe reflects a comparable multi-day lookback on both venues surfaced a
real edge, independently at two different (tf, size) pairs: 60m bars x size
96 (60min x 96 = 4.00 days) and 240m bars x size 25 (240min x 25 = 4.17
days).

Headline cell (tf=60m, size=96, tag=both [CHoCH+BOS], filter=vr_adx
[break-bar volume >= 1.5x SMA20 AND ADX14 >= 20], IS 2022-01-01 to
2024-12-31, demeaned = signed forward return minus the equal-weight
51-symbol universe return over the identical wall-clock window):

| H | n | demeaned bps | t | frac symbols +ve |
|---|---|---|---|---|
| 4h | 2678 | +15.50 | 3.83 | 0.686 |
| 12h | 2677 | +21.78 | 3.72 | 0.745 |
| 24h | 2677 | +27.67 | 3.48 | 0.706 |
| 48h | 2677 | +38.37 | 3.66 | 0.765 |
| 72h | 2678 | +45.10 | 3.31 | 0.667 |

Monotone rising with horizon, 51 symbols, 0.667-0.765 of them individually
positive at each horizon.
The independent tf=240/size=25 cell confirms the same rising shape at
weaker significance: +11.87bps (t 2.37) at H=4 rising to +40.05bps (t 2.11)
at H=72.
Pooled random-entry control across the whole 270-cell sweep: mean +0.145bps,
t 0.303 - indistinguishable from zero, confirming the demeaning machinery
itself introduces no spurious edge.

### 16e. It survived a serious adversarial attack (`i7_robustness.py`)

Five independent attack categories, all run on the headline cell:

1. **Overlapping-window corrections.** HAC/Newey-West, block bootstrap,
   non-overlapping thinning, day-clustering and symbol-clustering standard
   errors all keep |t| > 3 at H=4-48. H=72 fails only the strictest
   correction (symbol-clustering: t 2.945, just under 3; every other
   correction at H=72 still clears 3).
2. **Survivorship add-back.** Re-including LUNAUSDT and ANCUSDT (both
   delisted, 6 extra events each) mildly HELPED at H=4/12/24/48 (t rises to
   3.88/3.88/3.54/3.67); at H=72 it mildly hurt (t 3.18 vs naive 3.30) - the
   11 extra H=72 events average -143bps, a small negative drag, not a
   reversal.
3. **Concentration.** No single symbol exceeds 15% of the total edge at
   H=4-48 (max 10.6/11.3/14.9/14.7%); at H=72 GALAUSDT alone reaches 20.4% -
   flagged as the weakest horizon along with its failed symbol-cluster
   correction above. Every one of 12 calendar quarters (2022Q1-2024Q4) is
   individually positive at every horizon. Dropping all of 2022, or just Q4
   2022 (the FTX quarter), RAISES the edge rather than lowering it (H=72:
   44.98 naive -> 49.77 ex-2022 -> 48.47 ex-Q4'22) - the edge is not an
   FTX-collapse artifact.
4. **The one genuine IS weakness:** the top 5% of events by magnitude carry
   97-120% of the total edge across horizons (97.4/119.5/120.0/101.2/106.6%
   at H=4/12/24/48/72) - a fat-tail statistic, a handful of large moves
   driving the mean, not a steady small edge on every trade.
5. **Independent recomputation and multiple-testing correction.** An
   independently recomputed demeaning matched the study's own numbers to
   0.0bps (H=24 spot check, max and mean abs diff both 0.0). Across the full
   270-cell sweep, 25 cells exceed |t|>3 against an expected 0.73 under
   independence (0.027 using an effective-N of 10 correlated tests); the
   headline cell's p-value (0.00049) survives Benjamini-Hochberg FDR at
   q=0.05, ranking 11th of 270 tested cells.

### 16f. The IS tradeable portfolio looked excellent - but was mostly beta, not selection

`i7_v2_bt.py` locked the headline config BEFORE touching OOS: 60m bars,
structure size 96, tag=both, filter=vr_adx, pure 48h time exit, no stop, no
target (mirrors I2's own ~96% clock-exit reality, section 15), real funding
cost, taker 5bp + slip 3bp, gross-exposure cap 3x, $1M book / $100k notional
per trade.

- IS trade stream: n=2678, gross +115.52bps, net **+102.49bps/trade**, t
  **6.48**, PF 1.443, 43/51 symbols individually positive.
- null_random: net -14.96bps (t -1.0). null_flip (direction reversed): net
  **-134.41bps** (t -8.50) - a near-mirror of real, the signature of a
  genuinely directional signal, not a bracket artifact.
- Slippage sensitivity, IS only (no second OOS look): at 5bp/side vs the
  locked 3bp, net falls only to +98.50bps (t 6.22) - the edge is robust to
  cost, which rules out friction as a candidate failure mode before OOS is
  even read.
- Unhedged $1M book: **+292.71% over 2.99 years, CAGR 58.0%, Sharpe 1.525,
  maxDD -14.53%.**
- **But this was substantially crypto beta, not stock-selection alpha.** The
  book's net exposure swings widely (p5 -1.40x to p95 +0.90x of capital)
  around a near-zero mean (-0.048x) - not a persistent long bias but a large
  time-varying one. Stripping it with an hourly-rebalanced BTC hedge that
  fully neutralizes exposure collapses the book: Sharpe 1.525 -> 0.554, maxDD
  -14.53% -> -55.93%, and the hedge leg's OWN P&L is -$1,401,340 against the
  $1M book - real BTC-correlated gains that vanish once market exposure is
  removed. The hedge also cost $829,920 in turnover (a near-full second
  round-trip on every position, from rebalancing hourly against a swinging
  exposure). The gap between the demeaned signal-information reading
  (headline IS 48h: +38.4bps) and the unhedged book's realized net
  (+102.5bps/trade) is mostly this beta, not selection skill the demeaning
  credits it with.
- **The long/short split confirms this.** IS long: n=1199, net +76.44bps. IS
  short: n=1479, net +123.61bps - the short side carried the larger share of
  the IS edge, and IS's best year (2022, +153.0bps combined) was crypto's
  broad 2022 bear market. This is consistent with the edge being partly a
  bear-market short-side effect rather than pure structure-break selection -
  and per hard rule 5, every short-side variant tested elsewhere in this repo
  has lost OOS (4-cond SELL, PE options, short ST flips, mirrored SMC CHoCH
  short in section 14h). I7's short side is now another data point for that
  pattern, not an exception to it.

### 16g. OOS killed it - the single pre-registered read

- OOS trade stream: n=1626, gross **-13.5bps**, net **-25.29bps/trade**, t
  **-1.35**, PF 0.908, 23/50 symbols positive (50 not 51: MATICUSDT's
  contract stops trading before 2025, renamed to POLUSDT, already present
  separately in the universe - `docs/DATA-INVENTORY.md` section 14b flags
  the same MATIC/POL transition for funding data).
- null_random: net -12.05bps (t -0.74). null_flip: net -6.75bps (t -0.36).
  **Both nulls beat the real signal OOS** - a random entry or a reversed
  signal lost less money than actually following the CHoCH break.
- Per year: 2025 -22.81bps, 2026 -29.26bps - negative through the whole
  holdout, not a one-bad-quarter blip.
- OOS long: n=671, net +0.85bps (flat). OOS short: n=955, net **-43.66bps**.
  The short side, which had carried the larger share of the IS edge, is what
  died - consistent with 16f's reading that the 2022 bear-market short
  effect did not recur.
- Unhedged $1M book OOS: **-20.57% over 1.63 years, CAGR -13.2%, Sharpe
  -0.009, maxDD -48.1%.** Hedged is worse, not better: -27.10%, CAGR -17.7%,
  maxDD -57.7% (hedge P&L +$432,006 against $497,280 of turnover cost - the
  hedge itself is now a net cost, not a rescue).
- Gross OOS is negative (-13.5bps): this is not a cost or friction problem,
  the signal itself lost money before a single fee was applied.

### 16h. This session's diagnostic: did the SIGNAL decay, or did the BOOK fail to harvest it?

`i7_signal_study.py`'s own declared primary metric is the cross-sectionally
demeaned edge, never previously read OOS.
`i7_v2_bt.py`'s tradeable book instead measures raw outright P&L, which is
what failed in 16g.
To tell these apart, this session added an opt-in `--split oos` flag to
`i7_signal_study.py` (repoints IS_START/OOS_START at 2025-01-01/2027-01-01,
no other change - the IS default sweep behind every number in 16d/16e is
untouched) and a `--headline` flag restricting the grid to the single
headline cell, then ran it ONCE on OOS, 2025-01-01 to 2026-12-31, tf=60m /
size=96 / tag=both / filter=vr_adx
(`backtest/results/i7_signal_study_oos_headline.json`):

| H | n | demeaned bps | t | frac symbols +ve |
|---|---|---|---|---|
| 4h | 1633 | +6.54 | 1.34 | 0.56 |
| 12h | 1633 | +11.37 | 1.51 | 0.62 |
| 24h | 1630 | +17.39 | 1.70 | 0.60 |
| 48h | 1626 | +20.59 | 1.59 | 0.58 |
| 72h | 1624 | +22.24 | 1.25 | 0.58 |

The matched random-entry control on the same OOS window and grid stays flat
(n=12793, mean +0.328bps, t 0.113) - the demeaning machinery is still clean
OOS, so the reading above is real.

**Reading: neither failure mode cleanly, and the honest answer is closer to
signal decay than to a harvesting failure.** The demeaned edge did not flip
sign or vanish to noise - it stayed positive at every horizon and kept the
same monotone-rising shape as IS. But it roughly halved in magnitude at
every horizon (IS 15.5/21.8/27.7/38.4/45.1bps -> OOS 6.5/11.4/17.4/20.6/
22.2bps) and lost essentially all statistical significance (IS t 3.3-3.8 at
every horizon -> OOS t 1.2-1.7, never above 1.7, nowhere near the |t|>3 bar
16e's robustness checks were held to). Zero cells at the headline config
clear even the loose 16bps + |t|>3 + 60%-positive screening bar OOS. This
reads as an edge that decayed by roughly half in size and lost its
statistical footing entirely - not one that vanished to exactly zero, and
not one where a full-strength signal was present but the book design
(direction-taking, cost-bearing, unhedged) simply failed to capture it: the
book's own gross OOS return was negative (16g), which a demeaned edge that
merely weakened but stayed real should not by itself produce. The beta
effect in 16f is the more direct explanation for why gross went negative
even though the market-neutral signal itself only weakened rather than
disappearing.
**Per the pre-registration, this diagnostic does not upgrade the verdict.**
The tradeable book is what decides, and it failed OOS regardless of how the
underlying signal-information metric reads.

**And no other book construction rescues it either - this is worth stating
because it closes the question rather than leaving it open.**
The obvious objection to 16g is that the book was unhedged and therefore
beta-contaminated, so a properly market-neutral construction might still
harvest the residual demeaned alpha in the table above.
That objection can be settled arithmetically from numbers already in hand,
without a second OOS look at a new backtest.
Grant the most generous possible case: a perfectly beta-neutral book (so the
demeaned figure IS the realised edge, beta fully stripped) that pays ZERO
hedging cost (physically impossible - 16f measured the real hedge at
$829,920 IS / $497,280 OOS in turnover alone).
Each position still pays its own 16bps round trip (5bp taker + 3bp slip per
side).
Subtracting that from the OOS demeaned edge, and propagating the same
standard error:

| H | OOS demeaned | t | s.e. | net of 16bps | t of net |
|---|---|---|---|---|---|
| 4h | +6.54 | 1.34 | 4.89 | **-9.46** | -1.94 |
| 12h | +11.37 | 1.51 | 7.52 | **-4.63** | -0.62 |
| 24h | +17.39 | 1.70 | 10.22 | **+1.39** | 0.14 |
| 48h | +20.59 | 1.59 | 12.92 | **+4.59** | 0.36 |
| 72h | +22.23 | 1.25 | 17.82 | **+6.23** | 0.35 |

The best cell in the best imaginable world nets +6.23bps at t=0.36, which is
statistically indistinguishable from zero, and the two shortest horizons are
outright negative before any hedging cost is charged at all.
The breakeven requirement is a 16bps demeaned edge; the largest OOS demeaned
edge observed at any horizon is 22.23bps.
There is no vehicle, hedge scheme, or sizing rule that turns this into a
profitable strategy, because the residual OOS alpha does not clear its own
friction with any statistical confidence.
The DEAD verdict is therefore construction-independent, not an artifact of
having picked the wrong book.

### 16i. Discipline and audit trail

OOS was read exactly once, with the locked config, per 16f's
pre-registration.
After that read, an off-by-one was found and fixed in the exposure/hedge
diagnostic bookkeeping only (two positions were double-counted at an exact
hour-boundary handoff, spuriously showing gross exposure exceeding the 3x
cap); both splits were re-run once to pick up the corrected exposure/hedge
fields.
That fix touched only exposure/hedge bookkeeping - the signal, the
accept/reject logic, and every trade-level number (n, bps, t-stat, PF) are
byte-identical before and after.
No parameter was retuned after OOS was seen.
Self-checks (`i7_v2_bt.py --self-check`, plus a direct check of both trade
dumps run this session): 0 lookahead violations across all 2678 IS + 1626
OOS trades; exit lands exactly on entry+48h for 99.96% of IS trades and
100% of OOS trades, and never after the target; funding hand-check
reconciles to 1e-6; daily book P&L reconciles with per-trade attribution via
two independent code paths to 1e-6; gross exposure never exceeds the 3x cap.

### 16j. The methodological lesson

IS robustness testing, however thorough, did not predict OOS survival.
The headline cell survived HAC/Newey-West correction, block bootstrap, day-
and symbol-clustering, thinning to non-overlapping windows, survivorship
add-back, a 12-quarter jackknife, dropping the FTX quarter, an independent
recomputation, and Benjamini-Hochberg FDR at q=0.05 across 270 tested cells.
It still lost money net OOS, with both null controls beating it.
**Robustness testing can kill a bad idea - a fragile, one-symbol,
one-quarter, or multiple-testing artifact would not have survived all five
attacks in 16e - but it cannot confirm a good one.** Only the holdout
decides.
This is the same shape as section 5b (Supertrend flip-to-flip: alive
2022-25, flat/dead in 2026) and section 2 (overnight continuation: real,
decaying 23bps -> 9bps).
The honest reading of I7 is a regime-specific 2022-24 effect - concentrated
in the short side, in a period that was crypto's broad bear market (16f) -
that decayed once that regime ended, surviving in weakened, sub-significant
form in the demeaned signal-information metric (16h) but not in a form the
tradeable book could turn into money.

**VERDICT: DEAD.** Never earned capital, holds no candidate or paper-log
status. Exit mix: **100% time exit** - the locked `i7_v2_bt.py` config has
no stop and no target, a pure 48h clock, the same mechanism as the rest of
the SMC family - the owner trades TP/SL/trailing-SL, so this is a further
data point against, not for, that trading style (section 15).

### Do not re-test

- **15m bars / structure-size-25 crypto CHoCH port** (16b/16c) - a units
  bug, not a parameter to re-tune: 25 pivot-confirmation bars means a full
  NSE session on 15m NSE bars but only 6.25 wall-clock hours on 24/7 crypto
  bars, and the bracket-free study shows it carries no information at any
  horizon from 1h to 168h.
- **The 1.5R fixed bracket on crypto perps** - refuted twice now,
  independently: here (16b, close to a coin-flip payoff structure masking
  whatever the CHoCH event carried) and in section 13 (inside-candle
  breakout, same bracket shape, real-vs-random-entry indistinguishable).
- **Hourly-rebalanced, fully-neutralizing BTC beta-hedging of a
  swinging-exposure perp book** (16f) - the turnover cost of continuously
  flattening a book whose net exposure ranges from -1.4x to +0.9x of capital
  ($829,920 IS / $497,280 OOS on a $1M book) exceeds whatever beta P&L it
  removes; it made the book worse (Sharpe down, maxDD roughly quadrupled) in
  both splits, not better.

---

## 17. I8 - cross-sectional funding-rate positioning (2026-08-20) - DEAD

Origin: I7's autopsy (section 16f) found the short side carried most of
the IS edge, then died OOS - motivating a search for a crypto positioning
signal that needs no directional price exposure at all.
The funding rate is a direct observable of leveraged positioning: short
the most-crowded-long perps, long the most-crowded-short perps, collect
funding on both legs mechanically, dollar-neutral by construction, so it
needs no hedge leg (which is what sank I7, section 16f).

**VERDICT: DEAD.**
The full-51-symbol result is positive in both splits, but on the liquid,
tradeable subset the strategy is negative in-sample and only positive
out-of-sample - a sign flip across splits that hard rule 4 exists to
catch, not an edge.

Files: `backtest/i8_funding_bt.py`.
Results: `backtest/results/i8_funding_{sweep_is,is,oos}.json`,
`i8_oos_cost{8,12,20}.json`, `i8_{is,oos}_liq{25,35}.json`.

### 17a. Design

51 Binance USDⓈ-M perps.
Signal = trailing mean funding rate over the last L settlements strictly
before the rebalance.
Rank all 51 symbols, short the top N (highest funding, most crowded
long), long the bottom N (lowest funding, most crowded short), equal
notional, gross 1x, rebalance every R hours.
No stops, no targets - a pure periodic rebalance.
Costs 8bps per unit of one-way turnover (5bp taker + 3bp slip), charged
only on turnover, not on static notional.
Real historical funding via `crypto_funding.py`, not a flat
approximation.

**Exit mix: 100% time-based.**
Positions roll forward on a fixed rebalance clock (every R=72h in the
locked cell) with no price-based exit at all - the position is simply
re-ranked and resized every 72h.

### 17b. IS 45-cell sweep locked the widest, slowest cell

Swept L in {1, 3, 9, 21, 63}, N in {3, 5, 10}, R in {8, 24, 72} = 45
cells, IS only, before any OOS look.
Sharpe rose monotonically in both dimensions: by L the medians were
-0.325, -0.393, 0.129, 0.487, 0.569; by N the medians were -0.058, 0.299,
0.504.
Longer averaging and wider books won, which is the robust direction (more
averaging, more diversification) rather than the overfit direction (short
lookback, narrow book).
Locked before any OOS look: **L=63, N=10, R=72h**.

### 17c. IS and OOS, full 51-symbol universe

IS (2022-01-01 to 2024-12-31): real Sharpe 1.295, CAGR +24.27%, maxDD
-24.78%, t 2.22.
Decomposition: price leg +14.01bps, funding leg +7.83bps, cost 2.65bps,
turnover 0.331 per period.
null_random Sharpe -0.892 (CAGR -13.45%, cost 12.45bps - the higher
turnover of random rebalancing pays away more in friction).
null_flip Sharpe -1.651 (CAGR -27.02%), an exact mirror on both legs
(price -14.01, funding -7.83).
Per year: 2022 +15.74%, 2023 +27.93%, 2024 +27.95%.

OOS (2025-01-01 to 2026-08-18, read once): real Sharpe 2.145, CAGR
+42.02%, maxDD -10.86%, t 2.73.
Decomposition: price +25.17bps, funding +8.35bps, cost 3.49bps.
null_random Sharpe -1.316, null_flip Sharpe -2.637 (again an exact
mirror, price -25.17 / funding -8.35).
Per year: 2025 +47.74%, 2026 +19.75%.

### 17d. Cost robustness, OOS

At 12bps/side: Sharpe 2.021, CAGR 39.05%, t 2.58.
At 20bps/side: Sharpe 1.774, CAGR 33.28%, t 2.26.
The full-51 result is robust to cost because turnover is low (0.436 per
period OOS) - this is not what kills it.

### 17e. THE KILL - fails hard rule 4 on the liquid universe

Restricting to the most liquid subset by median USD volume, config
otherwise untouched:

- **liquid-25**: IS Sharpe **-0.233**, CAGR **-5.62%**, t -0.35, price leg
  **-6.16bps**, funding +4.75bps.
  OOS Sharpe 1.085, CAGR +12.55%, t 1.38, price +10.34bps, funding
  +2.59bps.
- **liquid-35**: IS Sharpe **0.054**, CAGR **-0.62%**, t 0.09, price leg
  **-2.70bps**, funding +5.68bps.
  OOS Sharpe 1.318, CAGR +18.96%, t 1.68, price +14.32bps, funding
  +3.85bps.

IS per-year, liquid-25: 2022 -6.8%, 2023 +4.28%, 2024 -9.36%.
IS per-year, liquid-35: 2022 -15.39%, 2023 +1.36%, 2024 +14.52%.

**On the tradeable universe the strategy is negative in-sample and
positive out-of-sample.**
A sign flip across splits is noise, not an edge.
The +42% full-51 OOS headline lives entirely in the illiquid tail, which
is exactly the failure mode hard rule 4 exists to catch - full-universe
crypto results inflate edges via names too thin to get real size in.

### 17f. What is real, and the link to section 18

The funding-carry leg alone was positive in all 6 cuts tested (IS and
OOS, three universe widths): +7.83 / +4.75 / +5.68bps IS and +8.35 /
+2.59 / +3.85bps OOS.
The price leg is what flips sign across universe width and split.
That observation motivated section 18: delete the price leg entirely and
hold only the carry.

### Do not re-test

- **Cross-sectional funding-rate ranking with directional perp legs, on
  the liquid universe** (17e) - full-51 is positive in both splits
  (+24.27% IS, +42.02% OOS CAGR), but liquid-25/35 is negative IS and
  only weakly positive OOS (t 1.38/1.68).
  The headline number is an illiquid-tail artifact; do not re-run this
  shape expecting the full-universe number to survive a liquid-universe
  check.

---

## 18. I9 - cash-and-carry basis trade, long spot / short perp (2026-08-20) - DEAD for capital, mechanism validated

**Closing note added after the fee-sensitivity read: the capital ceiling is
structural, and breadth cannot lift it.**
The obvious objection to calling I9 dead is that N=10 concurrent pairs out of
49 symbols leaves most of the universe unused, so more slots should mean more
money.
That objection is wrong, and it can be settled from the OOS numbers already
read, with no second look.
The per-trade edge at maker fees is +5.81bps over an average 308h hold, so one
slot recycles 8766/308 = 28.5 times a year and earns 28.5 x 5.81bps = 1.65%
per year on the 2 gross units a pair consumes (spot notional plus perp
notional).
Adjusting to the capital actually posted - the spot leg fully funded at 1.0x
plus perp initial margin - gives 3.15% a year at 5% IM, 3.01% at 10% IM, and
2.76% at 20% IM.
Adding slots adds capital and return in the same proportion, so N cancels
out: the figure is a RATE, not a total, and breadth cannot raise a
percentage.
The ceiling is therefore about 3% a year on realistic capital, at maker fees,
with delta-neutral risk - below cash, and that is before any operational cost
of running spot and perp legs across 49 symbols.
Leverage is the only lever that moves it, and levering a carry trade to reach
an equity-like return reintroduces exactly the liquidation risk that made the
trade attractive for being riskless.
This closes I9 analytically rather than by assertion, in the same way 16h
closes I7.


Origin: section 17f's finding that the funding-carry leg alone was
positive in 6 of 6 cuts, while the price leg is what flipped sign.
Delete the price leg: hold the same asset long on spot and short on the
perp, netting out directional exposure and leaving the funding stream the
short perp receives, plus a small basis spread.
This is a carry trade, not a directional signal - a different animal from
everything else in the registry.

**VERDICT: DEAD for capital, but not for the usual reason.**
There is a genuine positive-expectancy, delta-neutral OOS edge at maker
fees, but it is killed by capital efficiency, not by a broken signal: the
unlevered CAGR ceiling is 2.52% even at zero fees, which is below cash.

Files: `backtest/i9_basis_bt.py`, `backtest/scripts/fetch_binance_spot.py`.
Results: `backtest/results/i9_basis_{sweep_is,oos}.json`,
`i9_oos_c{0,2,4,8}.json`.
New data store: `backtest/data/crypto_spot_1h/` (49 symbols, Binance SPOT
1h klines, 2022-01-01 to 2026-07-31 - `docs/DATA-INVENTORY.md` section 18).

### 18a. Design

49 symbols with spot + perp + funding all present.
Enter when trailing mean funding over L settlements >= a threshold; exit
when trailing mean funding goes negative, or after MAXH hours, whichever
comes first.
Equal notional per pair, at most N=10 concurrent pairs, evaluated on the
8h funding cadence.
A pair is 2 legs in and 2 legs out, so a full round trip is 4 legs; at
8bps/leg that is 16bps per unit of gross exposure.

**Exit mix: 100% carry-logic exit, no price-based stop or target.**
Every position exits on either a funding-sign flip or the MAXH=720h cap -
there is no stop-loss or take-profit level of any kind.

### 18b. IS 36-cell sweep - the hold-length gradient is the finding

Swept L in {3, 9, 21}, threshold in {0, 0.5, 1, 2}bps, MAXH in {72, 240,
720}h = 36 cells.
The gradient came out exactly as the friction-versus-carry arithmetic
predicts:

- **MAXH=72h**: every cell is negative, -0.77 to -11.7bps/trade.
- **MAXH=240h**: cells are mixed, -6.32 to +26.54bps/trade.
- **MAXH=720h**: at threshold >= 0.5bps and lookback in {9, 21}, every
  cell is positive, +11.05 to +89.48bps/trade, t 7.1 to 11.75.
  The single exception is lookback=3 at threshold=0.5, which is still
  negative (-1.14bps, t -1.29) at 720h; lookback=3 only turns reliably
  positive once threshold reaches 2bps (+69.47bps, t 11.83).

Raising the funding threshold monotonically raised net bps/trade in every
one of the 9 (L, MAXH) combinations tested.
Locked before OOS: **L=21, threshold 0.5bps, MAXH=720h, N=10** - best IS
simple CAGR (2.83%), n=443, t 9.78, avg hold 559.8h.

### 18c. OOS (read once), 8bps/leg taker

n=406, net **-6.19bps/trade**, t -8.41, PF 0.376, CAGR -1.59%, avg hold
308.0h.
Decomposition: funding leg **+8.93bps**, basis leg +0.88bps.
Per year: 2025 -3.84bps, 2026 -9.18bps.
5 of 44 symbols individually positive.
null_random -14.22bps, null_flip -17.30bps - real beats both nulls, so
the signal carries information, but it is negative net of taker costs.

**The decomposition is the finding.**
The carry arrived exactly as designed (+8.93bps) and delta-neutrality
worked (basis only +0.88bps, so price risk really did vanish), but 16bps
of four-leg taker friction ate a gross +9.81bps.
Holds also shortened OOS (308h vs 559.8h IS) because the
funding-turns-negative exit fired more often, so less carry accrued per
round trip.

### 18d. Fee sensitivity, OOS, same locked cell - breakeven is about 4.9bps/leg

- 8bps/leg (taker): -6.19bps, t -8.41, PF 0.376, CAGR -1.59%.
- 4bps/leg: +1.81bps, t 2.45, PF 1.385, CAGR +0.46%.
- 2bps/leg (maker): +5.81bps, t 7.88, PF 3.255, CAGR +1.49%.
- 0bps/leg (ceiling): +9.81bps, t 13.31, PF 9.416, CAGR +2.52%.

Gross is identical (+9.81bps) at every cost level tested, confirming this
is the same trade stream re-costed, not a re-selected one.
Interpolating linearly between the 4bps and 8bps cells, net crosses zero
at approximately 4.9bps/leg.

### 18e. Verdict: dead for capital, precisely why

There is a genuine positive-expectancy delta-neutral OOS edge at maker
fees: 406 trades, +5.81bps, t 7.88, PF 3.26.
It is killed by capital efficiency, not by a broken signal.
The unlevered CAGR ceiling is 2.52%/year even at zero fees, below the
return on cash.
It only becomes interesting at 3-5x leverage (roughly 4.5% to
7.5%/year), and that reintroduces liquidation risk on a strategy whose
entire appeal was being riskless.
Record as a cash-yield overlay candidate contingent on maker execution,
not as an alpha strategy - it never earned capital.

### Do not re-test

- **Taker-executed cash-and-carry basis on crypto perps** (18c/18d) - the
  signal is real (beats both null controls OOS, funding leg +8.93bps) but
  four-leg taker friction (16bps) exceeds the gross edge (+9.81bps).
  Breakeven is ~4.9bps/leg; do not re-run at taker fees expecting a
  different sign.
  Only worth revisiting with confirmed maker fills, and even then the
  unlevered ceiling is ~2.5%/year - a capital-efficiency problem, not a
  signal problem.

---

## 19. I10 - cross-sectional momentum on liquid-30 perps (2026-08-20) - REJECTED AT THE IS GATE, OOS never read

Script `backtest/i10_xmom_bt.py`.
Results `backtest/results/i10_xmom_sweep_is.json`.

Motivation was the cross-cutting finding from sections 16-18: I7, I8 and I9 all
died at transaction costs rather than at signal, so the class worth testing was
the one where friction is structurally negligible - long formation windows, long
holds, low turnover.
Cross-sectional momentum is also the best-documented crypto factor in the
literature, so this was a test of a known effect rather than a pattern hunt.

Process fix carried over from I8: the liquid-30 universe was PRIMARY from the
first line of the script, not a post-hoc validation.
I8 looked excellent on all 51 symbols and was negative in-sample on tradeable
names, so selection here never saw the illiquid tail.

Design: formation = trailing F-day return, rank, long top N / short bottom N,
equal notional, dollar-neutral, hold H days, no stops or targets.
Real funding included. Costs 8bps per unit of one-way turnover.
Grid 5 formations x 3 holds x 3 widths = 45 cells, IS only.

**A falsifiable prediction was stated BEFORE the sweep ran**: if the mechanism
is friction amortization, the winning cells must cluster at LONG holds (14-30d).
Clustering at the shortest hold would contradict the stated mechanism and was
pre-declared as grounds for suspicion rather than acceptance.

**The prediction failed.**
The top six cells by Sharpe are all H=7d, the shortest hold tested.
The H=30d cells are mostly catastrophic: F=7/H=30/N=3 at -83.11% CAGR and
-99.39% maxDD, F=60/H=30/N=3 at -104.03% maxDD, F=30/H=30/N=8 at -29.97% CAGR.
The best cell overall (F=14, H=7, N=5) reaches Sharpe 1.143 and CAGR 37.85% but
t is only **1.96**, below the significance bar, on a -27.55% drawdown.
The parameter surface is noisy rather than monotone: F=14/H=7 returns +37.85%
while F=7/H=30 returns -83.11%, with no coherent gradient in either dimension.
Compare I8's surface, which rose monotonically in both dimensions - that is what
a real effect looked like even when it later failed the liquid test.
Drawdowns exceed -18% in every single one of the 45 cells.

**VERDICT: REJECTED AT THE IS GATE. The OOS split was NEVER READ for this
strategy, and the holdout is therefore still clean for future work.**
No cell cleared significance, the surface shows overfit structure rather than a
plateau, the drawdowns are untradeable, and the hold-length gradient runs
BACKWARDS from the mechanism that motivated the test.
Spending the single OOS read on a candidate that fails its own pre-registered
prediction would have burned holdout data to confirm a result already known to
be unsound.

**Do not re-test**: plain cross-sectional price momentum on liquid crypto perps
at 7-90d formation and 7-30d holds.
Note what this does NOT refute - the literature's crypto momentum factor is
typically constructed with volatility scaling, larger universes and monthly
rebalancing; this is a refutation of the simple equal-notional decile form on a
30-symbol perp universe, not of the factor in general.

---

## 20. Crypto market-regime and IS/OOS holdout study (2026-08-20) - KEEP THE SPLIT, ADD A REGIME GATE

Mandated by `docs/MULTI-MARKET-PLAN.md` Phase B, which flags that I7, I8, I9
and I10 (sections 16-19) all reused NSE's IS 2022-24 / OOS 2025-26 split on
crypto data without ever checking whether that split means anything for
crypto.
This section closes that gap.
**Descriptive only, per the mandate that created it** - no signal was tested
and no strategy was backtested here, so the 2025-26 holdout stays clean for
every crypto strategy that has not yet spent its OOS read.

Method mirrors `docs/DATA-INVENTORY.md` section 10 exactly: position vs a
50-day SMA plus the SMA's 21-day slope, with a +/-2% flat deadzone, giving
BULL / BEAR / FLAT per day.
Applied to two series: BTCUSDT daily close (the market proxy) and an
equal-weight daily-rebalanced index of the full 51-symbol perp universe
(mean of daily returns across whatever symbols exist that day, so late
listings only enter once they exist, no lookahead).
Universe, data range and known holes (the MATIC->POL rename seam, the
13-symbol 2022 outage, the ICP gap) are exactly as documented in
DATA-INVENTORY sections 14 and 14b; nothing new was fetched.
Funding excludes MATICUSDT settlements after 2024-09-11 per the documented
trap in section 14b (the funding file keeps emitting fictional flat-0.0001
rows after the contract retired).

Script `backtest/scripts/crypto_regime_analysis.py`.
Results `backtest/results/crypto_regime_study.json`.

### 20a. Regime classification, 2022-03-12 to 2026-08-18 (1,621 days classified; first ~10 weeks are SMA/slope warmup)

BTCUSDT overall split:

| Regime | Days | Share |
|---|---|---|
| FLAT | 678 | 41.8% |
| BULL | 514 | 31.7% |
| BEAR | 429 | 26.5% |

BTCUSDT per year:

| Year | BULL% | BEAR% | FLAT% | BTC return |
|---|---|---|---|---|
| 2022 | 5.8 | 54.9 | 39.3 | -65.3% |
| 2023 | 53.4 | 14.5 | 32.1 | +154.7% |
| 2024 | 41.5 | 10.1 | 48.4 | +111.5% |
| 2025 | 31.2 | 24.7 | 44.1 | -7.4% |
| 2026 (through Aug 18) | 15.7 | 37.8 | 46.5 | -27.1% |

BTCUSDT longest episodes: BULL 2023-10-23 to 2024-01-13 (83 days), FLAT
2025-08-23 to 2025-11-09 (79 days), BEAR 2022-05-09 to 2022-07-18 (71 days).

Equal-weight universe index overall split:

| Regime | Days | Share |
|---|---|---|
| BEAR | 655 | 40.4% |
| FLAT | 581 | 35.8% |
| BULL | 385 | 23.8% |

Equal-weight universe index per year:

| Year | BULL% | BEAR% | FLAT% | EW return |
|---|---|---|---|---|
| 2022 | 10.5 | 52.9 | 36.6 | -77.2% |
| 2023 | 31.0 | 25.2 | 43.8 | +134.1% |
| 2024 | 41.8 | 26.8 | 31.4 | +54.2% |
| 2025 | 17.3 | 46.8 | 35.9 | -60.1% |
| 2026 (through Aug 18) | 10.9 | 60.0 | 29.1 | -40.3% |

EW longest episodes: BULL 2023-10-31 to 2024-01-20 (82 days), BEAR
2025-01-27 to 2025-04-21 (85 days), FLAT 2023-04-09 to 2023-05-18 (40 days).

BTC alone reads as a plausible single-asset proxy: its BULL/BEAR/FLAT mix
looks broadly similar in both halves of the archive.
The equal-weight index - the thing every cross-sectional crypto strategy in
this repo (I7, I8, I9, I10) actually trades a slice of - tells a much more
bearish story, especially from 2025 onward.
BTC's 2025 and 2026 BEAR share (24.7%, 37.8%) is roughly half the
equal-weight index's (46.8%, 60.0%) in the same years.
**Using BTC as "the crypto market proxy" understates how bearish the
tradeable universe actually was in the back half of the archive**, the same
direction of error DATA-INVENTORY section 10 already flagged for NIFTY
understating the F&O midcap bull.

### 20b. Is IS 2022-24 / OOS 2025-26 a fair split for crypto? No, not on the measure that matters.

| Metric | IS 2022-24 | OOS 2025-26 |
|---|---|---|
| BTC total return | +96.1% | -31.6% |
| Equal-weight universe return | -11.94% | -74.71% |
| BTC annualised vol | 54.46% | 43.08% |
| Equal-weight annualised vol | 75.93% | 71.88% |
| BTC max drawdown | -66.74% | -52.98% |
| Equal-weight max drawdown | -77.44% | -77.36% |
| BTC regime share (BULL/BEAR/FLAT) | 35.5 / 24.6 / 40.0 | 25.2 / 29.7 / 45.0 |
| EW regime share (BULL/BEAR/FLAT) | 28.9 / 33.7 / 37.3 | 14.8 / 51.9 / 33.3 |
| Avg pairwise correlation (universe) | 0.5614 | 0.6622 |
| Avg cross-sectional dispersion (daily) | 3.133% | 2.600% |

**Verdict: not comparable.**
Three separate signals point the same direction.
First, on the metric that actually matters for a portfolio trading the
universe rather than one coin, OOS is far worse than IS: equal-weight
return -74.71% OOS versus -11.94% IS, a roughly 63-point gap, even though
BTC itself looks like it merely swapped a big gain for a moderate loss.
Second, the equal-weight BEAR share nearly doubles OOS (51.9% vs 33.7%)
while its BULL share is cut by half (14.8% vs 28.9%) - this is a
structurally more bearish period for the tradeable book, not a
same-mix-different-decade coincidence.
Third, average pairwise correlation rises (0.56 to 0.66) while
cross-sectional dispersion falls (3.13% to 2.60%) OOS - the universe moves
more as one systemic block and offers less idiosyncratic spread, which is
specifically bad news for any cross-sectional/relative-value construction
(I8, I10) independent of overall direction.
Max drawdown is the one metric that looks similar (-77.44% vs -77.36% for
the equal-weight index) - but that similarity is misleading on its own,
since it hides that OOS never really recovers (return -74.71%) while IS's
drawdown is followed by a partial rebound (return -11.94%, a smaller net
loss despite a similar peak-to-trough).
For NSE, DATA-INVENTORY section 10 calls the 2025-26 OOS "one long flat +
one sharp bear... the honest regime test" precisely because it is harder
than IS, by design, on a benchmark whose IS was a genuine bull.
Crypto's OOS is harder than IS for the same reason, but starting from a
worse place: IS itself is already net negative for the tradeable universe
(-11.94%), so OOS is not "bull then bear," it is "bad then much worse."

### 20c. Funding-rate regime

| Split/Year | Mean bps/8h | Median bps/8h | % positive | Annualised % (median across symbols) |
|---|---|---|---|---|
| Overall (2022-2026) | 0.260 | 0.839 | 72.1% | 4.90% |
| IS 2022-24 | 0.454 | 1.000 | 76.4% | 7.07% |
| OOS 2025-26 | -0.071 | 0.424 | 64.8% | 1.31% |
| 2022 | -0.327 | 0.508 | 61.4% | 0.17% |
| 2023 | 0.508 | 1.000 | 79.8% | 7.83% |
| 2024 | 1.038 | 1.000 | 85.4% | 13.57% |
| 2025 | 0.156 | 0.519 | 69.8% | 3.25% |
| 2026 (through Jul 31, funding horizon) | -0.452 | 0.150 | 56.4% | -0.32% |

(245,311 settlements, 51 symbols overall - 50 in OOS after MATIC's funding
series is discarded post-retirement. Annualisation uses each symbol's own
observed settlement frequency, not a fixed 3/day assumption, so it stays
honest for AXS/TIA/SOL's partial 4h-cadence stretches.)

**Every crypto strategy in this repo pays or receives real funding, and
that funding regime is not stable across the split.**
Mean funding flips sign: +0.454bps/8h IS (longs pay a real premium) to
-0.071bps/8h OOS (essentially flat, slightly favouring shorts on average).
The fraction of positive settlements drops from 76.4% to 64.8%.
Per-year, funding tracks price regime almost exactly: strongly positive in
the 2023-24 bull (funding 79.8%/85.4% positive, annualised 7.8%/13.6%), weak
or negative in the 2022 and 2026 bear-tilted years (61.4%/56.4% positive,
annualised 0.17%/-0.32%).
A strategy tuned on IS funding income (I7's dollar-neutral book, I8's
funding-ranking book) was implicitly tuned on a period paying roughly 5-7x
the annualised funding income of OOS - not because of a flaw in those
strategies, but because the funding regime itself was IS-favourable.

### 20d. Volatility and trend structure

| Year | Median annualised vol (universe) | abs(autocorr) lag1 | lag5 | lag10 | lag20 | lag30 |
|---|---|---|---|---|---|---|
| 2022 | 110.4% | 0.066 | 0.046 | 0.080 | 0.046 | 0.038 |
| 2023 | 82.2% | 0.065 | 0.044 | 0.036 | 0.053 | 0.049 |
| 2024 | 101.2% | 0.053 | 0.040 | 0.039 | 0.039 | 0.029 |
| 2025 | 92.8% | 0.043 | 0.023 | 0.031 | 0.035 | 0.032 |
| 2026 (partial) | 75.4% | 0.054 | 0.036 | 0.056 | 0.073 | 0.074 |
| **IS 2022-24 (pooled)** | **100.2%** | 0.032 | 0.024 | 0.035 | 0.024 | 0.024 |
| **OOS 2025-26 (pooled)** | **86.6%** | 0.036 | 0.017 | 0.024 | 0.024 | 0.026 |

Realised vol is somewhat lower OOS (median 86.6% annualised vs 100.2% IS
across the universe) - a quieter, not louder, environment on this measure,
despite OOS being the more bearish period by return.
Average absolute autocorrelation of daily returns is small in both splits
at every lag tested (roughly 0.02-0.04, versus a hypothetical strong-trend
regime that would show >0.15-0.20) and does **not** differ materially
between IS and OOS - there is no lag at which one split shows persistence
the other lacks.
This corroborates I10's IS-only finding (section 19) that simple
cross-sectional price momentum carries little robust signal in this
universe: the weak, roughly IS/OOS-symmetric autocorrelation here means
that finding was not an artifact of which years I10 happened to sweep on.

### 20e. Universe composition drift (liquid-30 by median daily quote volume)

| Transition | Turnover | Entering | Leaving |
|---|---|---|---|
| 2022 -> 2023 | 23.3% | 1000PEPE, ARB, INJ, LDO, SUI, TIA, WLD | AAVE, AXS, CHZ, MANA, RUNE, SAND, THETA |
| 2023 -> 2024 | 10.0% | AAVE, ENS, UNI | ATOM, DYDX, LDO |
| 2024 -> 2025 | 13.3% | HBAR, LDO, TRX, XLM | ENS, GALA, INJ, MATIC |
| 2025 -> 2026 | 10.0% | INJ, XMR, ZEC | ETC, LDO, TIA |

Average annual turnover across the four transitions is **14.2%** of the
liquid-30 list.
That is the same order of magnitude as the NSE liquid-N drift that
DATA-INVENTORY section 17 says was worth 7-8bps/trade once I6 corrected for
it - a point-in-time crypto universe will differ from the full-period
`liquid30_by_year` snapshot used by I8/I10 for exactly the same structural
reason, and any crypto strategy still selecting its universe on full-period
liquidity (rather than a point-in-time ranking, the way `i6_costs.pit_ranks`
already does for NSE) is carrying the same lookahead I6 found and fixed.
Two entries are mechanical rather than a genuine liquidity judgment: MATIC
leaves the 2024->2025 list only because the contract was renamed to POL
(section 14's documented seam), and 2026's ranking is against a partial year
(through 2026-08-18), so its turnover figure is noisier than the three full
prior transitions and should be treated as provisional until the year
closes.

### 20f. Recommendation

**Keep the 2022-24 / 2025-26 boundary dates as-is.**
Do not redraw them, and do not re-run or reinterpret I7, I8, I9 or I10
(sections 16-19) under a different split.
I7, I8 and I9 already spent their single OOS read against this exact
boundary; choosing a different boundary now, with the benefit of already
knowing how those three strategies performed against it, is precisely the
kind of after-the-fact data mining CLAUDE.md's holdout rule exists to
prevent.
I10 never read its OOS at all (section 19), so it has nothing to revisit.

What the numbers above argue for is not a different split but a **regime
gate on top of the existing one**.
20b shows the current OOS is not a random redraw of the same conditions - it
is a measurably harsher, more correlated, less dispersed, funding-poorer
environment for the actual tradeable universe than IS.
That is useful information to require of every future crypto strategy, the
same way I6 already requires NSE strategies to be positive in all three
NIFTY regimes rather than just positive overall:

1. Every future crypto strategy report must show its performance split by
   the BULL/BEAR/FLAT classification in 20a, computed on the equal-weight
   universe index (not BTC alone, per the 20a finding that BTC understates
   how bearish the tradeable book actually was).
   A strategy that only clears its bar in the high-dispersion,
   low-correlation, funding-rich regime that dominates IS has been
   implicitly regime-fit even if its raw IS/OOS headline numbers look clean.
2. Leave the IS 2022-24 / OOS 2025-26 boundary untouched for any strategy
   that has not yet read its OOS.
3. When genuine new time accrues (2027 onward), add a **third**, forward
   validation window rather than moving the existing OOS boundary - this is
   the only way to get an independent second read on an already-registered
   crypto strategy (I6-style) without touching the holdout that earlier
   strategies were scored against.
4. If a future proposal argues it specifically needs a less
   alt-bear-dominated OOS window to be evaluated fairly, that argument must
   be written down and pre-registered here **before** its OOS is read, not
   adopted after seeing the result - exactly the discipline I10 already
   modelled by pre-declaring its hold-length prediction before the sweep ran
   (section 19).

Net: the split stays because changing it now would contaminate holdout
integrity for no analytical gain, but the split's own harshness is real
and should be measured explicitly (via the regime gate above) rather than
silently absorbed into a single pass/fail OOS number.

---

## 21. I11 - vol-targeted time-series momentum on PIT-liquid crypto perps (2026-08-20) - REJECTED AT THE IS GATE, OOS never read

Pre-registration `docs/PREREG-I11.md`, locked before any backtest of this family ran.
Scripts `backtest/i11_core.py`, `backtest/i11_tsmom_bt.py`.
Results `backtest/results/i11_tsmom_sweep_is.json`.

### 21a. Why this family, and the ID

`I8` and `I9` are permanently taken by DEAD strategies and IDs are never reused.
`I10` was consumed as the label of the section-19 rejected arm.
This work therefore takes **I11**.

Motivation was cross-cutting lesson 11: I7, I8 and I9 all died at transaction costs rather than at signal, so the untested class was the one where friction is structurally negligible.
Section 19's own closing note named the specific untested construction: *"the literature's crypto momentum factor is typically constructed with volatility scaling, larger universes and monthly rebalancing; this is a refutation of the simple equal-notional decile form ... not of the factor in general."*

Two corrections that were decisive on the NSE side had never been applied to crypto, and both were applied here for the first time:

- **Point-in-time universe.** I8 and I10 both ranked liquidity over the full sample period, the same full-period-ranking lookahead that inflated I1-I5 and was worth 7-8 bps/trade when I6 corrected it (section 14a). `i11_core.pit_universe()` ports `i6_costs.pit_ranks()` semantics to crypto: rank by the PRIOR calendar year's median daily quote volume, require at least 200 days of prior-year history.
- **Volatility scaling.** I10 sized equal-notional, letting a 120%-vol altcoin carry the same dollar risk as a 40%-vol major. This was the leading hypothesis for why all 45 of its cells ran drawdowns worse than -18%.

Design: signal = sign of trailing F-day return (two-sided, time-series not cross-sectional), weights inverse-vol or equal, book scaled to 25% annualised target vol off its own trailing 30d realised vol, gross capped at 3.0, rebalance every R days, real funding, 8bps per unit one-way turnover.
Grid 5 formations x 3 rebalances x 2 sizings = 30 cells, IS only.
**Exit mix: 100% time-based**, no stop and no target, the same clock-exit mechanism as the rest of the repo's winners and against the owner's stated style.

### 21b. The verdict

**Selection rule, locked in advance:** discard cells failing P1 (2022 must be positive), then discard `|t| < 2`, then take the highest IS Sharpe.

- **Step 1, P1: 16 of 30 cells positive in 2022.** Materially better than I10.
- **Step 2, significance: ZERO of 30 cells reach `|t| >= 2`. The maximum `|t|` in the entire grid is 1.648.**

The rule terminates at step 2 with an empty survivor set.
**REJECTED AT THE IS GATE. The OOS split was NEVER READ and the crypto holdout remains clean.**

This is worse than I10, which reached t 1.96 before being rejected on the same bar.

### 21c. The pre-registered predictions, scored honestly

| pred | claim | outcome |
|---|---|---|
| P1 | 2022 net positive (the bear-market test) | PASS, 16/30 cells, but see 21e |
| P2 | Sharpe higher in the long-formation half (F >= 60) | **FAIL** |
| P3 | inverse-vol beats equal on Sharpe and on drawdown | **MIXED** |
| P4 | plateau, not a spike | **FAIL** |
| P5 | beats vol-matched BTC buy-and-hold | PASS, but see below |

**P2 failed.** Median Sharpe is 0.510 for F <= 30 against 0.373 for F >= 60, and the best cell is F=30, not a long formation.
Per-formation median Sharpe: F=14 0.271, F=30 0.833, F=60 **-0.080**, F=90 0.643, F=120 0.572.
The friction-amortisation mechanism that motivated the family is contradicted by its own surface, which is the same way section 19 failed.

**P3 is mixed and does not rescue I10.** Inverse-vol beats equal on maximum drawdown in 12 of 15 matched (F, R) pairs, which is a real effect, but on Sharpe it wins only 8 of 15, a coin flip.
Vol scaling improves the shape of the drawdown without improving risk-adjusted return.

**P4 failed, and this is the clearest single result.** The best cell F=30/R=7 posts Sharpe 0.952, and its immediate neighbour F=60/R=7 posts **-0.091**.
That is a cliff, not a plateau. Compare I8's surface, which rose monotonically in both dimensions.

**P5 passes but the hurdle was weaker than intended.** BTC in-sample returned +96.1% over three years at 54.5% annualised vol, a Sharpe near 0.46, against the best cell's 0.952.
Per section 20 the out-of-sample period is bear-dominated, so this benchmark would have been negative there; the pass should not be read as strong evidence.

### 21d. The family's core premise collapsed

Vol targeting was supposed to fix I10's untradeable drawdowns.
It did not.
**All 30 cells run a maximum drawdown worse than -18%, with a median of -49.3%** - the identical failure that section 19 recorded for all 45 of I10's cells.

The mechanism is visible in the numbers: median realised annualised volatility is **33.2% against a 25% target**, while average gross leverage is only 0.56.
The book is usually under-levered and still overshoots its vol target, which means the trailing 30-day realised-vol estimate systematically under-predicts forward volatility in crypto.
Vol targeting off a trailing window does not control risk in this asset class at this horizon.
That is a transferable finding and it applies to any future vol-targeted crypto book, not only to this one.

### 21e. A disclosed lookahead, confined to 2022 universe membership

The crypto archives begin exactly on 2022-01-01 and no 2021 data exists anywhere in the repo, so year 2022 has no prior year to rank on under strict point-in-time rules.
`build_universe_by_year()` bootstraps 2022's membership from 2022's own full-year volume, printing a loud one-time exception.
Signal computation and risk sizing inside 2022 remain strictly point-in-time; only membership is affected, and 2023 onward use strict prior-year PIT.

**This must be weighed against P1, because P1 is precisely a 2022 test.**
The 16-of-30 pass rate for 2022 is therefore softer than it appears.
It does not change the verdict, which was decided at step 2 on significance rather than at step 1, but a future crypto strategy that leans on 2022 should either source 2021 data or treat 2022 as partially contaminated.

### 21f. The t-statistic is not comparable across the Ix family

Worth recording because it affects how every crypto arm is judged against the NSE arms.

For a portfolio strategy measured on daily returns, the t-statistic is arithmetically `Sharpe x sqrt(years)`.
This reproduces every crypto number in the registry: I8 IS 1.295 x sqrt(2.99) = 2.24 against a reported 2.22; I10 best 1.143 x sqrt(2.99) = 1.98 against 1.96; I11 best 0.952 x sqrt(3.00) = 1.65 against 1.648.

The consequence is that the house gates mean something very different on this axis:

- `t >= 2` on a 3.00-year in-sample requires **Sharpe >= 1.155**
- `t >= 3` on a 1.58-year out-of-sample requires **Sharpe >= 2.387**

An OOS Sharpe of 2.39 is not a bar that honest strategies clear.
By contrast I6's OOS t of 3.32 is a **per-trade** statistic over n=846 trades, where `sqrt(846) = 29.1` does the work; it is not the same quantity and the two are not comparable.

**This means "beat every Ix on t-stat" is ill-posed as a goal.**
Crypto portfolio arms and NSE per-trade arms must be compared on axes that survive the translation - CAGR, maximum drawdown, and return per unit of drawdown - or by recomputing both on one common statistic.
Recommend that `docs/CROSS-MARKET-COMPARISON.md`, already proposed but never created, be the place this is fixed.

### 21g. What this does and does not refute

**Do not re-test:** vol-targeted two-sided time-series momentum on liquid crypto perps at 14-120 day formations and 7-30 day rebalances, at a 25% vol target with a 3x cap.
Combined with section 19, simple price-momentum construction on crypto perps is now refuted in both its cross-sectional and its time-series form, with and without volatility scaling.

Section 20 independently corroborates this rather than merely accompanying it: daily-return autocorrelation across the universe is weak, roughly 0.02 to 0.04 at lags 1, 5, 10, 20 and 30, in **both** splits and with no material IS/OOS difference.
There is little serial dependence in this universe for a momentum construction of any form to harvest, which is why two independent momentum families both failed on their own pre-registered predictions.

**Not refuted:** momentum on a much wider universe than 30 names, monthly-or-slower rebalancing, and any construction using a forward-looking or implied volatility estimate rather than a trailing realised one, which section 21d specifically indicts.

---

## 22. Family B - cross-sectional low-volatility / betting-against-beta on crypto perps (2026-08-20) - REJECTED AT THE IS GATE, OOS never read

Pre-declared in `docs/PREREG-I11.md` section 7b as independent of Family A.
Script `backtest/i11b_lowvol_bt.py`. Results `backtest/results/i11b_lowvol_sweep_is.json`.

Hypothesis: low-volatility perps deliver better risk-adjusted returns than high-volatility perps, so a dollar-neutral book long the lowest-vol K names and short the highest-vol K names earns a positive risk-adjusted return net of costs.
The friction argument was that volatility ranks are highly persistent, giving the lowest turnover of any cross-sectional signal.
Same PIT liquid-30 universe, same 25% vol target and 3x cap, same 8bps turnover cost and real funding as Family A.
Grid V (vol lookback) 20/30/60/90 x K (per side) 3/5/8 x R (rebalance) 7/14/30 x sizing equal/invvol = **72 cells, IS only**.
**Exit mix: 100% time-based.**

### 22a. Verdict

- P1 (2022 positive): **63 of 72 cells pass** - a book that is long low-vol and short high-vol naturally profits when the high-vol tail crashes, which is what 2022 was.
- Significance: **0 of 72 cells reach `|t| >= 2`.** Best cell V=90/K=3/R=30/invvol posts Sharpe 0.367, CAGR 6.71%, maxDD -31.7%, t 0.636.

**REJECTED AT THE IS GATE. OOS never read.**

All 72 cells draw down worse than -18% (median -51.7%), and median realised vol is 29.3% against the 25% target - the same trailing-window vol-targeting failure recorded in section 21d, reproduced independently on a different signal.

### 22b. The one coherent gradient found, and it runs backwards

Unlike every other surface in this session, Family B's is cleanly **monotone in the volatility lookback**:

| V (days) | min Sharpe | median Sharpe | max Sharpe |
|---|---|---|---|
| 20 | -0.947 | **-0.624** | -0.230 |
| 30 | -0.692 | -0.408 | -0.087 |
| 60 | -0.211 | -0.008 | +0.219 |
| 90 | -0.139 | **+0.162** | +0.367 |

At short lookbacks the factor is strongly and consistently NEGATIVE.
The worst cell (V=20, K=8, R=14, invvol) returns -29.5% CAGR at Sharpe -0.947, t -1.64, negative in 2022 (-22.7%) and catastrophic in 2023 (-53.7%).

Read directionally, this says **high-volatility crypto perps outperformed low-volatility ones in-sample**, which is the INVERSE of the equity-market low-volatility anomaly the hypothesis was borrowed from.
The effect strengthens as the vol estimate gets shorter, consistent with it being a short-horizon vol-clustering effect rather than a slow risk premium.

**The inverse is not tradeable either.** Its best `|t|` is 1.640, still under the house minimum of 2, and its drawdowns are worse than the long form's.
It is recorded as a described regularity, not a candidate. Anyone tempted to simply flip the sign should note that doing so would be selecting a direction after seeing the data, and would need its own pre-registration and its own OOS read.

### 22c. Family C is dead by pre-registration

Section 7b declared Family C (trend plus carry) **conditional on Family A passing its IS gate**, because C is A with a carry overlay rather than an independent idea.
Family A failed, so C is not run.
This is recorded rather than quietly dropped, per the accounting rule in section 7b.

Section 20's finding sharpens the point independently: out-of-sample mean funding across the universe is **negative** (-0.81% annualised against +5.39% in-sample), so the carry leg C would have overlaid does not even carry the same sign across the two splits.

### 22d. Multiple-testing correction across the whole session

Section 7b required Benjamini-Hochberg at q=0.05 across every cell actually run, not per family.

- Total cells tested this session: **102** (Family A 30, Family B 72).
- Smallest p-value across all 102: **0.0994**, from Family A's best cell at `|t|` 1.648.
- BH threshold for rank 1 at q=0.05: **0.00049**.
- **Cells surviving BH-FDR: 0.**

The gap is two orders of magnitude, so nothing here is marginal or a near-miss.
For context, a single cell needs Sharpe >= 1.155 to reach t = 2 on a 3.00-year in-sample (section 21f); the best achieved was 0.952 in Family A and 0.367 in Family B.

### 22e. Honest summary of the session's search

Three families were declared in advance; two were run and one was foreclosed by its own stated condition.
All 102 cells tested are reported above, not only the best.
No strategy from this session earns a registry ID, because the registration bar is a completed OOS read and no OOS read was spent.
**The crypto holdout remains clean and unspent**, which is the main asset this session preserved.

---

## 23. I12 - selective long-horizon funding carry on Binance perps (2026-08-20) - OOS READ SPENT, real edge, FAILS the profitability bar

Pre-registration `docs/PREREG-I12.md`, locked before any I12 backtest ran.
Scripts `backtest/i12_carry_bt.py`, `i12_validate.py`, `i12_oos_read.py`.
Results `backtest/results/i12_carry_sweep_is.json`, `i12_p1_forward_funding.json`, `i12_validation.json`, `i12_oos_read.json`, and the decision trail in `i12_IS_GATE_STATE.md`.

### 23a. What it is

I9's cash-and-carry (long spot, short perp, delta-neutral) at **much longer holds** and on a
**5x wider universe**. I9 died because a fixed four-leg taker friction of 16 bps exceeded its
+9.81 bps gross. Two levers were pre-declared to close that gap.

- **Lever 1, selectivity**: raise the entry threshold from I9's 0.5 bps so each trade carries more.
- **Lever 2, hold length**: hold far longer, since carry accumulates with time while the four-leg
  cost does not. I9's own sweep already showed the gradient (72h negative, 240h mixed, 720h
  positive) and 720h was the longest it tested.

Universe 241 symbols with perp + spot + funding all present, from the wide archives fetched this
session, point-in-time liquid ranking. Grid 4 thresholds x 3 max-holds x 2 lookbacks x 2 widths
= 48 cells, IS only. **Exit mix 100% carry-logic**, no stop and no target.

### 23b. Lever 1 is REFUTED, Lever 2 is CONFIRMED

**Lever 2 works.** Median net bps by max hold, cells with n >= 30: **720h +89.5, 2160h +124.2,
4320h +176.3.** Monotone, extending I9's own gradient. The mechanism is friction amortisation and
it is real: breakeven cost rises to **52-81 bps/leg against the 8 bps charged**, where I9 broke
even at 4.9. Long holds turn a cost-bound trade into a cost-insensitive one.

**Lever 1 fails on two independent grounds.**
1. **Every cell with T >= 2 has ZERO trades in 2022.** Raising the threshold does not buy richer
   trades, it buys a high-funding REGIME (2023-24) and deletes the bear year. All 12 cells that
   trade all three IS years sit at T = 0.5, which is I9's original threshold.
2. **P1 fails as written.** Realised funding per trade across T = 0.5 -> 2 -> 5 -> 10 goes
   65.79 -> 260.40 -> 326.42 -> **251.99**, falling at the top. Per-settlement carry IS monotone
   (0.054 -> 0.779 -> 0.922 -> 1.373), so the rate improves, but the per-trade quantity does not.

**Funding mean-reverts hard, and this is the transferable number.** Realised forward funding is
only **5.6% / 35.7% / 17.9% / 13.3%** of the trailing rate that triggered entry, at
T = 0.5 / 2 / 5 / 10. Selecting on trailing funding buys far less forward carry than the entry
rate advertises. PREREG-I12 section 2 predicted this before the run, from I9's own numbers.

### 23c. The pre-registration contained a defect, found by running it

Section 6 step 4 says take the highest IS net bps per trade among cells passing n >= 30 and
|t| >= 2. It does not filter on year coverage at the selection stage.
Applied literally it selects **T=2.0/4320/L63/N25**: 421.1 bps/trade, adjusted t 4.99, but
per_year_n = {2022: 0, 2023: 3, 2024: 37} and frac_pos 1.00 - a single-year 2024 result inside a
three-year window, with no losing trades at all.
Section 7's registration bar separately requires positive in every calendar year, which that cell
cannot satisfy: it is not negative in 2022, it is **absent**.
**The rule as written selects a cell the bar then rejects.** Recorded, not patched - editing a
selection rule after seeing results is what pre-registration exists to prevent.
Resolution used: apply step 4 within the every-year constraint, giving T=0.5/MAXH=4320/L=63/N=10.

### 23d. Overlap inflates every per-trade t-statistic in this family

Holds run 600-3300 hours and many positions are concurrent, so trades are not independent
observations. The nominal winner had 40 trades at 3276h average hold in a 26,280h window, about
5 concurrent positions and roughly **8 effectively independent observations, not 40**.
Adjusting by adj_t = t * sqrt(min(eff_n, n)/n) left 23 of 27 nominal survivors above 2 in-sample.
**Out of sample the same correction is decisive** - see below. Any future strategy in this repo
with overlapping multi-week holds must report an overlap-adjusted t; the raw per-trade t is not
interpretable.

### 23e. THE OOS READ, spent once on two pre-specified cells

CELL-B = T=0.5/MAXH=4320/L=63/N=10 (primary). CELL-C = T=0.5/MAXH=2160/L=63/N=25 (secondary).
OOS 2025-01-01 to 2026-07-31.

| | CELL-B | CELL-C |
|---|---|---|
| n | 179 | 569 |
| net bps/trade | **+18.41** | +5.87 |
| nominal per-trade t | 4.11 | 3.02 |
| **overlap-adjusted t** | **1.328** | **0.615** |
| PF | 2.931 | 1.482 |
| CAGR | 2.073% | 0.843% |
| maxDD | **-0.543%** | -1.075% |
| Sharpe | 2.314 | 1.322 |
| **return / \|maxDD\|** | **6.069** | 1.241 |
| capital utilisation | 95.5% | 96.2% |

Per year: CELL-B 2025 +16.73 (n=110), 2026 +21.09 (n=69). CELL-C 2025 +8.37, 2026 +2.13.
Nulls: real beats both in both cells (B: +18.41 vs -4.48 random vs -24.50 flip).
Regime, equal-weight index: CELL-B positive in all three - BEAR +13.16, BULL +47.84, FLAT +21.56.
CELL-C is **negative in BEAR (-0.50)**, which is 379 of its 569 trades.
Fees: breakeven 17.2 bps/leg (B) and 10.9 (C) against 8 charged; the asymmetric true-Binance row
(10 bps spot legs, 5 bps perp legs) barely moves either.
Concentration: CELL-B top symbol 13.77%, within the limit. **CELL-C breaches it, ONE at 15.74%.**

**CELL-C fails outright**: adjusted t 0.615, negative in the dominant BEAR regime, and a
concentration breach.

### 23f. Verdict on CELL-B against the section 7 registration bar

| gate | measured | result |
|---|---|---|
| OOS positive net of taker costs | +18.41 bps/trade | PASS |
| OOS per-trade t >= 3 | nominal 4.11, **overlap-adjusted 1.328** | **FAIL** |
| positive in every calendar year | 2025 +16.73, 2026 +21.09 | PASS |
| beats both null controls | +18.41 vs -4.48 / -24.50 | PASS |
| survives the asymmetric fee row | +19.41 bps | PASS |
| unlevered CAGR above cash | **2.073%** | **FAIL** |

Against I6, the strategy it had to beat: OOS CAGR **2.07% vs 25.6%**, OOS maxDD -0.543% vs -4.1%
(I12 better), OOS return per unit of drawdown **6.069 vs 9.90** (I6 better).

**I12 does NOT beat the Ix field. Status: DEAD for capital, mechanism validated out of sample.**

### 23g. What is genuinely new here, stated without inflation

**I12 is the first crypto strategy in this repo to survive an out-of-sample read at all.**
I7 died OOS (-25.3 bps, both nulls beat it). I8 flipped sign between universe widths. I9 went
negative at taker fees. I10 and I11 never reached OOS. I12 is positive out of sample, positive in
both OOS years, positive in all three market regimes including the bear regime that dominates
51.9% of OOS days, beats both null controls, and is genuinely delta-neutral at 95% capital
utilisation with a maximum drawdown of half a percent.

It fails on **magnitude, not on validity**. The IS-to-OOS decay is severe and was predicted:
net 145.85 -> 18.41 bps/trade, CAGR 4.78% -> 2.07%, return/drawdown 15.32 -> 6.07.
Section 20 measured why in advance: OOS mean funding across the universe is **-0.81% annualised
against +5.39% in-sample**. A strategy that harvests funding was always going to shrink when the
funding pool drained, and it did, by roughly the factor the regime study implied.

This is the same ending as I9 and it should be named plainly: **a capital-efficiency kill, not a
signal kill.** The edge is real, survives honest costs with a wide margin, and is uncorrelated
with everything else in the repo. It simply does not pay enough unlevered. Mechanical scaling puts
CELL-B at 6.33% CAGR at 3x and 10.73% at 5x, with drawdowns of -1.6% and -2.7%, but that is
arithmetic on a measured curve, not a backtest of a levered book, and it ignores margin calls
during basis dislocations, funding on the larger notional, and borrow cost.

**Do not re-test:** cash-and-carry on Binance perps at entry thresholds 0.5-10 bps and holds of
720-4320h, at taker fees, unlevered. The threshold lever is refuted; the hold lever is confirmed
and already harvested.
**Not refuted:** the same trade at maker fees or with a levered, actively margin-managed book,
both of which are execution-infrastructure questions rather than research questions - the same
place I9 landed.

---

## 24. I13 - liquidation-cascade reversal on Binance perps (2026-08-20) - REJECTED AT THE IS GATE, OOS never read

Pre-registration `docs/PREREG-I13.md`, locked before any backtest of this family ran.
Script `backtest/i13_reversal_bt.py`. Results `backtest/results/i13_reversal_sweep_is.json`,
`i13_mechanism.json`.

### 24a. Why it was worth testing

Every previous crypto family in this repo was a **trend or carry** bet (sections 13, 16-19, 21-23).
**Reversal had never been tested on crypto here**, and it is the one mechanism with a working
precedent in this repo: section 8's RSI2/RSI3 daily mean-reversion family, which became I1, is
recorded as a NEAR-PASS on NSE equities.

The structural argument was that the effect should be STRONGER in crypto than NSE, and it was
mechanical rather than behavioural: Binance perps carry **forced liquidations** and NSE cash does
not, so when price moves against crowded leverage, positions are closed at market regardless of
value, pushing price past fair value. Crypto also runs 24/7 with no circuit breakers to interrupt
a cascade.
The design also satisfied cross-cutting lesson 11 by construction: trading only after extreme
events is inherently selective, so per-event moves are large against a 16 bps round trip.

Design: hourly bars, PIT liquid-50, event when the trailing-W-hour return standardised by trailing
30d hourly vol crosses +/- Z, entry at the NEXT hourly open, pure time exit after H hours, no stop
and no target (deliberately - sections 13 and 16b both showed a fixed-RR bracket on a crypto signal
produces random-entry-equivalent results). Equal notional, at most 10 concurrent, gross 1.0x, 8 bps
per side plus real funding. Long and short as separate cells.
Grid 3 windows x 3 thresholds x 4 holds x 2 sides = **72 cells, IS only**.

### 24b. Verdict - a triple rejection

**Selection cascade (PREREG section 6, with the every-year filter applied AT selection, correcting
the I12 defect of section 23c):**

| filter | cells surviving |
|---|---|
| all cells | 72 |
| n >= 50 | 72 |
| overlap-adjusted \|t\| >= 2 | 23 |
| **positive in all three IS years** | **0** |

**P1 FAILED. The edge does not strengthen with event extremity.**
At the best (W=4, H=72, long) combination, net bps by threshold: Z=2.0 **+6.009**, Z=3.0 **-1.750**,
Z=4.0 **+16.815**. Not monotone, and it changes sign in the middle. A bigger dislocation does not
produce a bigger bounce, which is the core claim.

**P2 FAILED. The edge does not decay with holding time.**
Net bps per hour held at (W=4, Z=4.0, long): H=4 **1.030**, H=12 **0.253**, H=24 **-0.132**,
H=72 **+0.234**. An overshoot correction is a fast effect and must decay; this does not.

Per PREREG section 6, zero survivors OR a P1 failure OR a P2 failure is each independently
sufficient for rejection. All three occurred.
**REJECTED AT THE IS GATE. The OOS split was NEVER READ and the crypto holdout remains clean.**

### 24c. What the numbers actually say

Best cell overall (W=4, Z=4.0, H=72, long): n=2682, net **+16.8 bps**, nominal t 0.827,
**overlap-adjusted t 0.305**, PF 1.048, fraction positive 0.478.
Median net bps across 36 cells per side: **long -9.93, short -25.49.** Both sides lose on median,
and the short side loses roughly 2.5x as much - the eighth independent confirmation of hard rule 5
in this repo.

**The 23 cells that reach |adjusted t| >= 2 are significantly NEGATIVE, not positive.** None is
positive in all three years and the median is negative. Buying crashes in crypto perps does not
revert, it continues losing, and it does so with statistical significance in a third of the grid.

**P5 (the short-volatility warning) was correct and is the clearest single number here.**
Worst single trades run **-3,672 to -6,537 bps** - that is 37% to 65% of position notional lost on
one trade. The strategy wins slightly less than half the time (frac positive 0.478 at the best cell)
and carries a catastrophic left tail. This was declared in advance as the expected failure shape,
and it is exactly what appeared.

### 24d. What this refutes, and what it does not

**Do not re-test:** contrarian entry after extreme adverse hourly moves in liquid crypto perps, at
z-thresholds 2-4 over 4-24 hour windows, held 4-72 hours, at taker fees. Both directions are refuted.

Combined with sections 19, 21 and 22, the position is now that on liquid crypto perps at retail
taker cost, **neither trend nor reversal is harvestable** at any horizon this repo has tested, from
4 hours to 120 days. Section 20's autocorrelation reading (0.02-0.04 absolute at lags 1-30 in both
splits) is consistent with both refutations having the same cause: there is very little exploitable
serial dependence in this universe in either direction.

**Not refuted:** reversal at maker fees or as a passive-quoting inventory strategy, which is a
market-making activity rather than a taker strategy, and is an execution-infrastructure question -
the same place I9 and I12 both landed. Also untested: reversal conditioned on an explicit
liquidation-volume feed rather than inferred from price z-scores; Binance publishes forced-liquidation
data that this repo does not currently hold.

---

## 25. I6 + I12 combined book - the diversification route, REFUTED under its own pre-committed weighting rule (2026-08-20)

Script/results `backtest/results/i14_combined_book.{json,md}`.
No new OOS read was spent: both components had already completed theirs, and this is portfolio
arithmetic on validated curves.

### 25a. The thesis

Return per unit of drawdown combines favourably across UNCORRELATED strategies, because returns add
linearly while drawdowns add sub-linearly. I6 alone posts OOS return/|maxDD| 9.90 as published;
I12 posts 6.069. At equal drawdown contribution and zero correlation the closed form gives
(9.90 + 6.07)/sqrt(2) = **11.29**, which would beat I6 without needing a sixth strategy.
The route was worth testing precisely because it required no new signal and no new holdout.

Weights were set by a rule fixed in advance - **equal drawdown contribution, computed on IS only,
held fixed through OOS** - specifically so the weight could not be fitted.

### 25b. The premise held. The conclusion did not.

**Correlation is genuinely near zero:** 0.014 IS full-calendar, 0.029 IS overlap-only,
0.026 OOS. The uncorrelated assumption was correct, and it was measured rather than assumed.

**But the rule allocated 88.4% of capital to I12** (w_I6 = 0.1162, w_I12 = 0.8838), because
I12's IS drawdown is -0.98% against I6's -7.46%. Equalising *drawdown* contribution on a very
low-volatility strategy requires an enormous *capital* weight. I12's own ret/|maxDD| of 6.07 is
materially worse than I6's, so the blend is dragged toward the weaker component.

**A methodology correction that matters more than the headline.** I6's published 9.90 is computed
on a trade-sequence drawdown convention. Measured day-by-day, which is the only way a combined
curve can be built, **I6 alone is 10.903**. That is the apples-to-apples baseline, and using the
published 9.90 instead would have manufactured a spurious win.

| book | OOS return | OOS maxDD | OOS return/\|maxDD\| |
|---|---|---|---|
| I6 alone (day-by-day) | 40.92% | | **10.903** |
| I12 alone | 3.30% | -0.543% | 6.069 |
| **combined, pre-committed weights** | **7.19%** | | **10.422** |

**The combination LOSES to I6 alone by 4.4% on the ratio, and gives up 82% of the absolute return.**
Realised combined drawdown exceeded the sqrt(2) quadrature approximation, which is the expected
consequence of max drawdown being path-dependent rather than variance-additive - the closed form
in 25a was indicative only, and it was flagged as such before the run.

### 25c. The weight that would have won, and why it is not taken

Weight sensitivity shows the ratio sits near or above the I6-alone baseline across roughly
90/10 to 75/25 I6-to-I12, and the rule-derived 11.6/88.4 overshoots well past that band.

**That weight is not adopted.** Selecting the mixture that wins, after seeing which mixtures win,
is the exact data-mining failure this session's entire methodology exists to prevent. The rule was
pre-committed, it produced 11.6/88.4, and 11.6/88.4 lost. That is the result.

A capital-weighted or risk-parity-on-volatility rule is a legitimate DIFFERENT hypothesis, and it
would need its own pre-registration, its own fixed rule, and its own honest read. It is recorded
here as an open question, not as a finding.

### 25d. Cost-schedule stress

Under I6's pessimistic cash-tier slippage schedule, which the registry flags as the stress case:
I6 alone's ret/|DD| roughly halves, 10.903 -> 5.63 (reproducing the registry's own +23.4% portfolio
and +11.2 bps figures exactly), and the combined book degrades 10.422 -> 7.92.
Interestingly the combined book is LESS sensitive to that schedule in relative terms, because most
of its capital sits in I12, which has no NSE slippage exposure at all. That is a real property of
diversification, and it does not rescue the ratio.

**Every number above inherits I6's central unresolved risk**: its participation-rate slippage model
has never been checked against a real fill, and its 2022 year flips sign between the two cost
schedules. A combined book built on I6 inherits that risk in full.


## 26. The equity-market question closed for the whole winning family (2026-08-23) - cash delivery loses on tax, cash intraday loses on price

**Question.** `docs/VEHICLE-DECISION.md` settled cash-versus-futures for I6 alone, and dismissed cash intraday on the grounds that no intraday edge exists to spend its cheap cost on.
This section closes both halves for the entire winning family, empirically rather than by argument.

**Method.** The same four already-fixed signals (I2, I4, I5, I6), the same PIT-160 universe (`i6_costs.pit_ranks`), the same liquidity-tiered slippage (`TIERS` for futures, `TIERS_CASH` for cash), the same post-2026-04-01 STT schedule, Rs1L house convention.
Three routes: stock futures, cash delivery/BTST, and a new cash-intraday route that forces every next-day-open exit to square off at the entry day's 15:15 bar instead.
No selection took place; these are pure re-pricings of registered signals.
Scripts: `backtest/vehicle_bt.py` (new `intraday` subcommand) and `backtest/equity_route_cmp.py`.
Data: `backtest/results/equity_route_cmp.json`.

| signal | route | IS n | IS gross | IS net | IS t | OOS n | OOS gross | OOS net | OOS t |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| I2 / I6 | stock futures | 1886 | 23.2 | **+12.8** | 3.27 | 846 | 25.0 | **+14.6** | 2.76 |
| I2 / I6 | cash delivery | 1886 | 16.7 | **-10.6** | -2.72 | 846 | 18.5 | **-8.8** | -1.67 |
| I2 / I6 | cash intraday @15:15 | 1883 | **-14.0** | -21.1 | -6.83 | 841 | **-11.5** | -18.6 | -4.38 |
| I4 | stock futures | 890 | 27.6 | +17.2 | 3.07 | 442 | 27.5 | +17.1 | 2.07 |
| I4 | cash delivery | 890 | 21.1 | -6.3 | -1.12 | 442 | 21.1 | -6.3 | -0.76 |
| I4 | cash intraday @15:15 | 889 | -8.6 | -15.7 | -3.33 | 439 | -13.1 | -20.1 | -3.22 |
| I5 | stock futures | 549 | 30.5 | +20.1 | 2.85 | 299 | 28.7 | +18.3 | 1.85 |
| I5 | cash delivery | 549 | 24.0 | -3.4 | -0.48 | 299 | 22.2 | -5.2 | -0.53 |
| I5 | cash intraday @15:15 | 549 | -4.9 | -12.0 | -1.97 | 296 | -12.5 | -19.6 | -2.66 |

Break-even gross bps per trade at Rs1L: futures **10.35**, cash delivery **27.36**, cash intraday **7.06**.

**Three findings.**

1. **Cash delivery fails on statutory cost, and the failure is signal-independent.**
Every signal's gross edge stays positive on cash (18.5 to 22.2 bps OOS) and every signal's net goes negative, because the 27.36 bps toll is larger than any of them.
The gap between routes is a fixed 17.0 bps that no signal can out-earn, which is why widening the universe, changing the confluence filter, or picking a different family does not help.

2. **Cash intraday is not the escape hatch, and it fails worse.**
Forcing the same trades to square off at 15:15 turns the gross figure **negative** on all four signals in both splits, before a single rupee of cost is charged.
Cash delivery loses money it first earned; cash intraday never earns it.
This is the strongest confirmation yet of §14i: the entire P&L of the SMC family is the overnight gap, and the intraday leg from entry to 15:15 is a **drag** of 11 to 14 bps gross.

3. **Where the edge actually sits, decomposed at ZERO slippage.**
The `gross` column above is net of slippage, because `i6_costs.reprice()` applies slippage to the entry and exit prices themselves.
Stripping slippage entirely gives the clean split of I6's raw price edge:

| leg | IS bps | IS t | OOS bps | OOS t |
|---|---:|---:|---:|---:|
| entry to 15:15 same day | **+7.6** | 2.45 | **+10.4** | 2.45 |
| 15:15 to next-day open (implied) | **+30.8** | - | **+30.0** | - |
| full hold, zero slippage | +38.3 | 9.77 | +40.5 | 7.61 |

**The intraday leg is mildly POSITIVE, not a drag.**
Roughly 80% of the raw edge is the overnight gap and 20% is the intraday leg, and both have the same sign.
Cash intraday fails not because the price goes the wrong way but because about 21 bps of round-trip cash slippage is charged against a 10 bps drift.

> **Correction, same day:** this bullet originally read that the intraday leg was "a drag of 11-14 bps gross" and called it intraday mean reversion.
> That was wrong: it mistook the slippage-inclusive gross figure for raw price drift.
> The raw drift is positive.
> The error mattered because it was the stated motivation for Family A of `docs/PREREG-I16.md`, which hypothesised intraday REVERSAL.
> Family A was run anyway, on the locked pre-registration, and independently found intraday CONTINUATION (§27b) - the same sign as the corrected figure here.
> The two measurements now agree.

**Verdict: the equity-market vehicle question is closed for the whole family.**
No combination of {I2, I4, I5, I6} x {cash delivery, cash intraday} is worth paper-trading.
Stock futures remains the house route, and it is the only route on which all four signals clear break-even OOS.
`I6 = I2 restricted to PIT-160` was confirmed to the last decimal, so PIT-160 is a universe-width choice and not a route effect.

**Housekeeping.** `vehicle_bt.py --check` was asserting the pre-hike I6 literals (IS 15.8/4.04, OOS 17.6/3.32) and now asserts the post-hike ones (IS 12.8/3.27, OOS 14.6/2.75); the delivery-versus-futures gap assertion moved from ~20 bps to ~17 bps for the same reason.


## 27. I16 - NSE equity, two families, BOTH REJECTED AT THE IS GATE (2026-08-23), OOS never read

**Pre-registration:** `docs/PREREG-I16.md`, locked before any code ran.
Two independent families with separate IS gates, chosen to attack the two things §26 and §14i left open.
**Neither family produced a single eligible cell. The OOS split was not touched.**
Per the registry's ID convention, `I16` is therefore a CONSUMED label holding no row, alongside I10, I11 and I13.

**Shared infrastructure.** `backtest/i16_panel.py` builds `data/eq_panel.parquet` (223,086 rows, 210 symbols, 2022-01-27 to 2026-07-03, one row per symbol-date) plus a NIFTY companion.
CA-adjusted via `engine/data.py::load_1m(ca_adjust=True)`, PIT ranks from `i6_costs.pit_ranks()`, delivery percentage joined from `sec_bhavdata`, F&O ban flags from `fo_secban`.
Four self-checks pass, including CA continuity across a 4:1 split.
This panel is reusable and is the cheap entry point for any future NSE cross-sectional study.

### 27a. Family B - overnight cross-sectional selection - REJECTED

Long-only, entry at the 15:15 close, exit at next-day open, stock futures, PIT top-N, tiered slippage, Rs1L convention.
Six selector arms x M in {10,20} x N in {100,160}, plus two controls.

**P0 harness check PASSES.** Control B0 (blanket long, every eligible name, every night, N=160, n=93,373) reads **-9.52 bps/night at t -35.1**, inside the pre-registered [-12, 0] band and consistent with §14i's -5.6 on PIT-100.
The harness agrees with a published repo result, so the rest of the grid is interpretable.

| arm | selector | best cell | n | net bps | t | 2022 | drop-top-10 |
|---|---|---|---:|---:|---:|---:|---:|
| B1 | top M by residual return (momentum) | M=10 N=100 | 6160 | **+6.48** | **4.84** | **-7.97** | **-1.45** |
| B4 | top M by relative volume | M=10 N=100 | 6160 | +5.02 | 3.52 | -2.18 | +0.18 |
| B5 | equal-weight composite | M=10 N=100 | 6160 | +4.71 | 3.73 | -7.57 | -1.69 |
| B2 | bottom M by residual return (reversal) | M=20 N=100 | 12320 | -7.11 | -8.20 | -8.49 | -8.92 |
| B3 | top M by delivery percentage | M=10 N=100 | 6160 | -10.26 | -11.11 | -15.15 | -11.89 |
| B6 | momentum restricted to low-vol | M=10 N=160 | 6160 | -7.52 | -8.16 | -13.58 | -9.57 |

**Predictions: P4 PASS, P6 PASS, P5 PASS BUT INVERTED, P7 FAIL.**

- **P4 (selectivity pays)** holds cleanly: B1 at M=10 earns +6.48 bps against **-0.11 at M=20**. Halving the selection count moves the arm from zero to positive, so the ranking does carry information.
- **P6** holds: the best candidate beats B0 by **16.0 bps**, above the 15 bps bar.
- **P7 FAILS and is the kill.** B1's +6.48 becomes **-1.45 (t -1.17)** once its ten largest contributors are dropped: ADANIGREEN, ADANIPOWER, ADANIENT, PAYTM, SUZLON, IRFC, ADANIPORTS, BHEL, AMBUJACEM, VBL. That is the 2022-24 Adani-and-PSU run, which is precisely the midcap-bull artifact the house holdout convention exists to catch. B1 also loses 2022 outright (-7.97, t -3.41), failing the every-year condition independently.
**The near-miss is B4, not B1, and it is the cell worth remembering.**
B1 has the highest t but fails two conditions.
**B4 (top 10 by relative volume, N=100) fails exactly one**: net +5.02 at t 3.52, and it **passes drop-top-10 at +0.18**, the only arm in the grid that does.
Its single failure is 2022 at **-2.18 bps**, a small negative against B1's -7.97.
So the arm whose edge is genuinely diversified across names is a relative-volume selector, not a momentum selector, and it misses the gate by roughly two basis points in one calendar year.
That is a narrow, honest miss and it is the strongest candidate this study produced.
It is NOT to be re-run with a tweaked definition to get 2022 over the line; that is the selection-rule editing that pre-registration exists to prevent (lesson #17).
If it is pursued, it needs its own pre-registration and its own OOS read.

- **P5 is monotone, which the prediction demanded, but runs BACKWARDS.** Overnight net bps by same-day delivery-percentage quintile, N=160: Q1 (lowest delivery) **-5.22**, Q2 -8.46, Q3 -10.27, Q4 -11.06, Q5 (highest) **-12.41**, with t from -7.2 to -22.6 and n around 18,000 per bucket. The gradient is clean, large and highly significant, and its sign says **high delivery percentage predicts WORSE overnight returns**, not better. Arm B3 ranked on the wrong end of a real effect.

**What the delivery finding actually is, and why it does not become a strategy.**
This is the first time `DELIV_PER` has been used as a signal anywhere in this repo, and it is not noise: a monotone five-bucket gradient of 7.2 bps at t -22 is as clean a cross-sectional reading as this repo has produced.
Read economically, high delivery means a larger share of the day's volume was genuine transfer of ownership, and those names give back more overnight.
But **every quintile is negative**, including the best one, because the blanket overnight book loses 9.5 bps a night.
Ranking on low delivery moves a losing book from -12.4 to -5.2; it does not make it positive.
The gradient is a real conditioning variable with no standalone edge, and it is recorded here so a future study can use it as an overlay rather than rediscover it as a selector.

**B7 mirrored short**, run to satisfy hard rule 5 and not eligible for selection: **-55.41 bps at t -41.2**.
The ninth independent short-side failure in this repo, and by some distance the worst.

**Diagnostics.** B1's selection skews slightly high-volatility (atr_pct 0.0291 versus universe 0.0265) and sits far closer to its 20-day high (dist_hi 0.99 versus universe 2.13). It buys names that have already run.

### 27b. Family A - cash-intraday cross-sectional residual reversal - REJECTED, and the sign is inverted

Formation at 11:15 or 12:15, beta-residualised against NIFTY, long the bottom decile, short the top decile in the LS cells, exit 15:15, cash-intraday costing, `TIERS_CASH` slippage, PIT top-100.

**P3, the pre-registered arithmetic kill-switch, fails on sign rather than on magnitude.**
The best LS cell's gross spread is **-41.8 bps**. The prediction required at least +40 bps of reversal; what the data shows is 41.8 bps of **continuation**.

Every one of the eight cells is negative on net bps per leg, ranging -25.5 to -34.1, at t from -10.5 to -25.8.
P1 (reversal monotone in extremity) is **False** at both formation times.
P2 (later formation reverts less) is **False**.
No cell satisfies any of the four §7 conditions. Eligible cells: none.

**The zero-cost diagnostic settles what kind of failure this is, and it is the sharpest kind.**
Stripped of all costs and all slippage, the LS book still reads **-3.84 bps/leg (t -3.03)** at 11:15 and -2.95 (t -2.71) at 12:15.
The verdict is **opposite effect, not absent effect**: the mechanism claim is wrong in direction, not merely too small to pay for.

**P1 returned False on its own terms while confirming the inverted effect is systematic.**
The prediction asked whether *reversal* strengthens with extremity; it does not, because there is no reversal.
But the *continuation* magnitude is cleanly monotone in extremity at both formation times: top 5% of `|e_i|` reads -28.89 bps gross, top 10% -26.19, top 20% -22.89 at 11:15, and -26.41 / -24.40 / -21.86 at 12:15.
Names that have already moved hard against their beta by midday keep moving that way into the close, and they do so more the harder they have moved.
This is a systematic intraday continuation effect, measured on 13,159 name-days, and it is the cleanest statement of the mechanism this study produced.

**Do not misread the -41.8 as a tradeable momentum edge in disguise.**
That figure carries slippage; the raw cross-sectional effect is the zero-cost -3.84 bps/leg, so the underlying momentum spread is only about **7.7 bps**, against roughly 18 bps/leg of measured cash slippage plus 7.06 bps statutory.
Flipping the book's sign converts a 29 bps/leg loss into a still-hopeless one.
The effect is real, signed toward continuation, and roughly a quarter the size of its own execution cost.

### 27c. What the two families jointly establish

1. **Intraday cross-sectional relative value is now refuted too, and it was the last untested intraday structure.** The repo's twelve-plus intraday failures were all directional single-name constructions; §12 killed cross-sectional alpha on the two-leg futures cost bar. Family A closes the remaining gap on the cheapest route in India. **Cash equity is finished as a vehicle for this repo, on all three routes, by measurement rather than by argument** (delivery in §26, intraday in §26 and here).
2. **Momentum beats reversal in the Indian equity cross-section at both horizons tested**, consistently: B1 (+6.48) over B2 (-7.11) overnight, and continuation over reversal intraday. This is a signed, reproducible reading, and it is the opposite of the crypto finding (§18: neither trend nor reversal is harvestable on perps).
3. **A high t-statistic bought with trade count does not survive concentration testing.** §7's design deliberately applied the registration bar at the selection stage, per lesson #17, and it worked exactly as intended: B1's t of 4.84 would have passed a naive t>=3 gate and was killed by drop-top-10 and by 2022. Had the gate been applied after selection instead of during it, this session would have spent an OOS read on an Adani-and-PSU artifact.
4. **The trade-count hypothesis behind this study is disproven as stated.** I16 was motivated by the observation that I6 misses the t>=3 bar for lack of power, and that a daily cross-sectional book generating 3,000-6,000 IS trades would buy that power. It does buy it, but the per-trade edge that survives concentration testing is not there. **Power cannot manufacture an edge that concentration testing removes.**

**Files:** `backtest/i16_panel.py`, `backtest/i16_famA_bt.py`, `backtest/i16_famB_bt.py`.
Results `backtest/results/i16_fam{A,B}_is.json` and `.md`. Pre-registration `docs/PREREG-I16.md`.


## 28. I17 - I6 plus a participation overlay - REJECTED AT THE IS GATE (2026-08-23), OOS never read

**Pre-registration:** `docs/PREREG-I17.md`, locked before any code ran.
Motivation: I6 passes four of five house gates and misses only OOS t >= 3, at 2.75.
Closing a 0.25 t gap needs roughly +2 bps/trade, not a new strategy.
§27a had just produced the repo's one clean unused conditioner (delivery percentage, monotone across five quintiles at t -7.2 to -22.6), so the question was whether it survives on top of I6's selection.

**Construction.** I6's registered trade stream, fixed and not re-derived (`results/i6_pit160_trades_stt2026.json.gz`).
Overlay weights only. Ten cells: veto arms A (drop top-q delivery), tilt arms B (delivery), tilt arms C (delivery + relative volume), and two null controls N (a seeded permutation of arm B's own weight vector).
Weights floored at 0.1, capped at 2.0, renormalised within each day so daily gross notional is identical to I6's and no arm can win by levering up.
Script `backtest/i17_overlay_bt.py`, data `results/i17_overlay_is.json`.

**P0 PASSES.** Arm B at k=0 and arm A at q=0 both reproduce I6's registered IS +12.82 bps t 3.27 exactly.

### 28a. The mechanism partly survives, but not in the form §27a found

Delivery quintiles **inside I6's IS trades**:

| quintile | n | net bps | t |
|---|---:|---:|---:|
| Q1 (low delivery) | 346 | +9.92 | 0.84 |
| Q2 | 382 | +10.00 | 1.13 |
| Q3 | 381 | **+17.53** | 2.11 |
| Q4 | 334 | +15.03 | 1.83 |
| Q5 (high delivery) | 325 | **+1.62** | 0.21 |

`corr(D, pit_rank) = 0.064`, so delivery is **not** a covert liquidity-rank proxy (objection 3 cleared).

**P1 passed on its literal criterion and the criterion was too weak.**
P1 asked only whether Q1 out-earns Q5, and it does, 9.92 against 1.62.
But the gradient is **hump-shaped, not monotone**: the middle of the distribution pays best and both tails pay worst.
§27a's blanket-universe reading was cleanly monotone; inside I6's selection it is not.
The honest statement is that high delivery still marks the worst overnight names, but low delivery is no longer the best - I6's selection has already absorbed whatever the low end was carrying.
**Any future test of this conditioner must specify monotonicity across all buckets, not an endpoint comparison.**

### 28b. The tilt arms are indistinguishable from randomly permuted weights

| cell | n | weighted net bps | t | drop-top-10 |
|---|---:|---:|---:|---:|
| I6 reference | 1886 | 12.82 | 3.27 | - |
| **N_0.3 (null)** | 1886 | **13.16** | 3.33 | 4.87 |
| **N_0.6 (null)** | 1886 | **13.60** | 3.35 | 5.27 |
| B_0.3 | 1886 | 13.11 | 3.27 | 4.25 |
| B_0.6 | 1886 | 13.42 | 3.22 | 3.99 |
| C_0.3 | 1886 | 13.29 | 3.36 | 4.68 |
| C_0.6 | 1886 | 13.75 | 3.44 | 4.89 |
| A_0.2 (veto) | 1561 | 15.05 | 3.32 | 5.79 |
| A_0.4 (veto) | 1227 | **17.74** | 3.23 | 6.19 |

**P4 FAILS and it is the decisive result.**
The best tilt cell C_0.6 beats the null overlay N_0.6 by **0.155 bps**.
Arm B_0.3 is actually WORSE than N_0.3.
A random permutation of the same weight vector reproduces the tilt arms' entire apparent improvement over I6.
**The tilt carries no information.** Its +0.3 to +0.9 bps over I6 is a mechanical property of weight dispersion, not conditioning.

**Every tilt arm's improvement over I6 was inside null noise, and only a null control could have shown that.**
Without N in the grid, C_0.6 at +13.75 and t 3.44 would have read as a modest genuine improvement and would have been carried to an OOS read.

**P2 was scored PASS and the substantive reading is the reverse.**
P2 predicted tilting beats vetoing, on the argument that filtering cuts n and costs t.
On t alone that holds (C_0.6 at 3.44 over A_0.2 at 3.32).
But on information content it is exactly backwards: the veto arms beat the null by **4.1 bps** while the tilt arms beat it by 0.16.
**Vetoing carries the signal and pays for it in sample size; tilting keeps the sample size and carries nothing.**
The prediction was right about the mechanics of n and wrong about where the information was.

**Two caveats that weaken arm C's reading, both recorded rather than smoothed over.**

1. **The relative-volume axis was inactive on 46% of trades.** `V` is only computable without look-ahead when the entry is at or before 12:15; **860 of 1,886 IS trades** entered later and fell back to weight 1.0 on that axis (828 after 12:15, 32 with NaN volume ratios). A further 118 fell back on the delivery axis for missing `deliv_per`. So arm C was effectively arm B on roughly half the sample, and "two-axis" overstates what was tested. Any future two-axis overlay on this signal needs a `V` definition that is computable at an arbitrary intraday entry time, not one pinned to fixed panel checkpoints.
2. **`docs/PREREG-I17.md` §4 says "eight selectable cells" while its §3 arms table defines six.** The six literal combinations were run and the discrepancy was flagged rather than resolved by inventing two cells. This is an authoring error in the pre-registration, recorded here because a locked document's internal inconsistency is exactly the kind of thing that gets quietly reinterpreted after seeing results.

**One genuinely encouraging number, which still does not clear the gate.**
The delivery veto substantially repairs I6's weakest year.
Per-year IS net bps: **A_0.4 reads 2022 +7.87 / 2023 +29.71 / 2024 +14.17** against I6's own 2022 +0.5.
I6's 2022 fragility, flagged repeatedly in this repo and in `VEHICLE-DECISION.md`, is concentrated in high-delivery names.
That is the most tradeable-looking fact this study produced, and it is not enough: t still stalls at 3.23 because the veto costs 35% of the sample.

### 28c. Two cells missed on margins set in advance, and were not rescued

| cell | fails | by |
|---|---|---|
| A_0.2 | condition 5 only (beat both nulls by >= 1.5 bps) | margin **1.453** against 1.500 - short by **0.047 bps** |
| A_0.4 | condition 2 only (IS t >= 3.3) | **t 3.23** against 3.30 - short by **0.07** |

Both pass the other four conditions, including all three IS years positive and drop-top-10 positive.
**Neither threshold was moved.**
The 3.3 bar was set deliberately above I6's own 3.27 so a cell could not qualify by reproducing I6, and the 1.5 bps null margin was fixed before any control was run.
Loosening either after seeing these numbers is precisely the post-hoc rule editing that pre-registration exists to prevent (lesson 25).
**Verdict: REJECTED AT THE IS GATE. The OOS split was not read.** `I17` is a consumed label holding no row.

### 28d. What this establishes

1. **The delivery conditioner is real at the universe level and largely spent inside I6's selection.** I6 already selects symbol-days in a way that captures most of what delivery percentage was marking. The exception is the top quintile, which is genuinely bad (+1.62 bps against a +12.82 book) and which arm A profitably removes.
2. **A veto on high-delivery names is the one thing here that carries measurable information**: dropping the top 40% by delivery takes I6's IS trades from +12.82 to +17.74 bps, beats the null by 4.1 bps, and improves drop-top-10 from 4.25 to 6.19. It does not clear the gate because n falls from 1,886 to 1,227 and t stalls at 3.23. This reproduces the I4/I5 finding in §14 B on a new axis: **filters raise bps per trade and do not raise t, because they buy edge with sample size.** That is now three independent confirmations and should be treated as a structural property of this signal family, not a coincidence.
3. **Null controls belong in every overlay and weighting study, not only in signal studies.** This is the second time in the repo a null control has overturned an apparently positive reading (I7 in §16 was the first). A weighting scheme is exactly the kind of change that produces a small improvement for mechanical reasons, and only a permuted-weight control separates that from information.
4. **I6's t-gap was not closed.** After two pre-registered attempts in one session (I16's two families, I17's overlay), I6 remains at OOS t 2.75 and remains the repo's best candidate. Nothing found here changes its status or its standing decision to stay at paper.

**Files:** `backtest/i17_overlay_bt.py`, `backtest/results/i17_overlay_is.{json,md}`, pre-registration `docs/PREREG-I17.md`.


## 29. I18 - I6 with its ADX gate removed - IS GATE PASSED, OOS READ SPENT, FAILS THE REGISTRATION BAR (2026-08-23)

**Pre-registration:** `docs/PREREG-I18.md`, locked before any code ran.
**The first idea this session to pass an IS gate and reach an OOS read.**
It fails the registration bar on the same gate I6 fails, and by a similar margin.

**Hypothesis.** Cross-cutting lesson 29, confirmed three times (I4, I5, I17 arm A), says filters on this signal family raise net bps and never raise t, because they buy edge with sample size.
The reverse had never been run.
I6 hard-filters its own events at **ADX(14) >= 20 and break-bar volume ratio >= 1.5** - verified directly, minimum ADX in the stream is 20.01 and minimum `vr` is 1.50, so nothing below exists in any saved artifact.
Those thresholds were selected in §10 on IS for their effect on net bps, and were never evaluated for their effect on t, which is the only gate I6 now fails.
**This is the one attempt in this session that removes constraints rather than adding them**, so a winner is simpler than I6, not more fitted.

**Where the gates live:** `smc_bt.py:229-230` (`vr`) and `smc_bt.py:231-232` (`adx`), inside `simulate()`'s admission loop, not `build_events()`.
`build_events()` emits every candidate unconditionally.
Because `simulate()` carries `busy_until` / `last_entry_day` state in arm-dependent order, a superset-then-filter shortcut is not sound by construction; all 12 cells were run as genuine separate `simulate()` calls sharing one `prep` + `build_events` per symbol.
Full 210-symbol, 12-cell run: **21 seconds**.

### 29a. P4 - the excluded signals are positive, and there are more of them than I6 keeps

| subset (IS, PIT-160, fully costed) | n | net bps | t |
|---|---:|---:|---:|
| everything I6's gates EXCLUDE | **2,660** | **+5.48** | **2.14** |
| ADX < 20 only (volume passes) | 560 | **+11.59** | 1.88 |
| vr < 1.5 only (ADX passes) | 1,611 | +4.62 | 1.42 |
| both fail | 489 | +1.30 | 0.24 |

§9 predicted a negative P4 as the single most likely outcome. It is positive.
I6 discards **2,660 positive-edge trades to keep 1,886**, and the ADX-only exclusions earn +11.59 bps, nearly I6's own +12.83.

### 29b. The IS grid - I6's own configuration is the global minimum of t in its own grid

t-surface, IS, PIT-160:

| ADX \ vr | off | 1.25 | 1.5 |
|---|---:|---:|---:|
| **off** | 3.86 | 3.75 | **3.76** |
| 10 | 3.82 | 3.73 | 3.75 |
| 15 | 3.67 | 3.72 | 3.73 |
| 20 | 3.49 | 3.45 | **3.27 (I6)** |

**All 11 relaxed cells beat I6's IS t of 3.27.** The surface is smooth, monotone down every column as ADX tightens, with no lone spike.

**The two gates do completely different jobs, and only one earns its place.**
Every cell with `vr` relaxed below 1.5 fails the all-years condition on a negative 2022; ADX relaxation never flips 2022's sign.
**The volume gate is load-bearing and the ADX gate is nearly vestigial**: at vr >= 1.5, removing ADX entirely versus setting it to 10 changes the book by 3 trades.

Eligible cells: `adxoff_vr1.5` (t 3.76), `adx10_vr1.5` (3.75), `adx15_vr1.5` (3.73).
**Selected by the pre-registered tie-break (highest IS t): ADX gate OFF, vr >= 1.5.** IS n=2,446, +12.54 bps, t 3.76.

### 29c. The OOS read, spent once

| condition | value | verdict |
|---|---|---|
| **OOS t >= 3** | **2.79** | **FAIL** |
| all five years positive | 2022 +1.16 · 2023 +20.40 · 2024 +14.28 · 2025 +9.30 · 2026 +21.09 | PASS |
| drop-top-10 positive | +4.39 (t 0.96) | PASS |
| beats null_flip | +12.96 against **-68.68** | PASS |
| beats null_random | +12.96 against **-16.71** | PASS |
| PIT universe, measured slippage | PIT-160, tiered | PASS |
| **OVERALL** | | **FAIL** |

OOS headline: **n=1,073, +12.96 bps, t 2.79, PF 1.27**, against I6's n=846, +14.6, t 2.75.
Exit mix: **96.6% time exits carrying 91.4% of net P&L**; TP and SL are 1.7% of trades each and nearly cancel (+45.9% and -37.3%). Unchanged from the family norm (§15).

**Why the pooled t stays under 3, diagnosed:** per-regime OOS reads BULL +24.97 (t 2.41, n=147), BEAR +31.26 (t 1.96, n=134), FLAT **+7.63 (t 1.43, n=792)**.
All three are positive, but **FLAT is 74% of the OOS sample and carries less than a third of the edge of either directional regime.**
The trades the relaxed gate admits land disproportionately in the flat regime, which is exactly where this signal pays least. That is the mechanical reason the sample-size gain did not convert into significance, and it is a more useful statement than "t moved 0.04".

**An adverse fact that must not be buried: I18 has LESS slippage headroom than I6.**
Break-even slippage is **11.45 bp/side IS and 11.66 OOS**, against I6's registered **15.09 IS and 15.91 OOS**.
Both clear the 4-14 bp schedule charged, but I18 gives up roughly 4 bp/side of margin against the single largest unmeasured risk in this whole family.
The marginal trades the ADX relaxation admits are thinner-edged, so a book built on them is more fragile to a slippage model that has never been checked against a real fill.
**On this axis I18 is worse than I6, and it partly offsets the realistic-config return advantage in §29d.**

**Methodology note:** `i7_core.py`'s null-control pattern is crypto-only and had no NSE-futures equivalent in the repo, so `null_flip` was built directly on `smc_bt`'s `prep` / `build_events` / bracket-walk path with the direction inverted and the stop mirrored. `null_random`'s n differs slightly from the real arm (1,084 against 1,073) because drawing entry bars uniformly over each symbol's timeline changes which symbol-year pairs clear PIT-160. Expected, not a defect.

**Relaxing bought exactly what it promised and it was not enough.**
n rose 846 to 1,073 (+27%), mean fell 14.6 to 12.96 (-11%), and t moved **2.75 to 2.79**.
The two effects very nearly cancelled.

### 29d. The tradeable comparison, which is the one that matters

| metric, OOS | I6 | I18 |
|---|---:|---:|
| net bps / trade | +14.6 | +12.96 |
| t | 2.75 | **2.79** |
| n | 846 | **1,073** |
| Rs50L equal-notional, return / \|maxDD\| | **7.95** | 7.77 |
| Rs50L realistic, 1 lot/name, k=6: return | +14.8% | **+17.0%** |
| Rs50L realistic, k=6: maxDD | **-3.6%** | -3.8% |
| 2022 (the known fragility) | +0.5 | **+1.16** |

**The two conventions disagree, and that is the honest headline.**
On I6's registered equal-notional convention, I18 raises t and **lowers** return per unit of drawdown, 7.95 to 7.77 - precisely the outcome PREREG §7 item 6 was written to catch, and it means the extra trades are not free.
On the configuration actually reachable at Rs50L (1 lot per name, k=6 concurrency, `VEHICLE-DECISION.md` §2), I18 returns **+17.0% against I6's +14.8%** for 0.2 points more drawdown, a ratio of 4.47 against 4.11.
Concurrency is unchanged in the middle of the distribution (median 2, p90 6, same as I6) but the tail is fatter: 57 of 354 OOS days exceed k=6, and 116 of 1,068 signals are skipped by the cap.

**Verdict: I18 gets a `DEAD` row.** It spent an OOS read on the house convention, so it earns an ID and a row, unlike I16 and I17. It fails the registration bar on OOS t.

### 29e. What this establishes

1. **Lesson 29 reverses, and lesson 6 is now narrower than it was written.** Relaxing filters does raise t on this family - every one of 11 relaxed cells beat I6's IS t. But lesson 6 said trend-existence gates (ADX >= 20) help; the correct statement now is that **the volume gate helps and the ADX gate does not**. ADX >= 20 has been carried since §10 and costs 560 trades worth +11.59 bps each while contributing nothing 2022 could not get from the volume gate.
2. **I6's registered configuration is t-suboptimal within its own parameter grid**, and has been since it was built. That is not a bug in I6; it is a consequence of §10 selecting on net bps per trade at a time when the t-stat was not the binding gate. It became binding only when the Budget 2026 STT hike pushed OOS t to 2.75.
3. **Sample size and per-trade edge trade off almost exactly here.** +27% n against -11% mean moved t by 0.04. Any future attempt to reach t >= 3 on this signal by adjusting the admission threshold is fighting a flat exchange rate and should not be expected to work.
4. **The gap is now closed from both directions and remains open.** Adding a filter (I17: +17.74 bps, t 3.23 IS) and removing one (I18: +12.54 bps, t 3.76 IS, 2.79 OOS) both fail the same OOS gate. **The t >= 3 bar is not reachable by admission tuning on this signal.** Reaching it needs a different signal or a longer OOS window, not a different threshold.
5. **The nulls were beaten by an enormous margin** (+12.96 against -68.68 flipped and -16.71 randomised), so the signal is unambiguously real. I18 fails a significance bar, not a validity test.

**Files:** `backtest/i18_relax_bt.py`, `backtest/i18_relax_run.py`, `backtest/results/i18_relax_is.json`, `backtest/results/i18_oos_read.json`, `backtest/results/i18_events_all210_slip3.json.gz`. Pre-registration `docs/PREREG-I18.md`.

**Per PREREG-I18 §0, this line of attack stops here for the session.** That cap was written into the pre-registration before any result was seen, precisely so a fourth attempt could not be justified after the fact.


> **Note on 2.75 vs 2.76 (verified 2026-08-23, both correct).**
> I6's OOS t appears as **2.75** in `results/i6_stt2026_summary.json` (the registered figure, quoted throughout `STRATEGY-REGISTRY.md`) and as **2.76** in `results/equity_route_cmp.json` and in §30's re-derivation.
> The two come from different pipelines rounding at different points, not from a disagreement about the data: n=846 and net +14.6 bps are identical in both.
> Neither figure is a typo and neither was edited to match the other. Any conclusion in these sections is unaffected at the third significant figure.

## 30. Is the t >= 3 gate measuring the strategy or the calendar? (2026-08-23) - a decision for the owner, not a result

Written after §29 closed the last lever on I6's t-stat. Nothing new was backtested; this re-reads figures already computed, and its purpose is to put one methodological choice in front of the owner rather than to argue a strategy past a gate.

**Both surviving candidates are strongly significant on the full sample and fail only on the holdout alone:**

| | IS n | IS t | OOS n | OOS t | **FULL n** | **FULL t** |
|---|---:|---:|---:|---:|---:|---:|
| I6 | 1,886 | 3.27 | 846 | 2.76 | 2,732 | **4.23** |
| I18 | 2,446 | 3.76 | 1,073 | 2.79 | 3,519 | **4.66** |

**The edge did not decay out of sample. It improved.**
I6's mean per-trade net is **+12.83 bps IS and +14.62 OOS**; I18's is +12.54 IS and +12.96 OOS.
Per-trade dispersion also fell slightly (I6 sd 170.3 IS to 154.3 OOS).
The OOS t-statistic is lower than the IS one **purely because the OOS window holds fewer trades**, not because the strategy weakened.

**How much more holdout would clear the gate, at the edge already observed:**

| | OOS n now | OOS n for t = 3 | multiple | implied OOS length |
|---|---:|---:|---:|---:|
| I6 | 846 | 1,002 | 1.18x | ~1.8 years |
| I18 | 1,073 | 1,243 | 1.16x | ~1.7 years |

The OOS window is currently **1.5 years** (2025-01-01 to 2026-07-03, the end of the 1m archive).
Both candidates need roughly **three to four additional months** of holdout at their measured edge.

**What this means, stated carefully.**
A `t >= 3` bar applied to the holdout alone is partly a statement about how much holdout happens to exist.
The same strategy, unchanged, would have passed this gate had the archive run to late 2026.
That is a property of the calendar, not of the edge.

**The counter-argument, which is strong and is why the bar exists.**
This repo adopted a strict holdout convention because it was burned precisely here: §3's daily 4-condition swing strategy showed IS PF 1.61 and died at OOS PF 0.86, and §16's I7 survived five categories of adversarial IS attack before failing its single OOS read.
A bar that can be argued down after the fact is not a bar.
Loosening it because a favoured candidate lands just under is exactly the failure mode the convention prevents, and **nothing in this section should be read as a recommendation to loosen it.**

**The trap in simply waiting.**
Re-reading the holdout each time it grows is itself repeated testing, and a strategy re-examined every quarter will eventually clear any fixed bar by chance.
The principled version is to **fix one future date now, in advance, and read once at that date.**

**Recommended decision, for the owner:**
- Keep I6 at paper, unchanged. Its status does not move on the strength of this section.
- **Pre-commit to a single re-read** when the 1m archive extends to **2026-12-31**, giving a 2.0-year OOS window with an expected n near 1,130 for I6. Write the date and the read protocol down before the data arrives.
- Treat that as the deciding read. If I6 clears t >= 3 there, it clears honestly on a pre-committed test. If it does not, the gate has been failed twice on a growing sample and the candidate should be demoted rather than re-examined a third time.
- The paper phase runs regardless, and it resolves the participation-rate slippage model, which remains this family's largest unmeasured risk and matters more than the t-statistic.

### 30a. How much information is the t >= 3 gate actually carrying? (bootstrap of the spent read)

Added after §30, and it changes how §30's recommendation should be read.
This is a **bootstrap of an already-spent OOS read**, 10,000 resamples with replacement, seed 0. It is not a new read and it selects nothing; it quantifies the sampling uncertainty in a number already recorded.

| | OOS t (point) | 95% CI | P(t >= 3.0) | P(t <= 0) |
|---|---:|---|---:|---:|
| I6 | 2.76 | **[0.86, 4.66]** | **40.7%** | 0.20% |
| I18 | 2.79 | **[0.90, 4.71]** | **41.5%** | 0.19% |

**Two things follow, and they point in opposite directions.**

1. **The edge is very well supported.** P(t <= 0) is **0.2%** for both. Whatever else is true, the probability that these strategies have no edge at all is negligible. That is consistent with the null controls being beaten by 80+ bps.
2. **The t >= 3 gate carries far less information at this sample size than its use implies.** The 95% interval on I6's OOS t runs from **0.86 to 4.66**. Resampling the same trades, the same strategy passes the gate **41% of the time and fails it 59%**. A test whose outcome is close to a coin flip on resampled data is not cleanly separating strategies that clear a bar from strategies that do not.

**This is NOT an argument to lower the bar, and it must not be used as one.**
A noisy test is not a wrong test. The bar exists because §3 and §16 showed that IS performance predicts nothing, and a wide CI on the holdout is precisely why the holdout must be respected rather than argued with.

**What it does change is the diagnosis.** §29 concluded "the t >= 3 gate is not reachable by admission tuning on this signal". The bootstrap sharpens that: at n=846, **no amount of admission tuning could reliably move a statistic whose own 95% interval is nearly 4 t-units wide.** I18 moved the point estimate by 0.03 against a CI width of 3.8. The three failed attempts (I16, I17, I18) were not defeated by a subtle property of the signal; they were attempting to move a number dominated by sampling noise.

**Consequence for the plan.** It strengthens §30's recommendation rather than weakening it. The binding constraint is **sample size**, and the only thing that fixes sample size is time. Engineering effort spent moving a point estimate inside a 3.8-wide interval is wasted effort, which is the honest retrospective verdict on this session's second half.

**Consequence for future work.** Any strategy in this repo judged on a per-trade t-stat at n under roughly 1,000 should have its bootstrap CI reported alongside the point estimate. Quoting `t = 2.79` without `[0.90, 4.71]` overstates how much has been measured.

**What must not happen:** reading the holdout again before that date, or reading it repeatedly as the archive grows. Both convert a genuine test into a foregone conclusion.


## 31. The gate outcome is COSTING-CONVENTION dependent, and the deciding input does not exist (2026-08-23)

The single most consequential finding of this session, and it arrived last, by checking an assumption every earlier section had inherited without question.

**Everything in §26-§30 used the Rs1L house convention.** `docs/VEHICLE-DECISION.md` §1, written 2026-08-20 and therefore BEFORE this session, had already established that this convention **mis-costs the strategy**: at Rs1L the flat Rs20/order brokerage is a large fixed toll, while at a real futures lot (median Rs6.40L on I6's trades) it amortises away. That document states plainly that I6 is "+21.1 bps OOS at t 3.97, not +17.6 at t 3.32."
That correction was never propagated into the registry's headline figures, and this session ran three pre-registered attempts against the mis-costed number without re-checking it.

### 31a. Re-priced at the size actually traded, post-STT-hike

Identical trades, identical PIT-160 universe, identical tiered slippage, identical current STT. The only change is notional per position: one real futures lot instead of Rs1L.

| | sizing | IS n | IS net | IS t | OOS n | OOS net | **OOS t** |
|---|---|---:|---:|---:|---:|---:|---:|
| I6 | Rs1L (house conv.) | 1886 | +12.8 | 3.27 | 846 | +14.6 | 2.76 |
| **I6** | **1 futures lot (real)** | 1869 | +16.5 | 4.18 | 842 | **+18.1** | **3.41** |
| I18 | Rs1L (house conv.) | 2446 | +12.5 | 3.76 | 1073 | +13.0 | 2.79 |
| **I18** | **1 futures lot (real)** | 2426 | +16.4 | 4.89 | 1068 | **+16.5** | **3.55** |

**At the size actually traded, both clear the t >= 3 gate. The full battery, spot proxy, real lot:**

| gate | I6 | I18 |
|---|---|---|
| net > 0 | +18.1 PASS | +16.5 PASS |
| **OOS t >= 3** | **3.41 PASS** | **3.55 PASS** |
| all five years positive | 2022 +4.6 · 2023 +26.6 · 2024 +16.2 · 2025 +12.9 · 2026 +30.0 **PASS** | 2022 +5.3 · 2023 +23.7 · 2024 +18.3 · 2025 +13.0 · 2026 +24.3 **PASS** |
| drop-top-10 positive | +9.00 PASS | +7.87 PASS |
| beats both nulls | n/a (not re-run) | +16.5 vs -68.7 / -16.7 **PASS** |

Note that the Rs1L convention was also suppressing 2022, the year flagged as I6's fragility throughout this repo: at real lot size 2022 reads **+4.6** rather than +0.5.

### 31b. And the correction that goes the other way, which cancels it

`VEHICLE-DECISION.md` §3 documents a second correction of comparable size and opposite sign, and it must be applied in the same breath or the above is cherry-picking.

**Every futures backtest in this repo runs on CASH 1-minute bars.** There is no expired-futures 1m data in India for retail. Stock futures trade rich (median basis +22.8 bps of spot) and that premium decays; on I6 entry days it decays at -7.18 bps/day against a -1.74 baseline. A long futures position eats that decay.

Re-run today at real lot size under the current STT (`vehicle_bt.py basis`):

| | n | net bps | t |
|---|---:|---:|---:|
| IS 2022-24, spot proxy | 1886 | +16.3 | 4.16 |
| IS 2022-24, **+ real basis** | 1361 | **+2.8** | **0.67** |
| OOS 2025-26, spot proxy | 846 | +18.6 | 3.50 |
| OOS 2025-26, **+ real basis** | 752 | **+12.8** | **2.36** |

With the basis drag applied, OOS t falls to **2.36** and IS 2022 goes to **-10.0**. Both gates fail.

### 31b-bis. The basis correction's dropout is NOT random, and it invalidates the IS reading

The basis figure can only be computed for trades where the near-month contract is measurable on BOTH the entry and exit date and does not roll in between. Coverage is **72% IS** (1,361 of 1,886) and **89% OOS** (752 of 846). Nobody had asked whether the dropped trades resemble the kept ones. They do not.

Spot-proxy net bps at real lot size, split by whether the basis was measurable:

| split | covered n | covered spot-proxy | dropped n | dropped spot-proxy | gap |
|---|---:|---:|---:|---:|---:|
| **IS** | 1,361 | **+7.32** (t 1.79) | 525 | **+39.57** (t 4.28) | **+32.25** |
| OOS | 752 | +19.98 (t 3.65) | 94 | +7.32 (t 0.39) | -12.66 |

**In-sample, the trades the basis correction silently discards are more than five times better than the ones it keeps.**

**This decomposes the apparent IS collapse into two different things, only one of which is a basis drag.**

| step | IS net bps | what it is |
|---|---:|---|
| full sample, spot proxy | +16.3 | the measurement |
| restricted to basis-covered trades, still spot proxy | **+7.32** | **pure selection effect, -9.0 bps** |
| covered trades, basis applied | +2.8 | actual basis drag, **-4.5 bps** |

So of the -13.5 bps that §31b's IS row attributes to the basis, roughly **two thirds is a selection artifact of the coverage filter and only about one third is basis**. The headline "IS falls to +2.8 at t 0.67, 2022 goes to -10.0" is therefore **not** a fair statement of what the basis does to I6. It is mostly a statement about which trades happen to be measurable in the early sample, where `bhav_full` coverage is thinnest and rolls are most often unresolvable.

**The OOS reading is far more trustworthy** at 89% coverage and a smaller, opposite-signed gap. Measured apples-to-apples on the same 752 covered trades: spot proxy **+19.98 (t 3.65)** against basis-corrected **+12.8 (t 2.36)**, a genuine drag of about **7.2 bps** that does take t below 3 on that subsample.

**Net effect on §31c's band.** The lower endpoint (2.36) survives as a real OOS reading, so the band stands. But the claim that the basis destroys I6's in-sample edge does not survive: that number is dominated by a coverage artifact. **Anyone re-reading §31b must not quote the IS basis row as evidence of anything about the basis.**

### 31b-ter. I18 with the basis applied - the gap I left open, now closed

§31b measured the basis correction on I6 only. I18 carries 27% more trades, so it was an open question whether the extra sample rescues it. It does not, and the reason is structural.

**OOS, real futures lot, basis-corrected, restricted to basis-covered trades so the comparison is apples-to-apples:**

| | covered n | spot proxy | + real basis | drag | verdict |
|---|---:|---:|---:|---:|---|
| I6 | 748 (89%) | +19.41, t **3.55** | **+12.29, t 2.26** | -7.12 | FAIL |
| I18 | 955 (89%) | +18.28, t **3.80** | **+11.35, t 2.37** | -6.92 | FAIL |

Per-year basis-corrected: I6 2025 +5.8 / 2026 +26.3; I18 2025 +7.4 / 2026 +19.6. Both positive, both years, both strategies.

**The drag is essentially identical on the two strategies (-7.12 against -6.92 bps), and that is the structural point.** The basis drag is a **per-trade cost**, so adding trades cannot dilute it - it scales the mean down by a near-constant amount regardless of n. I18's larger sample raises the spot-proxy t from 3.55 to 3.80, and after the basis both land within 0.11 of each other at 2.26 and 2.37.

**This closes the question that this session's five attempts were all circling.** Every route to t >= 3 on this signal family runs through the basis, and the basis is:

- **the same size for every variant tested** (about 7 bps OOS),
- **not reducible by admission tuning** (I18 removed a gate: drag unchanged),
- **not reducible by filtering on the basis itself** (I20: the filter works but is contaminated by alpha selection, §33),
- **and not measurable to better than an upper bound** with data available to Indian retail.

**Both strategies clear every house gate on the spot proxy at real lot size and neither clears t >= 3 once the measured basis is subtracted.** That is the complete and final state of this question as of 2026-08-23.

### 31c. The honest position

**The t >= 3 gate is not a property of the strategy alone. On this signal it is decided by which of two documented, real, opposite-signed corrections you apply:**

| costing | I6 OOS t | verdict |
|---|---:|---|
| Rs1L house convention (registry standard, known to mis-cost) | 2.76 | fails |
| **Real futures lot** (brokerage amortises correctly) | **3.41** | **passes every gate** |
| Real lot **+ real basis** (basis is an UPPER bound on the drag) | **2.36** | fails |

The honest band for I6's OOS t is **2.36 to 3.41**, and the gate sits inside it.

**Neither endpoint is the answer, and the deciding measurement cannot be made with data that exists.** The basis figure is measured close-to-close, a window strictly longer than the trade (mid-afternoon entry to next-day open), so it is an upper bound on the true drag by construction. Settling it requires intraday futures data, which `DATA-INVENTORY` §3 records as unavailable from any Indian retail source.

**Correction to the paragraph originally written here.** This section first called the real-lot reading "post-hoc convention shopping" and deferred to the Rs1L figure. That was over-conservative and is wrong on the record: **`VEHICLE-DECISION.md` §5 decision 4, dated 2026-08-20, already states "The house Rs1L costing convention should be retired for anything sized in futures. It charges a cost the strategy would not pay."** Using real lot size is therefore the STANDING DOCUMENTED RECOMMENDATION of this repo, made before this session and independent of any result here. It is not shopping.

**What that changes, and what it does not.** It removes the objection to the real-lot column, so I6's honest OOS on the recommended convention is **+18.1 bps at t 3.41** on the spot proxy. It does NOT remove the basis drag, which is real and measured at about 7.2 bps OOS on an apples-to-apples subsample (§31b-bis). Applying both gives **t 2.36**.

**`VEHICLE-DECISION.md`'s own published band mixes conventions and should be read with care.** Its 2026-08-23 re-verification quotes I6's honest OOS as "t 2.36-2.75", where 2.36 is real-lot-plus-basis and 2.75 is Rs1L-without-basis. That upper endpoint uses the very convention decision 4 retires. **The internally consistent band, real lot throughout, is t 2.36 (with basis) to t 3.41 (spot proxy)** - the figure quoted in §31c.

**What it does establish, and it is the actionable part:**

1. **The three failed attempts of this session (I16, I17, I18) were optimising against a costing convention already documented as wrong.** Combined with §30a's finding that the target statistic was noise-dominated anyway, the correct retrospective is that the entire second half of this session attacked a mis-specified target. That is a process failure, not a data failure, and the fix is procedural: **re-derive the costing convention before optimising against a gate, not after.**
2. **`VEHICLE-DECISION.md` §3's standing recommendation is now confirmed under the new STT schedule.** It said I6's status should be "capital candidate pending a measured fill AND a basis-corrected re-read". That is exactly right, and the basis question - not the t-statistic - is the binding open item.
3. **The paper phase resolves both open items at once.** A real fill measures the slippage model AND the basis simultaneously, because a live futures fill is a futures price, not a proxied cash price. **This is now the single highest-value action available, and no further backtesting can substitute for it.**

**Files:** re-priced inline from `results/i6_events_all210_slip3.json.gz` and `results/i18_events_all210_slip3.json.gz` using `results/fut_lot_sizes.json`; basis via `backtest/vehicle_bt.py basis`.
---

## 32. I19 - delivery-cost horizon amortisation of the I6 signal - REFUTED AT THE IS GATE (2026-08-23), OOS never read

The last untested structural adaptation of the winning family to the EQUITY market. §26 left o1-on-delivery net-negative (-10.6 bps): the ~27 bps delivery round trip is a FIXED toll regardless of hold length, so the only rescue never tried was lengthening the hold to amortise that toll over more gross edge. This is distinct from §14h, which swept holding horizons under FUTURES costing, where costs already amortise; here the question is whether N-day holds can outrun the delivery tax itself.

**Method.** Reused the committed event streams behind §14h (`results/i6_horizon_all210_slip3.json.gz`; its o1 arm is set-identical to the registered baseline), repriced via `i6_costs.reprice()` at PIT-160 with `TIERS_CASH` slippage; statutory costs via `engine.costs.delivery_btst_rt` at Rs1L notional. Exits are day-N-open, N in {1, 2, 3, 5}, o1 being the registered next-open control. **Control check PASSED:** o1 reads n 1884, -10.57 bps, t -2.70 against §26's n 1886, -10.6, -2.72; the delta is Dec-24 straddles excluded from the stream. **No OOS data was touched:** 2025 onward is never computed, hard-stopped in code.

| exit | n | net bps | t | PF | gross | medH (d) | 2022 | 2023 | 2024 | drop-top-10 | TP%/SL%/time% |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| o1 ctrl | 1884 | -10.57 | -2.70 | 0.83 | 16.8 | 1 | -23.0 | -0.1 | -10.7 | -18.98 | 1.6/2.2/96.2 |
| o2 | 1880 | -13.84 | -2.42 | 0.86 | 13.5 | 2 | -34.7 | +9.2 | -19.6 | -23.33 | 8.3/10.4/81.3 |
| o3 | 1876 | -8.21 | -1.18 | 0.93 | 19.2 | 3 | -31.8 | +16.5 | -13.4 | -22.50 | 13.4/18.0/68.6 |
| o5 | 1857 | +0.67 | +0.08 | 1.00 | 28.1 | 4 | -37.4 | +37.0 | -4.1 | -15.86 | 22.5/29.3/48.2 |

Gross includes TIERS_CASH slippage; net additionally carries the statutory delivery RT.

**Reading: the amortisation mechanism is real but exactly consumed.** Gross rises sublinearly 16.8 to 28.1 bps as median hold stretches 1 to 4 days - echoing §14h's futures-costing 33 to 63 - while the delivery toll is hold-length-invariant at ~27.4 bps. So o5 nets to zero (t 0.08) while carrying the worst drop-top-10 of the family's record (-15.86). And as N grows the bracket stops being decorative: TP exits climb 1.6% to 22.5% and SL exits 2.2% to 29.3%, pulling P&L toward exactly the TP/SL mix that §15 shows cancels.

**Verdict.** The pre-declared selection rule - every IS year positive, then highest t - selects NO cell, so the single OOS read is never spent. Label I19 is consumed with no registry row. As with I16's B4 cell (§27a), this must NOT be re-parameterised - longer N, looser brackets, universe trims - to chase 2023's +37.0; such a variant is a NEW strategy needing full IS-only selection plus one OOS read. With §26 and §27c this closes equity-market adaptation for the winning family on every structural route: o1 on delivery (§26), cash intraday (§26/§27b), and now extended-hold delivery (here).

**Files:** `backtest/i19_stage1_is.py`, `backtest/results/i19_stage1_is.json`.


## 33. I20 - basis-at-entry filter on I6 - REJECTED AT THE IS GATE (2026-08-23), OOS never read

**Pre-registration:** `docs/PREREG-I20.md`, locked before any code ran.
This is the experiment `VEHICLE-DECISION.md` §6 had listed as pending since 2026-08-20: *"skip signals where the basis is in its top quartile ... a free, data-available experiment ... Not yet run."*
It targets the basis drag, which §31 identified as the binding open item, rather than the t-statistic, which §30a showed is noise-dominated.

**ID note.** Locked as I19 and renumbered to **I20** before any result was recorded, because a **concurrent session in this same repository** consumed I19 for an unrelated experiment (§32) while this document was being written. Details in `PREREG-I20.md`'s header.

**Costing:** one real futures lot throughout, per `VEHICLE-DECISION.md` §5 decision 4. **P0 PASSES**: unfiltered baseline reproduces §31a exactly at n=1,869, +16.49 bps, t 4.183.

### 33a. P1 - the mechanism is REAL and cleanly monotone

Mean basis decay over the hold, by entry-basis cross-sectional percentile, IS, n=1,347 covered:

| entry-basis quartile | n | mean decay over hold |
|---|---:|---:|
| Q1 (cheapest futures) | 341 | **+8.66 bps** |
| Q2 | 314 | +0.11 |
| Q3 | 328 | -8.94 |
| Q4 (richest futures) | 364 | **-17.06 bps** |

Monotone across all four buckets, spanning **25.7 bps**.
`VEHICLE-DECISION.md` §3's mechanism claim is confirmed directly and at trade level: **when I6 fires on a name whose futures are already rich, the position eats the reversion; when it fires on a cheap one, the basis pays it.**
PREREG §7 predicted a flat gradient as the most likely outcome. It was wrong, decisively.

### 33b. And the filter still fails, on the condition designed to catch exactly this

| cell | n | skipped | spot-proxy net (t) | basis-corrected net (t) | 2022 | 2023 | 2024 |
|---|---:|---:|---:|---:|---:|---:|---:|
| baseline | 1869 | 0 | +16.5 (4.18) | +2.5 (0.61) | -10.1 | +12.2 | +3.0 |
| q0.75 | 1485 | 384 | +19.9 (4.52) | +8.5 (1.88) | -2.4 | +19.3 | +6.7 |
| q0.75 null | 1485 | 384 | +21.2 (4.68) | +7.0 (1.44) | -6.9 | +14.8 | +10.9 |
| q0.60 | 1260 | 609 | +22.5 (4.59) | **+13.9 (2.77)** | +8.2 | +17.7 | +15.0 |
| q0.60 null | 1260 | 609 | +18.6 (3.64) | +1.4 (0.25) | -13.4 | +15.3 | -0.3 |
| **q0.50** | 1138 | 731 | +24.9 (4.73) | **+17.0 (3.10)** | +10.5 | +21.3 | +17.9 |
| q0.50 null | 1138 | 731 | +19.9 (3.65) | +1.7 (0.29) | -12.3 | +15.6 | -1.0 |

**P3 PASSES** for all three arms (basis-corrected gain over baseline: +5.95, +11.44, +14.53).
**P4 PASSES** at q0.60 and q0.50, by +12.54 and +15.32 over their size-matched, month-stratified nulls. The nulls are crushed, so this is not a mechanical consequence of removing trades.

**P2 FAILS for all three arms, and P2 is the whole point of the design.**
The filter was required NOT to improve the spot-proxy number by more than 2 bps, because the spot proxy contains no basis and therefore cannot legitimately benefit from a basis filter. Observed spot-proxy improvement: **+3.4, +6.0, +8.4 bps.**

**Read plainly: the basis filter is substantially an alpha filter wearing a cost-shaped disguise.**
Entry basis is correlated with something that predicts the trade's spot return, so screening on it screens on setup quality. That is the move refuted three times already (lesson 29), and P2 existed precisely to catch it dressed up as cost avoidance.

Even setting P2 aside, the best cell's basis-corrected IS t is **3.10** against the pre-registered 3.8 bar. No cell is eligible on two independent grounds.

**Verdict: REJECTED AT THE IS GATE. The OOS split was not read.** `I20` is a consumed label holding no row.

### 33c. What survives, and it is not nothing

1. **The strongest single mechanism result of the session.** A 25.7 bps monotone gradient in basis decay across entry-basis quartiles is a clean, large, trade-level confirmation that I6 systematically enters when futures are rich. That is a real defect in the signal, now quantified, and it is the best available explanation for why the basis correction bites this family so hard.
2. **The basis is not usable as a filter, but it may be usable as an EXECUTION rule.** The distinction matters: a filter drops the trade and forfeits its alpha, which is why P2 fired. Delaying or repricing an entry when the contract is rich does not drop the trade. That is a paper-phase question about fills, not a backtest question, and it cannot be resolved here.
3. **P2 earned its place in the design.** Without it, q0.50 at basis-corrected +17.0 bps and t 3.10, crushing both nulls, would have looked like a genuine cost-avoidance win worth an OOS read. **The condition that killed it was written before the numbers existed**, which is the entire argument for pre-registration.
4. **Four families, four rejections, and every one failed a DIFFERENT pre-registered condition** (I16 on sign and concentration, I17 on the null, I18 on OOS t, I20 on the alpha-contamination guard). The gates are not a single blunt instrument being repeatedly tripped; each caught a distinct real defect.

**Files:** `backtest/i20_basisfilter_bt.py`, `results/i20_basisfilter_is.{json,md}`, `results/i20_basis_cache.json.gz`.

---

## 34. I23 - crypto track: daily-bar families on BTC/ETH majors (2026-08-24) - ALL DEAD

**Pre-registration:** `docs/PREREG-I23.md`, locked before any strategy code ran, plus Appendices A-D each locked before their letter's code. **ID note:** the registry's integer gap I21-I23 was owner-reserved (`PREREG-I24.md` header); on 2026-08-24 the owner directed, in session, that the crypto track be labelled **I23** with letter suffixes forever (I23-a, ...). Recorded in PREREG-I23's header.

**Scope & costing.** Vehicles: BTCUSDT + ETHUSDT Binance USDⓈ-M perps, daily bars, direct `1d` klines fetched from data.binance.vision 2019-12-31 → 2026-08-22 (`backtest/data/crypto_daily_majors/`; 8 more mega-caps added for I23-c). IS = 2022-01-01..2024-12-31 selection only; OOS = 2025-01-01..2026-08-22 read ONCE per locked cell. Costs: flat 16 bp RT (8 bp/leg) + real funding per settlement from `crypto_funding_wide/` (cap 2026-07-31 flagged; past-cap settlements counted 0). Signals on closed daily bars, fills at next UTC-daily open, no leverage. Nulls: seeded random-entry long/cash books matched to each cell's fill count, 200 draws. Exit mixes reported throughout; v1/a families are 100% signal-exit (no TP/SL/time legs).

### 34a. v1 long-only trend families - all DEAD at OOS

Four pre-declared families (grids fixed before running): Donchian N∈{10,20,55}×M∈{5,10,20}; SMA-regime L∈{100,150,200,300}; RSI(W∈{7,14}, θ∈{40,50,60}); weekly TSMOM Lw∈{1,2,4}. Selection per §6 (PRIMARY canonical cell first if CAGR>0 ∧ MAR>B&H-MAR ∧ n≥8, else best-by-CAGR/MAR). All eight locked cells failed their single OOS read:

| family | BTC locked cell | BTC OOS | ETH locked cell | ETH OOS |
|---|---|---|---|---|
| F1 Donchian | (20,20) best-by-MAR | **−4.7%/yr**, t −0.06 | (10,5) best-by-MAR | **−3.9%/yr**, t 0.11 |
| F2 SMA-regime | l=100 best-by-MAR | +2.6%/yr, **t 0.29**, inside null q95 (+12.4%) | l=200 primary | +1.2%/yr, **t 0.28**, inside null q95 (+37.2%) |
| F3 RSI regime | (14,50) primary | +3.4%/yr, **t 0.33**, inside null band | (7,60) best-by-MAR | +5.4%/yr, **t 0.41**, inside null band |
| F4 weekly TSMOM | lw=4 best-by-MAR | **−5.9%/yr** | lw=1 primary | **−17.9%/yr** |

OOS context: BTC buy-and-hold **−11.2%/yr** (maxDD −53%), ETH **−17.9%/yr** (maxDD −68%) — the holdout is a bear/chop window. F2/F3 sit mostly in cash and print small positive returns that are statistically indistinguishable from random-timing nulls; that is cash drag arithmetic, not alpha.

### 34b. I23-a two-sided mirrors - 6/6 DEAD at OOS

Hard-rule-5 arms: exact mirrors of the four families (Donchian symmetric channel, SMA always-in long/short, RSI two-sided with hold-state, signed weekly momentum), universe adds SOLUSDT. Shorts bled in nearly every IS cell; SOL catastrophic everywhere (Donchian(20,10): **−88.8%/yr** IS). Six locked cells read once, six DEAD. Best honest near-miss: **SMA-always-in ETH l=100 — OOS +48.9%/yr net, MAR 1.15 vs B&H −0.26, fee-robust at 24 bp — but t 1.17 (<1.5) and inside the ±1 random-null band (q95 +106.9%)**. Two-sided random entries have enormous variance; beating them needs an edge this window cannot certify.

### 34c. I23-b funding-z contrarian, I23-c XS rotation, I23-d consensus gate, I23-e pair reversion, I23-g lead-lag

- **I23-b (funding-z contrarian on majors): DEAD AT THE IS GATE, no read spent.** Trailing-mean funding z-score almost never crosses ±1.5 post-2022 — the signal is structurally empty on BTC/ETH (funding vol collapsed); the few triggered cells lose.
- **I23-c (weekly XS rotation, top-K of the 10 mega-caps that were top-10 mcap before 2022 — membership lookahead-free):** locked F=4/K=1 (IS +37.4%, MAR 0.57) → OOS **−35.9%/yr** (2026 alone −46.5%). DEAD.
- **I23-d (dual-major consensus gate: long only when BOTH BTC and ETH are above their SMA(L)):** PRIMARY L=100 weakly qualified and blocked the stronger L=150/L=200 cells by the pre-written rule; its owed read: OOS +20.9%/yr net, beats B&H MAR, survives 24 bp — but **t 0.79 < 1.5** and inside null band (q95 +38.1%). DEAD on (c)+(e). Re-opening selection to rescue L=150/L=200 after seeing these numbers was considered and REFUSED as post-hoc fishing.
- **I23-e (BTC/ETH log-spread pair reversion, z-entry/z-half-exit or MAXH cap, 32 bp/pair RT):** primary (W=60,Z=2.0,MAXH=40) → OOS **−17.3%/yr, t −1.68**. DEAD outright.
- **I23-g (cross-market lead-lag QQQ→BTC daily):** screening regression QQQ_t → BTC_(t+1) over full history: **beta t 0.76, corr 0.02** — the mechanism is absent at daily granularity. Locked G2 (3-day momentum arm, IS +14.4%) read once: OOS **−25.1%/yr, t −1.39**. DEAD.

### 34d. THE KILL, and why it generalises

Fifteen OOS-equivalent reads spent across 8 mechanism families; zero survivors. The binding constraint is not any single design: it is that the 2025–26 holdout pays a bear/chop regime in which random-timing nulls carry ±40–100%/yr 90% bands, so §7's joint bar (net>0, beats B&H MAR, nominal t≥1.5, fee-robust at 24 bp, outside the null band) is unreachable for anything but an enormous edge — and every edge family this repo can construct on crypto majors measured small or negative. Combined with prior closures (§13 intrabar brackets, §16 SMC, §17–§19 cross-sectional books, §21 TSMOM, §22 low-vol, §23 carry-for-capital at taker, §24 liquidation reversal, §25 combined book), **every mechanism family reachable with this repo's crypto data has now been tested to a DEAD verdict under the house bar.**

**Do not re-test:** any of the grids above re-parameterised; short-side mirrors of trend on majors (bled IS *and* died OOS); funding-z contrarian signals below |z|<1.5; XS rotation among fixed mega-caps at weekly horizons; BTC/ETH spread reversion at daily bars; QQQ→BTC daily lead-lag. Remaining live paths are NOT research on existing data: maker-fill execution for the validated-but-subscale carry mechanism (§23g), I15 quarterly term structure (other session's locked prereg), options vol premium (needs an options archive this repo does not hold).

### 34e. Protocol deviations (disclosed, both corrected on the record)

1. v1's IS sweep accidentally computed statistics over rows back to 2019-12-31 instead of strictly 2022-01-01+ (spec violation; caught after the reads were spent). The spent cells are dead regardless of window, so reads were not re-spent; letters a-g compute strictly.
2. The `-c/-e/-d` runner lock code added an unregistered IS-side MAR-vs-B&H kill, wrongly spending zero reads for d/e primaries. Corrected by executing the owed reads per the locked text (results above). Lesson: the pass-bar belongs entirely to the pre-registered document, never to incidental code structure.

### 34f. What is real / reusable regardless of verdicts

1. **Standalone daily-bar crypto harness** — `backtest/i23_core/`: `i23_lib.py` (long/cash sim + metrics + nulls), `i23_lib2.py` (three-state two-sided engine, funding-z signal, pair machinery), runners and one-shot OOS readers per letter; results CSV/JSON under `backtest/results/i23/`. Reusable for ANY future daily crypto signal under house conventions.
2. **Fresh archives** — `backtest/data/crypto_daily_majors/` (10 symbols, 2019-12→2026-08-22 daily, DATA-INVENTORY §20) and `nas100_1h.csv.gz` (QQQ NASDAQ-100 proxy hourly, 2018-12→2026-08-21, DATA-INVENTORY §21).
3. **A clean negative-space map:** the untried mechanisms now all require new engineering, not new ideas — which is itself the answer to "keep looking" until new data arrives.

**Files:** `docs/PREREG-I23.md` (+ Appendices A-D), `backtest/i23_core/{i23_lib,i23_lib2,i23_run,i23_oos,i23_run_ab,i23_oos_ab,i23_run_cd,i23_run_e,i23_oos_de,i23_run_g,i23_oos_g,i23_oos_c}.py`, `backtest/results/i23/{is_sweep,is_sweep_a,is_sweep_c,is_sweep_d,is_sweep_e,is_sweep_g}.csv`, `backtest/results/i23/{locked,locked_a,locked_cd,locked_e,locked_g,oos_read,oos_read_a,oos_read_c,oos_read_de,oos_read_g}.json`.

---

## 35. I21 futures track — momentum dead, expiry-week drift alive-but-underpowered, three more families refuted (2026-08-24)

Owner-mandated single-ID session: every iteration carries the I21 label as
sub-variants (I21-a…e), no new integers. Two OOS reads spent (a: fail;
b: gate-fail-but-positive → registered WATCHLIST), three families refuted at
the IS gate with reads unspent. Prereg: `docs/PREREG-I21.md` (+ Addendum A).

### 35a. Harness

`backtest/i21_bt.py`: 648-cell IS sweep over three overnight futures-signal
families on cash bars + `futures_rt` statutory + PIT-tiered slip (house TIERS),
PIT-160 by entry year, `fut_oi.csv` first-listing gate, next-session-open
entries asserted strictly after signal date, drop-top-10 + matched-random-null +
direction-flip null per config, month-clustered and NW(overlap) t. Cache:
`data/cache_i21_dailies.parquet`. Results: `results/i21_is_sweep.json`,
`i21_trades_all.json.gz`. Short-side mirror of ALL families run separately
(`i21_short_mirror.py` → `results/i21_short_mirror_is.json.gz`) — rule-5.

### 35b. I21-a — cross-sectional XS momentum: DEAD (OOS read spent)

IS sweep winner `C_L21_t10_H21_month|h21`: monthly first-day entry, top-10 of
21d-skip-1w formation return, hold 21 sessions. IS n=318 **+344.4 bps/trade,
plain t 7.04, NW-overlap t on date means 6.56**, PF 2.81, all IS years
+332/+344/+355, drop-top-10 +228, random-null gap +196. Short mirror −388 t−7.9
(tenth consecutive short-side failure). Bracket exits (sl2/tp3 cap 10d) are
net-NEGATIVE in every one of ~40 C-cells (median hold 1 session, ~58% stopped) —
the P&L is the hold; TL/SL conversion kills it (§8b/§15 pattern again).
Pre-registered (`PREREG-I21.md §3-5`), then ONE OOS read:
**n=164, net −16.7 bps, t −0.2, PF 0.96; gross-before-cost collapsed +372.6 →
+11.7** — the momentum premium itself vanished in 2025–26 (2025 −63.2, 2026-partial
+75.6), drop-top-10 −175.8 (Adani-power/PSU concentration). No re-parameterisation.
Files: `results/i21_locked.json`, sweep keys `C_*`.

### 35c. I21-b — expiry-week drift on the next-month STF series: WATCHLIST (registered)

Recon (`fo_secban` + expiry calendar from bhav_full STF `XpryDt`; Thursday-era
through Aug-2025, Tuesday-era from Sep-2025) showed ban-list bounce accrues only
while banned (**untradeable**: post-exit +35 t1.2 = noise) but expiry-week drift
strong. Academic anchor IGIDR MFC-11 (pre-expiry abnormal return/volume, NSE SSF).

Locked cell (Addendum A, pre-OOS): **enter close(E−1), exit close(E+1)**, all
eligible PIT-160 names, priced on REAL contract-level EOD closes
(`bhav_full` STF ClsPric, CA-guarded, vol>0) on the **next-month series** — no
roll needed because near-vs-next gross parity is near-perfect (+170.4 vs +166.8).

- IS n=4,538 / 35 months: **+140.9 net, month-clustered t 5.37-family,
  boot95 [+86.9,+193.9], drop-top-10 +126.5**, years +137/+129/+156.
- Nulls: matched random mid-month windows **−30bps** (expiry-anchoring gap ≈
  +170); direction-flip strongly negative. Plateau across entries {close(E−1),
  close(E)} × H∈{1,2,3} × slices {t25,t50,t100,all}: +89…+150 everywhere;
  expiry-day-open→same-day-close alone is NEGATIVE (drift is around, not on, E).
- ONE OOS read: **n=2,762, net +48.0 bps, month-clustered t 1.51 (<3 bar),
  boot95 [−13.8,+105.7]**, both years positive (+40.8/+61.9), drop-top-10 +35.3.
  Edge halved vs IS; 18 OOS months cannot certify mc-t≥3 at this effect size.
- Verdict: fails the pre-committed significance bar → NOT promoted; registered
  as WATCHLIST/paper-log row with a pre-committed SINGLE re-read when the archive
  reaches 2026-12-31 (RL §30 protocol; never quarterly). Exit mix 100% clock —
  owner-style conflict declared up front; bracket conversion refuted at IS.
Files: `i21b_expiry_bt.py`, `i21b_contract_bt.py`, `i21b_refine.py`,
`results/i21b_{is_sweep,next_trades.parquet,contract_is}.json*`,
`data/cache_i21b_near_fut.parquet`, `data/cache_i21b_expiry_calendar.parquet`.

### 35d. Refuted at the IS gate (OOS unspent)

1. **I21-d basis/pricing-error XS sorts** (`i21d_basis_bt.py`) — SAGE JEMF-2017
   replication on NSE SSF: mechanism real and correctly signed vs shuffled-basis
   null (realized L5−L1 spread at null's 5th percentile) but gross 12–26 bp/
   basket-WEEK vs 26.7 bp/name-week cost floor; best net arm −2.1, mc-t −0.66;
   0/17 arms pass. Weekly turnover is the killer; deep-discount LONG at
   multi-month holds via delivery route = different strategy, untested.
   **Repo-level data finding:** vendor CA adjustments exist in the 1m store for
   ≥9 symbols absent from `ca_factors.csv` (KOTAKBANK ×5, TRENT ×1.5, HDFCBANK/
   HDFCAMC/PIDILITIND/ANGELONE ×2, MCX/CAMS/NUVAMA ×5 — all 2025–26); any future
   basis-level work touching OOS must use raw bhavcopy closes for these names
   (`data/cache_i21d_raw_close.parquet` built for this).
2. **I21-c PEAD-lite gap-drift** (`i21c_pead_bt.py`) — calendar-free post-gap
   events (gap≥K·ATR20pct + acceptance quartile + volume V×med20 ± delivery%
   gate), long AND short, 120 configs: **0 pass house gates**; best big-n cell
   n=66 +46.1 t1.29 fails drop-top-10 (−37.3) and mc-t (0.67). Delivery gate
   kills survival (44→2 events/stream). Long side trade-weighted −93bps.
3. **Dividend/buyback/bonus announcement fade** (§7 finding-5 scrap, formalised):
   exact §7b cell replicated (n=138 liq50-OOS, gross −65.26 ✓) and re-priced at
   house futures costs: OOS liq50 +44.3 net t2.31 both-years-positive BUT
   **excl-top-10 contributor symbols → −33.3 (n=91)** — concentration-fragile,
   not registrable. Stays a scrap.

### 35e. What is real / reusable regardless of verdicts

1. Expiry calendar + two-nearest-contract price panel from bhav_full
   (`cache_i21b_*.parquet`) — first real futures-price series in the repo;
   enables roll/basis work without waiting on Dhan harvest.
2. Random-window null methodology for calendar effects (matched symbol/H counts,
   windows ≥3 days clear of the event anchor) — reusable for any seasonality claim.
3. The negative-space map widens: after §35 the untested-and-plausible list for
   stock futures is essentially {multi-month discount-long via delivery route,
   MWPL-utilization pre-ban positioning if utilisation history can be sourced,
   option-chain-capture signals} — all needing new engineering or new data.

---


## Cross-cutting lessons (apply to every future idea)
1. **Costs are the strategy killer in Indian intraday.** 8–11bps RT hurdle for
   cash intraday, +20bps STT for delivery. Any gross edge under ~10bps is noise.
   Always backtest net-of-costs; futures execution is usually the only viable route.
2. **Always hold out 2025–26.** IS 2022–24 was a midcap bull; several strategies
   showed PF>1.5 IS and died OOS (swing §3 is the canonical example).
3. **Full-210 results lie.** Small/illiquid names show bigger apparent edges you
   cannot capture. Validate every winner on liquid-50 with ≥3bp slip (§5e).
4. **Every edge found is LONG-side only.** Shorts lose in every family tested
   (SELL confluence, PE options, short ST flips, and §14h's mirrored SMC CHoCH
   short: −36.4 bps IS / −21.9 OOS, negative in all five years and all three
   regimes). India drifts up overnight. The asymmetry is not "shorts are flat" —
   they are strongly negative, and pooling one into a working long book destroyed
   two previously-positive years.
5. **Intraday horizon has no edge for these signal families; overnight does.**
   Same signal, opposite result by horizon (§2, §5e).
6. **"Confirmation" filters that select the obvious trend hurt** (VWAP+vol gate,
   EMA200, 52wk-high, daily-HTF). Filters that measure *trend existence*
   (ADX≥20) + *flip persistence* (2-bar confirm) help.
7. **Win-rate is the wrong optimization metric** — judge net/trade, PF, per-year
   robustness, t-stat.
8. **The working strategies exit on the CLOCK, not on a price level** (§15).
   The whole SMC family (I2/I4/I5/I6) takes 94–96% next-day-open time exits and
   its TP/SL legs cancel; trailing stops have been refuted twice (§8b chandelier
   trails, §11 options step-trails). This conflicts with the owner's stated
   TL/SL/trailing-SL style — every new strategy must report its exit mix up front.
9. **Beware spectacular equity curves** (+703% options replay §4): find the
   unmodeled assumption (entry IV) before believing anything.
10. **IS robustness testing can only kill a bad idea, never confirm a good
    one** (§16). I7's IS edge survived HAC/Newey-West, block bootstrap,
    day- and symbol-clustering, survivorship add-back, a 12-quarter
    jackknife, and Benjamini-Hochberg FDR at q=0.05 across 270 tested cells
    - and still failed the single OOS read, with both null controls beating
    it. However thorough the IS attack, only the holdout decides.
11. **In crypto perps, friction is the binding constraint, not the
    signal.** Three separate crypto hypotheses this session - structure-
    break momentum (I7, §16), cross-sectional funding ranking (I8, §17),
    and basis carry (I9, §18) - all died at the same place: realistic
    transaction costs. Two of the three (I8's funding-carry leg, I9's
    whole mechanism) had genuine, measurable information that simply did
    not clear its own costs, either on a tradeable universe (I8) or at
    taker fees (I9).

12. **Trailing-window vol targeting does not control risk in crypto.** I11
    (§21d) targeted 25% annualised vol off a trailing 30-day realised estimate
    and delivered a 33.2% median realised vol while averaging only 0.56x gross
    leverage - under-levered and still overshooting. All 30 cells drew down
    worse than -18% (median -49.3%), the same failure vol scaling was introduced
    to fix in I10. Any future vol-targeted crypto book needs a forward-looking or
    implied vol estimate, not a trailing realised one.
13. **The t-statistic is not comparable between the crypto and NSE arms**
    (§21f). For a portfolio measured on daily returns t = Sharpe x sqrt(years),
    so `t >= 2` on a 3-year IS demands Sharpe >= 1.155 and `t >= 3` on the
    1.58-year OOS demands Sharpe >= 2.387 - a bar honest strategies do not clear.
    I6's OOS t of 3.32 is a per-trade statistic over n=846 where sqrt(846) = 29.1
    does the work. Rank crypto against NSE on CAGR, drawdown, and return per unit
    of drawdown, never on raw t.
14. **Crypto price momentum is now refuted in both forms.** Cross-sectional
    (§19, I10) and time-series with vol scaling (§21, I11) both failed their own
    pre-registered predictions on the same surface pathology - winners at the
    wrong end of the parameter that motivated the test, and a cliff rather than a
    plateau. §20's autocorrelation reading (0.02-0.04 at lags 1-30, both splits)
    says why: there is little serial dependence in this universe to harvest.

15. **Overlapping multi-week holds make the raw per-trade t-stat meaningless** (§23d).
    I12's OOS cell showed nominal t 4.11 and overlap-adjusted t **1.328** - the difference
    between passing and failing. With ~9.6 concurrent positions at 600-3300h holds, 179 trades
    are roughly 19 independent observations. Any strategy here with overlapping holds must
    report `adj_t = t * sqrt(min(eff_n, n)/n)`; the raw figure is not interpretable.
16. **Hold length beats selectivity for amortising fixed friction** (§23b). I12 tested both
    levers on the same trade. Longer holds raised breakeven cost from I9's 4.9 bps/leg to
    **17-81 bps/leg** against 8 charged, turning a cost-bound trade cost-insensitive. Raising
    the entry threshold instead just bought a high-funding REGIME - every cell at threshold
    >= 2 bps has **zero trades in 2022** - and realised forward funding is only 6-36% of the
    trailing rate at entry, because funding mean-reverts hard.
17. **A pre-registration can select a cell its own registration bar rejects** (§23c). I12's
    locked rule (highest net bps among significant cells) picked a cell with zero 2022 trades
    and a 100% win rate, which the every-year bar then failed. The defect was recorded rather
    than patched, because editing a selection rule after seeing results is precisely what
    pre-registration exists to prevent. Future pre-registrations should apply the registration
    bar's constraints AT the selection stage, not only after it.

18. **On liquid crypto perps at taker cost, neither trend nor reversal is harvestable**
    (sections 19, 21, 22, 24). Trend is refuted cross-sectionally and in time-series form, with
    and without vol scaling, at 7-120 day horizons. Reversal is refuted at 4-72 hour horizons in
    both directions, and its significant cells are significantly LOSING. Section 20's
    autocorrelation reading (0.02-0.04 at lags 1-30, both splits) is the common cause: there is
    very little exploitable serial dependence in this universe in either direction. Five
    directional families have now failed. The only crypto mechanism that has ever survived an
    OOS read here is delta-neutral funding carry (I12), and it failed on magnitude, not validity.

19. **Equal-drawdown-contribution weighting overweights the low-volatility component**
    (section 25). Combining I6 (IS maxDD -7.46%) with I12 (-0.98%) at equal drawdown contribution
    puts **88.4% of CAPITAL** into I12, because equalising drawdown on a very low-vol strategy
    demands an enormous capital weight. Since I12's own return/drawdown (6.07) is worse than I6's
    (10.90), the blend is dragged below I6 alone: 10.422 vs 10.903, giving up 82% of absolute
    return. Uncorrelated is not sufficient; the added component must have a COMPARABLE
    return/drawdown ratio, not merely a low drawdown.
20. **Drawdown is path-dependent and does not add in quadrature.** The sqrt(2) closed form for
    combining two uncorrelated books overstated the real result (predicted 11.29, measured 10.42).
    Use it to decide whether an idea is worth testing, never as the result.
21. **Compare on ONE drawdown methodology.** I6 reads 9.90 on its published trade-sequence
    convention and 10.903 measured day-by-day. Combining a day-by-day book against the published
    trade-sequence figure would have manufactured a win that does not exist (section 25b).

22. **Cash equity is closed as a vehicle for this repo, on all three routes, by measurement**
    (sections 26 and 27). Delivery loses on a fixed 17 bps statutory gap no signal can out-earn.
    Cash intraday has the cheapest statutory cost in India (7.06 bps) and still fails, because the
    binding constraint there is SLIPPAGE, not tax: ~21 bps round trip on the measured cash tier
    schedule against a ~10 bps intraday drift. Do not propose a cash-equity strategy again without
    first showing it clears ~21 bps of round-trip slippage, which is a far harder bar than the
    statutory one everyone quotes.
23. **A slippage-inclusive "gross" figure is not raw price drift, and confusing the two inverts
    conclusions** (section 26's own correction). `i6_costs.reprice()` applies slippage to the entry
    and exit PRICES, so every "gross" number downstream of it is already net of slippage. Reading
    one as raw drift produced a published claim of intraday mean reversion where the truth is mild
    intraday continuation. Any decomposition claim must be recomputed at an explicit zero-slippage
    tier table before it is written down.
24. **Trade count buys statistical power, not edge** (section 27). I16 was built on the premise that
    I6 misses the t>=3 bar for lack of observations, and that a daily cross-sectional book with
    3,000-6,000 IS trades would supply them. It supplied them - the best arm reached t 4.84 on
    n=6,160 - and the edge still evaporated under drop-top-10 (+6.48 to -1.45). Power cannot
    manufacture an edge that concentration testing removes, and a high t-stat on a concentrated book
    is the specific failure this repo's gates exist to catch.
25. **Applying the registration bar AT the selection stage works, and it paid for itself immediately**
    (section 27, implementing lesson 17). PREREG-I16's gate required all-years-positive and
    drop-top-10-positive as ELIGIBILITY conditions rather than post-hoc checks. The highest-t cell
    would have passed a naive t>=3 gate and was an Adani-and-PSU 2022-24 artifact. The design saved
    an OOS read. Every future pre-registration should be written this way.
26. **Delivery percentage is a real cross-sectional conditioner with the opposite sign to intuition,
    and no standalone edge** (section 27a). Overnight net bps falls monotonically across same-day
    `DELIV_PER` quintiles, -5.22 / -8.46 / -10.27 / -11.06 / -12.41, at t -7.2 to -22.6 on ~18,000
    name-nights per bucket. HIGH delivery predicts WORSE overnight returns. Every bucket is negative,
    so it cannot be a selector; use it as an overlay or a veto, never as a ranking signal on its own.
27. **In the NSE equity cross-section, momentum beats reversal at both horizons tested**
    (section 27c), which is the opposite of the crypto reading in lesson 18. Overnight: top-decile
    residual momentum +6.48 versus bottom-decile reversal -7.11. Intraday: continuation, monotone in
    extremity, at 13,159 name-days. Neither is tradeable as measured, but the SIGN is now established
    and a future equity idea that assumes mean reversion is arguing against this repo's own data.

28. **Null controls belong in overlay and weighting studies, not only signal studies** (section 28b).
    I17's tilt arms beat I6 by +0.3 to +0.9 bps and reached t 3.44, which reads as a modest real
    improvement. A seeded PERMUTATION of the same weight vector reproduced all of it: the best real
    tilt beat its null by 0.155 bps, and one tilt arm was worse than its null. Weight dispersion
    moves a weighted mean for mechanical reasons. Without the control, that cell would have been
    carried to an OOS read. Second time a null control has overturned a positive reading here
    (I7, section 16, was the first).
29. **Filters raise bps per trade and do not raise t, on this signal family, now three times over**
    (I4 and I5 in section 14 B, and I17's arm A in section 28b). Vetoing the top 40% of I6's trades
    by delivery percentage lifts IS net from +12.82 to +17.74 bps and beats its null by 4.1 bps, so
    the information is genuine, but n falls 1,886 to 1,227 and t stalls at 3.23. Treat "filter to
    improve the t-stat" as a structurally refuted move for the SMC family. Width, not selectivity,
    is what fixed I2 (section 14).
30. **State monotonicity across ALL buckets, never as an endpoint comparison** (section 28a). I17's
    P1 asked only whether the lowest delivery quintile out-earns the highest, and it passed, while
    the actual gradient inside I6's trades is hump-shaped: the middle quintiles pay best and both
    tails pay worst. An endpoint test cannot tell a monotone effect from a hump, and the two imply
    completely different strategies.
31. **A conditioner measured on a blanket universe can be already spent inside a selective strategy**
    (section 28d). Delivery percentage is monotone and highly significant across ~94,000 blanket
    name-nights, and mostly gone inside I6's 1,886 selected symbol-days, because I6's selection
    already correlates with whatever it was marking. Always re-measure a universe-level conditioner
    ON the target strategy's own trades before designing an overlay around it.

32. **I6's own configuration is t-suboptimal within its own parameter grid, and its ADX gate is
    vestigial** (section 29). All 11 relaxed cells in I18's 12-cell grid beat I6's IS t of 3.27; I6 is
    the global minimum of its own surface. The ADX >= 20 gate carried since section 10 discards 560
    trades worth **+11.59 bps each**, nearly I6's own +12.83, and contributes nothing to 2022 that the
    volume gate does not already provide. The break-bar volume gate is the load-bearing one: every
    cell that relaxes it fails on a negative 2022. This is not a defect in section 10's work - it
    selected on net bps per trade, which was the binding criterion before the STT hike made t binding.
33. **The t >= 3 gate is not reachable by admission tuning on the SMC signal, closed from both
    directions** (sections 28 and 29). Adding a filter (I17's delivery veto: +17.74 bps, IS t 3.23)
    and removing one (I18: IS t 3.76, OOS t 2.79) both fail the same OOS gate. Sample size and
    per-trade edge trade off almost exactly: I18 bought +27% n for -11% mean and moved OOS t from
    2.75 to **2.79**. Stop tuning thresholds on this signal; reaching t >= 3 needs a different signal
    or a longer OOS window.
34. **A strategy can fail a significance bar while passing every validity test.** I18 beats its
    direction-flipped null by 81.6 bps and its randomised-entry null by 29.7 bps, is positive in all
    five calendar years and all three regimes, and survives drop-top-10 - and still misses t >= 3 at
    2.79. Report such a result as "fails significance, not validity", because the two invite completely
    different follow-ups: more data versus a new mechanism.
35. **Report the capital curve on BOTH sizing conventions when they can disagree** (section 29d).
    I18 raises t and LOWERS return per drawdown on the registered equal-notional convention
    (7.77 against I6's 7.95), while RAISING return on the realistic Rs50L 1-lot/k=6 config
    (+17.0% against +14.8%). Quoting either alone misrepresents the result. The pre-registration
    requiring return/drawdown to lead, ahead of the t-stat, is what surfaced the split.

36. **Distinguish "the edge decayed" from "the holdout is short" before concluding anything from a
    failed t-gate** (section 30). I6 and I18 both fail OOS t >= 3 while posting FULL-sample t of 4.23
    and 4.66, and both have a HIGHER mean per-trade edge out of sample than in sample (I6 +12.83 IS
    to +14.62 OOS). Their OOS t is lower only because the window holds fewer trades. Each needs about
    1.17x its current holdout, roughly three to four more months, to clear the gate at its measured
    edge. This is not an argument for loosening the bar - it is an argument for stating which of the
    two situations you are in, because they call for opposite responses: a decayed edge means abandon,
    a short window means wait and read once.
37. **A holdout re-read as the data grows is repeated testing and will eventually pass by chance**
    (section 30). The only honest way to use a lengthening OOS window is to fix the future read date
    and the protocol IN ADVANCE, then read exactly once. Never re-examine a holdout each quarter to
    see whether a favoured candidate has crossed the line yet.
38. **Check the log before proposing a mechanism, including late in a session when the obvious levers
    are exhausted.** A NIFTY beta hedge on I6 was proposed this session as the untouched
    variance-reduction lever and is already REFUTED in section 14: hedging degrades monotonically in
    beta (PIT-150 OOS t 3.28 to 2.65 to 1.81 at beta 0 to 0.5 to 1.0) and worsens 2022. The reasoning
    that motivated it was also wrong in the same way section 26 was wrong: the -5.6 bps blanket
    overnight figure is mostly ROUND-TRIP COST, not negative market drift, so I6 is not carrying an
    uncompensated negative beta. The market move over the hold is a WINNING component of this trade.

39. **Report a bootstrap CI beside any per-trade t-stat at n under ~1,000; the point estimate alone
    overstates what was measured** (section 30a). I6's OOS t of 2.76 carries a 95% interval of
    **[0.86, 4.66]**, and the same trades resampled clear t >= 3 about **41%** of the time. The gate's
    outcome at this sample size is close to a coin flip. This is NOT grounds to lower the bar - a noisy
    test is not a wrong test, and the holdout convention exists precisely because IS results predict
    nothing. It is grounds to stop spending effort moving a point estimate inside a 3.8-wide interval.
40. **Before engineering to move a statistic, check whether the statistic can be moved at all.**
    Three pre-registered attempts this session (I16, I17, I18) tried to lift I6's OOS t past 3.0.
    The best of them moved it 2.76 to 2.79 against a sampling interval nearly 4 t-units wide. The
    honest retrospective is that the target was dominated by noise and no admission-side change could
    have reliably reached it. A five-minute bootstrap at the START of that work would have redirected
    it toward the only real lever, which is more holdout, i.e. time. Run the noise calculation first.

41. **Re-derive the costing convention BEFORE optimising against a gate** (section 31). This session
    ran three pre-registered attempts (I16, I17, I18) to lift I6's OOS t past 3.0 while using the Rs1L
    house convention, which `VEHICLE-DECISION.md` had ALREADY documented as mis-costing the strategy.
    At a real futures lot the flat Rs20/order brokerage amortises and I6's OOS t is **3.41**, not 2.76 -
    the gate the whole session was attacking. Checking the convention first would have redirected all
    three attempts. Combined with lesson 40, the rule is: before engineering to move a number, verify
    the number is both movable AND correctly specified.
42. **On this signal the t >= 3 gate is decided by costing convention, not by the strategy**
    (section 31c). I6's OOS t is **2.76** at Rs1L, **3.41** at a real futures lot, and **2.36** at real
    lot with the measured basis drag. The honest band is 2.36 to 3.41 and the gate sits inside it. Two
    documented corrections of comparable size point in opposite directions, and the deciding one (the
    true intraday basis drag) CANNOT be measured with data available to Indian retail. Do not quote any
    single one of these three numbers as "the" t-stat without naming its convention.
43. **A cash-proxied futures backtest has an unmeasurable bias, and it is the binding open item for the
    whole SMC family** - larger than the t-statistic, the slippage model, or any signal refinement.
    Futures trade rich (+22.8 bps median) and decay -7.18 bps/day on I6 entry days against a -1.74
    baseline, so the signal is buying futures precisely when they are expensive relative to spot. The
    close-to-close measurement is an upper bound. **Only a real fill settles it**, which makes the paper
    phase the highest-value next action in this repo and one that no further backtesting can substitute for.

44. **When a correction drops rows, test whether the dropped rows resemble the kept ones BEFORE
    quoting the corrected number** (section 31b-bis). The basis correction covers only 72% of I6's IS
    trades, and the 525 it discards average **+39.57 bps against the kept trades' +7.32** - five times
    better. Two thirds of the apparent -13.5 bps "IS basis drag" is a selection artifact of the coverage
    filter, not basis. A correction with non-random coverage measures its own coverage as much as the
    effect it targets. This applies to every filtered re-measurement in this repo, not just basis.
45. **`bhav_full` coverage is thinnest in early 2022 and rolls are least resolvable there**, so any
    correction keyed on near-month futures data will silently under-sample the early period and
    over-weight whatever is special about later trades. Check coverage per year before trusting any
    basis-, OI-, or expiry-keyed adjustment, and report the coverage rate alongside the adjusted figure.

46. **CONCURRENT SESSIONS IN THIS REPO CAN COLLIDE ON ID ALLOCATION** (section 33). `I19` was consumed
    by another Claude session working in this same repository at the same time as `PREREG-I19.md` was
    being written for a completely different idea; the collision was caught by a subagent, not by the
    author, and the document was renumbered to I20 before any result was recorded. **Before locking any
    pre-registration, re-read `STRATEGY-REGISTRY.md`'s next-free-ID line IMMEDIATELY before writing the
    file, and re-check it again before recording the outcome.** The registry is the only allocator and
    it is not locked against concurrent writers.
47. **I6 systematically enters when stock futures are RICH, and it costs 25.7 bps across the
    cross-section** (section 33a). Mean basis decay over the hold, by entry-basis quartile: **+8.66 /
    +0.11 / -8.94 / -17.06 bps**, cleanly monotone. This is the trade-level confirmation of
    `VEHICLE-DECISION.md` §3 and the best explanation for why the basis correction hurts this family so
    much. It is a real defect in the signal, not a measurement artifact.
48. **A cost-side filter can be an alpha filter in disguise, and only a pre-committed guard catches it**
    (section 33b). I20's basis filter improved the basis-corrected number by up to +14.5 bps and crushed
    its month-stratified nulls by +15 bps, which reads as a clean cost-avoidance win. But it also
    improved the SPOT-PROXY number by up to +8.4 bps, and the spot proxy contains no basis at all, so
    the gain cannot have been cost avoidance. Any filter justified on cost grounds must be required in
    advance to leave the cost-free measurement unchanged. Without that condition this would have gone to
    an OOS read.
49. **The basis may still be usable as an EXECUTION rule even though it failed as a filter.** A filter
    drops the trade and forfeits its alpha, which is what P2 detected; delaying or repricing an entry
    when the contract is rich does not. That is a fills question for the paper phase, not a backtest
    question, and it is the one live idea to come out of I20.

## Data-source knowledge (hard-won, don't rediscover)

- **Alice Blue a3 chart API**: only resolutions "1" and "1D" work; NSE cash 1m
  history back to ≥2022-01-27 (docs claim 2y — wrong); ~92k candles/request →
  fetch 180-day chunks; NFO = current expiry only; `time` field is a naive-IST
  datetime STRING. Full protocol: `alert-system/ALICEBLUE_API.md`.
- **pya3 (old SDK) does NOT work for a3 accounts** (`customer/getUserSID` →
  "Invalid Input"). Use the a3 open-api OAuth flow only.
- **Expired-option data**: Alice Blue, Kite, TradingView = dead ends. Free:
  NSE F&O bhavcopy UDiFF zips (`nsearchives.nseindia.com`, daily EOD, expired
  contracts included). If minute-level ever needed: Breeze API (3y of 1m
  options, free with ICICI account) or Upstox Plus expired API (Oct-2024+).
- **NSE expiries are TUESDAYS now** (not Thursdays).
- **Daily futures OI**: free via NSE bhavcopy (`download_fo_oi.py`), 2024+ only
  (legacy 2022–23 archive download failed). No free intraday OI — OI-based
  filters can only be validated in the paper phase via the data flywheel.
- **NSE website APIs** for the scanners: bulk equity feed removed; per-stock
  quote APIs blocked; `live-analysis-oi-spurts-underlyings` gives all ~215
  underlyings in one call (buildup-scanner's source); needs `curl_cffi` Chrome
  TLS impersonation.
- **AlgoTest rejected** as backtester: cannot express the custom MAC-channel
  confluence across 210 stocks or OI filters. Own engine built instead
  (backtest–live parity via alert-system's `indicators.py`).

## Current status & agreed next steps (as of 2026-07-08)

Roadmap (locked 2026-07-03): backtest → fine-tune → **paper trade** → live.
Phase one instrument: cash equity intraday was REFUTED by backtest; the
surviving candidates are overnight futures strategies, currently flat on
liquid names.

1. **Paper-log, don't trade**: signals_history.jsonl captures settled ST flips;
   same logging exists in buildup-scanner (`history/`). Measure forward edge of
   arm-C and 4-cond fresh-BUY overnight signals against live data.
2. **OI filters** (buildup-scanner, option-chain) have no historical data —
   validate in paper phase by logging trades with vs without OI confirmation.
3. Integration architecture (agreed): alert-system = trigger, buildup-scanner =
   OI confirmation, option-chain = context/veto; a future orchestrator + risk
   manager + paper/live execution layer consumes all three. Not built yet.
4. Execution autonomy (semi vs full auto) deferred until paper results.
   Capital sizing deferred to live phase.

## 36. I24 - forex track: G10 spot FX, every documented premium family refuted at the IS gate (2026-08-24), OOS never spent

**Owner-allocated ID** (2026-08-24): I24, letter suffixes forever (I24-a...), never
incrementing — recorded in `PREREG-I24.md`'s header. The pre-allocation dodged the
same-day I21/I22/I23 collisions by design. Pre-registrations: `docs/PREREG-I24.md`
+ amendments 1-6, each locked before its run; every amendment changed MECHANISM,
never parameters of a failed cell.

### 36a. Data and protocol

10 Dukascopy pairs (EURUSD GBPUSD USDJPY USDCHF AUDUSD USDCAD NZDUSD EURJPY EURGBP
GBPJPY), bid-side 1m bars UTC-naive, 2015-01 .. 2026-08 (~4.33M rows/pair after the
mid-track backfill; DATA-INVENTORY section 19). Costs: fixed RT pips per pair
1.2-2.5 (ECN-grade, conservative), every result reported at x1.5 stress which all
gates use; family A/T/K/XS charged via turnover ledger (flip = full RT). No
repainting anywhere; both sides in scope natively or via explicit long/short arms.
Splits: IS scoring 2018-01..2024-12 for amend5/6 (2022-24 for base+amend1-4 as
originally locked); OOS 2025-26 NEVER READ - no cell ever became eligible to spend
the read. Harness: `backtest/i24_fx_bt.py` (+ selftest), results
`backtest/results/i24_fx_{sweep,amend1..6}.csv` + per-cell IS trades.

Gates (base prereg, unchanged throughout): E1 net edge >0 at x1.5; E2 portfolio
families IS daily Sharpe >=1.0 / event families per-trade t >=2 & n>=100; E3 EVERY
IS calendar year net-positive; E4 drop-best-pair stays positive; E5 side
decomposition with side-dependent flags.

### 36b. Results by family (IS only)

- **Trend / time-series momentum: REFUTED.** Unit-slot SMA{30,60,120,200}/Donchian
  {20,55}: best Sharpe +0.16 (A_SMA30), yearly swings +/-450bps. Proper vol-scaled
  monthly TSMOM (amend1 T1-T6, MOSP construction, target/vol scaling capped 2x):
  ALL NEGATIVE (best T3 L=252d Sharpe -0.17). Honest caveat kept: data began 2022
  then, so T3's IS was really 2023-24; the amend5 long-sample re-run did not include
  T cells, but nothing about the negative result suggests a longer sample rescues it.
- **Cross-sectional momentum (amend6 XS1/XS2, rank top3/bottom3 by trailing
  return): REFUTED.** Sharpe -0.40 (63d) / -0.09 (252d) over 2018-24.
- **Session/intraday (12 cells, 1h bars): NO GROSS EDGE AT ALL.** London-open
  continuation AND fade, Asian-range breakouts w1/w2: every arm <=0 BEFORE cost
  stress at ~1.2-2.5 pip RT. FX majors' intraday session momentum 2022-24 is dead
  at ECN costs. Not revisited.
- **Mean reversion: the track's most instructive refutation.** On 2022-24 the same
  mechanism near-missed three times under three parameterisations (D_sma_d t 0.98;
  ATR-gated R1 t 1.78; z-score G1 t 1.99, PF up to 1.26) - convergent-looking! On
  the 7-year sample it VANISHED: R1 t 0.82, G1 t 0.49, D_sma_d outright negative
  (-3.54 bps/trade). The 2022-24 "edge" was one regime's artifact. THE GATES WERE
  RIGHT: had we relaxed t>=2 to admit G1 at 1.99, we would have registered a
  strategy whose true edge is zero. Weekend-exit variant F1 dead too.
- **Turn-of-month: WEAK.** C_short positive every 2022-24 year but t 0.94; mom-gate
  M1 t 0.62; on the long sample not re-scored separately (subsumed by the verdict:
  nothing reached gates).
- **Donchian 4h + ATR chandelier trail (E1/E2): ZERO NET.** Win 37%, trail exits
  100% (owner's preferred exit style tested honestly): gross edge ~= costs exactly.
- **Carry: REAL BUT UNCERTIFIABLE.** Policy-rate differential books (rank top3/
  bottom3 and sign-of-carry, monthly, from a hand-tabulated public rate table
  2015-2026 held flat beyond early 2025 - declared approximation): POSITIVE IN SIX
  OF SEVEN IS YEARS with huge per-segment edges (CARRY1 +482bps x1.5 over 15
  segments; K4 vol-scaled rank book Sharpe 0.92 on 2022-24, +316/+221/+608 yearly).
  What kills it: **2020.** The COVID carry unwind printed -264..-410 bps in ONE
  year across all four constructions, violating E3 outright and dragging 7-year
  Sharpe to 0.48-0.54 vs the 1.0 bar. Vol-gating (75th-pct bucket vol) and
  vol-scaling softened nothing that mattered. Textbook carry profile: premium real,
  crash risk intrinsic, NOT certifiable at spot level under honest gates.

### 36c. Verdict and closure

ZERO of 57 evaluated cells passed eligibility. Per PREREG-I24-amend5/amend6 locks,
**the G10 spot-FX track is CLOSED at the IS stage.** The single OOS read was never
spent - correctly, because there was nothing worth spending it on. This mirrors the
crypto track's outcome (section 34) and confirms a pattern across both non-NSE
venues tried so far: documented premia exist but none clear an honest multi-year
net-of-cost gate on liquid instruments without either (a) instruments that monetise
the crash risk directly (FX options/vol - no data in repo), or (b) microstructures
with structural inefficiencies (INR crosses' managed-float dynamics - no source yet).

### 36d. What is real / reusable regardless of verdicts

1. `fetch_fx_1m.py` + fx_1m archive now spans 2015-2026 for 10 pairs (~43M rows)
   - any future FX idea starts warm, no sourcing blocker.
2. `i24_fx_bt.py`: reusable harness with locked-stage discipline (--stage sweep/
   amendN physically locks OOS out), selftest-covered accounting, ledger-attributed
   segments that cannot disagree with printed Sharpes.
3. The hand-tabulated policy-rate table `_R` in i24_fx_bt.py (8 currencies,
   2015-2026 monthly, declared tolerance) - first rates input in the repo; enables
   any future carry/term-structure work including NSE currency derivatives.
4. Methodological confirmation for lesson 46's spirit: three consecutive IS
   near-misses on one mechanism (t 0.98 -> 1.78 -> 1.99) FELT like convergence but
   were regime contamination - the long-sample re-run exposed them. Near-misses are
   not evidence.

## 36b. I24-a — USDINR managed-float track: the premium is real, still uncertifiable (2026-08-24), OOS never read

Reopened per owner instruction after §36 via self-sourced data: FRED `DEXINUS`
daily noon rates 2000–2026 (`backtest/data/fx_1m/_usdinr/DEXINUS.csv`, 6,945 obs),
live vehicle NSE USDINR futures (~1.5 bps RT, ZERO STT), carry overlay from an
INR policy-rate table appended to `_R` (exact 2015+, declared coarse 2000–14).
Locked spec: `docs/PREREG-I24-a.md`; IS = 2000–2024 (25 years, deepest in repo),
fills at next close, futures TR ≈ dspot + differential accrual. Harness:
`i24_fx_bt.py --stage usdinra`.

### Results (IS only)

- **U0 always-long roll: IS Sharpe 1.02 over 25 years** (+~700bps/yr avg) — the
  managed-float drift+differential premium is REAL and large, but E3 fails on five
  losing years (2007 −579: RBI allowed the big appreciation; 2003/04/09/17 mild).
- **U1/U3 spike-fade reversion: t −4.21 / −2.88, n 2176/1221** — REFUTED HARD, and
  this is the finding with real content: **RBI manages volatility, not level.**
  Depreciation spikes persist; fading them loses monotonically for 25 years.
- U2 trend SMA{120,252}: Sharpe 0.23/0.34, dead as predicted.
- U4a/U4b turn-of-month: t −1.90 / +0.66, dead.
- **U0v vol-managed long (amendment a2): Sharpe 1.14** — scaling flips 2003/2007
  positive but creates new losers (2004 −606 at max leverage in a calm adverse
  year); E3 fails on four years. Per the a2 lock: consumed.

### Verdict

**I24-a CONSUMED, no registry row; USDINR closed permanently under the I24 letter
scheme.** Two consecutive FX vehicles have now produced the same shape of answer:
a genuine structural premium exists (G10 carry: 6/7 years positive; INR drift:
Sharpe 1.02–1.14 over 25y) and neither survives an every-year-positive gate,
because the bad years are intrinsic to what the premium is compensation FOR.
The honest portfolio implication is not "no strategy" but "this premium cannot be
certified at spot/futures level without either accepting multi-percent drawdown
years or hedging them with instruments the repo has no data for."

Reusable regardless: DEXINUS loader + INR rate table + `_u_ledger` (single-
instrument ledger machinery) all live in `i24_fx_bt.py`; results in
`results/i24_fx_usdinr_a.csv`.

## 37. I20 letter-series (owner-mandated label) — equity-market-only hunt: eleven families, zero survivors, two OOS reads spent (2026-08-24)

Owner-directed session: find a profitable equity-only strategy, all output
under label **I20** as sub-variants `I20-a…` (owner instruction recorded in
`docs/PREREG-I20A.md`; note I20 was previously consumed by §33's basis filter
— reassignment is owner's call, documented in-file). Web-mined practitioner +
academic candidate space, screened against every prior refutation, then tested
under full house discipline (PIT-160, futures_rt post-STT-hike, 3bp/side slip,
closed candles only, IS 2022–24 lockout, drop-top-N + day-block bootstrap CIs;
beta-null = excess over equal-weight PIT-160 universe over each trade's exact
holding window).

### 37a. Kills at the IS gate (OOS never touched)

- **I20-b results-drift PEAD-lite** (`i20b_results_drift_bt.py`): 3,256 unique
  results events from the announcements dump; best arm th0_h8 +40.9bps t 1.49,
  every arm flips sharply negative exTop10 (−32…−175). Post-results drift on
  NSE large caps does not exist net of costs. DEAD.
- **I20-c announcement-pop fade (short)** (`i20c_annfade_bt.py`): clean
  regex formalization of §7b's LLM finding; all arms ≤ t 0.11, n ≤ 184 after
  PIT+theta filters. The coarse-classifier reading does not survive rules-only
  construction on the futures route. §7b's OOS fade number should be treated as
  unreplicated. DEAD.
- **I20-e rebalance announce→effective drift** (`i20e_recon_bt.py`, ~350
  stock-level events web-mined from official niftyindices PRs): ADD-side IS
  +187 → OOS-window −166 (t −1.19); DEL-short the mirror flip. The academic
  effect is pre-traded before official announcement dates now. n per window
  too small for any bar regardless. One date-ordering bug on dual-listed
  symbols noted in the trades file (irrelevant to verdict). DEAD.
- **I20-i buyback tender run-up** (`i20i_buyback_bt.py`): offer prices live in
  letter-of-offer PDFs, not attchmntText → premium conditioning impossible
  (parse rate 6.7%); n=22 IS trades, t 1.57, exTop5 flips negative, single-
  event lottery (ADANIENSOL/BSE/LT/INFY/TRENT carry everything). INCONCLUSIVE-
  THIN, not preregistrable without PDF-parsing infrastructure.
- **I20-g 52wH-proximity weekly basket** (`i20g_52wh_bt.py`,
  `i20g2_inference.py`): headline was the session's best — q90_K15_H10
  +132.8bps t 7.55 PF 1.72, ALL years positive, CI [99,167]. **Beta-null
  killed it**: equal-weight PIT-160 universe returned +118bps over the same
  windows; excess +14.7bps t 0.95, CI [−23,+59]. This is the §3 midcap-bull
  trap quantified cleanly: selection added nothing over universe beta. DEAD.
- **I20-h block/bulk-print continuation** (`i20h_blocks_bt.py`,
  `i20h2_inference.py`): 1m-value≥₹5cr & ≥3-5% of day volume buy prints.
  Raw h=3 arms looked alive (+33.7 t 5.5, all years positive) — beta-null:
  best residual +9.0bps exT 1.6, exBlkCI [−1.8,+26.6]. ~75% of raw edge =
  universe beta; residual indistinguishable from zero. DEAD.
- **I20-j delivery%-veto on the I6 stream** (`i20j_dper_veto.py`): §17's real
  information did NOT replicate under a fresh binary percentile construction
  on the stt2026-costed stream — quartiles non-monotone (Q1 33.5 > Q4 23.7),
  all veto lifts NEGATIVE (−1.9…−4.2), fail null95. Either §17's tilt carried
  weight-dispersion artifact after all, or the conditioning is stream-specific.
  DEAD; do not re-attempt threshold vetoes here.

### 37b. OOS reads spent (both failed their locked rules)

- **I20-a delivery%-spike multi-day continuation** (`PREREG-I20A.md`;
  `i20a_delivery_bt.py`, `i20a2/3/4`, `i20a_oos_bt.py`): relative-spike
  (dper ≥ 75th pct trailing 60d) up-day, hold 6 sessions, open exits.
  IS: n=2158 +63.3bps t 5.76 (overlap-adj 2.18), plateau across q×h grid,
  exTop10 +34, near-results share only 1.5% (not earnings-driven).
  **OOS read 09:21 IST: +9.5bps t 0.77, block-CI [−60,+67], exTop10 −22.5**
  vs locked bar (>+20, CI>0, both years+, liq50+). FAILED → DEAD. Same
  IS→OOS decay shape as §2/§3: 2022–23 accumulation drift was regime beta.
- **I20-d B4 rel-volume overnight selector** (`PREREG-I20-B4.md`; read via
  `i16b4_oos_read.py`, artifacts `results/i20d_b4_oos_read.*`): byte-exact
  reproduction of the stored IS cell first (+5.02 t 3.52), parity gate inside
  the single OOS pass. **OOS: −8.27bps t −3.97, WR 44.6%, both years
  negative, drop-top-10 −12.85** vs locked bar (>+8, t≥2, liq50>0, exTop10>0)
  — all four conditions FAIL. Sign flipped outright: §27's razor-thin
  drop-top-10 pass (+0.18) was absence of disproof, not evidence. DEAD;
  closes the last open question from §27a.

### 37c. Deprioritized / structurally distinct last checks

- **I20-f I6 15:15-entry execution variant**: entry-time P&L distribution on
  the stt2026 stream is flat (10:xx +28.9 vs 14:xx +26.5) and 100% of entries
  are same-day next-bar fills — delaying to 15:00 forfeits positive intraday
  carry for fill-quality only. An execution tweak, not a strategy; remains a
  paper-phase fills question alongside lesson #49 (basis repricing).
- **I20-k market-neutral pairs reversion** (`i20k_pairs_bt.py`): the one class
  immune to the beta-null — 90 pre-committed same-sector pairs, z-score
  log-spread reversion, dollar-neutral futures legs. **Uniformly ANTI-
  predictive**: −34…−84bps/trade, dayT −2.8…−5.9, negative all years, worse at
  deeper entries. Spread divergence persists (relative-value momentum), and
  the mirrored book nets ≈ zero after double-leg costs. Closes mean-reversion
  on Indian equities at EVERY horizon/haircut tested in this repo.

### Verdict

**Eleven families, zero survivors, two OOS reads spent.** No new profitable
equity-market strategy was found; nothing earned a registry row. Combined with
§35 (I21 momentum dead) the accumulated picture is now very hard:

1. Directional equity drift on NSE futures ≈ universe beta. Selection overlays
   add <15bps and die under day-block CIs or OOS reads.
2. Mean-reversion is anti-predictive at every horizon, haircut, and neutrality
   structure tested (intraday §5a/§13, daily pairs I20-k).
3. Event classes (results/dividends/recon/buybacks) are either pre-traded,
   thin (n<40), or blocked on data (offer PDFs).
4. The repo's only capital-grade strategy remains **I6** — unchanged by this
   session, still parked at paper pending measured fills + basis re-read
   (§30/§31). Its full-sample t is 4.23 and the edge IMPROVED in OOS.

Reusable regardless: dper panel cache (`cache_1m/i20a_dper_panel.parquet`),
results-event-day table (`cache_1m/i20a_res_days.csv`), PIT-rank helpers,
the beta-null harness pattern (`i20g2_inference.py` — apply it BEFORE any
future directional-family celebration), and the fully-enumerated index
rebalance event table embedded in `i20e_recon_bt.py`.

## 38. I22 - the owner-mandated options-market workstream (2026-08-24) - letters a/b/c/d CONSUMED at gates or OOS; what the wreckage proves

Owner-directed session: iterate relentlessly on the OPTIONS market until a
strategy clears the house gates, under label **I22** with letter suffixes
forever, never incrementing past the integer (owner instruction 2026-08-24,
twice/final). Allocation history is itself a cautionary tale (lesson 46): the
owner first said **I23**, corrected to **I22-for-options** the same day; the
crypto track keeps **I23** (owner override recorded in `PREREG-I23.md`'s
header), and during the rename an `mv` briefly clobbered the sibling crypto
draft that had just landed at `PREREG-I22.md` — its bytes were restored
verbatim to `docs/PREREG-I23.md` and this track reclaimed I22 (full collision
note in the `PREREG-I22.md` header; no backtest ever ran under the wrong
label's name — the deterministic-reproduction check below proves byte-level
equivalence). `docs/PREREG-I22.md` is the canonical protocol, locked BEFORE
any I22 code ran; later letter specs (§4b/§4c/§4d) were each locked before
their first run and changed MECHANISM, never parameters of a failed cell.
Engine extensions built for this workstream: an **idx_1m index-spot adapter**
(`session_filter: true` handles off-session prints), a **premium-slippage
hook** (opt-in `slippage_bp`, headline pinned at 0 with −25/−50bps-of-premium
haircut views reported), and an **overnight exit type `next_open`**.
Regression cover: `backtest/tests/test_i22_engine.py`, **38 checks, all
passing** (re-executed 2026-08-24), including golden-run parity against the
committed `p3_ce_momentum_real_eod` baseline (hash `7d5ece4f…`). Costs:
`options_premium_rt` route (brokerage ₹15×2, txn, STT 0.0015 sell-premium,
GST); IS 2022-01→2025-01 under `purpose: tune` OOS lockout; one OOS read per
letter. Every variant reports its exit mix up front (§15 rule): a/c/d =
prem-SL/TP legs + 15:15 clock square-off (clock leg disclosed per I3
precedent); b = pure `next_open` overnight vs its own EOD arm.

### 38a. I22-a - stock-option expiry-day momentum - DEAD AT THE IS GATE (power), no OOS read

12-cell grid (thr{2%,3%} × rv{1.5,2} × (sl,tp){(.25,.75),(.4,1)} × side,
single-side thr3/rv2 cells dropped by lock), IS-only. The expiry-day CE
effect is REAL: best cells (thr3 CE) show **PF 2.13–2.58, +₹3.9–7.6k/lot**
— but **n ≤ 34** on liquid-50 monthly expiries and max t **1.67**, nowhere
near the n≥100/t≥3 gate. Every PE leg t NEGATIVE; BOTH-side pools t ≤ 1.45
(the PE mirror dilutes, not doubles). Seed-7 random-entry null LOSES
**₹476–738/lot** (PF<1) on identical slots/exits — the effect is not a
cost artifact. Non-expiry-day diagnostic: CE **−₹229** vs expiry-day
**+₹1,655** ⇒ the §6 expiry-specificity prediction (>2× net mean ratio)
**CONFIRMED**. Verdict: dead on event starvation, not on absence of signal;
no OOS read spent. Bookkeeping note: the same runs also exist under
mislabeled `i23a_*` names from the ID collision (deterministic
reproduction verified identical); those stray yamls are being removed, the
run directories stay untouched.

### 38b. I22-c - index weekly/monthly expiry-day momentum - DEAD AT THE IS GATE, no OOS read

Motivated by 38a's confirmed specificity: weekly expiries multiply events ~4×.
All eight NIFTY/BANKNIFTY × thr{40,70}bps × CE/PE legs FAIL the gate.
NIFTY CE is outright NEGATIVE (thr40: n36, **−₹944/lot, t −1.87, PF 0.33**);
BANKNIFTY uniformly negative (pooled views **t −1.06…−1.44**). Nulls also
lose. Asymmetry INVERTS vs stocks (38a PE-negative; here PE mildly positive)
— whatever drives expiry-day drift on single names does not transplant to
index weeklies post-Thursday→Tuesday switch. Verdict: DEAD at the IS gate;
no read earned.

### 38c. I22-b - overnight fresh-BUY selection via long ATM calls - IS PASSED, THE SINGLE OOS READ SPENT AND FAILED; LETTER CONSUMED

The §14i overnight edge expressed through options for the first time. IS
cell `nextopen/thr02/CALL`: **n 2013, +₹3,511/lot, t 3.73, PF 1.65, all
three IS years positive, t 3.28 at the −50bp haircut**. Convention warning,
disclosed because it decides the gate: t 3.73 is on the **₹/lot** series;
the engine-native bps-of-notional series reads **t 2.23** — the same trades
pass or fail t≥3 depending on sizing convention (lessons 41/42; conventions
must be named on every quote, which is now house rule). Mechanism audit:
next_open beats its OWN EOD arm by **+₹3,789/lot** ⇒ the edge IS the
overnight gap; §14i-through-options is confirmed mechanically, theta/IV
carry does not eat it. Null Δ **+₹3,671 ≥ SE 907**; day-block bootstrap CI
**₹[641, 7155]**. Gates passed ⇒ the ONE pre-committed OOS read (2025-01→
2026-07): **n 1592, +₹199/lot, t 0.49, PF 1.038**; 2025 +₹1.28L / 2026
−₹0.96L; −50bp view **−₹37**; bootstrap CI **[−1367, +1866]** ⇒ FAIL on the
locked bar. Letter consumed permanently. Interpretation: the option VEHICLE
works (delta carried the gap both directions); what decayed is the
SELECTION edge, into 2025–26, exactly like its §2 parent — this is the
third independent confirmation that the 2022–24 overnight accumulation
drift was regime, not skill.

### 38d. I22-d - intraday option-OI×IV aggression buying - DEAD AT THE IS GATE, no read earned

First intraday-OI test in repo history (per-minute `oi`/`iv` from the Dhan
parquets). The locked tercile-monotonicity requirement (lesson 30) FAILS
everywhere; the top-intensity tercile — the arm that had to clear the gate —
reads **t −3.31, PF 0.883, 0/3 years positive**: the strongest "informed
flow" fires are the WORST entries (aggression spikes at local tops). Two
structural findings outlive the letter: (1) **intraday stock-option buying
loses ~₹600/lot after costs EVEN AT RANDOM** (seed-7 null: n 18,664,
**−₹629/lot**) — STT-on-sell + spreads + intraday theta are a floor no
selection signal at this frequency has cleared; (2) data honesty items:
62% of fires refused fills (no print at the entry bar / premium < 0.5),
and RELIANCE's `iv` field is ≡0 until mid-2024 (data hole — any IV
conditioning must PIT-guard coverage). Verdict: DEAD at the IS gate; the
read was never in question and never spent.

### What the wreckage proves

1. **Expiry-day stock-option momentum is real but event-starved**: PF 2.1–2.6
   on monthly expiries with n≤34 cannot fund a gate; the effect exists at
   breadth (200-name universe) but liquid-50 monthly calendars give ~34
   trades in three years.
2. **Index weeklies don't carry it** — the asymmetry even flips sign; do not
   re-attempt index expiry-day momentum without a new mechanism.
3. **The overnight option vehicle works; the selection decayed** — I22-b's
   vehicle audit passed cleanly (own-EOD carry +₹3,789/lot), and the OOS
   flatline replicates §2/§27/I20-a decay, closing the family's third route.
4. **~₹600/lot structural drag means intraday option-BUYING strategies start
   deep in the hole** — treat any future intraday long-premium idea as
   needing >₹600/lot gross alpha just to reach zero (cf. §11's friction
   floor).
5. **Convention discipline can flip gate outcomes**: the same trade stream is
   t 3.73 in ₹/lot and t 2.23 in bps (lessons 41/42). Sizing convention must
   be named and frozen in the pre-registration BEFORE the gate is applied.

Letter **e is locked** (`PREREG-I22.md` §4e: expiry-day CE, thr 3% rv 2.0,
universe = every symbol with option coverage, −100bp binding haircut,
day-clustered gates) as the workstream's single disciplined continuation —
it fixes 38a's event-starvation by widening the EVENT SET, never the
parameters. Its outcome is recorded separately when run.

### Letter e outcome (recorded 2026-08-24): CONSUMED - NO READ EARNED

Single cell, all-optionable CE thr3/rv2/sl.25–tp.75: universe 215 explicit →
**213 loaded** (SENSEX/MIDCPNIFTY skipped, no spot). **n 110, net +₹1485/lot
(+1147bps), day-clustered t 1.41, PF 1.42, WR 30%**, years −++; CI95 bps
[−389, +2833]. Haircuts −25/−50/−100/−150bps → +1122/+1097/+1047/+997bps
(₹ +1188/+891/+296/−299). Seed-7 null (n 2200) **+₹263/lot (+2042bps),
t_cl 5.59** — the null OUT-EARNS the cell on bps (Δ −895 < SE 365) while the
cell beats it in ₹/lot (+1221): §4e forgot to pin the null-compare
convention — flagged as gate-convention ambiguity, lesson 42 reinforced;
fails t≥3, CI-low>0, null-beat regardless. liquid50 diagnostic row:
n 29, **+₹5463/lot, PF 3.07, t_cl 2.25**, yrs+++, CI [+476, +5633] —
quality persists, power doesn't. Verdict: letter e consumed, no OOS read.
Workstream closing state: five letters spent (a,b,c,d,e), zero registrations,
three confirmed micro-facts (expiry-specificity real on liquid stocks;
overnight-call vehicle sound but parent signal decayed 2025–26; ~₹600/lot
structural drag on intraday stock-option buying even at random). Further
options work needs a NEW owner-sanctioned front (real spread/bid-ask data
for honest smallcap fills, or a different mechanism family), not more
letters on these corpses.

## 39. I25 — ICT liquidity-sweep fade, 1m through 60m, all four markets (2026-08-25) — CONSUMED, OOS read SPENT and FAILED

Source prompt: `prompts/ICT-sweep-fade-plan.md`, itself from `prompts/ICT-1-in-25000.md`
(the one Silver Bullet config that survived a 25,000-config search on NQ/ES 1m).
Harness: `backtest/i25_core/` (`i25_data.py`, `i25_engine.py`, `i25_run.py`,
`i25_probe.py`, `test_i25.py`). Results: `backtest/results/i25_*.json`.

**Verdict: the sweep-fade has large, genuine predictive power whose SIGN FLIPS
with the market regime, which makes it untradeable as a fixed-side rule.** The
best long-only crypto 15m cell was strongly profitable in-sample (+25.88 bps,
t 5.46, beating a random-entry null by z 10.68) and **failed all five
pre-registered OOS criteria** (−47.50 bps, t −5.00, and significantly WORSE than
random at z −4.46). The single OOS read was spent on it via `docs/PREREG-I25-g.md`
and is gone. Full detail in §39i, which is the most important part of this entry.

### 39a. What was tested

Five variants, letter-suffixed on the one ID per owner instruction:

| Variant | Spec | Outcome |
|---|---|---|
| **I25-a** | The plan verbatim: sweep → displacement FVG → limit at the gap's proximal edge | DEAD, negative gross on all 24 IS cells |
| **I25-b** | I25-a with risk scale decoupled from signal scale (stop off ATR(60)/ATR(240), min-risk floor) | DEAD, and it refuted its own hypothesis |
| **I25-c** | Sweep fade, market entry next open, **no FVG**, conditioned on sweep depth + vol expansion, clock exit | Best 1m arm in every market, still 3.4x–99x short of costs |
| **I25-d** | I25-c on 5m / 15m / 60m bars — cost is fixed per trade while bar ATR grows, so cost/ATR falls | Edge per trade does rise with the bar; crypto 15m is the only market that reaches its cost |
| **I25-e** | I25-d plus a filter on the **realized depth** of the sweep bar (distinct from the detection threshold) | The one net-positive cell, and it fails four robustness checks |

Universes: NSE stock 1m (liquid-50, CA-adjusted, Muhurat-filtered), NSE index
(NIFTY/BANKNIFTY/FINNIFTY), 51 Binance USDⓈ-M perps, 10 G10 spot FX pairs.
IS 2022-01-01..2024-12-31 throughout. Rows outside the IS window are dropped
before any statistic is computed; every result JSON contains only 2022–2024.

### 39b. The four findings that matter

**1. The FVG step destroys the edge.** This is the headline and it is the exact
opposite of the source video's claim. Measured on FX (n=563k, the cleanest
sample), gross forward return from the fill in the traded direction:

| Arm | fwd5 | fwd15 | fwd60 | fwd240 |
|---|---|---|---|---|
| Sweep → market entry next open, **no FVG** | +0.067 (t 11.8) | **+0.108 (t 12.2)** | +0.155 (t 9.3) | +0.186 (t 5.7) |
| Sweep → wait for FVG → market entry | −0.033 | −0.025 | −0.004 | +0.083 |
| Sweep → wait for FVG → limit at proximal edge | −0.107 (t −13.1) | −0.081 (t −6.4) | −0.045 | +0.014 |

Waiting for the displacement gap does not filter chop, it removes the edge and
overshoots into negative. The plan's control **A1 beat every FVG-conditioned cell
in the grid**. P1 confirmed (sweep conditioning is load-bearing); P2 confirmed in
the repo's favour — §10's "market entry beats every retracement entry style"
transfers intact from 15m to 1m, and the limit-at-the-gap arm is worst of all,
which is what adverse selection on resting orders looks like. §12b's Inversion-FVG
remains the only ICT component that has worked here, and it worked as a filter on
an existing signal, never as an entry trigger.

**2. Fade is the right sign, but not everywhere.** On the market-entry arm the
fade is positive on FX (+0.108 fwd15) and crypto (+0.431, t 4.42) while the
continuation mirror is negative on both. NSE stock inverts: fade is positive only
to fwd15 (+0.324, t 3.12) and continuation is better at fwd60 (+0.417, t 2.40).
Do not assume the sign transfers across markets.

**3. The edge does not scale with stop distance (I25-b refuted).** The obvious
rescue for a sub-cost edge is a bigger trade, so a fixed per-trade cost becomes a
smaller share. It fails: the edge is a roughly fixed absolute quantity, not a
fixed fraction of risk. FX, 10 pairs, one config, bucketed on the stop distance
known at entry:

| Risk bucket (bps) | n | median risk | gross bps | edge/risk |
|---|---|---|---|---|
| 0–3 | 139,809 | 1.45 | 0.180 | 0.124 |
| 3–6 | 64,420 | 4.07 | 0.175 | 0.043 |
| 6–10 | 20,983 | 7.24 | 0.124 | 0.017 |
| 10–15 | 5,006 | 11.58 | 0.088 | 0.008 |

Gross flat, edge/risk down 15x. A single-pair read had shown +1.89 bps in the
wide bucket; it was an n=542 artifact the 10-pair sample erased. **Widening stops
on a thin edge buys nothing.**

**4. Raising the bar timeframe DOES raise edge per trade (I25-d).** This is the
one lever that works, because cost is fixed per trade while a bar's ATR grows
with the timeframe. Median 1m ATR and the resulting cost/ATR:

| Market | tf=1m | tf=5m | tf=15m | tf=60m |
|---|---|---|---|---|
| fx cost/ATR | 1.05 | 0.40 | 0.22 | 0.11 |
| crypto cost/ATR | 1.19 | 0.46 | 0.25 | 0.12 |
| nse_stock cost/ATR | 2.81 | 1.22 | 0.70 | 0.36 |

Conditioned gross edge climbs with it: crypto 0.76 → 3.55 → 17.11 → 10.73 bps
across 1/5/15/60m. **Crypto 15m is the only (market, timeframe) pair whose edge
reaches its round trip.** FX 60m nominally clears cost too but at t 1.42 on
n=1,442, which is not distinguishable from zero. NSE stock is negative at 1m, 5m
and 15m and only turns positive at 60m on a thin, insignificant sample.

### 39c. Cross-market comparison — which market pays best

Traded arm (I25-c), 1m bars, best cell per market by gross, net of costs, IS only:

| Market | best cell | n | gross | t | cost | **net** | PF | win | TP/SL/time |
|---|---|---|---|---|---|---|---|---|---|
| fx | `sw1.5\|ar1.0\|time\|stop3.0\|hold240` | 63,541 | +0.47 | 6.82 | 1.61 | **−1.14** | 0.82 | 25.9% | 0/70/30 |
| nse_index | `sw0.5\|ar0.0\|time\|stop3.0\|hold240` | 8,128 | +2.33 | 5.03 | 14.35 | **−12.02** | 0.46 | 24.9% | 0/59/41 |
| nse_stock | `sw0.5\|ar0.0\|time\|stop3.0\|hold240` | 119,923 | +1.16 | 5.03 | 26.35 | **−25.19** | 0.42 | 25.3% | 0/55/45 |
| crypto | `sw1.0\|ar1.0\|time\|stop3.0\|hold240` | 450,385 | +0.32 | 1.45 | 16.00 | **−15.68** | 0.74 | 27.1% | 0/69/31 |

Every market's winner is the **same structure**: clock exit at 240 bars behind a
wide 3-ATR stop. No take-profit cell won anywhere. Gross is positive at t 5.0–6.8
in three of four markets, which is the durable part: the signal is real and it
reproduces across four unrelated markets.

Ranked by fraction of its own friction recovered at 1m: FX 29.4%, NSE index 16.2%,
NSE stock 4.5%, crypto 2.0%. Ranked by absolute gross bps the order flips to NSE
index (+2.33), NSE stock (+1.16), FX (+0.47), crypto (+0.32). Long and short are
both negative net in all four, so hard rule 5 is satisfied with no surviving
one-sided variant. **At 15m, crypto overtakes everything** — see below.

Taking each market at its **best feasible timeframe** with the I25-e filter, which
is the fairest cross-market answer to "where does this pay most":

| Market | best tf | best cell | n | gross | **net** | t | verdict |
|---|---|---|---|---|---|---|---|
| **crypto** | 15m | `md2.0\|ar1.0\|time\|stop3.0\|hold30` | 7,757 | +23.68 | **+7.68** | 1.99 | net-positive, fails 4 robustness checks |
| fx | 60m | `md1.0\|ar0.0\|time\|stop3.0\|hold30` | 2,114 | +2.82 | **+1.25** | 0.94 | positive, not distinguishable from zero |
| nse_stock | 15m | `md3.0\|ar1.0\|time\|stop3.0\|hold8` | 124 | +27.71 | +1.36 | 0.09 | n degenerate |
| nse_index | 15m | — | 7 | — | ~0 | 0.00 | n degenerate |

**Crypto is the answer to "which market makes most".** It is the only one with a
net-positive, adequately powered cell, and it is not close: crypto's 15m cell has
60x the trade count of NSE's and the only t-stat above 1.

A structural caveat on the NSE rows, which is a limit of the design rather than a
verdict on the market: **an NSE session holds 25 bars at 15m and exactly 7 at
60m.** A k=3 fractal needs 7 bars and is only usable 3 bars after it forms, and
this engine refuses to sweep a level from a previous session, so at 60m barely
anything can fire (n=21 across 50 names over 3 years). NSE was genuinely tested at
1m and 5m and is clearly negative there; at 15m and 60m it is **untested, not
refuted**. Testing it would need cross-session levels, which is a different
strategy (overnight gaps then carry the signal, cf. §26).

### 39d. The one net-positive cell, and why it does not count

`I25-e`, crypto, 15m bars, `md2.0|ar1.0|time|stop3.0|hold30`: first-touch sweep
detection, keep only sweeps whose bar pierced the level by ≥2 ATR, require
ATR(14)/ATR(240) ≥ 1.0, market entry next open, 3-ATR stop, clock exit at 30 bars
(7.5 hours). n=7,757, 8.0 trades/day across 51 coins.

| Metric | Value |
|---|---|
| gross | **+23.68 bps** (t 6.14) |
| cost | 16.00 bps |
| **net** | **+7.68 bps** (t 1.99) |
| PF / win | 1.066 / 51.98% |
| exit mix | 0% TP / 26% SL / **74% time** |
| 2022 / 2023 / 2024 | **−4.91** / +20.30 (t 4.43) / +0.67 |
| long / short | +16.74 (t 3.50) / **−7.36** (t −1.13) |
| drop-top-10 of 51 coins | **−1.64** (t −0.39) |
| net at 1.5x cost | **−0.32** |

It clears net>0 and the crypto t≥1.5 bar, and fails everything else. Four
independent robustness failures, not one gate technicality: the edge lives in
2023, in 10 of 51 coins, on the long side only, and dies to a 50% cost increase.
2023 was a crypto recovery year and a long-biased fade of downside sweeps is
exactly what profits from it. **Recorded as the best variant found, not as a
candidate. The OOS read was not spent on it.**

Deeper filtering does not rescue it: `md3.0` raises gross to 20.48 but t falls to
0.71, 2024 goes to −52.45, and drop-top-10 to −11.59. The apparent gain from
tightening is n collapsing from 7,757 to 3,204.

### 39e. Falsifiable predictions, scored

| # | Prediction | Result |
|---|---|---|
| P1 | Sweep conditioning is load-bearing, A1 > A2 | **CONFIRMED**, and more strongly than stated: A1 beat every FVG arm |
| P2 | FVG limit entry ≤ market entry | **CONFIRMED**; the plan expected a possible flip at 1m, it did not flip |
| P3 | A3 (HTF bias filter) lowers t | **NOT RUN** — the cost gate fired first |
| P4 | A4 (no TP/SL) carries most of the P&L | **CONFIRMED in shape**: clock exits beat TP/SL on the same signal in all four markets, and no TP cell won anywhere |
| P5 | Win rate lands 48–56%, not 70–80% | **REFUTED both ways**: 25–27% on the 1m RR2/clock cells, 52% on the 15m clock cell. The folkloric figure is wrong and so was the plan's; an RR>1 exit mechanically produces sub-50% hit rates |

### 39f. Exit mix, and the standing tension with the house style

Reported up front per CLAUDE.md. The edge is drift that accumulates over roughly
15–60 bars, not a bounce, so a clock exit beats TP/SL everywhere tested. **No
take-profit cell won in any market at any timeframe.** The best cells run 0% TP,
26–70% SL, 30–74% time.

This is §15 again. Converting this signal to target-level or trailing stops
removes the mechanism carrying its P&L, and trailing stops are already refuted
twice (§8b, §11). Moot here since nothing survives, but it is one more datapoint
that this repo's measurable edges keep landing on clock exits while the stated
trading style is TL/SL/trailing-SL.

### 39g. Engineering notes worth keeping

- **`sizing_atr` memoised by `id(b)`.** CPython reuses object addresses after GC,
  so a joblib worker processing symbols in sequence could receive a previous
  symbol's ATR array — silently corrupting the vol-regime feature and throwing
  IndexError when the stale array was longer. Cache now lives on the `Bars`
  object. **Any per-object memo keyed by `id()` is a latent correctness bug in a
  multi-symbol loop.**
- **Detection threshold ≠ realized-value filter.** `sweep_buf` changes which bar
  fires (a level survives shallow pierces); a filter on the realized depth of the
  bar that did fire keeps first-touch detection and then selects violent sweeps.
  Both are implementable, they select different samples, and they differ by 4x in
  measured edge (5.82 vs 23.68 bps gross). Conflating them cost an hour.
- **Quantile conditioning is soft lookahead.** The probe's "> p70" thresholds are
  computed over the whole IS sample and are not knowable live. Absolute ATR-unit
  thresholds are, and here they scored *better* — but the quantile version must
  never be quoted as a result.
- **Non-atomic cache writes corrupt under concurrency.** Three `_cache_i25`
  parquet files were truncated to 4 bytes by racing workers, and one NSE grid ran
  on 47 of 50 names before it was caught. Writes are now tmp+`os.replace`.
  `find -size -1k` does not find 4-byte files on macOS (block rounding); use
  `-size -1000c`.
- **`pgrep -f <script>` in a wait loop matches the wait loop itself**, because the
  shell's own command line contains the string. Such a loop never exits. Match on
  the interpreter too (`pgrep -f "python3.11 .../i25_run.py"`).
- **`M&M` breaks an unquoted shell symbol list** — `&` backgrounds the command and
  silently truncates a 50-symbol run to 11. Quote symbol lists.
- `test_i25.py` carries a truncation-based no-lookahead check: run on the full
  series and on a prefix, and every trade closing inside the prefix must come back
  bit-identical. Passes on both the FVG and market-entry arms.
- `i25_data.py` is the reusable piece: one loader returning identical numpy
  structs for NSE stock (CA-adjusted), NSE index, crypto and FX at any timeframe,
  with a session-id field that carries NSE's 15:20 square-off, the FX weekend stop
  and crypto's 24/7 continuity without the engine knowing which market it is on.
  Any future multi-market bar study should start there.

### 39h. What would have to be true to revisit

Not a re-parameterisation of these grids; they are exhausted, and tightening the
filter only trades n for noise. Two things would genuinely change the arithmetic:

1. **A cheaper crypto round trip.** At 16 bps taker the 15m cell nets +7.68 and
   dies at 1.5x stress. A validated maker-fill model near 5 bps would move it to
   roughly +18 bps and make the robustness failures the only obstacle — but
   `crypto_costs.MAKER_IS_UNVALIDATED` is True for a reason, and no maker-fill
   model exists in this repo.
2. **A reason for the 2023-only, long-only, 10-coin concentration.** If that is
   regime rather than noise, the honest form of this idea is a regime-conditional
   long-only crypto strategy, which is a different pre-registration and a
   different ID.

Both are vehicle and regime questions, not signal questions. The signal itself is
settled: it exists, it is worth roughly 9% of one bar's ATR, and that is less than
it costs to trade anywhere this repo can reach.

### 39i. The OOS read, and the reason it was worth spending

The 1m work (§39a–h) died on costs. Pushing to 15m bars, restricting to the long
side (40 short cells, zero positive IS) and filtering on realized sweep depth
produced a cell that looked genuinely good in-sample:

`crypto | tf=15m | md2.0|ar1.0|long|time|stop5.0|hold30` — n 4,853, net **+25.88
bps** (t 5.46), PF 1.257, win 56.4%, +17.88 at 1.5x cost stress, drop-top-10
**+15.11** (t 2.94), and it beat a matched random-entry null by **+42.81 bps,
z 10.68**. Five of six house gates, and the N0 control that killed I20-g and
I20-h passed comfortably. Its one known IS failure (2022 negative) was declared
in the pre-registration before the read.

`docs/PREREG-I25-g.md` was locked with five pass criteria and five falsifiable
predictions, then **exactly one OOS read (2025-01-01..2026-08-18) was spent.**

**It failed all five.** OOS net −47.50 bps (t −5.00), *gross* −31.50 (t −3.32),
drop-top-10 −62.67, and against the null it came in at −26.12, **z −4.46 on the
wrong side**. A sign flip, not a decay, and not a cost problem.

The decomposition is the finding. Alpha over the matched random-entry null, by
year, across all five:

| Year | edge over null | z | crypto tape |
|---|---|---|---|
| 2022 | −4.18 | −0.50 | bear |
| 2023 | +62.42 | **+12.82** | recovery |
| 2024 | +61.99 | **+7.44** | bull |
| 2025 | −89.25 | **−10.44** | drawdown |
| 2026 | +55.58 | **+7.47** | up |

**|z| between 7 and 13 in both directions.** This is not a weak edge, and it is
not noise — it is a large effect whose sign is set by the regime. Fading a swept
low pays when the market mean-reverts and is actively harmful when it trends
down, because the swept low simply keeps going. The two down-regimes (2022, 2025)
are the two failures; the three up-regimes are all strongly positive.

Corroborating this from the other side: **3 of 40 OOS short cells were
net-positive (best +17.53)** — the first time short-side cells have paid anywhere
in this repo — in exactly the window where the long side collapsed. That is the
same fact seen from the mirror.

Predictions scored: P1 refuted (OOS −47.50 vs a predicted +5..+45; by the
prereg's own wording the IS number was selection noise). P2 refuted (z −4.46 vs
predicted >3). P3 split (win 46.7% refuted, exit mix 81.6% clock confirmed).
P4 refuted (short side paid OOS). **P5 confirmed emphatically** — the regime
dependence was the one thing predicted correctly, and it turned out to be the
whole story.

**Lesson for the next idea.** A null control on the full sample can hide a
sign-flipping edge: aggregated over 2022–24 this signal beat its null at z 10.68
and still had a year of zero edge inside it. **Run the null per regime, not just
pooled.** Had that been the IS bar, this cell would have been rejected before the
OOS read was spent, because 2022 already showed z −0.50.

The obvious follow-up — a regime detector that flips the *side* rather than
gating entry — is a different mechanism. It needs its own ID, its own
pre-registration and its own OOS read. **I25 is closed.**

## 40. I26 — regime-conditional sweep fade (2026-08-25) — CONSUMED, OOS read SPENT and FAILED

Successor to I25 (§39). Pre-registration: `docs/PREREG-I26.md`, locked before the
read. Harness: `backtest/i25_core/` (`regime_sign` in `i25_engine.py`, grid `i26`
in `i25_run.py`, null in `i25_null.py`). Results: `backtest/results/i25_i26_*.json`.

**Verdict: DEAD, six of six pre-registered criteria failed. Together with §39i
this closes the ICT sweep-fade idea across two independent OOS reads.**

### 40a. The hypothesis, and why it deserved an ID

§39i established that the sweep signal carries alpha of |z| 7–13 against a
matched random-entry null **in both directions**, with only its sign tracking the
regime. I25-g fixed the side long-only and was destroyed. I26 conditions the side
on the sign of a trailing 960-bar return instead: uptrend ⇒ take swept-low fades
(long), downtrend ⇒ take swept-high fades (short), disagreement ⇒ no trade.

That is a different mechanism, so it took the next free ID rather than an eighth
I25 letter. The direction of the fix came from I25's *OOS* evidence, not from
fitting IS.

### 40b. It passed everything IS, including the check I25 lacked

`crypto | 15m | md2.0|ar1.0|fade|reg960|time|stop5.0|hold30`, n=3,085:
net **+30.26 bps (t 5.01)**, gross +46.26, +22.26 at 1.5× cost, PF 1.302,
win 55.2%, drop-top-10 +14.49 (t 2.29). **All six house gates passed** — the only
cell in this whole line of work to do so. Two things I25-g could never manage:
2022 positive (+16.76, it had been −29.43) and **both sides net-positive**
(long +38.98 t 5.22, short +17.83 t 1.77), satisfying hard rule 5 by result
rather than by exclusion.

Per-year null control, the check whose absence cost I25 its read:

| Year | edge over null | z |
|---|---|---|
| 2022 | +31.98 | **3.24** |
| 2023 | +44.32 | **7.22** |
| 2024 | +68.54 | **6.49** |
| pooled | +47.44 | 9.74 |

Every individual year beat its null, bear year included. The IS case was as
strong as this repo's methodology can make one.

### 40c. The OOS read killed it anyway

| Metric | IS | OOS |
|---|---|---|
| n | 3,085 | 1,264 |
| gross | +46.26 (t 7.66) | **−1.67 (t −0.19)** |
| net | +30.26 (t 5.01) | **−17.67 (t −1.99)** |
| drop-top-10 | +14.49 | −37.53 |
| long / short | +38.98 / +17.83 | **−43.21 (t −3.27)** / −0.96 |
| vs null pooled | +47.44 (z 9.74) | **−3.69 (z −0.51)** |
| vs null 2025 / 2026 | — | **−27.49 (z −2.74)** / +26.89 (z +3.09) |

Six of six criteria failed. P3, the central pre-registered test ("2025 must be
positive or null-beating, else the regime switch is cosmetic"), failed at −40.84.

### 40d. What two spent reads jointly prove

| | IS net | OOS net | 2025 vs null | 2026 vs null |
|---|---|---|---|---|
| I25-g, fixed side | +25.88 (t 5.46) | −47.50 (t −5.00) | z **−10.44** | z +7.47 |
| I26, regime-conditional | +30.26 (t 5.01) | −17.67 (t −1.99) | z **−2.74** | z +3.09 |

The regime switch **worked in the predicted direction** — it cut 2025's
anti-predictiveness from z −10.44 to z −2.74 and more than halved the OOS loss.
It was not enough.

The joint finding is the durable one: **whichever configuration wins in-sample,
the out-of-sample window systematically favours a different one.** In this read
the top three OOS cells were all `cont` (continuation) — the family IS selection
scored at −20 to −37 bps and rejected. Same in §39i, where short cells paid OOS
for the first time in repo history, in exactly the window the long side collapsed.
A signal whose profitable configuration is only identifiable in hindsight is
non-stationary, and non-stationary is untradeable regardless of how large the
in-sample t-stat is.

### 40e. Cross-market

The I26 mechanism was run IS-only on the other three markets: **zero gate-passing
cells out of 180** (fx 60m and 15m, nse_stock 15m and 5m, nse_index 15m). Closest
was fx 60m at t 1.63, net +10.53, below the t≥2.0 FX bar. The nse_index top row
(net +130 bps, t 2.79) is n=4 trades over three years and fails on sample size —
a reminder to read n before net.

### 40f. Lessons

1. **Run the null per regime, not pooled** (from §39i). I26 applied it and still
   died, which means it is necessary but nowhere near sufficient.
2. **Passing every IS gate, including a per-year null at z 3–7, was not
   predictive of OOS survival.** This is the strongest single caution in this
   repo's history: the IS bar can be maxed out and still tell you nothing. Two
   pre-registered reads on two mechanisms, both failed.
3. **Deriving a fix from an OOS read does not immunise it.** I26's mechanism came
   from I25's OOS evidence, which felt principled, and it still overfit.
4. Do not chase the arm that happened to win OOS. Both reads ended with the
   rejected family topping the OOS table; substituting it is the error
   pre-registration exists to prevent.

**The ICT sweep-fade idea is closed.** A third attempt needs a genuinely new
information source, not another way to slice this one.

## 41. I27 — walk-forward config switching on the sweep signal (2026-08-25) — NOT REGISTRABLE, no OOS read taken

Harness: `backtest/i25_core/i27_wf.py`. Successor to §39/§40.

### 41a. The gap in my own §40 conclusion

§40d concluded that the sweep signal's winning configuration is "only
identifiable in hindsight". That inference is wrong as stated. Hindsight is
needed to pick a config for a *fixed* window; it is not needed if regimes
**persist**, because then trailing data identifies the regime with no forward
information at all. The regimes here last roughly a year each (2022 down,
2023–24 up, 2025 down, 2026 up), so the claim was worth testing rather than
asserting.

I27 scores each candidate every `rebal` days on the trailing `lookback` days,
using **only trades that had already closed** by the decision instant, then
trades the winner forward. No trade in the track uses its own future.

### 41b. Result — adaptive beats both fixed configs and is still not a strategy

Crypto 15m, 51 coins, 2022-01-01..2026-08-18, `md2.0|ar1.0|stop5.0|hold30`,
candidates {fade, cont}:

| Config | n | net bps | t | per-year (22/23/24/25/26) |
|---|---|---|---|---|
| always-fade | 11,035 | −0.73 | −0.21 | — |
| always-cont | 10,934 | −34.09 | −9.69 | — |
| WF lb90 rb30 | 10,101 | −1.73 | −0.48 | −50/+12/−6/+10/+5 |
| **WF lb180 rb60** | 10,135 | **+5.87** | 1.64 | −50/+20/+15/+24/−6 |
| WF lb365 rb90 | 10,141 | −0.90 | −0.25 | −3/+20/+15/−11/−56 |

Switching does add value: the best walk-forward beats always-fade by ~6.6 bps and
always-cont by ~40. **It is still not registrable.** Net +5.87 bps at t 1.64
fails the every-year gate (2022 −50, 2026 −6), the lookback was chosen after
seeing all four variants, and the track runs across 2025–26, a window already
read twice in §39i and §40. Nothing here is clean out-of-sample, and **no OOS
read was spent** — there was no clean holdout left to spend one on.

The failure mode is specific and worth recording: **the lag at regime turns costs
more than the switch saves.** A 180-day lookback needs months to notice a turn,
and the turns are exactly where the losses concentrate. Shorter lookbacks react
faster and whipsaw instead (lb90 is negative, with 10 flips over 51 blocks).

### 41c. The decisive test — it is 100% beta, 0% alpha

Every variant to this point was directional, so every one carried market
exposure. If the sign flips with the regime, the natural reading is that the
"signal" IS the regime. That is testable directly: measure each trade's return
**relative to the equal-weight move of the whole 51-coin universe over that
trade's own holding window**. This is what a balanced long/short book earns; the
shorts hedge the longs, so there is no extra hedge leg and cost stays 16 bps.

Crypto 15m, IS 2022–24, `ar1.0|stop5.0|hold30`, both sides:

| window | md | n | directional | t | **cross-sectional** | t |
|---|---|---|---|---|---|---|
| IS 2022–24 | 1.0 | 24,421 | −7.58 | −3.55 | −9.25 | −4.85 |
| IS 2022–24 | 1.5 | 13,145 | −1.13 | −0.38 | −6.78 | −2.50 |
| **IS 2022–24** | **2.0** | 7,658 | **+12.36** | **3.07** | **−0.30** | **−0.08** |
| OOS 2025–26 | 2.0 | 3,384 | −31.08 | −4.85 | **−24.07** | **−5.24** |
| **FULL 2022–26** | **2.0** | 11,035 | −0.73 | −0.21 | **−7.55** | **−2.44** |

Cross-sectional per-year at md2.0: 2022 −12, 2023 +15, 2024 −12, 2025 −21,
2026 −28. Four of five years negative.

At the exact IS threshold where the directional book earns +12.36 bps at t 3.07,
the beta-neutral book earns **−0.30 bps at t −0.08** — zero to two decimal places
of t-stat. Over the full five years it is **−7.55 at t −2.44**, and out-of-sample
**−24.07 at t −5.24**.

So the finding is stronger than "no alpha". **The ICT sweep fade has NEGATIVE
cross-sectional alpha: the coins it selects underperform the universe.** Its
entire apparent edge was market beta, and its actual coin-selection content is
worse than picking at random. Checked in all three windows, so this is not a
single-window artifact.

This single number explains every earlier result at once:

- why the sign flips by regime (the sign *is* the regime: 2022 and 2025 down,
  2023/24/26 up);
- why I25-g and I26 both looked excellent IS and inverted OOS (they were fitting
  which way the market went in the fitting window);
- why beating a random-entry null at z 9.74 was not evidence of skill — the null
  randomises *entry timing* but the real book and the null both carry beta, so
  the comparison rewards market timing, which does not persist;
- why the walk-forward in §41b lands at break-even (timing beta with a lag);
- why no cost model or timeframe could rescue it: there was never an alpha to pay
  costs out of, and the selection component was negative.

**Methodology lesson, and the most transferable thing in §39–§41: a random-entry
null does NOT establish alpha for a directional book.** It controls for entry
timing, not for market exposure. The beta-neutral (cross-sectional) test is the
one that separates skill from exposure, it costs one extra column of arithmetic,
and it would have killed this idea before either OOS read was spent. Run it
first, on any directional strategy, in any market.

### 41d. Where this leaves the idea

Nine mechanisms have now been tested on this one signal: the source FVG spec,
risk scaling, conditioned market entry, timeframe escalation, realized-depth
filtering, side selection, regime-conditional side, adaptive switching, and
cross-sectional neutralisation. Two earned pre-registered OOS reads and both
failed.

The idea is closed, and §41c says why rather than merely that: **the sweep fade
carries no cross-sectional alpha at all.** What looked like a signal was market
exposure, timed. You cannot build a strategy out of it because there is nothing
in it to build with. A tenth slice of the same information is pointless; a new
information source is the only way forward.

---

## 42. Binance funding/basis carry, answering `ksi-plans/arbitrage-binance.md` (2026-09-21) — DEAD for capital, I15 CONSUMED at the IS gate

Full write-ups: `docs/CRYPTO-CARRY-VERDICT.md` (synthesis) and
`docs/CRYPTO-CARRY-REALITY.md` (measurements). Supporting numbers in
`backtest/results/quarterly_perp_spread_study.md`, `i15_is_sweep.md`,
`perm_hedge_is.md`, `funding_snipe_is.md`, `carry_capital_sweep.md`.
No OOS read was spent anywhere in this work.

The plan file describes I9 and I12, already DEAD for capital on capital
efficiency rather than on signal. This session tested seven things those two
runs did not, and the trade still does not pay.

**Real Binance fees, bps of gross notional per round trip.** Spot+perp 15.0
taker and 12.0 maker. Perp+quarterly 10.0 taker and 4.0 maker. Quarterly held
to delivery 7.5-10.0, with no extra fee leg because settlement is the close.
Fees turned out to matter far less than expected: on the I12 stream a fee-tier
step moves excess return by 0.3 to 2 points a year while a leverage step moves
it by 5 to 15. Breakeven round trip is 30.8 bps against 15 bps of real taker
cost, so the result does not depend on maker fills. That matters because
`crypto_costs.py` sets `MAKER_IS_UNVALIDATED = True` and this repo has no
maker-fill model anywhere.

**I15 is now CONSUMED, rejected at the IS gate, OOS never read.**
`docs/PREREG-I15.md` proposed replacing the expensive spot leg with a quarterly
futures leg. Two independent methods killed it and they agree. A descriptive
measurement over 36 BTC/ETH contracts 2022Q1-2026Q2 at three entry horizons
(108 observations) shows a futures-only book held to settlement earns exactly
realised funding minus basis at entry, path independent, and the net median is
NEGATIVE at every horizon: -0.93% at 90 DTE, -1.40% at 60, -0.98% at 30, with
only 36-42% of observations positive. The locked 64-cell I15 grid then died at
step 1 on trade count, best cell n=22 against a floor of 30. Binance lists
quarterly contracts for BTCUSDT and ETHUSDT only, so even a real premium could
never diversify past two correlated names.

**The general result, and the only part worth remembering.** A delta-neutral
crypto carry book is a synthetic dollar deposit. Compare the quarterly basis
against SOFR over the same window and the difference is +1.69 points in 2022
and -0.12 in 2023. The carry is the dollar risk-free rate wearing a crypto
costume, which is why no fee tier, no structure and no leverage step rescues
it. Exactly one configuration clears an Indian hurdle rate before tax, and it
gets there through 3x leverage rather than through any edge. Under the most
likely reading of Indian VDA tax law that configuration inverts into a large
loss, because the realised leg is taxed while the unrealised hedge leg is not.

**What survives as reusable knowledge.** The pooled cross-margined book's worst
adverse mark across both the May 2022 LUNA collapse and the November 2022 FTX
failure was 0.1133% of gross notional, giving a maximum safe leverage of 21.96x
against the 3x actually used. So the structure is genuinely robust; it is the
return that is absent, not the risk control.

**Data defect found and still open:** `backtest/data/crypto_perp_1h/BANANAUSDT.csv.gz`
is corrupted and breaks I12 replays, which is why a replay returned n=156
against the published n=179.

---

## 43. The `ksi-plans/` sweep — seven plans, four markets, zero survivors (2026-09-21)

Owner instruction: work through every plan in `ksi-plans/`, backtest each on
every applicable market, register only profitable iterations. Seven plans ran
(the eighth, `arbitrage-binance.md`, is §42). Six single-strategy plans plus
the combinations file. Every one is DEAD. One OOS read was spent and failed.

Markets available and their house round-trip costs, which decide most of what
follows: nse_stock 26.35 bps, nse_index 14.35, crypto 16.0, fx ~1.0.

### 43a. Verdict table

| plan | markets tested | decisive number | killed by |
|---|---|---|---|
| `fvg.md` | 4 | best gross fill +1.16 to +1.32 bps; net -19.5 to -22.7 | no gross edge, then cost by ~20x |
| `ifvg.md` | 4 | IS alpha real, overlap-adj t 0.6-1.0; **OOS -7.61 bps t -1.50** | overlap-inflated t, then OOS |
| `opening-range-bracket.md` | 4 | NSE gross +7.74 vs 12-15 hurdle; FX best +0.29 t 1.03 | no gross edge anywhere |
| `vwap-mean-reversion.md` | 4 | gross -0.85 to +1.64 across all 18 cells | no gross edge anywhere |
| `vix-mean-reversion.md` | nse_index | excess over buy-and-hold +9.5 bps t 0.49, n 18-36 | 100% index beta |
| `pead.md` | NSE equity | surprise proxy unbuildable; EAR version beta-neutral -26.11 t -1.26 | data, then beta |
| `combinations.md` | see §43g | see §43g | parentage |

### 43b. `fvg.md` — standalone FVG fill, and a control-bias trap worth recording

The plan asked whether the gap fill adds or destroys edge when run as a fully
standalone signal, the one arrangement §10, §39b and §12's `ab110` never tested.
Answer: it destroys, a fourth independent confirmation.

The trap is the part worth keeping. The first pass measured the no-wait control
only over gaps that eventually FILLED, which made the control read -9.08 / -15.73
/ -28.03 bps on nse_stock at t -39 / -42 / -35, and crypto at t -138. Those
numbers said the fill entry beat the control by 10-40 bps in every market, which
would have contradicted §10 and §39b. It was selection bias: a gap fills only when
price moves back against the direction it points, so restricting the control to
filled gaps conditions it on an adverse move and drives it negative by
construction. **A control sample whose n equals the treatment sample's n is the
tell.** The corrected control runs over every formed gap.

Corrected, IS, gross, fill vs unconditioned control (fwd5/fwd15/fwd60 bps):

| market | fill | control |
|---|---|---|
| nse_stock | +1.16 / +1.32 / -1.03 | **+2.97 / +5.11 / +4.54** |
| nse_index | +1.07 / +0.18 / -0.76 | **+1.19 / +1.58 / +2.02** |
| crypto | -0.14 / -0.07 / +0.04 | -1.65 / -0.01 / -1.04 |
| fx | +0.15 / +0.07 / -0.16 | -0.17 / -0.23 / -0.55 |

Base rate worth knowing: **87-90% of formed gaps trade back into their own zone
within 40 bars** in every market. That high fill rate is why dropping the
never-filled 10-13% cost almost no sample size while injecting a large bias.

### 43c. `ifvg.md` — the one signal with real alpha, killed by overlap then by OOS

§12's `ab001` prior reproduced cleanly standalone. On nse_stock liquid-50 long,
gross forward return rises monotonically with horizon while cost stays fixed per
trade, and the cross-sectional alpha rises with it:

| hold (15m bars) | n | gross | net | alpha | alpha t |
|---|---|---|---|---|---|
| 26 | 16,314 | 13.9 | -12.46 | +6.40 | 3.67 |
| 50 | 11,167 | 27.8 | +1.47 | +11.38 | 3.83 |
| 100 | 6,764 | 44.8 | +18.49 | +23.43 | 4.51 |
| 150 | 4,856 | 68.2 | +41.81 | +34.41 | 4.60 |
| 200 | 3,785 | 86.9 | +60.50 | +44.83 | 4.68 |

Alpha holds at ~50% of gross at every horizon, so half is market and half is
selection. Removing the stop is what turns it positive: the same signal reads
-20 to -24 net with the plan's gap-edge stop attached, and no stop width gets the
fire rate under 20% (70.5% at 3x ATR, 56.2% at 5x, 40.0% at 8x). The plan's
bracket is a clock exit wearing a stop-loss costume.

**Two checks killed it.** Overlap-adjusted t (§23d method) sits at 0.6-1.0 at
every horizon, never near the 2.0 selection bar: the IS window holds only 90-690
effectively independent observations behind 3,785-16,314 nominal trades, a 5-6x
deflation against I12's 3x. And per-year alpha t decays monotonically, 7.3-7.6 in
2022 down to 1.3-1.6 in 2024, so the significance sits in the first year.

The OOS read was then SPENT and FAILED: liquid-50 n 4,506, net **-7.61 bps
t -1.50**, both OOS years negative (2025 -0.07, 2026 -22.22), drop-top-10 -18.64
at t -3.67. Full-210 fails the same way at -5.24 t -1.88. Short side stays dead
everywhere (OOS -17.93 t -3.85).

**The most instructive number in the whole session:** OOS beta-neutral alpha is
**+35.30 bps at naive t 7.15**, deflating to ~1.44 under the same §23d correction.
So the signal really does carry universe-relative selection content, out of
sample, and it still loses money, because gross directional return of +18.74
cannot cover a 26.35 bps round trip. Real alpha is not the same as a tradeable
edge when the alpha is smaller than the toll.

### 43d. Crypto IFVG is the §41c signature again

Crypto gross climbs with horizon to +34.97 bps at h400 and net reaches +18.97,
which looks like a winner until the alpha column is read: **-11.5 / -23.9 / -44.3
/ -93.2 / -184.4 bps at t -9 to -12**, getting worse with horizon. That is 100%
market beta with actively NEGATIVE selection content, exactly what §41c found on
I27. Same trigger, opposite sign of selection content on NSE and on crypto.

### 43e. `opening-range-bracket.md` and `vwap-mean-reversion.md` — no gross edge to buy

ORB: NSE full-210 N=15 no-buffer gross +7.74 bps at t 17.04 (short +9.98, long
+5.01) against a 12-15 bps all-in hurdle, and a stop-order entry fills into
momentum so the real toll sits at the top of that range. nse_index gross -0.21.
Crypto 00:00 UTC range, 0 of 27 cells positive. FX, the cheapest venue in the
repo at ~1 bp, got the full sweep across London 07:00 and NY 13:00 opens, 54
cells: best is +0.29 bps at t 1.03, and its beta-neutral decomposition reads raw
+1.66, dollar-basket-implied +0.64, **beta-neutral -0.48 at t -0.82**. The pooled
positive was the dollar factor.

VWAP fade: gross sits in a band of **-0.85 to +1.64 bps across all 18 cells** on
both nse_stock and fx, on 61k-245k trades per cell. This is not the
raise-k-and-starve-the-sample failure the plan predicted; the edge is flat at
zero regardless of k, sigma window or stop width. Mechanism finding: **70-75% of
fades hit the stop before ever touching VWAP** against 23-25% reaching target.
The stretch does not revert inside the session, it keeps going. §5c reached the
same conclusion from the opposite direction when it found the VWAP confirmation
gate anti-predictive.

### 43f. `vix-mean-reversion.md` and `pead.md`

VIX: best IS cell nets 112.5 bps/trade at t 2.64 and is positive every year,
which is entirely index beta. Excess over simply holding the future across the
same windows is **+9.5 bps at t 0.49**, and 0 of 180 cells clear the gate set.
Buy-and-hold NIFTY paid 4.8 bps/day over IS, BANKNIFTY 5.7, with no signal at
all. Trade count is the other killer: the best cells fire 18-36 times in three
years. Short side (fade a low-percentile VIX) is flat at -0.99 bps t -0.03.

PEAD died twice. The plan's self-referential surprise proxy **cannot be built**:
`backfill_announcements.py` keeps no attachment link and no XBRL, and
`attchmntText` is a one-line human summary of the filing. Across 63,724
results-tagged events a labelled PAT/EPS growth figure appears in **3**, and any
decimal at all in 3.48%. An independent 40-day random sample found 240 results
events with zero decimals. The consensus-free fallback from the literature, the
earnings announcement return, was then built properly (EAR = session-R return
minus the equal-weight universe over the identical session) and ranked
cross-sectionally, which neither I20-b (fired on every event, no ranking) nor
I20-c (a short fade on dividend/buyback pops, different event family) had tested.
Best arm is n=428, +17.85 bps, t 1.41, below the t>=2 bar. Its beta-neutral read
is **-26.11 bps at t -1.26**, and the combined book's cross-sectional alpha is
0.11 bps at t 0.01. At a 10-day hold the long leg earns +78.66 (t 3.4) while the
short leg loses -64.10 (t -2.83), which is a bull market, not a drift signal.

### 43g. `combinations.md` — all five dead, and the mechanism that kills them

Script `backtest/combinations_bt.py`, results `backtest/results/combinations_is.md`.
IS only. The IFVG family's holdout was already spent by §43c, so nothing in this
round could earn a registration and no OOS read was taken.

Three combinations died on parentage without a sweep. Combos 1 and 3 gate or
filter the VWAP fade, whose gross is flat at zero across all 18 cells and both
markets (§43e), so there is no edge to condition. Combo 4 needs the PEAD surprise
ranking, which cannot be built from this repo's data (§43f).

Combos 2 and 5 ran against the one parent with measurable IS alpha:

| cell | n | net bps | t nominal | eff_n | **t adj** |
|---|---|---|---|---|---|
| parent (IFVG long, h=200, 3.0x ATR) | 7,459 | +28.60 | 5.83 | 201.0 | **0.96** |
| combo 2 (VIX side-switch) | 7,256 | -10.07 | -2.34 | 213.3 | **-0.40** |
| combo 5 (ORB-context filter) | 3,071 | +40.49 | 5.02 | 197.8 | **1.27** |

Beta-neutral alpha under the same correction: parent +32.59 bps, adj t 1.13;
combo 2 +5.43, adj t 0.21; combo 5 +33.22, adj t 1.11. Nothing reaches t>=2.

**The mechanism, and it generalises past this plan file.** Effective sample size
under the §23d correction depends only on average HOLD TIME, not on trade count:
`eff_n = window_hours / avg_hold_hours`. A filter removes trades but does not
shorten the hold, so eff_n barely moves (201.0 to 197.8 while n falls 59%).
Combo 5's bps/trade rose 42% on 41% of the parent's trades, which is exactly
lesson 29's shape, and its small adjusted-t gain comes from the `sqrt(eff_n/n)`
term rising as n falls rather than from any new information. **For an
overlapping-hold strategy, no filter can raise the honest t-statistic. Only a
shorter hold or a longer window can.** That is a stronger statement than lesson
29 and it is arithmetic, not an empirical regularity.

Combo 2 fails a second way, as its own plan text predicted. Switching to the
short side on stressed days imports IFVG's measured negative short edge, and
every year gets worse or flips: 2022 +12.29 to +0.02, 2023 +49.34 to -13.38,
2024 +24.32 to -15.93.

### 43h. Cross-cutting lessons from this sweep

1. **A control sample whose n equals the treatment sample's n is a bias tell.**
   §43b's first pass restricted the no-wait control to gaps that filled,
   conditioning it on an adverse move, and produced a spurious result that would
   have overturned §10 and §39b in the record. Check control n against treatment
   n before reading any comparison.

2. **Beta-neutral alpha can be real, significant and out-of-sample, and still not
   be tradeable.** §43c's OOS alpha is +35.30 bps at naive t 7.15 while the same
   trades net -7.61. Gross directional return of +18.74 cannot cover a 26.35 bps
   round trip. Alpha smaller than the toll is a fact about the market, not an edge.

3. **Filters cannot fix an overlap-limited t.** See §43g. Add this to lesson 29:
   filters raise bps and not t, and for overlapping holds that is arithmetic.

4. **Gross edge that rises with horizon is the expected shape, not a discovery.**
   Cost is fixed per trade while bar ATR grows, so any signal's gross rises with
   hold length. §43c and §43d both show it and both are dead. The question is
   never whether gross rises, it is whether ALPHA rises and survives the overlap
   correction.

5. **The same trigger can carry opposite-signed selection content in two markets.**
   IFVG alpha runs at +50% of gross on NSE and -11.5 to -184.4 bps at t -9 to -12
   on crypto (§43d). Do not port a signal across markets on the strength of its
   gross curve.

6. **An intraday round trip of 26.35 bps on NSE stock futures is the binding
   constraint on this entire plan family.** Four of the seven plans produced a
   real but small gross edge (+1.2 to +7.7 bps) that no parameter choice could
   grow past the toll. Cross-cutting lesson 1 is re-confirmed with four fresh
   independent examples.

### 43i. Process note — an OOS read was spent out of order

The §43c OOS read was dispatched by a subagent while the coordinator's
"hold the read, run the overlap and per-year checks first" instruction was in
transit, and completed before that instruction arrived. The overlap check and the
OOS read were then run in the wrong order and agree with each other, so no
conclusion here depends on the sequencing. The read is spent regardless.
**The 2025-26 holdout for the standalone IFVG signal family is now burned and
must not be read again.**

## 44. I14 - short-premium NIFTY weekly options, straddle and iron fly (2026-10-08) - CONSUMED at the IS gate, OOS read NOT spent

Run against the locked `docs/PREREG-I14.md` (locked 2026-08-20), NIFTY weekly options only, IS 2022-01-01 to 2024-12-31, real Dhan 1-minute premiums.
All 216 pre-registered cells were run (entry 09:30 / 10:15 / 11:00 / 12:15, DTE 0-2, SL and TP grid, naked straddle and iron fly with wings 5 strikes out), intraday with a 15:15 square-off.
Costs: `options_premium_rt`-style fees plus Rs 0.25 per side slippage on every leg, at STT 0.10% (the prereg's rate) and 0.15% (today's).
Full report: `put-ur-answers-here/work/search/i14/I14-REPORT.md`.

### 44a. The committed script was fiction - do not reuse it

`backtest/i14_shortprem_bt.py` had never been run end to end (its self-check failed 1 of 16, its cache directory never existed).
Run as written it passes all 216 cells at a median 91% win rate, PF up to 106, t up to 29.5.
Three bugs make that up.
1. It prices every exit off the rolling ATM file, whose strike changes intraday on all 743 IS days, so the sold contract is never tracked and a big move never shows as a loss. This is exactly the DATA-INVENTORY section 3 trap.
2. It charges no slippage, where the prereg prices Rs 0.25 per side per leg.
3. Its lot table is wrong (traded volume shows NIFTY lot 25 from 2024-04-26 to 2024-12-26; the script used 50, then 75).
The corrected copy `put-ur-answers-here/work/search/i14/i14_fixed.py` tracks the sold strikes across all 21 ATM-offset files (parity pricing for strikes outside ATM+-10 on 2 days); 100 sampled trades, and a separate 25-trade sample re-run by the main session, match an independent recomputation from the raw files.

### 44b. Verdict

REJECTED AT THE IS GATE at both STT rates, under every reading of P3's sizing (1 lot on Rs 5L, or the lots Rs 5L of margin funds at low, mid and high margin).
The cascade ends at zero: 216 cells pass n>=50, 2-4 pass the P3 tail test, 0-1 pass P5 (every IS year positive), 0 pass Benjamini-Hochberg at q 0.05 (needs |t| about 2.4; best IS t is 1.31).
The 81-82 cells that do clear BH all have NEGATIVE means.
The verdict holds at zero slippage (best t 1.55) and at Rs 1 per side (no cell passes P3).
The OOS split and BANKNIFTY were never read.

| structure (all 108 cells pooled, STT 0.15%) | win % | avg net / lot / trade | before costs | slippage | fees and taxes |
|---|---|---|---|---|---|
| naked straddle | 60.4 | -Rs 60 | +Rs 71 | Rs 44 | Rs 87 |
| iron fly | 46.4 | -Rs 256 | -Rs 8 | Rs 87 | Rs 160 |

- The iron fly is worse than the naked straddle in all 108 matched pairs, and not one iron-fly cell is positive. The protection costs more on ordinary days than it saves on crash days.
- The best naked cell (09:30, DTE 0, SL 1.3x, no TP) makes +Rs 227 per lot per trade, n 156, PF 1.30, t 1.30, and lost in 2023. It is the luckiest of 216 and nothing more.
- Worst trade: the naked 10:15 / DTE 2 / SL 2.0 cell on election-result day 2024-06-04 lost Rs 20,239 on one 25-unit lot, about 30% of a Rs 5L account at full-margin sizing. The iron fly lost Rs 500 to 1,000 per lot that day.
- Exit mix across the grid: SL 17.9%, TP 11.7%, 15:15 square-off 70.4%. Most trades end on the clock even in this "price-level exit" family.
- BANKNIFTY weekly options ended in November 2024, so a weekly version cannot run on BANKNIFTY today.

### 44c. What this closes, and what it does not

This closes the pre-registered intraday short-premium design.
It does not test holding to expiry, wider wings, strangles or overnight carry; each of those is a new family needing its own pre-registration and its own OOS read.
The cross-cutting lesson is the same one section 4 learned for option buying, from the other side: on 1-minute NIFTY options, slippage plus fees (Rs 130 to 250 per lot per round trip) is larger than the gross premium edge of intraday structures.

## 45. Course-strategy search for the owner's mother (2026-10-08) - seven families, zero survivors, no ID

Owner instruction: find a profitable strategy for his mother (NIFTY / BANKNIFTY / SENSEX, Rs 3-5 lakh; option buying, hedged option selling, index futures; intraday or overnight), starting from her SMC course (60 lectures across batches 139 and 142, all transcribed).
All work lives in `put-ur-answers-here/` (untracked): rules in `RULEBOOK.md` and `work/decisions.md`, tests in `work/bt/` and `work/search/*/`.
Every test below was written down before it ran, tuned on 2022-24 only, and allowed one 2025-26 read only after passing its IS gate.

| Family | Vehicle | Verdict | Key numbers | Folder |
|---|---|---|---|---|
| Her six SMC setups (MOR tap, MOR FA, base over base, strong base, KL tap, KL FA), four versions | ATM CE/PE buy, 1-minute real premiums | DEAD, OOS read SPENT | NIFTY+BANKNIFTY V1 IS -Rs 3.42L (n 1,417), OOS -Rs 2.03L (n 779); gross -Rs 57 to +16/trade vs costs Rs 187-204 | `work/bt/` (FINAL-REPORT.md, PREREG.md) |
| VWAP 3rd-SD fade (her own script) | NIFTY1! futures, 1 lot, TradingView Deep Backtesting | DEAD before costs | 944 trades Oct 2023-Oct 2026, gross -2.5 pts/trade, costs about Rs 900/trade; as written her sizing bought up to 28 lots on Rs 25k | `work/vwap/` |
| Expiry-day mean reversion (L26 1:52 onward) | ATM buy; hedged short spread | DEAD at IS gate, OOS unspent | 24 of 24 cells negative, best t -2.96; price reaches 1R before the stop about half the time | `work/search/expiry_mr/` |
| Intraday straddle / iron fly | I14, see section 44 | DEAD at IS gate | Iron fly -Rs 256/lot/trade | `work/search/i14/` |
| Opening-range sweep reversal (batch 139 "ORB day 1") | ATM buy; credit spread | DEAD at IS gate, OOS unspent | Spot gross -2.6 to +0.4 bps, net -14 to -17 bps; positive only in 2023 (section 39's regime pattern) | `work/search/or_sweep/` |
| ATR-band iron condor held to expiry (the course's option-selling rule, hedged) | NIFTY weekly, 4 arms | DEAD, OOS read SPENT | W3-ADJ IS +Rs 248/lot (t 1.96), OOS +Rs 24/lot (t 0.07); negative at Rs 0.50 slippage | `work/search/condor/` |
| I2/I6 CHoCH signal on the index, held overnight (the repo's only surviving family, ported) | NIFTY/BANKNIFTY futures proxy, 1 lot | DEAD at IS gate, OOS unspent | Registered signal fired 2 times in 3 years; without the volume filter n 47, +23.6 bps net, day-clustered t 1.59, 2022 negative. Plain buy-close/sell-next-open: NIFTY -2.0 bps, BANKNIFTY -4.1 bps net, the 0.05% STT eats the whole overnight drift (section 6 numbers, now persisted) | `work/search/choch_index/` |

### 45a. What the search established

- Intraday direction signals from this course pick direction no better than chance on NIFTY and BANKNIFTY. Gross per trade sits at about zero in every family, so any vehicle's costs (Rs 190 per option round trip, about Rs 900 per futures lot at today's STT) decide the result.
- The rules version of the course's MOR matches the instructor's own chart marks on 16 of 28 held-out days (`work/mor/REPORT-mor.md`). The rest is discretion that cannot be backtested.
- The course itself says Indian option selling tops out near 2% a month and that it does not recommend it (batch 139 induction 0:55:27-0:55:46); its large return claims are leveraged crypto option selling on one platform (batch 142 induction 0:28:41-0:29:01).
- Holding hedged premium to expiry removes exit costs but not the problem. The edge left after wings and slippage is too small to survive one holdout read.

### 45b. Data traps found on the way

Both are now recorded in DATA-INVENTORY.md.
1. `idx_1m` holds five NSE mock-trading Saturdays in 2022 with junk prints; drop any date not in `bhav_full`.
2. Thinly traded far-OTM strikes in `bhav_full` carry stale closes; check volume before using a close as a price.

## 46. Owner's weekly NIFTY iron fly held to expiry (2026-10-10) - DEAD, no ID

Owner's rule, as stated: at 09:30 on the first trading day after an expiry (Wednesday under Tuesday expiries, Friday under the Thursday expiries before Sep 2025), sell the ATM CE and ATM PE, and buy the CE at ATM + P and the PE at ATM - P, where P is the ATM straddle premium.
All four legs are held to expiry and settled at intrinsic.
A second reading, "everyday morning", opens the same fly at 09:30 every trading day into the current weekly expiry.
The rule has no free parameters and nothing was tuned, so both splits were read in one pass.

Method: reuses the §45 condor engine (`put-ur-answers-here/work/search/condor/`), meaning strike tracking across all 21 ATM-offset files, the out-of-window estimator, and the same cost model (Rs 20/order, exchange charges, STT 0.15% on sells and on ITM settlement, GST).
P is read from the 09:29 bar closes and fills come at the 09:30 open with Rs 0.25 slippage per leg per side.
Only 1.4% of legs needed the estimator.
Script and trades are in `put-ur-answers-here/work/search/ironfly_wk/` (`ifly.py`, `analyse.py`, `results/trades_slip*.parquet`).

| weekly arm, per lot | n | win % | avg net | total | PF | t |
|---|---|---|---|---|---|---|
| IS 2022-24 | 156 | 36.5 | -Rs 435 | -Rs 67,805 | 0.78 | -1.30 |
| OOS 2025-26 | 80 | 48.8 | +Rs 738 | +Rs 59,003 | 1.20 | 0.74 |

- Per year, avg net per lot per week: 2022 -394, 2023 -572, 2024 -337, 2025 +1,271, 2026 (to July) -310. All of the OOS profit comes from 2025.
- Gross before costs averages +Rs 153 per lot per week over all 236 weeks, and costs average Rs 191, so the net is -Rs 37.
- Slippage stress over all weeks: Rs 0.50 gives -Rs 91 per week, and Rs 1.00 gives -Rs 197.
- NIFTY settled beyond a wing in 41.9% of weeks. The straddle breakeven is close to the move the market actually delivers.
- Max drawdown is about Rs 1.1 lakh per lot, against a median margin of about Rs 52,500 per fly. The worst week was the 2025-05-15 expiry at -Rs 14,354 per lot, after a 980-point move.
- Daily-entry reading: IS -Rs 168 per lot per trade (n 737, t -1.40), OOS +Rs 186 (n 376, t 0.55), with 2026 at -Rs 558.

This is the third short-premium NIFTY structure in a row to come out flat or negative after costs (§44 intraday, §45 condor held to expiry, this one).
Wing placement and holding period don't fix it, because the gross premium edge is smaller than the round-trip toll.

## 47. Course follow-ups for the owner's mother (2026-10-10) - exits, vehicles, other markets, a YouTube channel - no survivor, no ID

Every test here reuses the §45 setup layer (`put-ur-answers-here/work/bt/signals.py`, frozen) through hooks (`v5.py`, `v6.py`) that assert every frozen column is unchanged.
All rows are net of costs. NB = NIFTY + BANKNIFTY. IS 2022-24, OOS 2025-01-01..2026-07-08, the last day of the Dhan data.
The 2025-26 window was already spent in §45, so every OOS figure below is a contaminated second look and cannot certify anything.
Lots from mid-session on were 10 NIFTY / 5 BANKNIFTY / 20 SENSEX. Scripts and trade files live in `put-ur-answers-here/work/`.

| Test | NB result | Where |
|---|---|---|
| V5: stop and target at the nearest confirmed 3-bar swing, no minimum R | IS -Rs 199/trade (n 5,812, t -10), today's lots; gross -Rs 13 | `bt/v5.py` |
| 14 price stops (swing+ATR, ATR multiples, % of the way to the day extreme, day extreme, none) on the V5 A+ trades | every one loses IS, -Rs 559 to -710; the spread between stops is only Rs 150 | `bt/tune_stop.py` |
| Time stops, 15 min to 5 h, no price stop | all lose both splits; 79% of no-stop trades hit the target, 56% inside 15 minutes, but misses average about -Rs 30k | `bt/timestop.py` |
| India VIX at 09:15 as a day filter | VIX 15-18 is about break-even in both splits (IS -39, OOS -5); VIX > 20 is worst | `bt/vix_split.py` |
| Half at 1R, stop to entry, rest at 2R | no better than holding to 2R | `bt/partial_be.py` |
| Index futures, 1 lot, no stop: intraday, BTST, 7 days, to the monthly expiry | all lose (-Rs 860 to -1,750/trade); futures STT 0.05% (about Rs 800/lot) exceeds the median swing target of 19 NIFTY points | `bt/fut_hold.py` |
| Her four refinements: MOR 50-pt skip, half at the first swing plus stop to entry, MOR stop below the whole band +5-10 pts, target >= 2x the swing stop | all four together with a stop: IS -Rs 64 (t -0.08, n 188), OOS -Rs 44 (n 105), i.e. break-even | `bt/v6.py`, `bt/v6_eval.py` |
| v7, built from her two marked days (31 Jul, 3 Aug 2026): swing stop, target the next swing beyond the nearest, take only >= 2R, MOR 50-pt skip, at most 3 a day per index | IS +Rs 468 (t 0.47, n 329), OOS +Rs 349 (t 0.30, n 214); NIFTY +456 / +787, BANKNIFTY +484 / -49, SENSEX loses | `bt/v7_eval.py` |
| SMC A+ without failed auctions on NASDAQ-100 (Dukascopy CFD 1m, NY session mapped minute-for-minute onto the NSE clock) | gross -0.8 pts IS, -7.5 pts OOS against a 0.7-pt toll | `nq/nq_bt.py` |
| Batch-142 ORB breakout as lectured (09:15-09:30 range, 5m close, half-candle stop, 1:2), NB futures | gross under 1 bp in both splits | `orb142/orb142.py` |
| YouTube @Mellow_Unfiltered (73 videos, 65 captioned, Silver Bullet transcribed by Whisper): Silver Bullet and OTE on NASDAQ; Silver Bullet on NB futures and options | about zero on NASDAQ; loses on NB in 2025-26 | `mellow/` |

- **Look-ahead caught.** The first run of the channel's Silver Bullet showed +12.7 pts at t 3.5 IS and +20 pts OOS, because the limit order could fill before the market-structure shift that defines it had printed. Gating the order on both the FVG and the MSS bars dropped it to -2.0 pts (t -0.46). Any entry defined by a later confirmation needs that gate.
- **v7 is the only rule set positive in both splits**, but its t is well under 1, it was shaped after dozens of looks, and its OOS window was already spent. It is a candidate for checking against her own marked days (TradingView 1m NIFTY 2026-07-27..10-09 is in `pine/tv-data/export_jul31_aug3.csv`), not a result.
- The engine reproduced her two marked days closely: MOR bands within about 5 points, the same failed-auction and key-level entries, and her targets equal the engine's next-swing target.
- The exit lesson repeats §15: on a gross-zero entry, stops, targets, partials, time limits and holding periods move losses between columns. Only the entry can create an edge.
