# F&O 15m Alert System

Scans **every NSE F&O stock** on multiple intraday timeframes (**3m and 15m** by
default, switchable in the UI) and raises a **BUY** or **SELL** alert when all
four conditions line up. Data comes from your **Alice Blue** account. Runs at
**http://localhost:9000**.

Both timeframes are computed from a single 1-minute fetch per stock (resampled
locally), so adding timeframes costs no extra API calls — switching in the UI is
instant with no re-scan.

## Signal logic (15m candles)

| | BUY | SELL |
|---|---|---|
| VWAP | close **above** VWAP | close **below** VWAP |
| MAC channel | close **above** channel | close **below** channel |
| MACD | MACD line **above** signal | MACD line **below** signal |
| Volume | **rising** | **falling** |

A **BUY** fires only when *all four* buy conditions hold on the latest closed
candle; **SELL** likewise. Everything else is **NEUTRAL**. The ✦ marks a fresh
MACD crossover on the latest candle. Each condition also shows as a coloured dot
so you can spot partial (3/4) setups.

Data comes via Alice Blue's **new a3 "open-api"** (OAuth-style). Full protocol
notes are in [`ALICEBLUE_API.md`](ALICEBLUE_API.md).

## Setup

```bash
uv sync                                  # from the repo root, installs every component
cp config.example.json config.json       # then edit with your credentials
```

Create an app at <https://a3.aliceblueonline.com/> → **Apps** → **Create App**,
with **Redirect URL = `http://127.0.0.1:9000`** and your public IP whitelisted.
It gives an **App Key** and **App Secret Key**. Fill `config.json` (git-ignored):

```json
{ "user_id": "CLIENT_ID", "app_code": "APP_KEY", "api_secret": "APP_SECRET_KEY" }
```

(Or use env vars `ALICE_USER_ID` / `ALICE_APP_CODE` / `ALICE_API_SECRET`.)

## Run

```bash
uv run python alert-system/server.py     # from the repo root -> http://localhost:9000
```

Open **http://localhost:9000**, click **Login to Alice Blue**, and authenticate.
The redirect lands back on this server, which captures the session and starts
scanning — you only log in **once per trading day** (the session is cached to
`session.json`). A background thread then scans all ~210 F&O stocks continuously
(throttled to ~2 req/s); progress shows as `142/210 scanned` and a full first
cycle takes ~1–2 minutes.

If `"15"` resolution ever returns no candles, the server automatically fetches
1-minute data and resamples it to 15m.

## Tuning to match your Alice Blue chart

Indicator parameters are env-overridable so they can match your chart exactly:

| Env var | Default | Meaning |
|---|---|---|
| `MAC_LENGTH` | `20` | Moving Average Channel EMA length |
| `MAC_MODE` | `band` | `band` = EMA(high)/EMA(low) breakout · `mid` = EMA(close) midline |
| `VOL_LENGTH` | `20` | candles in the volume baseline |
| `VOL_MODE` | `avg` | `avg` = vs rolling mean · `prev` = vs previous candle |
| `MACD` | `12/26/9` | (edit `IndicatorConfig` in `indicators.py`) |
| `ALERT_PORT` | `9000` | web port |
| `ALERT_TIMEFRAMES` | `3,15` | timeframes (minutes) computed each scan; toggle in the UI |
| `ALERT_DEFAULT_TF` | `15` | timeframe shown on load |
| `ALERT_MIN_INTERVAL` | `0.55` | seconds between Alice Blue calls (~2 req/s limit) |
| `ALERT_CYCLE_PAUSE` | `30` | seconds rest between full scans |
| `ALERT_LOOKBACK_DAYS` | `12` | days of 1-minute history fetched per stock |
| `ALERT_SIGNAL_DAYS` | `7` | days of Supertrend flips kept in the feed |
| `LOG_LEVEL` | `INFO` | Python logging level |

Example — midline-style MAC channel, volume vs previous candle:

```bash
MAC_MODE=mid VOL_MODE=prev uv run python alert-system/server.py
```

## Supertrend signal feed

`http://localhost:9000/supertrend` lists **cleaned Supertrend reversals** for
every F&O stock, newest first, with timestamp, price and stop level. The board
is **long-only** and mirrors `indicators/tsm_s3_supertrend_labels.pine`:

- **BUY (entry)** fires only when the raw up-flip clears the out-of-sample
  cleaning — **ADX ≥ 20** at the flip bar (skip the ranging "dead zone") **and**
  the up-flip **persists 2 bars** with no re-flip. A BUY that fails the gate is
  shown dim (`BUY?`). VWAP and volume are displayed for context only — the old
  VWAP+volume confluence filter was disproven out-of-sample and no longer gates
  entries.
- **SELL (exit)** fires on the **bare** flip down — it is the exit of the long,
  never a short entry (backtests show shorting these flips loses).

Same data pipeline as the scanner — signals are computed per timeframe from the
resampled 1-minute candles, flips are taken on candle close only (the forming
bar is ignored, so nothing repaints), and the feed keeps the last
`ALERT_SIGNAL_DAYS` (7) days. Every flip is appended to `signals_history.jsonl`
for forward outcome analysis. Filters: BUY/SELL, timeframe, symbol search.
JSON at `/api/supertrend`.

Defaults match the TradingView indicator (ATR 10, multiplier 3, hl2); tune with
`ST_LENGTH`, `ST_MULT`, `ST_SRC` and the cleaning knobs `ST_ADX_THR` (20),
`ST_ADX_LEN` (14), `ST_DI_LEN` (14), `ST_CONFIRM_BARS` (2). The edge has decayed
to flat on liquid names, so treat this as a **monitor / paper-log**, not a live
trade signal.

## Health and login safety

`GET /healthz` returns `needs_login`, `degraded` or `ok`, with the scan cycle, progress and last error.
The OAuth landing only accepts alphanumeric `authCode` and `userId` values and answers 400 otherwise.
Broker error text on the login-failure page is HTML-escaped.

## Files

- `indicators.py` — pure, tested indicator + classification math
- `aliceblue.py` — Alice Blue client: credentials, daily session, chart history, F&O universe (read-only, it never places orders)
- `server.py` — background scanner, signal feed, health check, HTTP server
- `index.html` — the alert dashboard
- `supertrend.html` — the Supertrend signal feed page
- `test_indicators.py`, `test_aliceblue.py`, `test_alert_server.py` — `uv run pytest alert-system` from the repo root

## Notes

- Data is delayed per your broker feed; this is informational, **not advice**.
- Contract-master CSVs (`NFO.csv`, `NSE.csv`) are re-downloaded daily.
