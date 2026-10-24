# OCD — Option Chain Dashboard

Live NSE option chain for 210 F&O stocks + 5 indices, in your browser.

## Run it

- Install once, from the repo root: `uv sync`
- Start: `uv run python option-chain-dashboard/server.py`
- Open: http://localhost:8000
- Stop: `Ctrl+C` in the terminal

## Server API

| Route | What it returns |
|---|---|
| `GET /api/chain?symbol=&type=&expiry=` | The NSE chain, tagged `_source` fresh, cache, stale or sample |
| `GET /api/symbols` | Indices and F&O stocks, with a five-stock fallback when NSE is down |
| `GET /healthz` | Liveness plus cache size and freshness |

`/api/chain` answers 400 before calling NSE unless `symbol` is an NSE ticker (letters, digits, `&`, `-`), `type` is `equity` or `index`, and `expiry` is empty or looks like `30-Dec-2025`.

| Env var | Default | Meaning |
|---|---|---|
| `OCD_PORT` | `8000` | HTTP port |
| `OCD_CACHE_TTL` | `2` | seconds an identical request is served from memory |
| `OCD_MIN_INTERVAL` | `0.35` | minimum seconds between NSE hits |
| `LOG_LEVEL` | `INFO` | Python logging level |

## Controls

- **Stock/Index** — pick any F&O stock or index (NIFTY, BANKNIFTY, FINNIFTY, etc.)
- **Expiry** — choose the expiry date; defaults to the nearest one
- **Refresh (↻)** — pull latest now
- **Auto** — auto-refresh every 2s / 5s / 10s / 30s, or Off
- Your last stock + auto setting are remembered on reload

## The table

- **CALL side (left) · Strike (middle) · PUT side (right)** — standard chain layout
- **ATM strike** is highlighted pink and auto-scrolled into view
- **Built Up** column = market interpretation per strike:
  - 🟢 **Long Buildup** — price up + OI up → fresh longs (bullish)
  - 🔴 **Short Buildup** — price down + OI up → fresh shorts (bearish)
  - 🟡 **Long Unwinding** — price down + OI down → longs exiting (weak)
  - 🔵 **Short Covering** — price up + OI down → shorts exiting (strong)
- **OI-change cells** are shaded — greener = more OI added, redder = more OI shed
- **IV** columns show implied volatility for calls and puts

## Analytics bar (top)

- **Support** — strike with highest Put OI; price tends to bounce here (marked 🟩 S)
- **Resistance** — strike with highest Call OI; price tends to stall here (marked 🟥 R)
- **Max Pain** — strike price often drifts toward near expiry
- **Exp. move** — today's ATM straddle = expected up/down range by expiry
- **PCR** — Put/Call OI ratio + tilt (high = bullish, low = bearish)
- **ATM IV + skew** — put IV minus call IV; positive skew = downside being hedged

## How an intraday trader uses it

- Trade **inside Support–Resistance**; breakouts beyond them signal a trend day
- Watch **OI buildup shifts** live — Short Covering near resistance or Long Buildup near support = momentum
- Use **Expected move** to size targets/stops and pick strikes
- **Max Pain** is a magnet on expiry day (Tuesday for indices)
- Rising **PCR** intraday = put writers confident = support holding

## Important limits

- Data is **delayed** (NSE source delay + refresh interval) — **not live tick data**
- **Do NOT use for scalping or fast in-and-out trades** — use it for levels, bias, and OI reads
- Informational only, not trading advice
