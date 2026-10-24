# F&O Buildup Scanner

A one-glance table of **every NSE F&O stock** and its **buildup state** — the
sibling of `option-chain-dashboard`, but one signal per *stock* instead of one
per option strike.

| Stock | Buildup | Spot % | Total F&O OI Chg |
|-------|---------|--------|------------------|
| RELIANCE | Long Buildup | +1.24% | +3,45,000 |
| TCS | Short Buildup | −0.80% | +1,10,000 |

## How the signal is computed

Two axes:

- **Spot % change** = (live spot − previous close) ÷ previous close
- **Total F&O OI change** = futures + options open-interest change for the stock

| Spot | OI | Signal |
|------|----|--------|
| ↑ | ↑ | **Long Buildup** (fresh longs, bullish) |
| ↓ | ↑ | **Short Buildup** (fresh shorts, bearish) |
| ↓ | ↓ | **Long Unwinding** (longs exiting) |
| ↑ | ↓ | **Short Covering** (shorts exiting) |

### Where the data comes from (and why)

NSE removed its old bulk equity price-change feed (`equity-stockIndices` now
404s) and blocks per-stock quote APIs (`quote-equity` 403, `quote-derivative`
404). There is **no live "spot % change" feed anymore**, so the scanner
reconstructs it:

- **Prev close** — daily security bhavcopy CSV (`sec_bhavdata_full_*.csv`),
  fetched **once per day**.
- **Live spot + total OI change** — `live-analysis-oi-spurts-underlyings`, one
  call covering **all ~215 F&O underlyings**.

So a full refresh is **one live call** (plus one CSV per day) — the page
populates instantly. (This is *total F&O OI*, which is futures-dominated and
matches the classic Long/Short buildup traders use. For *pure option OI* at the
strike level, use the sibling `option-chain-dashboard`.)

## Run

```bash
uv sync                             # from the repo root; curl_cffi does the Chrome TLS impersonation NSE needs
uv run python buildup-scanner/server.py   # -> http://localhost:8001
```

`GET /healthz` returns the scan cycle, the age of the last refresh and the last error.
It reports `degraded` once a refresh is more than three `BUS_REFRESH` intervals old.
`/api/scan?at=HH:MM` rejects anything that is not a 24-hour time with HTTP 400.

Click a count chip to filter (Long Buildup / Short Buildup / …); click a header
to sort; type in the box to search a symbol; set an auto-refresh interval.

### Time-travel ("At" field)

NSE only serves the *live* snapshot — there's no API for "OI at 10:30 AM". So the
server records its own snapshot every cycle to `history/history-YYYY-MM-DD.jsonl`
(and reloads it on restart, so the morning isn't lost). Type a time into the
**At** box to freeze the table on the snapshot recorded at/just-before that time;
click **● Live** to resume. It can only show times **since the server was
running today** — it replays what we captured, it doesn't fetch NSE's past.

### Config (env vars)

| Var | Default | Meaning |
|-----|---------|---------|
| `BUS_PORT` | `8001` | HTTP port |
| `BUS_MIN_INTERVAL` | `0.35` | min seconds between NSE hits |
| `BUS_REFRESH` | `30` | seconds between live OI-feed polls |
| `BUS_REV_MIN_PTS` | `10` | snapshots needed before a reversal can fire |
| `BUS_REV_TURN` | `3` | momentum lookback, in snapshots |
| `BUS_REV_MOVE` | `0.4` | % recovery off the low (or drop off the high) for a reversal |
| `BUS_REV_VOL` | `1.2` | recent volume rate vs the day's average rate |
| `LOG_LEVEL` | `INFO` | Python logging level |

Informational only, not trading advice. NSE data is delayed.
