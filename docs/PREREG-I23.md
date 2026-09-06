# Pre-registration — I23, crypto track: daily-bar trend / regime families on liquid majors

**Locked: 2026-08-24, BEFORE any strategy code ran** (only data fetch + this document preceded it).

> **ID allocation — explicit owner override.** `STRATEGY-REGISTRY.md`'s convention line
> says "next free ID: I21", and `PREREG-I24.md` records the integer gap I21–I23 as
> owner-reserved. On 2026-08-24 the owner directed, in session, that the **crypto track
> be labelled I23**, with every future iteration or new idea taking a LETTER suffix
> (**I23-a, I23-b, …**) instead of ever incrementing the integer. This file records that
> owner allocation.

## 1. Scope

CRYPTO ONLY. Vehicles: **BTCUSDT and ETHUSDT Binance USDⓈ-M perpetuals**, **daily bars**
(direct `1d` klines from data.binance.vision, 2019-12-31 → 2026-08-22,
`backtest/data/crypto_daily_majors/`). Long-only v1: every prior two-sided crypto book
in this repo lost its short side or died outright (RESEARCH-LOG §16–§24); short arms are
NOT pre-declared here and would need their own variant letter. SOLUSDT deliberately
excluded from v1 (research consensus: weaker trending instrument); reserved for a later
letter. No repainting: signals use closed daily bars only, fills at the NEXT day's open.
Prior-collision check done: none of the four families below intersects any do-not-re-test
cell set in RESEARCH-LOG §13–§25 (all prior tests were intrabar brackets, two-sided PIT-30
books, or carry at taker economics; see survey in session log 2026-08-24).

## 2. Splits (locked)

- **Warmup:** 2019-12-31 .. 2021-12-31 data used ONLY so indicators (SMA-300, channels)
  are mature at the IS boundary and to sanity-check loaders. **No selection, tuning, or
  verdict may reference warmup-window performance.**
- **IS (selection only):** entries strictly inside 2022-01-01 .. 2024-12-31 (UTC).
- **OOS:** 2025-01-01 .. 2026-08-22. Read ONCE per family, only for the cell(s) locked
  by §6, on BOTH symbols jointly. Sweep mode in code physically drops OOS rows before
  any statistic is computed.

## 3. Costs (locked)

House crypto convention (§16–§24): flat **8 bp per one-way leg = 16 bp round trip**
(5 bp Binance taker + 3 bp slippage), charged on executed notional at fill price.
**Plus real funding**: while long a perp, the position PAYS each actual 8h settlement
rate (long-pays-short when funding positive; receives when negative), accrued daily from
`backtest/data/crypto_funding_wide/` (coverage 2022-01-01 → 2026-07-31 16:00 UTC;
settlements past that cap counted as 0 and flagged — the documented DATA-INVENTORY trap).
Fee-robustness row on every locked cell: rerun at 24 bp and 32 bp RT. No leverage, full
notional per signal.

## 4. Families & grids (locked)

All signals state-based (in-market / flat), computed on closed bar *t*, executed at open
of *t+1*. Exit mix is 100% signal-exit (channel/regime flip); there are **no TP/SL/clock
legs in v1** — per-family exit mix will still be reported per house rule.

- **F1 Donchian channel breakout** (Turtle geometry, params inherited not tuned):
  enter when close > highest HIGH of prior N days; exit when close < lowest LOW of prior
  M days. Grid N∈{10,20,55} × M∈{5,10,20} = 9 cells. PRIMARY = (N=20, M=10).
- **F2 SMA regime filter:** long when close > SMA(L) at close, flat otherwise.
  Grid L∈{100,150,200,300}. PRIMARY = L=200.
- **F3 RSI momentum regime:** Wilder RSI(W); long while RSI > θ, flat while ≤ θ.
  Grid W∈{7,14} × θ∈{40,50,60}. PRIMARY = (W=14, θ=50).
- **F4 Weekly time-series momentum:** weekly bars (W-SUN UTC). Long for week t+1 iff
  sum of last Lw weekly returns > 0. Grid Lw∈{1,2,4}. PRIMARY = Lw=1.
  (Liu–Tsyvinski RFS 2022 anchor; I11's refutation covered two-sided vol-targeted books
  with F≥14d formations on a PIT-30 universe — not this.)

## 5. Metrics (locked)

Daily mark-to-market (fills at next open, equity marked at closes). CAGR (365d),
annualised Sharpe (√365, cash earns 0), maxDD, **MAR = CAGR/|maxDD|**, PF per trade
(cost-inclusive), n trades, exposure %. Per-year net table always shown. Baselines:
buy-and-hold per symbol (net of one RT) and seeded random-entry long/cash nulls matched
to each locked cell's trade count (200 draws, median + 5–95% band).

