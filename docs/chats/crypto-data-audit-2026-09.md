# Crypto data audit — 2026-09-21

Snapshot taken before the Task 2 extend / Task 3 new-store work in the same
session. All four stores live under `backtest/data/`, gzip CSV, one file per
symbol (or contract), UTC-naive `datetime` = bar OPEN time.

## Store summary (as found, pre-extend)

| store | format | columns | symbols | global min | global max | rows/symbol (min/median/max) |
|---|---|---|---|---|---|---|
| `crypto_funding_wide/{SYM}.csv.gz` | gzip CSV | `datetime,rate` | 297 | 2022-01-01 00:00 | 2026-07-31 23:00 | 83 / 5,019 / 9,001 |
| `crypto_perp_1h/{SYM}.csv.gz` | gzip CSV | `datetime,open,high,low,close,volume,quote_volume` | 297 | 2022-01-01 00:00 | 2026-08-19 23:00 | 612 / 25,332 / 40,608 |
| `crypto_spot_1h_wide/{SYM}.csv.gz` | gzip CSV | `datetime,close,quote_volume` | 239 | 2022-01-01 00:00 | 2026-08-19 23:00 | 800 / 40,607 / 40,607 |
| `crypto_quarterly_1h/{CONTRACT}.csv.gz` | gzip CSV | `datetime,open,high,low,close,volume,quote_volume` | 40 contracts (BTCUSDT, ETHUSDT only) | 2022-01-01 00:00 | 2026-07-31 23:00 | 856 / 3,910 / 4,967 |

`crypto_spot_1h_wide` has zero short-coverage flags: every symbol's max
matches the store's global max, and rows/symbol is essentially constant
(40,607, the full-history count), so onboarding-date differences here don't
show up as truncation.

## Symbols with materially short coverage

Flag rule: symbol's last bar ends more than 3 days before the store's global
max. These are the same underlying set in `crypto_funding_wide` (25 symbols)
and `crypto_perp_1h` (28 symbols) — almost entirely delisted-in-2024 names,
plus a few live symbols that stopped funding/trading recently.

| symbol | last bar (perp) | likely cause |
|---|---|---|
| BTTUSDT, 1000BTTCUSDT, YFIIUSDT, AKROUSDT, DODOUSDT | 2022 | delisted 2022 |
| KEEPUSDT, NUUSDT | 2022-02-15 | Keep Network / NuCypher merged into T (Threshold), delisted |
| ANCUSDT, LUNAUSDT | 2022-05 | Terra/UST collapse, pair pulled |
| ANTUSDT, AUDIOUSDT, BLUEBIRDUSDT, BTSUSDT, COCOSUSDT, FOOTBALLUSDT, HNTUSDT, MBLUSDT, SRMUSDT, TOMOUSDT, GALUSDT, RNDRUSDT | 2024-05 to 2024-08 | batch delisting round, mid-2024 |
| MATICUSDT | 2024-09-11 | renamed to POL, see DATA-INVENTORY §14 known hole |
| FRONTUSDT | 2024-09-11 | delisted |
| EOSUSDT | 2025-05-21 | delisted |
| SXPUSDT | 2026-06-01 / 2025-12-05 (funding) | delisted 2026 |
| AERGOUSDT, BDXNUSDT, BTCSTUSDT | 2026-06/07 | recently delisted, still within the audit window |

None of these are gaps in an otherwise-live symbol; each one's file simply
stops at its delisting date, which is the expected/correct behavior for a
survivorship-bias-corrected archive (same convention as `crypto_1m`, §14).

## `crypto_quarterly_1h` — detailed findings (was unused by any backtest)

- **Only BTCUSDT and ETHUSDT have quarterly delivery contracts on Binance
  USD-M.** Confirmed live via the bucket-listing discovery in
  `fetch_binance_quarterly.py --dry-run`: the only base symbols with a
  `{SYM}_{YYMMDD}` directory under `data/futures/um/monthly/klines/` are
  `BTCUSDT`, `ETHUSDT`, and legacy `BTCBUSD` (2 contracts, Jan/Feb 2021,
  pre-dates any usable start). SOL/BNB/XRP/DOGE quarterly contracts **do not
  exist** — Binance never listed them. This is a Binance product-catalog
  fact, not a fetch gap.
- 20 contracts each for BTCUSDT and ETHUSDT, `{SYM}_{YYMMDD}` where `YYMMDD`
  is the settlement date (last Friday of Mar/Jun/Sep/Dec) — contiguous
  quarterly roll from 2022-03-25 through 2026-12-25 (the 2026-12-25 contract
  is currently trading, thin history since it just opened).
- **Contract-to-expiry mapping is fully recoverable from the filename alone**
  — no separate calendar needed for that mapping. `parse_contract()` in
  `fetch_binance_quarterly.py` decodes `YYMMDD` directly, and
  `last_friday(y, m)` independently reproduces every observed settlement
  date (asserted in `--selftest`). A `contract_calendar.json` was generated
  anyway (see below) so downstream code doesn't need to re-derive it.
- Adjacent contracts overlap by design (a new quarterly starts trading ~2-3
  months before the old one expires) — this is real market structure, not a
  duplicate/bug.
- Was genuinely orphaned: no `grep` hit for `crypto_quarterly_1h` outside the
  fetch script and its own `_inventory.json` before this session.

## Gaps and known issues (carried over, confirmed still present)

- `crypto_funding_wide` / `crypto_perp_1h`: identical short-coverage symbol
  set (delisted names), see table above. No further gaps found inside any
  individual file (that's checked per-file in Task 4).
- `crypto_funding_wide` lags `crypto_perp_1h` by design — funding only
  publishes monthly archives, perp klines get same-day dumps. Same trap as
  documented for the curated `crypto_funding` store (DATA-INVENTORY §14b):
  MATICUSDT-style dead-symbol funding rows and the silent-zero-past-horizon
  behavior in `crypto_funding.py` apply equally to the wide store if a wide
  loader is ever added.
