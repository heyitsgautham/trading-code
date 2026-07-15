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

Surviving candidates → `docs/STRATEGY-REGISTRY.md` (I1–I3).

**Bottom line (as of 2026-07-05): NO strategy in the repo currently justifies
capital.** The durable finding is a long-side overnight-continuation edge that
was real 2022–24 but has decayed to ~flat on tradeable (liquid) names in
2025–26. Current mode: **monitor + paper-log** (`signals_history.jsonl` data
flywheel) to detect if/when the edge returns.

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
   (SELL confluence, PE options, short ST flips). India drifts up overnight.
5. **Intraday horizon has no edge for these signal families; overnight does.**
   Same signal, opposite result by horizon (§2, §5e).
6. **"Confirmation" filters that select the obvious trend hurt** (VWAP+vol gate,
   EMA200, 52wk-high, daily-HTF). Filters that measure *trend existence*
   (ADX≥20) + *flip persistence* (2-bar confirm) help.
7. **Win-rate is the wrong optimization metric** — judge net/trade, PF, per-year
   robustness, t-stat.
8. **Beware spectacular equity curves** (+703% options replay §4): find the
   unmodeled assumption (entry IV) before believing anything.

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