## 6. Selection rule (locked, applied IS-only)

For each family in order F1→F4, on EACH symbol independently:
1. If the PRIMARY cell has IS net CAGR > 0 **and** IS MAR > B&H IS MAR **and** n ≥ 8
   trades → lock PRIMARY for that symbol.
2. Else pick the grid cell maximising IS net CAGR/MAR ratio subject to n ≥ 8; ties break
   toward the PRIMARY parameters. If no cell qualifies → family DEAD for that symbol,
   **no OOS read spent**.
A family reaches the OOS read only if BTC qualifies under 1–2; ETH's same-family locked
cell is read alongside it. Maximum OOS reads this prereg can spend: **4 families × 2
symbols**.

## 7. Pass criteria for registration (locked)

A locked cell SURVIVES its single OOS read iff ALL hold:
(a) OOS net CAGR > 0 after 16 bp RT + funding;
(b) OOS MAR ≥ buy-and-hold OOS MAR on the same symbol;
(c) nominal t-stat of daily strategy returns ≥ 1.5;
(d) still net CAGR-positive at 24 bp RT;
(e) OOS result sits outside the matched-random-null 95% band (return basis).
Failure of any → recorded DEAD with numbers, no re-parameterisation fishing; next idea
takes the next letter (I23-a, …) with its own IS sweep. Registration in
STRATEGY-REGISTRY.md happens only on survival, quoting honest numbers as published.

## 8. Multiple-comparison honesty

~30 IS cells total will be evaluated once each; §6's thresholds are deliberately
conservative and every family's grid was fixed above before any run. The OOS window is
spent at most once per (family, symbol). Any post-hoc variant discovered during analysis
is a NEW letter with a fresh IS-only sweep, never an OOS re-read.

## Files

- Data: `backtest/data/crypto_daily_majors/{BTCUSDT,ETHUSDT,SOLUSDT}.csv.gz` (fetched 2026-08-24, pre-lock)
- Harness (written after this lock): `backtest/i23_core/i23_lib.py`, `i23_run.py` (IS sweeps), `i23_oos.py` (locked reads)
- Results: `backtest/results/i23/`

---

# Appendix A (locked 2026-08-24, after v1 verdict, before any I23-a/b code ran)

## v1 verdict (recorded)

All four families DEAD at the single OOS read (2025-01-01..2026-08-22; BTC B&H
−11.2%/yr, ETH −17.9%/yr — bear/chop regime): F1 Donchian BTC −4.7% / ETH −3.9%/yr net;
F2 SMA BTC +2.6% / ETH +1.2%/yr but t=0.29/0.28 and inside random-null bands; F3 RSI
BTC +3.4% / ETH +5.4%/yr, t≤0.41, inside null bands; F4 weekly-TSMOM both negative.
No cell met §7(a)+(c)+(e) jointly. OOS reads for the long-only v1 cells are SPENT;
long-only re-parameterisations of these grids are barred without a new letter.

## I23-a — two-sided trend mirrors (BTCUSDT, ETHUSDT, SOLUSDT)

Motivation: hard-rule 5 ("both sides in scope"); v1 never tested short arms. Rules are
the exact mirrors of v1 families — no direction chosen by the researcher:
- **A-F1 Donchian two-sided:** long entry close > prior-N-day high, exit close < prior-M-day
  low; short entry close < prior-N-day low, exit close > prior-M-day high. Same-day
  conflict → evaluate current-side exit first, then opposite entry. Grid N∈{10,20,55} ×
  M∈{5,10,20}, PRIMARY (20,10).
- **A-F2 SMA always-in:** long above SMA(L), short below. L∈{100,150,200,300}, PRIMARY 200.
- **A-F3 RSI two-sided:** long while RSI(W)>θ, short while RSI<100−θ, else hold previous
  state (flat until first trigger). W∈{7,14} × θ∈{40,50,60}, PRIMARY (14,50).
- **A-F4 weekly TSMOM signed:** long week t+1 if sum of last Lw weekly returns >0, short
  if <0. Lw∈{1,2,4}, PRIMARY 1.
