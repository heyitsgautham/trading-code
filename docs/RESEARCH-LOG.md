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
