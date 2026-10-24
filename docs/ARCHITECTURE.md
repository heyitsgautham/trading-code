# Repo Architecture — what lives where and how it connects

## The big picture

Goal: an automated buy/sell pipeline for NSE F&O names, built in phases
(backtest → fine-tune → paper → live). Three independent live dashboards feed
a future orchestrator; a standalone backtest engine (sharing the live
indicator code for backtest–live parity) decides what is worth trading.

```
                       ┌──────────────────────┐
  Alice Blue a3 API ──▶│ alert-system   :9000 │──▶ trigger signals (15m confluence, ST flips)
                       └──────────────────────┘        │ signals_history.jsonl (flywheel)
                       ┌──────────────────────┐        ▼
  NSE website APIs ───▶│ buildup-scanner:8001 │──▶ stock-level OI confirmation   ┌─────────────────────┐
                       └──────────────────────┘                                  │ future orchestrator │
                       ┌──────────────────────┐                                  │ + risk + paper/live │
  NSE website APIs ───▶│ option-chain   :8000 │──▶ strike-level context / veto   └─────────────────────┘
                       └──────────────────────┘                                        (NOT BUILT YET)
                       ┌──────────────────────┐
  1m history archive ─▶│ backtest/            │──▶ verdicts in docs/RESEARCH-LOG.md
                       └──────────────────────┘
```

## Directory map

| Path | What it is |
|---|---|
| `alert-system/` | Main live scanner + web dashboard (port **9000**), Alice Blue a3 data |
| `backtest/` | Own backtest engine + every research script + 1m data archive + results |
| `buildup-scanner/` | Stock-level F&O OI buildup table (port **8001**), NSE data |
| `option-chain-dashboard/` | Live option chain viewer (port **8000**), NSE data |
| `news-alerts/` | News/filings capture + Telegram alerts + events calendar (no port; NSE fast lane + RSS). Verdict: context/veto only — RESEARCH-LOG §7 |
| `indicators/` | TradingView Pine v6 indicators (charting mirrors of the same logic) |
| `docs/` | This knowledge base |
| `CLAUDE.md` | Session entrypoint — points here |

## alert-system/ (port 9000) — the trigger engine

- `indicators.py` — pure, tested indicator math: VWAP, MAC channel, MACD,
  volume, Supertrend, Wilder ADX, `classify()` (4-cond confluence),
  `supertrend_flips()` (raw flips + ADX≥20/2-bar-confirm cleaning, `pending`
  handling so history only stores settled values). **The backtest engine
  imports this file — keep it pure and in sync with live.**
- `aliceblue.py` — Alice Blue a3 client: credentials, OAuth checksum exchange,
  daily session cache, throttled 1m chart history, F&O universe from contract
  masters. Read-only; it never places orders.
- `server.py` — background scanner thread (~2 req/s throttle, 1m fetch → local
  resample to 3m/15m), HTTP server + JSON APIs, `/healthz`, appends settled
  flips to `signals_history.jsonl`.
- UIs: `index.html` (4-cond alert board), `supertrend.html` (`/supertrend`,
  RAW ungated flip monitor), `supertrend_clean.html` (`/supertrend/clean`,
  cleaned long-only board).
- `ALICEBLUE_API.md` — full a3 open-api protocol notes (auth checksum flow,
  endpoints, rate limits, gotchas). The definitive reference; hard-won.
- `test_indicators.py` — run `uv run pytest alert-system` from the repo root (12/12 must pass).
- Machine-local (gitignored): `config.json` (credentials — see docs/SETUP.md),
  `session.json` (daily session cache), `NFO.csv`/`NSE.csv` (contract masters,
  auto-redownloaded daily), `*.log`.
- Committed data: `signals_history.jsonl` — **irreplaceable** captured signal
  history (the data flywheel for paper-phase validation).
- Env knobs: see README.md table (`MAC_MODE`, `VOL_MODE`, `ST_ADX_THR`,
  `ST_CONFIRM_BARS`, `ALERT_TIMEFRAMES`, …).

## backtest/ — the research engine

Everything runs off a local archive of Alice Blue 1-minute candles.

### Data (`backtest/data/`, committed to git — ~950MB)
- `1m/SYMBOL.csv.gz` — 211 F&O cash symbols, 1m OHLCV, 2022-01 → 2026-07.
  Refresh/extend with `download_history.py` (resumable, 180-day chunks).
- `idx/` — NIFTY/BANKNIFTY 1m index candles (for `nobrain.py`).
- `bhav/` — cached NSE bhavcopy zips (option premium calibration).
- `fut_oi.csv` — daily stock-futures OI 2024+ (`download_fo_oi.py`).