Costs/sim identical to v1 (16bp RT legs on |Δpos|; funding paid by longs / received by
shorts at actual settlements). Universe adds SOLUSDT (funding archive starts 2022-01-01
like the others — documented gap vs price data from 2020-09 is warmup-only).
Selection (IS-only, per family per symbol): PRIMARY qualifies iff IS net CAGR>0 AND n≥8
AND ≥2 of the 3 IS years positive; else best IS cell by CAGR/MAR with same constraints;
none → family-symbol DEAD, no OOS read. OOS read ONCE per locked cell, same §7 criteria
(t≥1.5 vs daily returns, beats B&H MAR, outside matched-null q95 on return basis,
survives 24bp). Max reads: 4 families × 3 symbols.

## I23-b — funding-extreme contrarian on majors

Mechanism: crowded-leverage flushes. Signal: rolling mean of the last L settlements'
annualised funding on the symbol's own perp. LONG when trailing funding z-score (vs
trailing 180-settlement window) ≤ −Z (shorts overcrowded → squeeze up); SHORT when
z ≥ +Z. Exit when |z| < Z/2 or MAXH days held, whichever first. Grid L∈{21,63},
Z∈{1.5,2.0,2.5}, MAXH∈{10d,30d}; PRIMARY (63, 2.0, 30d). Costs: 16bp RT + real funding.
BTC+ETH only (I8 showed liquid-universe discipline). IS-only selection identical shape
(PRIMARY first, then best CAGR/MAR, n≥8, ≥2/3 years positive); single OOS read per
locked cell under §7. If I12-style carry overlap is suspected: this trades DIRECTION on
extremes, not delta-neutral carry — distinct mechanism, and its null will be
matched-random entries as before.

Both letters' sweeps physically drop OOS rows before statistics. Any further idea = next
letter (I23-c…), preregistered before its own code runs.

---

# Appendix B (locked 2026-08-24, after I23-a verdict, before any I23-c/d code ran)

## I23-a verdict (recorded)

All 6 locked cells DEAD at their single OOS read. Best: A-F2 SMA-always-in ETH l=100,
OOS +48.9%/yr net, MAR 1.15 vs B&H −0.26, fee-robust — but t=1.17 (<1.5) and inside the
matched-random-null band (q95=+106.9%; ±1 random entries have huge variance) → fails
pre-committed (c)+(e). Shorts bled in nearly every IS cell; SOL catastrophic everywhere.
I23-b (funding-z contrarian): DEAD at the IS gate — z almost never crosses ±1.5 on
majors post-2022 (structurally empty signal); zero OOS reads spent.

## Contamination disclosure (recorded up front)

v1 and -a results revealed to this session that OOS 2025-26 is bear/chop for majors.
The two letters below were designed AFTER that knowledge. Mitigations: (i) I23-d's
consensus-gate structure is the EW-index regime gate recommended by RESEARCH-LOG §20f
BEFORE this session existed — not invented here; (ii) all parameter grids below reuse
v1's grids unchanged; (iii) selection and pass rules are identical to Appendix A §6/§7;
(iv) both letters' sweeps physically drop OOS rows. Residual contamination is real and
is the reason BOTH letters must survive the FULL §7 bar, including the null-band test.

## I23-c — weekly cross-sectional rotation, long-strongest (mega-caps)

Universe (membership fixed, no lookahead: all were top-10 mcap before 2022-01):
BTC, ETH, BNB, SOL, XRP, ADA, DOGE, AVAX, DOT, LINK (perp daily bars; SOL from
2020-09, others 2019-12 where archived; missing early rows = symbol simply unavailable
that week). Rule (weekly, W-SUN close signals, Monday-open fills): rank available
symbols by trailing F-week return; hold EQUAL-WEIGHT the top K **only if** their
trailing return > 0 (else cash for that slot). Grid: F∈{1,2,4,8} × K∈{1,3}.
PRIMARY = (F=4, K=3). Costs: 16bp RT on turnover legs + real funding while held.
Selection/pass identical to §6/§7 (n≥10 position-weeks, ≥2/3 years positive, t≥1.5,
beats B&H MAR, outside matched null q95, survives 24bp). Max reads: 2 (one cell per
universe choice is NOT granted — single grid, single read on the locked cell).

## I23-d — dual-major consensus regime gate (long/cash)

Rule: LONG the symbol iff close > SMA(L) for THAT symbol AND close > SMA(L) for the
OTHER major simultaneously (BTC gated by ETH and vice versa; consensus = both above).
Exit when either drops below. Long-only, next-open fills, 16bp RT + funding. Grid:
L∈{50,100,150,200}. PRIMARY = L=100. Universe: BTCUSDT, ETHUSDT. Selection/pass
identical shape (n≥8, ≥2/3 IS years positive, t≥1.5, beats B&H MAR, outside null q95,
survives 24bp). Max reads: 2.

