# trading

An NSE F&O research and live-scanner monorepo in Python.
It has three live dashboards, a news and filings alerter, and a backtest engine with the research scripts behind every strategy verdict.
The goal is an automated pipeline built in phases (backtest, then paper, then live), and no strategy here has earned capital yet.

Informational and research use only, not trading advice.
Nothing in this repo places, modifies or cancels orders.

## Components

| Path | Port | What it does | Data source |
|---|---|---|---|
| [`alert-system/`](alert-system/) | 9000 | 4-condition confluence alerts and cleaned Supertrend flips for every F&O stock | Alice Blue a3 open-api (read-only) |
| [`buildup-scanner/`](buildup-scanner/) | 8001 | Stock-level OI buildup table with intraday replay and reversal stars | NSE website APIs |
| [`option-chain-dashboard/`](option-chain-dashboard/) | 8000 | Live option chain with support, resistance, max pain and PCR | NSE website APIs |
| [`news-alerts/`](news-alerts/) | none | RSS and NSE filings classified by an LLM, pushed to Telegram, plus an events calendar | RSS, NSE, Anthropic API |
| [`backtest/engine/`](backtest/engine/) | none | Config-driven backtest engine with costs, OOS lockout, walk-forward and a run registry | 1-minute archive (not in git) |
| [`backtest/`](backtest/) | none | One script per research question, each tied to a section of `docs/RESEARCH-LOG.md` | 1-minute archive (not in git) |
| [`indicators/`](indicators/) | none | TradingView Pine mirrors of the live indicator logic | none |

## Architecture

```
  Alice Blue a3 ──> alert-system :9000 ──> trigger signals, signals_history.jsonl
  NSE APIs ───────> buildup-scanner :8001 ──> stock-level OI confirmation
  NSE APIs ───────> option-chain :8000 ──> strike-level context and veto
  RSS + NSE ──────> news-alerts ──> Telegram, news_history.jsonl
  1m archive ─────> backtest/engine ──> verdicts in docs/RESEARCH-LOG.md
```

The dashboards are independent processes with no shared state.
Each one is a stdlib `http.server` that serves a static HTML page and a JSON API, with a background thread refreshing a shared snapshot.
`alert-system/indicators.py` is pure math, and the backtest engine imports it so live signals and backtests run the same code.
`alert-system/aliceblue.py` holds the broker client, which only reads candles and contract masters.

The backtest engine runs one YAML config plus one signal function per strategy.
It enforces the house rules in code: costs are always netted, `purpose: tune` cannot read the out-of-sample window, signals fire on closed bars and fill at the next open, and shorts need an explicit `allow_short`.
`backtest/engine/schema.py` validates every config with pydantic before any data loads, so a typo like `exit: {type: eodd}` fails at load time with the field named.
Trades, data stamps, scanner rows and indicator results are typed (`TypedDict`), and mypy checks them in CI.
Every service logs through `common/logging_setup.py`.
`LOG_LEVEL=DEBUG` shows per-symbol tracebacks, and `LOG_FORMAT=json` writes one JSON object per line, which docker-compose turns on.
Each HTTP request gets an id, from a well-formed `X-Request-ID` header or a fresh one, that every log line written while handling it carries and the response echoes back.
See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the full map and [`docs/BACKTEST-ENGINE-PLAN.md`](docs/BACKTEST-ENGINE-PLAN.md) for the engine design.

## Install

Requires Python 3.11 or 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
git clone git@github.com:heyitsgautham/trading-code.git
cd trading-code
uv sync                 # one locked environment for every component
uv sync --extra fetch   # optional: dukascopy-python for backtest/scripts/fetch_fx_1m.py
```

`uv.lock` pins the full dependency tree, and CI fails if it drifts from `pyproject.toml`.

## Configure

Copy `.env.example` to `.env` and fill in what you need.
Every variable is optional and the file lists each default.
The broker and Telegram credentials can also live in `alert-system/config.json` and `news-alerts/config.json`, which are gitignored.
[`docs/SETUP.md`](docs/SETUP.md) walks through creating the Alice Blue app.

## Run

From the repo root:

```bash
uv run python option-chain-dashboard/server.py   # http://localhost:8000
uv run python buildup-scanner/server.py          # http://localhost:8001
uv run python alert-system/server.py             # http://localhost:9000, log in once per day
uv run python news-alerts/news_alert.py --once   # one news cycle, needs news-alerts/config.json
uv run backtest/bt run backtest/strategies/smoke_nifty_idx_week.yaml   # needs backtest/data
```

Every dashboard answers `GET /healthz` with its scan state and last error.

### Docker

```bash
cp .env.example .env
docker compose up --build
```

`docker-compose.yml` runs the three dashboards from one image, binds them to 127.0.0.1, and checks each one through `/healthz`.
It mounts `alert-system/signals_history.jsonl` and `buildup-scanner/history/` so captured data outlives the containers.

## Data

The 1-minute archive (`backtest/data/`) and run outputs (`backtest/results/`) are several GB and are not in git.
[`docs/DATA-INVENTORY.md`](docs/DATA-INVENTORY.md) lists each dataset and the script in `backtest/scripts/` that rebuilds it.
Without the archive the dashboards and the test suite work, and the research scripts exit with a missing-file error.

## Test

```bash
uv run pytest                          # every suite, about 40 seconds
uv run pytest --cov                    # with coverage and the fail_under gate
uv run ruff check . && uv run ruff format --check .
uv run mypy
```

| Where | What it covers |
|---|---|
| `alert-system/`, `buildup-scanner/`, `news-alerts/`, `option-chain-dashboard/` | Each live system's parsing, validation and HTTP handlers, next to its code |
| `backtest/tests/test_engine_*.py` | The engine: costs, data layer, simulators, options, runner, walk-forward, web UI |
| `backtest/tests/test_signal_*.py` | Each engine signal, checked bar for bar against the study script it ports |
| `backtest/tests/test_*.py` (the rest) | The research studies and their shared libraries, on hand-built or synthetic bars |
| `backtest/i23_core/`, `backtest/i25_core/` | The crypto and FX sweep harnesses |

Tests never touch the network.
`conftest.py` blocks any socket past loopback and every `curl_cffi` request, builds a small synthetic NSE archive for the data-layer and engine tests, and serves each dashboard on a loopback port for its HTTP tests.
One golden-regression test needs the real archive and skips without it.
`test_strategy_configs.py` runs the signal of every committed strategy YAML with that YAML's own params.
`test_prereg_yaml_generators.py` fails if a locked I22 grid drifts from the script that generated it.
NumPy's generic-timedelta deprecation is an error under pytest, so code that would break on the next NumPy fails here first.

CI runs lint, mypy, pytest with coverage on Python 3.11 and 3.12, `pip-audit` on the locked tree and `gitleaks` on the full history, on every push and pull request.

## Docs

- [`docs/RESEARCH-LOG.md`](docs/RESEARCH-LOG.md) lists every strategy tested and its verdict; read it before proposing a new idea
- [`docs/STRATEGY-REGISTRY.md`](docs/STRATEGY-REGISTRY.md) is the only place strategy IDs are allocated
- [`docs/VEHICLE-DECISION.md`](docs/VEHICLE-DECISION.md) explains why the strategies trade stock futures
- [`CONTRIBUTING.md`](CONTRIBUTING.md) covers the workflow and the house rules for new code
