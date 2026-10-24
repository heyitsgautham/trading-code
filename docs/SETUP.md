# New-machine setup — get running from a fresh clone

The repo is designed to be machine-independent: **all code, research results,
1m market data (~950MB) and captured signal history are in git.** The only
things you must recreate on a new machine are the secrets — plus, since
2026-07, the bulk data archives (Dhan options ~20GB, bhav_full, idx_1m) which
are gitignored; see `docs/DATA-INVENTORY.md` §"Machine portability" for how to
re-derive or rsync them.

## 1. Prerequisites

- Python 3.11+ and [uv](https://docs.astral.sh/uv/) (project developed on Windows; everything is plain-Python,
  works on Linux/macOS too).
- Git + an SSH key registered with GitHub (repo is **private**:
  `github.com/heyitsgautham/trading`).

```bash
git clone git@github.com:heyitsgautham/trading.git
cd trading
uv sync                    # one environment for every component, pinned by uv.lock
uv sync --extra fetch      # adds dukascopy-python for backtest/scripts/fetch_fx_1m.py
```

## 2. Secrets — the ONE manual step

`alert-system/config.json` is gitignored (real Alice Blue credentials). Create it:

```bash
cd alert-system
cp config.example.json config.json   # then fill in:
```

- `user_id` — your Alice Blue client ID
- `app_code` — the App Key of the "FnO Alerts" app created at
  <https://a3.aliceblueonline.com/> → Apps. **Gotcha: the key ends in a ZERO,
  not the letter O** — a wrong appcode gives the same misleading "Invalid
  vendor name or vendor key" toast as an unapproved app.
- `api_secret` — the App Secret Key.

App requirements (already configured; only relevant if recreating the app):
Redirect URL must be exactly `http://127.0.0.1:9000`, and your **current public
IP must be whitelisted** (home connection IP is dynamic — if login starts
failing from a new network/IP, update the whitelist in the app settings).

Env-var alternative: `ALICE_USER_ID` / `ALICE_APP_CODE` / `ALICE_API_SECRET`.

`session.json` (daily session cache) and `NFO.csv`/`NSE.csv` (contract
masters) recreate themselves — no action needed.

## 3. Run the live dashboards

```bash
python alert-system/server.py            # http://localhost:9000  (login once/day)
python buildup-scanner/server.py         # http://localhost:8001
python option-chain-dashboard/server.py  # http://localhost:8000
```

alert-system: click "Login to Alice Blue", authenticate, the OAuth redirect
lands back on :9000 and scanning starts (~1–2 min first full cycle).
Boards: `/` (4-cond alerts), `/supertrend` (raw flips),
`/supertrend/clean` (cleaned long-only).

**Ops gotcha (cost hours once): kill stale `server.py` processes before
restarting** — orphaned background instances keep serving OLD code on :9000.
Windows: `taskkill /F /IM python.exe` (or find the PID via
`netstat -ano | findstr :9000`).

## 4. Backtesting

The `trading-code` copy of this repo ships without `backtest/data/` and `backtest/results/` (several GB).
Restore them from the capture machine or rebuild them with `backtest/scripts/` (see `docs/DATA-INVENTORY.md`) before running research scripts.
Scripts run directly, e.g.:

```bash
cd backtest
python backtest.py            # 4-cond engine baseline
python st_study.py            # supertrend filter study
```

- **Extend/refresh candles** (needs a logged-in alert-system session, ~2 req/s,
  hours for full history but resumable/incremental): `python download_history.py`
- **Refresh daily futures OI** (free NSE bhavcopy, 2024+): `python download_fo_oi.py`
- Tests: `uv run pytest` from the repo root runs every suite on synthetic fixtures.

Before writing ANY new research script, read `docs/RESEARCH-LOG.md` — the
idea has likely been tested, and the engine helpers you need (`load_1m`,
`resample`, cost models) already exist in `backtest/backtest.py`.

## 5. What is machine-local vs in git

| In git (portable) | Machine-local (recreated) |
|---|---|
| All code, all docs | `config.json`, `session.json` (secrets/cache) |
| `backtest/data/` 1m archive + OI (not in `trading-code`) | `NFO.csv`/`NSE.csv` (auto-downloaded daily) |
| `backtest/results/` all verdict data (not in `trading-code`) | `*.log`, `__pycache__` |
| `signals_history.jsonl` (flywheel) | `.claude/settings.local.json` |
| `buildup-scanner/history/` snapshots | |

**On the machine where signals are being captured live**: commit and push
`signals_history.jsonl` + `buildup-scanner/history/` regularly, so the data
flywheel is backed up and available on other machines.