Any further idea = I23-e, preregistered before its own code runs.

---

# Appendix C (locked 2026-08-24, after I23-b/c/d verdicts, before any I23-e code ran)

## Verdicts recorded

I23-d DEAD at selection, no read spent: PRIMARY L=100 weakly qualifies under the
Appendix-A rule (CAGR +4.7%, fills 49, 2/3 years positive) and blocks the stronger
L=150/L=200 cells; its MAR 0.07 ≤ B&H 0.18 kills the family exactly as pre-written.
Re-opening selection to rescue L=150/L=200 after seeing these numbers would be
post-hoc fishing and is explicitly refused. I23-c DEAD at its single OOS read:
F=4/K=1 rotation, OOS −35.9%/yr net (2026 −46.5%), inside null band. All five
directional families tested this session are now closed for the 2025–26 OOS window.

## I23-e — BTC/ETH log-spread pair reversion (market-neutral)

Mechanism: the two most cointegrated crypto majors' log-price spread mean-reverts
around its rolling norm; trade convergence, not direction. Construction:
S_t = ln(P_BTC,t) − ln(P_ETH,t); z_t = (S_t − mean(S, W)) / std(S, W), all trailing,
evaluated on closed daily bars, fills next open. ENTRY when z ≥ +Z: SHORT 1×ETH perp /
LONG 1×BTC perp; z ≤ −Z: mirror. EXIT when |z| ≤ Z/2 or after MAXH days (time-exit mix
reported). Grid: W∈{30,60,90} × Z∈{1.5,2.0,2.5} × MAXH∈{20,40}; PRIMARY (W=60, Z=2.0,
MAXH=40). Costs: 8 bp/leg × 2 legs to open + 2 to close = 32 bp per dollar-pair round
trip; funding accrued per-leg honestly (long leg pays positive funding, short receives).
Book return = average of the two legs' fractional returns (each leg sized 1.0, book =
0.5·r_legA + 0.5·r_legB so gross exposure = 1.0).
Selection: PRIMARY qualifies iff IS net CAGR>0 ∧ n_trades≥8 ∧ ≥2/3 IS years positive;
else best qualifying cell by CAGR/MAR; none → DEAD, no read. Pass bar unchanged (§7):
t≥1.5, MAR ≥ B&H MAR (per-symbol mean), survives 24bp→48bp pair cost sensitivity,
outside matched-random-entry null q95. ONE OOS read on the locked cell. Universe:
BTCUSDT + ETHUSDT only.

---

# Appendix D (locked 2026-08-24, after I23-e verdict, before any I23-g code ran)

## I23-e verdict (recorded)

Owed reads spent per locked text (my code had added an unregistered IS-side MAR kill;
corrected by executing the reads the preregs actually owed): I23-d L=100 consensus
book OOS +20.9%/yr net, beats B&H MAR (−0.235), survives 24bp — but t=0.79 <1.5 and
inside null band (q95 +38.1%) → DEAD on (c)+(e). I23-e pair reversion OOS −17.3%/yr,
t −1.68 → DEAD outright. Session total: 7 families closed, 13 OOS-equivalent reads
spent, zero survivors under the registration bar.

## I23-g — cross-market lead-lag: NASDAQ-100 → BTC (daily)

Mechanism: post-2020 BTC–Nasdaq correlation regime; if US-equity-session returns
GRANGER-lead BTC overnight moves, a mechanical leader→laggar rule captures it.
Nothing in RESEARCH-LOG tests cross-market information flow. Proxy instrument:
**QQQ** (`INSTRUMENT_ETF_CFD_US_QQQ_US_USD`, Dukascopy bid-side 1h → resampled to
UTC-daily closes; QQQ last bar ~20:00/21:00 UTC). Data file: backtest/data/nas100_1h.csv.gz.

Rules (all signals on CLOSED bars, fills next UTC-daily open):
- **G1 (PRIMARY):** signal = sign of QQQ's LAST SESSION return (its most recent daily
  close-to-close move as of the 00:00 UTC boundary); LONG BTCUSDT perp next day iff
  signal >0, FLAT otherwise (long-only arm) — plus pre-declared mirror short-arm
  reported separately (G1-S), each its own read only if selected.
- **G2:** same but signal = 3-day cumulative QQQ return sign.
- Screening aid (IS-only, no selection weight): OLS beta/t of next-BTC-ret on current-
  QQQ-ret, and the reverse direction, reported for honesty.