### Engine application (`backtest/engine/` + `bt` CLI) — built 2026-07-11
The `backtest.py`-era logic refactored into a package per
`docs/BACKTEST-ENGINE-PLAN.md` (all 4 phases shipped, parity-gated against the
old scripts' committed numbers — see `results/parity_gate_phase1.txt`):
- `engine/data.py` — 1m loader (CA-adjust from `ca_factors.csv`, 2024-11-01
  Muhurat filter, parquet cache in `data/cache_1m/` [not in git], gz = source
  of truth), resample, universe resolution, OOS lockout for `purpose: tune`.
- `engine/sim.py` — trade loops: intraday (eod/flip/sl_tp/trail),
  `next_open` (overnight), `flip_close` (st_clean flip-to-flip). Exact ports.
- `engine/costs.py` — cost routes: intraday_equity / futures / futures_flat15
  / delivery_btst / options_premium. No gross-only mode exists.
- `engine/options.py` — options P&L on real `dhan_options_1m` premiums
  (rolling-series contract tracking; refuses to synthesize).
- `engine/walkforward.py` — `bt wf`: grid × rolling train/test windows →
  stitched OOS-only curve, min-trades floor, grid-size overfit warning.
- `engine/runner.py` + `registry.py` + `report.py` — YAML config → run →
  HTML+JSON report card (per-year table, IS/OOS in distinct color, bootstrap
  PF CI, VALIDATED stamp only for liquid-50 ≥3bp) → SQLite registry
  (`results/registry.db`) with config-hash dedup ("already tested").
- `engine/webui.py` (+`web.html`) — `bt web` on :9100: edit config → run →
  live log → report browser → 2-run compare.
- Strategy = YAML in `strategies/` + signal fn in `strategies/signals/`
  (fourcond / st_flip / ce_trigger). Parity ports live in `strategies/parity/`
  with `check_parity.py` (the Phase-1 gate). `bt run|wf|web|runs list|search|
  compare`. Loader tests: `tests/test_data_layer.py`.

### Legacy core (kept; engine parity-tested against these)
- `backtest.py` — the original engine: imports alert-system `indicators.py`
  (vectorized), builds 4-cond signals, entry = signal-on-close → next bar open,
  4 exit variants (eod / flip / sl_tp / trail), 15:15 square-off, full Indian
  intraday cost model. Other scripts import its helpers (`load_1m`, `resample`,
  `components`, `build_signals`, cost fns).
- `portfolio.py` — capital-constrained slot-based replay of any trade file.
- `download_history.py` / `download_fo_oi.py` — data acquisition.

### Research scripts (what each one answered — verdicts in RESEARCH-LOG.md)
| Script | Question it answered |
|---|---|
| `research.py` | Walk-forward grids over the 4-cond strategy (entries × exits × TFs) |
| `diag_overnight.py` | Where does price go AFTER a confluence signal? (found the overnight edge) |
| `overnight_bt.py` | Overnight continuation as a real strategy (costs, routes) |
| `project_20L.py` | ₹20L deployment replay of the overnight strategy |
| `swing.py` | 4-cond on daily bars (the walk-forward trap) |
| `opt_stage_a.py` | Spot triggers with big same-day continuation |
| `opt_engine.py` | Black-Scholes option P&L model (no historical chains exist) |
| `opt_stage_b.py` | ATM option-buying sim on Stage-A triggers + ₹5L replay |
| `opt_sensitivity.py` | IV-markup / spread stress of the option model |
| `iv_calibration.py` / `iv_calibration2.py` | Model vs REAL NSE premiums (v2 = bhavcopy archives; the strategy killer) |
| `supertrend_backtest.py` | ST(10,3) intraday + flip-to-flip baseline |
| `supertrend_confluence_bt.py` | VWAP+volume BUY gate on ST flips (refuted it) |
| `st_overnight_bt.py` | ST BUY flip → hold one overnight (arms A/B/C) |
| `st_overnight_liquid.py` | Arm C pressure test on liquid-50 (illiquidity mirage) |
| `st_clean_bt.py` | Anti-whipsaw cleaning: ADX gate + N-bar confirm (the winner) |
| `st_study.py` | Full filter × timeframe robustness study |
| `st_oi_test.py` | Daily OI-rising filter on the winner |
| `nobrain.py` | Buy-close/sell-open every day on index futures |

### Results (`backtest/results/`, committed)
Trade-level files are `*.csv.gz`; summaries are `*.json`. Naming:
`oos_*` = 4-cond OOS runs, `swing_*` = daily swing, `opt_*` = options,
`st_*` = supertrend studies, `supertrend_*` = ST baseline,
`research_report*` = walk-forward grids, `liquid_universe.json` = top-50 list.
`st_clean_bt.py` results were not persisted — rerun the script to reproduce.

## buildup-scanner/ (port 8001)

Stock-level Long/Short Buildup table for all ~215 F&O underlyings:
spot %-change (reconstructed: daily bhavcopy prev-close + live OI-spurts feed,
because NSE removed bulk quote APIs) × total F&O OI change. One NSE call per
refresh. `curl_cffi` Chrome TLS impersonation required. Records its own
snapshot history to `history/history-YYYY-MM-DD.jsonl` (committed — the
"time-travel" feature and OI data flywheel; NSE has no historical OI API).

## option-chain-dashboard/ (port 8000)

Live NSE option chain per stock/index: per-strike buildup classification,
Support/Resistance (max Put/Call OI), Max Pain, PCR, ATM IV + skew, expected
move. `PROMPT.md`/`transcript.txt` are the original Google-Sheets-era design
docs (historical artifacts; superseded by the Python server).

## indicators/ (TradingView Pine v6)

- `tsm_s3_supertrend_labels.pine` — ST flips with the validated ADX+confirm
  cleaning; **must stay logically in sync with `alert-system/indicators.py`
  `supertrend_flips()`** (BUY gated, SELL = bare exit, raw flips faded).
- `cpr_pivots.pine` — CPR + floor pivots (D/W/M + next period).
- `liquidity_sweep_avwap.pine` — liquidity sweeps + anchored VWAP.
- `orderflow_volume_profile.pine` — volume delta/CVD + volume profile.

## Cross-cutting invariants

1. **Backtest–live parity**: backtest engine imports the live `indicators.py`.
   Any change to indicator math affects both — run `test_indicators.py` and
   consider whether historical results still describe the live signal.
2. **Nothing repaints**: signals are computed on closed candles only; the
   forming bar is ignored everywhere (live and backtest).
3. **Secrets never enter git**: `config.json`, `session.json`, `.env` are
   gitignored. The repo is private, but credentials stay out regardless.
4. **The data flywheel is append-only capture** — `signals_history.jsonl` and
   `buildup-scanner/history/` are irreplaceable; don't delete or rewrite them.
5. **Crypto cost model is the flat house 8 bp/leg, not the real Binance
   schedule.**
   Every crypto script (`i7_core.py:164`, `i8_funding_bt.py:35`,
   `i9_basis_bt.py:45`, `i11_tsmom_bt.py:64`, `i12_carry_bt.py:75`,
   `i23_core/i23_lib.py:100`) charges a flat 8 bp per leg one-way, being
   5 bp taker plus 3 bp slippage, for 16 bp per round trip.
   That convention is deliberately instrument-blind so results stay
   comparable across I7 through I23, which makes it optimistic on spot legs
   and pessimistic on perp legs.
   The real Binance VIP0 schedule, verified against the published rates
   2026-08-24:

   | Venue / role | Base | With BNB |
   |---|---|---|
   | USDⓈ-M perp maker | 2.0 bp | **1.8 bp** (10% off futures) |
   | USDⓈ-M perp taker | 5.0 bp | 4.5 bp (10% off futures) |
   | Spot maker/taker | 10.0 bp | 7.5 bp (25% off spot) |

   Those rows are commission only and carry no slippage allowance, unlike the
   house 8 bp which bundles 3 bp of slip, so never compare them to the house
   number without saying which side of that difference you are on.
   A cash-and-carry structure is four legs per round trip (spot in, perp in,
   spot out, perp out) and the spot leg dominates its friction, which is what
   killed I9 and I12 (RESEARCH-LOG §18, §23) and is the entire premise of the
   unrun I15 (`docs/PREREG-I15.md`).
   **Maker rows are an unvalidated upper bound**: this repo has no maker-fill
   or adverse-selection model anywhere, so every maker figure assumes 100%
   fill at quote with zero adverse selection.
   Report maker numbers as a disclosed sensitivity row, never as the primary
   basis for a registration decision.
   All of the above is machine-readable in `backtest/crypto_costs.py`, whose
   `fee_rows(kind)` returns the three mandatory rows (house / maker / taker)
   for a directional perp, a spot-perp pair, or a perp-perp pair.
   New crypto scripts should import it; the nine existing scripts keep their
   own local `8.0` constants deliberately, because repointing them would move
   numbers already published in `results/registry.db`.
6. Ports: alert-system 9000 (also the OAuth redirect target — fixed),
   buildup-scanner 8001, option-chain 8000.
