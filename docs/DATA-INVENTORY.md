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

- Same schema as `1m/`. Covers 2021-07-08 → 2021-12-31. Source: Dhan
  `/charts/intraday` (different vendor — volumes may differ slightly from
  Alice Blue conventions; do not mix vendors within one day).
- Loader rule: use for dates < 2022-01-03 only; `1m/` wins on overlap.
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

## Refresh playbook (go-forward)

| What | Cadence | How |
|---|---|---|
| bhav_full append | daily/weekly | `backfill_bhav_full.py` (resumes from last file; bump `end`) |
| fut_oi + ca_factors | after bhav refresh | `rebuild_fut_oi_and_ca.py` |
| spot 1m | existing alert-system flow | unchanged |
| Dhan options top-up | ~6-monthly or before sub lapses | re-subscribe Data API 1 month, bump `TO` in `harvest_dhan_options.py`, run all three phases |
| Scrip master | auto | scripts re-download if missing |

## Machine portability (fresh clone)

git has: 1m spot archive, fut_oi, ca_factors, idx dailies, all scripts, docs.
Re-derive the rest: bhav_full (~20 min, free), fut_oi rebuild (~5 min),
idx_1m + options archive (needs 1-month Dhan Data sub, ~2 days wall-clock,
~25GB disk). Or rsync `backtest/data/` from the old machine — fastest.
