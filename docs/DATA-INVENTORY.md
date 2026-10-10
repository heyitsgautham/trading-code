# Data Inventory — schemas, conventions, provenance, known holes

Companion to `docs/BACKTEST-ENGINE-PLAN.md`. **A build session must read this
before writing any loader.** Everything below was validated 2026-07-08 → -10;
refresh scripts live in `backtest/scripts/` (all resumable — rerunning skips
existing files).

All paths relative to `backtest/data/`. Committed to git unless marked
**[not in git]** — those are re-derivable via the named script.

## Dhan access token (needed only for re-harvest/refresh)

`~/.dhan_token.txt` (chmod 600, never in repo). Generate: web.dhan.co → My
Profile → DhanHQ Trading APIs. Validity configurable up to 30 days (default
24h). Scripts re-read the file on every call — refresh mid-run works.
Data API subscription: ₹499+GST/mo, active until 2026-08-07, auto-pay OFF.
Rate cap 5 req/s shared across all scripts.

---

## 1. `1m/{SYM}.csv.gz` — spot 1-minute archive (canonical)

- 210 F&O symbols, 2022-01-03 → 2026-07, ~83M rows. Source: Alice Blue.
- Columns: `datetime` (IST naive, "YYYY-MM-DD HH:MM:SS"), `open,high,low,close,volume`.
- **NOT corporate-action-adjusted** — apply `ca_factors.csv` at loader level.
- Known defects: 2024-11-01 Muhurat session glitch (34 symbols, 1 bogus candle
  each — filter that date or those candles at loader); 63 symbols have split/
  bonus overnight gaps (that's what ca_factors fixes).
- Audit: `scripts/validate_data.py` (0 dupes, 0 non-positive, 0 bad OHLC).

## 2. `1m_ext2021/{SYM}.csv.gz` — spot 1m extension **[not in git]**

- Same schema as `1m/`. Source: Dhan `/charts/intraday` (different vendor —
  volumes may differ slightly from Alice Blue conventions; do not mix vendors
  within one day).
- ⚠ **CORRECTED 2026-08-19 (RESEARCH-LOG §14j): coverage is 2021-07-08 →
  ~2021-10-01, NOT 2021-12-31 as previously documented here.** Verified by
  scanning all 192 files: rows by month are Jul 1.08M / Aug 1.21M / Sep 1.35M /
  **Oct 76k (a single session)**; 190 of 192 symbols end in 2021-10 and the
  other 2 in 2021-09; median **60 sessions** per symbol (max 60). Cause:
  `extend_spot_2021.py` issues two Dhan calls per symbol (Jul–Oct, Oct–Jan) and
  the second returned nothing for every symbol. So this is a **Q3-2021 stub**,
  not an H2-2021 extension. Consequence: any trailing-window liquidity screen
  anchored in early 2022 has no usable history — a 6-month window cannot rank
  anything before ~Apr 2022.
- ⚠ **The documented loader rule is NOT implemented.** `engine/data.py::load_1m`
  reads `data/1m/{SYM}.csv.gz` only and never references `1m_ext2021/` (grep
  confirms zero hits). Anything wanting 2021 must load these files itself and
  re-apply CA adjustment / muhurat filtering — see `backtest/i6_liquidity.py`
  for a worked example. The intended rule was: use for dates < 2022-01-03 only,
  `1m/` wins on overlap.
- 192/210 symbols. Missing 18 = 15 post-2021 IPOs (LICI, PAYTM, NYKAA,
  SWIGGY, HYUNDAI, JIOFIN, DELHIVERY, IREDA, KAYNES, KFINTECH, MANKIND,
  NUVAMA, POLICYBZR, PREMIERENE, VMM, WAAREEENER) — correctly absent —
  plus ADANIPOWER, CDSL (genuine Dhan depth holes, confirmed on 2 passes).
- Rebuild: `scripts/extend_spot_2021.py`.

## 3. `dhan_options_1m/{SYM}/{FLAG}/{STRIKE}_{SIDE}.parquet` — options 1m **[not in git]**

Source: Dhan `/v2/charts/rollingoption` (expired-options API). ~20GB, 3,700+
series. Rebuild: `scripts/harvest_dhan_options.py index|stocks|index2 [workers]`.

- Coverage:
  - `NIFTY`, `BANKNIFTY`: FLAG ∈ {WEEK, MONTH} × strikes ATM-10…ATM+10 × CALL/PUT
  - `FINNIFTY`, `MIDCPNIFTY`, `SENSEX` (BSE): same grid (harvested 2026-07-10)
  - `{FLAG}_NEXT` dirs = next-expiry series (expiryCode=2), indices only
  - 210 stocks: MONTH only × ATM-3…ATM+3 × CALL/PUT
  - Range: 2021-07-08 → 2026-07-08 (per-symbol start = F&O entry date, see holes)
- Columns: `open,high,low,close,iv,volume,strike,oi,spot,ts`.
  `ts` = epoch seconds UTC; IST = `pd.to_datetime(ts + 19800, unit="s")`.

### ⚠ Rolling-series semantics (the trap — read twice)

A file like `RELIANCE/MONTH/ATM+2_CALL.parquet` is **NOT one option contract**.
It is a *rolling series*: on every date it holds the contract that was ATM+2
(relative to spot) of the *front* expiry on that date. Consequences:

1. The actual strike is the per-row `strike` column — it changes over time.
2. The contract rolls to the next expiry after expiry day (Dhan expiryCode=1
   = current/front expiry; the unreachable expiryCode=0 is a Dhan server bug).
3. Expiry is NOT in the data — infer it: WEEK = nearest expiry ≥ date,
   MONTH = last expiry of that calendar month (take expiry list from
   `bhav_full` for that date/symbol).
4. An engine backtesting a held position must fix (strike, expiry) at entry
   and then track *that contract's* candles — i.e. filter the series files
   for rows where `strike` == entry strike while date ≤ expiry, or price
   exits from `bhav_full` closes for EOD granularity.

### ⚠ CA-adjusted units

Dhan rewrites history into **post-split units** (strike AND premium). E.g.
BAJFINANCE Feb-2023 traded strike 7000 appears as 700 (÷10, the 2025
split+bonus). This matches a CA-adjusted spot series — convenient for
backtests — but to compare vs raw NSE (`bhav_full`) multiply by the
`ca_factors.csv` factor. Lot sizes scale inversely, so rupee P&L is preserved.

### Validation status

- Index (2026-07-08): 2,016 contract-days vs bhav_full, 100% matched,
  close diff median 2.13% (expected: NSE close = last-30-min weighted avg,
  ours = last 1m close), OI ratio median 1.011.
- Stocks (2026-07-10): 2,094 contract-days, 97.7% direct-matched; the 2.3%
  = CA-adjusted strikes (explained above) + strikes with zero trades that day
  (absent from bhav by construction). Zero unexplained mismatches.
  OI ratio median 1.0000. Validators: `scripts/validate_dhan_harvest.py`
  (index), `scripts/validate_stocks_harvest.py`.
- FINNIFTY/MIDCPNIFTY (2026-07-11): 1,329 contract-days, 98.6% matched,
  close diff median 2.57%, OI ratio 1.0066. SENSEX: no NSE bhav to cross-check
  (BSE product); spans 2023-05-15 → 2026-07-08, sanity-clean.
- Archive FINAL 2026-07-11: 3,780 parquets (168 NIFTY/BANKNIFTY + 672
  FINNIFTY/MIDCPNIFTY/SENSEX + next-expiry + 2,940 stocks), ~20GB, zero
  failed series.

### Known holes (permanent)

- Renamed symbols lose pre-rename history (Dhan serves current securityId
  only): ETERNAL (ex-ZOMATO, ~3yr lost), UNITDSPR (ex-MCDOWELL-N), MOTHERSON,
  SHRIRAMFIN, LTF, LTM.
- Per-symbol start = NSE F&O entry: 34 symbols begin 2024-11-29 (NSE F&O
  expansion), later IPOs later still. Not a defect.
- No wings beyond ATM±3 (stocks) / ATM±10 (index) — Dhan API limit.
- No expired-futures 1m (Dhan doesn't offer it — no Indian retail source does).
- No tick/order-book depth history.

## 4. `bhav_full/{YYYYMMDD}.csv.gz` — official NSE F&O EOD **[not in git]**

- 1,117 files, every trading day 2022-01-03 → 2026-07-07 incl. 7 special
  sessions (Muhurat etc.). ~548MB.
- Columns: `FinInstrmTp,TckrSymb,XpryDt,StrkPric,OptnTp,ClsPric,SttlmPric,TtlTradgVol,OpnIntrst,ChngInOpnIntrst`.
- `FinInstrmTp`: STF/STO = stock fut/opt (all symbols); IDF/IDO = index
  fut/opt (NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY only).
- Only contracts that traded/settled that day appear — an absent strike ≠
  data hole.
- **Raw NSE units — NOT CA-adjusted** (unlike Dhan options).
- Rebuild: `scripts/backfill_bhav_full.py` (UDiFF, 2024+) +
  `scripts/backfill_bhav_legacy.py` (2022-23 legacy format, mapped to same
  schema). Both resumable; NSE needs no auth, ~0.3s/day throttle.
- ⚠ **Stale closes on thin strikes (found 2026-10-08).** Far-OTM strikes that barely trade carry the last traded close for days, so a price curve built across strikes from `ClsPric` shows cliffs. Check `TtlTradgVol` before using a close as a price, especially for wings outside the Dhan ATM±10 window.

## 5. `fut_oi.csv` — stock futures OI daily

- `date,symbol,fut_oi,chg_oi`; 220,603 rows, 2022-01-03 → 2026-07-07.
- = sum of STF OpnIntrst per symbol-date from bhav_full (verified 100% exact
  vs prior archive on 124,600-row overlap; old file kept as fut_oi.csv.bak).
- Rebuild: `scripts/rebuild_fut_oi_and_ca.py` (also regenerates ca_factors).

## 6. `ca_factors.csv` — corporate-action adjustment table

- `symbol,date,raw_ratio,factor,status`; 81 events, 0 unresolved.
- `factor` = prev_close / next_open clean ratio (e.g. 10.0 = 10:1 value split).
  To express pre-CA prices in post-CA units: **divide by factor** (this is
  what Dhan already does to options).
- `status`: auto / auto_wide (ratio-matched), market_event (≥3 symbols same
  date = crash, factor 1.0, do NOT adjust), verified_* (hand-checked:
  360ONE 4.0, INOXWIND 4.0, MOTILALOFS 4.0, VEDL 2.677 demerger), 
- Loader contract (Phase 2): for each symbol, divide all 1m prices before
  `date` by the cumulative product of that symbol's later factors.

## 7. `idx_1m/{SYM}.parquet` **[not in git]** + `idx/INDIAVIX_daily.csv.gz`

- NIFTY, BANKNIFTY, FINNIFTY, INDIAVIX 1m spot, 2021-07-08 → 2026-07-08,
  ~520k rows each. Columns: `open,high,low,close,volume,timestamp` (epoch s).
- INDIAVIX_daily: `date,open,high,low,close`, 1,238 rows.
- Rebuild: `scripts/fetch_index_vix.py`.
- ⚠ **Mock-trading Saturdays (found 2026-10-08).** NIFTY/BANKNIFTY hold NSE mock-session days with junk prints: 2022-01-08, 2022-01-22, 2022-02-05, 2022-04-09, 2022-04-30. They create fake breaches, skew ATR, and fed a 3,000-point BANKNIFTY "previous day" target in one study. Drop any date not present in `bhav_full`. One weekday bad tick also exists, NIFTY 2022-03-07 10:07.

## 8. `nifty_options_1m/` — HuggingFace third-party **[not in git, grey license]**

- artist-23/nifty-options-data, NIFTY only, 2020-12 → 2025-12. Cross-check
  only. **Never redistribute or commit.**

## 9. `bhav/` — legacy partial EOD archive

- Pre-existing subset; superseded by `bhav_full/`. Kept for old scripts.

---

## 10. Market regime over the archive (bull / bear / flat)

**The archive is a MIX — majority flat/range-bound, net mildly bullish, bearish
almost entirely confined to 2026.** Characterized on NIFTY daily close (broad-
market benchmark) via position vs 50-day SMA + the SMA's ~1-month slope, ±2%
flat deadzone. Reproducible: `scripts/regime_analysis.py`
(reads `idx_1m/NIFTY.parquet`; regenerate if the range extends).

Range classified: **2022-03-10 → 2026-07-08, 1,075 trading days** (first ~2
months of 2022 are SMA warmup, unclassified).

| Regime | Days | Share |
|---|---|---|
| FLAT (chop/consolidation) | 734 | **68.3%** |
| BULL | 264 | **24.6%** |
| BEAR | 77 | **7.2%** |

Full-range NIFTY: **+35.5% total (~7.5%/yr), max drawdown −17.8%.**

Per-year (share of that year's days + net return):

| Year | BULL% | BEAR% | FLAT% | NIFTY return |
|---|---|---|---|---|
| 2022 | 17.6 | 9.3 | 73.2 | +2.8% |
| 2023 | 25.6 | 0.4 | 74.0 | +19.3% |
| 2024 | 47.0 | 1.6 | 51.4 | +9.1% |
| 2025 | 19.3 | 6.0 | 74.7 | +10.0% |
| 2026 | 0.0 | 30.2 | 69.8 | −8.6% |

Longest continuous episode of each regime:

| Regime | Window | Length |
|---|---|---|
| FLAT | 2025-07-24 → 2026-03-16 | 160 trading days |
| BULL | 2024-07-01 → 2024-10-04 | 67 trading days |
| BEAR | 2026-03-17 → 2026-04-20 | 21 trading days |

**Implications for strategy work:**
- A strategy is really only stress-tested against 2026's bear + the 160-day
  2025-26 flat. Most of the archive is a grind-up — beware curves that are just
  long beta (the swing trap, RESEARCH-LOG §3).
- **NIFTY understates the tradeable universe's bull.** The 210-stock F&O set is
  mid-cap-heavy; 2022-24 was a stronger *midcap* bull than large-cap NIFTY shows
  here (why IS-only midcap results are worthless — RESEARCH-LOG holdout rule).
- OOS 2025-26 = one long flat + one sharp bear = the honest regime test; the
  IS/OOS split isn't arbitrary, it separates the grind-up from the chop/decline.

---

## 11. `sec_bhavdata/{YYYYMMDD}.csv.gz` — NSE cash-market bhavcopy + delivery% **[not in git]**

- 1,244 files, every trading day 2021-07-08 → today (all NSE series: EQ, BE,
  govt securities GS, etc — full universe, not just 210 F&O). ~125MB.
- Columns: `SYMBOL,SERIES,DATE1,PREV_CLOSE,OPEN_PRICE,HIGH_PRICE,LOW_PRICE,
  LAST_PRICE,CLOSE_PRICE,AVG_PRICE,TTL_TRD_QNTY,TURNOVER_LACS,NO_OF_TRADES,
  DELIV_QTY,DELIV_PER`. `DELIV_PER` = delivery % of traded qty (institutional-
  participation proxy) — the only place in the repo with delivery data.
- Filter to `SERIES.str.strip() == "EQ"` for standard equity cash-market rows;
  other series (BE, GS, SGB, etc.) also present, un-filtered.
- **Raw NSE units — NOT CA-adjusted** (unlike Dhan options); apply
  `ca_factors.csv` at loader level same as `1m/`.
- Source quirk (found + fixed during harvest): NSE serves the *prior* trading
  day's file (mislabeled) on some holidays instead of 404ing — harvester
  validates `DATE1` inside the file matches the requested date and rejects
  mismatches as holidays.
- Known holes (permanent): 2021-11-04 (Diwali Muhurat session, stale-served),
  2022-08-08 (NSE served a corrupt XLSX under the `.csv` URL that date).
- Rebuild: `scripts/harvest_sec_bhavdata.py` (resumable, no auth).
- Loader: `engine.data.sec_bhavdata_day(date)` — cached day-frame, all symbols.

## 12. `fo_secban/{YYYYMMDD}.csv` — F&O security-ban-list history **[not in git]**

- 1,245 files, every trading day 2021-07-08 → today. ~5MB. Raw text: either
  `Securities in Ban For Trade Date DD-MON-YYYY: NIL` or a numbered list of
  banned symbols (>95% MWPL that day).
- Known hole (permanent): 2025-05-06 — genuinely absent from NSE's own
  archive (confirmed 404, not a holiday).
- Rebuild: `scripts/harvest_fo_secban.py` (resumable, no auth).
- Loader: `engine.data.fo_secban_day(date)` — returns set of banned symbols
  (empty set on NIL/missing).

## 13. `ind_close/{YYYYMMDD}.csv.gz` — daily close, ALL NSE indices **[not in git]**

- 1,246 files (complete — every trading day 2021-07-08 → today, 0 holes).
  ~9MB. Covers Nifty 50/100/200/500, Next50, Midcap, Smallcap, all sectoral
  indices (Bank/IT/Auto/Pharma/FMCG/Metal/Realty/...) — the broad-index
  coverage this repo lacked (previously only NIFTY/BANKNIFTY/FINNIFTY/VIX via
  `idx_1m/`).
- Columns: `Index Name,Index Date,Open/High/Low/Closing Index Value,Points
  Change,Change(%),Volume,Turnover (Rs. Cr.),P/E,P/B,Div Yield`.
- Source quirk (found + fixed): NSE occasionally swaps day/month in `Index
  Date` when both are ≤12 (e.g. content dated "04-06-2023" for a file
  requested as 2023-04-06 — actual April 6, not June 4, confirmed since
  June 4 2023 was a Sunday). Harvester tries both parse orders before
  rejecting a mismatch as a stale holiday.
- Rebuild: `scripts/harvest_ind_close.py` (resumable, no auth).
- Loader: `engine.data.ind_close_day(date)` — cached day-frame, all indices.

## 14. `crypto_1m/{SYM}.csv.gz` - Binance USDⓈ-M perpetuals 1-minute archive **[not in git]**

- **51 symbols**, coverage 2022-01-01 → 2026-08-18, 1.4GB of gzip CSV.
  Plus a 3.9GB raw-zip cache under `_raw/` (5.2GB for the whole store).
  Source: Binance public data dumps `data.binance.vision`, no API key required.
- Columns: `datetime` (bar OPEN time, UTC naive, "YYYY-MM-DD HH:MM:SS" -
  differs from the NSE `1m/` store, which is IST naive - crypto is 24/7 so
  UTC is used), `open,high,low,close,volume`.
- Not corporate-action adjusted (N/A - crypto has no corporate actions), no
  session filter (24/7).
- **Universe selection (2026-08-20):** ranked by live 24h quote volume on the
  USDⓈ-M perp board, then filtered to listings old enough to carry the repo's
  IS 2022-24 / OOS 2025-26 holdout.
  The 2025-26 listings that top the raw volume table (BTW, HYPE, PUMP, GPS,
  MUBARAK and similar) were deliberately excluded - large volume today, zero
  IS history, useless for the holdout.
  Redo the ranking before adding symbols; do not just append whatever is
  trending.

### Coverage tiers

| tier | count | symbols | rows/symbol |
|---|---|---|---|
| full history, no gaps | 26 | 1000SHIB AAVE ADA ALGO ATOM AVAX AXS BCH BNB BTC CHZ COMP CRV DOGE DOT DYDX ENS ETC ETH GALA LINK RUNE SNX THETA UNI XMR | 2,435,040 |
| full history, shared 2022 outage | 13 | FIL GRT HBAR LTC MANA NEAR SAND SOL TRX VET XLM XRP ZEC | 2,427,840 |
| full history, ICP source gap | 1 | ICP | 2,427,690 |
| later listing (all of OOS covered) | 10 | OP 2022-06-01, INJ 2022-08-17, LDO 2022-09-22, APT 2022-10-19, ARB 2023-03-23, SUI 2023-05-03, 1000PEPE 2023-05-05, WLD 2023-07-24, TIA 2023-10-31, POL 2024-09-13 | 1.0M - 2.2M |
| retired series | 1 | MATIC (2022-01-01 → 2024-09-11) | 1,417,543 |

All 51 files verified 2026-08-20: zero NaN closes, zero duplicate datetimes,
strictly increasing timestamps.

### Known holes (all upstream, not fixable client-side)

- **Shared 2022 outage, 13 symbols, 7200 minutes each** - two windows,
  2022-02-25 23:59 → 2022-03-01 00:00 (4320 min) and
  2022-03-31 23:59 → 2022-04-03 00:00 (2880 min).
  Absent from both the monthly and daily Binance archives.
  Previously documented for SOL only; it is the same outage across all 13.
- **ICPUSDT, 7350 minutes** - 2022-09-22 → 2022-09-27 02:30.
  Days 09-22 through 09-26 404 on both the monthly and the daily endpoint.
- **MATICUSDT ends 2024-09-11 09:42** - Polygon renamed MATIC → POL and the
  MATICUSDT perp was retired.
  POLUSDT picks up 2024-09-13, so the two chain with a ~2-day seam.
  Treat them as one instrument only if that seam is acceptable to the
  strategy; they are separate contracts.

### Rebuild

`scripts/fetch_binance_klines.py` - monthly zips, with daily-zip fallback when
a monthly is missing **or truncated**.
Handles both ms and µs epoch formats and zips with or without a CSV header row.
`--selftest` runs an offline check of the truncation-backfill path.

The truncation check exists because of a real trap: Binance served
`ICPUSDT-1m-2022-09.zip` with **HTTP 200 and only 5610 of 43,200 rows**, while
the daily zips for that month were complete.
The original script only fell back to daily on a 404, so it silently accepted
the short month and ICP carried 37,590 missing minutes until 2026-08-20.
Any month below 95% of its expected minutes now triggers a daily backfill.

## 14b. `crypto_funding/{SYM}.csv.gz` - Binance USDⓈ-M funding-rate history **[not in git]**

- One file per symbol for all 51 symbols in `crypto_1m/`, 1.2MB total
  (plus a 10MB raw cache under `_raw/`).
  Source: same public dumps, no API key.
- Columns: `datetime` (settlement time, UTC naive, `calc_time` floored to the
  second - observed jitter is under 30ms so flooring always lands on the grid),
  `rate` (decimal, 0.0001 = 1bp per interval).
- Coverage 2022-01-01 → **2026-07-31 16:00**.
  Only monthly archives exist upstream, so the current month is absent until
  Binance publishes it - klines run ~3 weeks ahead of funding.
- Row counts are ~5019 at the 8h cadence (00:00/08:00/16:00 UTC).
  Higher counts are legitimate and mean Binance ran a 4h interval for part of
  the window: AXS 5760, TIA 6024, SOL 5094.
- **Trap - MATICUSDT funding is fiction after 2024-09-11.** The klines
  correctly stop at the rename, but the funding file keeps emitting rows to
  2026-07-31 at a flat 0.0001 with zero variance.
  Discard any MATIC funding past 2024-09-11.
- **Trap - silent zero past the funding horizon.** `funding_bps()` returns 0.0
  without warning when the file exists but has no settlement inside the trade
  window, so trades after 2026-07-31 16:00 book zero funding rather than
  raising.
  The warning only fires when the file is missing entirely.
- Loader: `backtest/crypto_funding.py` →
  `funding_bps(symbol, entry_ts, exit_ts, side)`, +1 long / -1 short, returns
  bps of notional, positive = cost.
- Rebuild: `scripts/fetch_binance_funding.py` (defaults to every symbol
  present in `crypto_1m/` at run time).

## 15. `corp_actions/corp_actions_full.csv` — raw NSE corporate-actions calendar **[not in git]**

- 13,129 rows, 2021-01-01 → today, ALL equities (not just 210 F&O). One API
  call returns the full range — not date-partitioned upstream, so the script
  overwrites the whole file each run (idempotent, no day-loop).
- Columns: `symbol,comp,isin,series,faceVal,subject,exDate,recDate,
  bcStartDate,bcEndDate,ndStartDate,ndEndDate,caBroadcastDate,ind`.
  `subject` is free text (e.g. "Interim Dividend - Rs 7.10 Per Share",
  "Bonus 1:1", "Stock Split") — no separate structured ratio/type column,
  parse `subject` if a loader needs ratio extraction.
- Purpose: cross-check/backfill `ca_factors.csv`, which is currently derived
  from price-gap inference (§6) and can miss small-ratio events invisible in
  price data.
- Source: `nseindia.com/api/corporates-corporateActions`, free, no
  auth/cookie needed (plain UA header suffices).
- Rebuild: `scripts/harvest_corp_actions.py`.

## 16. `fii_dii/{YYYYMMDD}.csv` — FII/DII cash-market daily net flows **[not in git]**

- One row per category (DII, FII/FPI) per day captured. **Live-snapshot
  endpoint only** — NSE exposes no date-range/historical parameter, so this
  only builds history from whenever it starts running daily (started
  2026-08-12); no backfill possible for free.
- Columns: `category,date,buyValue,sellValue,netValue` (Rs cr).
- Source: `nseindia.com/api/fiidiiTradeReact`, free, no auth/cookie needed.
- Rebuild/append: `scripts/harvest_fii_dii.py` — must run daily (e.g. cron)
  to accumulate history; re-running same-day is a no-op (skips if today's
  file exists).

---

## 17. Liquidity + futures-depth tables (2026-08-19, RESEARCH-LOG §14)

Three small derived tables, all committed under `backtest/results/`. They exist
because `liquid_universe.json` is a *full-period* ranking and therefore cannot
be used to decide what was tradeable on a past date.

- **`liquidity_by_year.json`** — `{SYM: {YYYY: {adv_cr, med_px, ndays}}}` for
  all 210 symbols, 2021–2026. `adv_cr` = median over that year's sessions of
  `sum(close*volume)`, in ₹ crore. Built from `1m/` (+ `1m_ext2021/` for 2021)
  with `ca_adjust=True, muhurat_filter=True`. Years are OMITTED, never zeroed,
  where a symbol has no data — 17 genuine pre-IPO symbol-years, plus 18 symbols
  with no 2021 at all. **2021 covers only H2 (max 60 sessions)**, so any
  minimum-session filter must be ≤60; `i6_costs.MIN_DAYS` uses 40.
  Consumer: `i6_costs.pit_ranks()` builds the point-in-time universe — top-N by
  the PRIOR calendar year's `adv_cr`. Use this, not `liquid_universe.json`, for
  anything that decides membership on a past date.
- **`liquidity_by_month.json`** — same shape keyed `YYYY-MM` instead of `YYYY`,
  built by `backtest/i6_liquidity.py` (has a self-check). Consumer:
  `i6_costs.rolling_ranks(window_months, min_days, lag_months)`, which ranks on a
  trailing window ending `lag_months` before the target month — use this when a
  universe decision has to be made mid-year. RESEARCH-LOG §14j found it buys only
  ~1 bp over the prior-calendar-year screen, and that a 6-month window cannot
  rank anything before ~Apr 2022 because of the Q3-2021 stub (§2) — a short
  window silently empties the early-2022 universe rather than erroring.
- **`fut_lot_sizes.json`** — `{SYM: lot}` for 228 FUTSTK symbols, extracted from
  `dhan_scrip_master.csv` (`SEM_EXCH_INSTRUMENT_TYPE == 'FUTSTK'`,
  `SEM_LOT_UNITS`). These are CURRENT lot sizes; NSE revises them, so historical
  turnover computed with them drifts the further back you go.
- **`fut_turnover_oos_cr.json`** — `{SYM: median daily stock-futures traded
  value in ₹ crore}` over 2025-01 → 2026-07, from `bhav_full` × lot size.

⚠ **`bhav_full`'s `TtlTradgVol` is in LOTS (contracts), `OpnIntrst` is in
SHARES.** Mixing them silently understates futures turnover by ~3 orders of
magnitude. Confirmed by reconstruction: RELIANCE futures ₹1,290 cr/day and
HDFCBANK ₹2,938 cr/day when treated as lots, versus ₹2.6 cr and ₹5.3 cr when
treated as shares. The measured result: **stock-futures turnover is 1.44×–1.93×
cash turnover, and the ratio RISES with illiquidity rank** — which is why a
cash-derived slippage estimate is too harsh for the futures route.

## 18. `crypto_spot_1h/{SYM}.csv.gz` - Binance SPOT 1-hour klines **[not in git]**

Built for I9 (RESEARCH-LOG §18), the cash-and-carry basis trade: long spot /
short perp needs a spot price series alongside the existing `crypto_1m/`
(perp) and `crypto_funding/` stores.

- 49 symbols - the subset of the `crypto_1m/` 51-symbol perp universe that
  also has a Binance SPOT listing with funding data.
  One file per symbol, `datetime,close` columns, UTC naive.
- Coverage 2022-01-01 to 2026-07-31, hourly.
- **Fetched at 1h resolution, not 1m, deliberately.**
  Funding settles every 8h, so 1m detail on the spot leg buys no additional
  signal precision - the trade's entire cadence is the 8h funding grid - and
  costs roughly 60x the bytes and fetch time of 1h bars for zero benefit.
  `crypto_1m/`'s 1-minute resolution exists because the perp side is used by
  other strategies (I2-I7) that need intraday entries; the spot leg here only
  needs a price at each hourly mark to value the position and compute the
  basis spread.
- Source: `https://data.binance.vision/data/spot/monthly/klines/{SYM}/1h/...`
  (public dumps, no API key), same source family as `crypto_1m/` and
  `crypto_funding/`.
- Rebuild: `backtest/scripts/fetch_binance_spot.py [--symbols A,B] [--start
  2022-01] [--end 2026-08]` - defaults to every symbol present in
  `crypto_1m/` at run time. Raw monthly zip cache under `crypto_spot_1h/_raw/`.

## 19. `fx_1m/{PAIR}.csv.gz` - forex 1-minute archive **[not in git]**

- 10 pairs, 1-minute OHLCV, one gzip-compressed CSV per pair.
- Columns: `datetime` (UTC naive, "YYYY-MM-DD HH:MM:SS"), `open,high,low,close,volume`.
- File naming: `fx_1m/{PAIR}.csv.gz`, the same pattern as `1m/{SYM}.csv.gz`.
- Pairs (10): EURUSD, GBPUSD, USDJPY, USDCHF, AUDUSD, USDCAD, NZDUSD, EURJPY, EURGBP, GBPJPY.
- The four rupee crosses - USDINR, EURINR, GBPINR, JPYINR - are NOT available from this source (Dukascopy has no INR instruments at all) and are pending a separate fetch route, owned separately from this fetcher.
- `backtest/data/fx_1m/` is gitignored (`.gitignore:32`), same treatment as `crypto_1m/` and `cache_1m/` - local-only, rebuildable via the script below.
- Range fetched: 2022-01-01 → 2026-08-20, ~1.72M rows/pair, ~19-23MB gzipped/pair, ~205MB for all 10 pairs plus ~200MB of monthly raw cache under `_raw/`.

### Trap: timestamps are UTC, not IST

- Every other 1m equity store in this repo (`1m/`, `1m_ext2021/`) is IST naive, because NSE has one home session, 09:15-15:30 IST.
- FX trades 24x5 with no single home session, so `fx_1m/` timestamps are UTC naive instead.
- This matches the convention already used for `crypto_1m/` and `crypto_funding/` (§14, §14b), not the IST convention used for equities.
- `engine.data.resample()`'s `session_filter=True` branch hardcodes the NSE 09:15-15:25 window as IST wall-clock times.
- Passing `session_filter=True` against `fx_1m/` data will silently keep the wrong hours, because it will treat UTC timestamps as if they were IST.
- Any code reusing `engine.data.resample()` on FX data must call it with `session_filter=False` and, if a session concept is needed at all, apply its own weekday/hour mask on the UTC clock.

### NSE/BSE-tradeable pairs vs research-only pairs

- 7 pairs are tradeable on NSE/BSE currency derivatives via Alice Blue: the four rupee pairs USDINR, EURINR, GBPINR, JPYINR, plus the cross-currency contracts EURUSD, GBPUSD, USDJPY.
- The other 7 are research-only global pairs with no NSE/BSE listing and no Alice Blue execution path: USDCHF, AUDUSD, USDCAD, NZDUSD, EURJPY, EURGBP, GBPJPY.
- Any strategy intended to go live must restrict its tradeable universe to the first 7.
- The remaining 7 exist for cross-market research only, such as dollar-strength proxies or lead-lag studies, never for execution.

### No corporate actions, no Muhurat filter

- FX has no corporate actions, so `ca_adjust` must be `false` for this store - `ca_factors.csv` has nothing to look up for a currency pair.
- FX does not observe the NSE equity Muhurat-session glitch documented in §1, so `muhurat_filter` must also be `false` - that flag exists to drop one equity-specific bad session and has no FX analog.
- If a shared loader is written for `fx_1m/`, both flags should default to `false`, and ideally should not even be exposed as options, so a future caller cannot assume they mean the same thing they mean for `1m/`.

### Open question: does this need futures-expiry stitching

- NSE/BSE currency derivatives (the 7 tradeable pairs) trade as monthly-expiry futures contracts, the same structure as NSE equity/index futures.
- This repo has no existing precedent for a stitched continuous-futures price series to copy.
- `bhav_full` (§4) stores raw per-contract EOD rows with an explicit `XpryDt` column and does zero stitching, and §3's known-holes list says plainly there is no expired-futures 1m source anywhere in this repo today.
- The closest "rolling series" convention that does exist is the options moneyness-relative roll in §3, and that rolls by ATM offset rather than by front-month price level, so it is not a template for a futures price series either.
- Before treating `fx_1m/` as a futures series, confirm with whoever writes the fetcher whether the vendor serves continuous spot/interbank FX rates, which need no stitching at all, or the actual NSE/BSE listed currency-futures contracts, which would need the same expiry-inference-and-roll treatment as §3 adapted from moneyness offsets to price levels.
- Update this note with the answer once decided, since it changes how a `load_1m`-equivalent function for `fx_1m/` must be written.

### Source

- Source: Dukascopy, via the `dukascopy-python` PyPI package (`pip install dukascopy-python`).
- No API key or auth required.
- The package's `fetch()` call hits Dukascopy's free chart-widget JSON API at `freeserv.dukascopy.com/2.0/index.php?path=chart/json3`, which serves already-aggregated 1-minute bars directly.
- This is deliberately not the deterministic-URL bi5 tick endpoint (`datafeed.dukascopy.com/datafeed/...`) that most write-ups point to - that endpoint returned 503/connection-timeout on every probe during selection (2026-08-20), while the free-chart-widget JSON API worked cleanly on every probe.
- No documented rate limit was hit; the fetcher is polite anyway (a short sleep after every actual network call, monthly-cached so reruns only hit the network for new months).
- Rebuild: `backtest/scripts/fetch_fx_1m.py`.
- Usage: `uv run --with dukascopy-python --with pandas python backtest/scripts/fetch_fx_1m.py --pairs EURUSD,GBPUSD,... --start 2022-01-01 --end 2026-08-20` (or install `dukascopy-python` + `pandas` into whatever interpreter runs the repo's scripts - `uv run --with` is just the no-install way to get an interpreter with both).
- Resumable and idempotent: raw monthly caches live under `fx_1m/_raw/{PAIR}/{YYYY-MM}.csv.gz`, and a month already on disk is never re-fetched; the per-pair `fx_1m/{PAIR}.csv.gz` is always reassembled from the cache on every run.

## 20. `crypto_daily_majors/{SYM}.csv.gz` - Binance USDⓈ-M perps, DIRECT daily klines **[not in git]**

Built 2026-08-24 for the I23 crypto track (RESEARCH-LOG §34): the daily-bar
families needed indicator warmup before the IS boundary, which the 2022-01
start of `crypto_perp_1h/` cannot give.

- 10 symbols: BTCUSDT, ETHUSDT (2019-12-31 start), SOLUSDT (2020-09-14),
  BNB/XRP/ADA/DOGE/AVAX/DOT/LINK (2020-01→2020-09 starts). All end
  2026-08-22. Zero missing bars on the canonical grid.
- Schema `datetime,open,high,low,close,volume,quote_volume`, UTC naive,
  bar OPEN time — same convention as `crypto_perp_1h/`.
- **Fetched as native `1d` klines, not resampled from 1h** — identical UTC-day
  boundaries, one file per symbol, no resample step to reproduce.
- Source: data.binance.vision public dumps via
  `backtest/scripts/fetch_binance_perp_1h.py --interval 1d --out-dir
  backtest/data/crypto_daily_majors`. Raw monthly zip cache under `_raw/`.

## 21. `nas100_1h.csv.gz` - NASDAQ-100 proxy (QQQ CFD) hourly **[not in git]**

Single-file archive built 2026-08-24 for I23-g's cross-market lead-lag test.

- Instrument: Dukascopy `INSTRUMENT_ETF_CFD_US_QQQ_US_USD` (QQQ ETF CFD),
  bid side, hourly bars via `dukascopy-python`'s freeserv JSON API.
  13,355 rows, 2018-12-31 → 2026-08-21, schema
  `datetime,open,high,low,close`, UTC naive.
- **Traps:** this is an ETF CFD price series, NOT the index — levels track
  QQQ (≈700–740 in 2026), dividends are NOT adjusted (bid-side CFD carries
  them implicitly); US-session gaps (≈21:00–13:30 UTC untraded) are expected
  and must not be forward-filled for return computations; Dukascopy
  instrument enums live at `dukascopy_python.instruments.*` (v4.0.1), and the
  module has no top-level `instruments` attribute or `.consts`.

## Refresh playbook (go-forward)

| What | Cadence | How |
|---|---|---|
| bhav_full append | daily/weekly | `backfill_bhav_full.py` (resumes from last file; bump `end`) |
| fut_oi + ca_factors | after bhav refresh | `rebuild_fut_oi_and_ca.py` |
| spot 1m | existing alert-system flow | unchanged |
| Dhan options top-up | ~6-monthly or before sub lapses | re-subscribe Data API 1 month, bump `TO` in `harvest_dhan_options.py`, run all three phases |
| Scrip master | auto | scripts re-download if missing |
| sec_bhavdata / fo_secban / ind_close append | daily/weekly | rerun `harvest_*.py` (resumable, no auth, bump `end` if needed) |
| corp_actions refresh | weekly/monthly | rerun `harvest_corp_actions.py` (single call, overwrites, no auth) |
| fii_dii append | **daily, non-negotiable** | run `harvest_fii_dii.py` (live-only, missed days = permanent gaps) |
| crypto 1m append | before any crypto run | `scripts/fetch_binance_klines.py --symbols <list> --end YYYY-MM` (incremental, self-heals truncated months) |
| crypto funding append | after a klines append | `scripts/fetch_binance_funding.py` (defaults to every symbol in `crypto_1m/`; monthly archives only, so it always lags klines by up to a month) |

## Known-blocked (attempted, not solved — 2026-08-12)

- **Bulk/block deals** (`nseindia.com/api/historical/{bulk,block}-deals`):
  Akamai WAF returns 503 on every attempt (cookie warm-up, header variants,
  no query params) — these two endpoints get stricter bot protection than
  corp-actions/FII-DII on the same host. Would need real-browser automation
  (e.g. claude-in-chrome) to pass Akamai's JS challenge; not worth building a
  fragile daily-cron script around a browser session. Revisit only if a
  strategy specifically needs bulk-deal prints.
- **Shareholding pattern / promoter holding %**: no working endpoint found
  in two guesses (`/api/corporate-shareholding-pattern`,
  `/api/corporate-shareholding` both 404). Needs more reverse-engineering
  than justified without a concrete consumer.
- **Index constituent history** (membership changes over time): no bulk API
  exists on nseindia.com or niftyindices.com (niftyindices.com's historical
  endpoint is now login-walled, Sitefinity CMS — confirmed 2026-07-27). Only
  path is scraping periodic NSE "index maintenance" PDF circulars by hand, or
  a paid vendor. Not automated.

## Machine portability (fresh clone)

git has: 1m spot archive, fut_oi, ca_factors, idx dailies, all scripts, docs.
Re-derive the rest: bhav_full (~20 min, free), fut_oi rebuild (~5 min),
idx_1m + options archive (needs 1-month Dhan Data sub, ~2 days wall-clock,
~25GB disk), sec_bhavdata/fo_secban/ind_close (~15 min combined, free, no
auth). Or rsync `backtest/data/` from the old machine — fastest.