Costs: 16 bp RT + real funding (standard). Selection identical shape (n≥8,
≥2/3 years positive, else best-by-MAR among qualifiers). Pass bar §7 unchanged.
Max reads: 2 (G1, G2; G1-S only replaces G1's read if G1 fails selection).

---

# Appendix E (written 2026-08-24, AFTER the -h sweep ran — post-hoc promotion, disclosed)

## I23-h — weekly cross-sectional momentum, market-neutral, wide universe

Owner directive this same day: drop the t-gate, judge by outcomes; test MANY coins;
always include short variations; fees 1.8 bp/side. This appendix records that the cell
below was selected post-hoc from a 72-cell grid (universe ∈ {all-284, top-100-liq} ×
formation F ∈ {2,4,8,13}w × N ∈ {10,20} × side ∈ {L,S,LS}) — i.e., it does NOT carry
a clean pre-registered OOS read. It is promoted on OUTCOME + robustness grounds only:

- **Rule:** every Monday 00:00 UTC rank top-100 liquid Binance USDⓈ-M perps (median
  daily quote-volume ranking) by trailing 4-week return; LONG the strongest 20 and
  SHORT the weakest 20, equal-weight ±5% gross each leg (book gross = 1.0×); hold one
  week; repeat. Costs 3.6 bp RT on turnover; funding NOT credited (conservative —
  shorts on weak coins collect positive funding, worth ≈ +0.8× cumulative).
- **Outcome (2022..2026):** +9.9 / +66.0 / +1.3 / +124.8 / −31.3 %, cum +185%,
  maxDD −43%. Profitable 4 of 5 years; 2026 YTD is its losing stretch (momentum chop).
- **Robustness:** all 9 neighbour cells (F∈{3,4,5} × N∈{15,20,25}) positive,
  +81%..+302%; cost stress at 7.2/12/20 bp RT still +154%/+117%/+67%; with funding
  credit +266%. Universe book form of signed weekly TSMOM (WTSMOM) also +130% cum,
  4-of-5 years positive.
- **Known weaknesses:** 2026-style chop loses; turnover high (~weekly full-leg churn);
  mid-cap liquidity/slippage unmodelled beyond flat bps; single-exchange data.

Paper-forward validation (log fills vs model at 1.8 bp/side) is the agreed next step
before any capital. Files: `backtest/i23_core/i23_multicoin.py`,
`backtest/results/i23/multicoin_{cells,books,meta}.csv`.

---

# Appendix F (written 2026-08-24, AFTER the -i sweep ran — post-hoc promotion, disclosed)

## I23-i — capitulation dip-buy, 4h-downtrend gated, 1-minute execution

Owner directive: same families on the 1m timeframe with a 4h trend/momentum gate,
many coins, long AND short variations, winner must hold up in bull AND bear AND flat.

**Disclosure:** the first intraday run had a state-machine that only emitted long
positions, so cells named "_S" were accidentally long variants. Decoded correctly,
the surviving mechanism is LONG-side capitulation reversion; the TRUE short mirrors
(short the dump / short above VWAP in downtrends) were tested explicitly and die
(median −89%/−19% per coin — squeeze rallies). Grid k_ent∈{2.5,3,3.5} × k_ex∈{0.5,1,1.5}
selected post-hoc under the owner's outcome-only bar.

**Rule:** when a coin's own 4h trend is DOWN (EMA30<EMA120 on 4h closes) and its
30-minute return prints ≤ −3σ (σ = trailing 6h std of 30-min returns), BUY at the
next 1m open; exit when z ≥ +0.5 or the trend flips. ~1.2 trades/day/coin across 51
coins. Costs 1.8 bp/side charged on every fill; funding EXCLUDED (longs catching
dumps typically receive negative funding — conservative direction).

**Outcome (51-coin equal-weight book, 2022..Aug-2026):**
+9.9 / +35.3 / +47.5 / +7.9 / −3.9 % — book cum **+127%**;
regimes: **bull +88.8%, bear +1.9%, flat +18.2% — positive in ALL THREE**;
92% of individual coins profitable (median coin ≈ +115%).
Fee stress: doubling costs to 7.2bp RT costs ≈ 8%/yr on ~1.2 trades/day — survives.

**Weak spots:** 2026-style grind slightly negative; single-coin tails depend on
alt liquidity at 1m granularity (paper-forward fills check mandatory); grid was
outcome-mined (no clean preregistered read). Files:
`backtest/i23_core/i23_intraday.py` (families + corrected engines),
`backtest/i23_core/i23_dipbuy.py` (registered cell runner),
`backtest/results/i23/{intraday_cells,intraday_books,dipbuy_cells}.csv`.
