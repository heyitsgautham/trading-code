# Backtest Engine Application — Build Plan

Status: **BUILD IN PROGRESS** (started 2026-07-11). Owner: Gautham. Drafted
2026-07-08.

- Phase 1 ✅ 2026-07-11 — engine package (`backtest/engine/`), `bt` CLI, HTML
  report card, SQLite registry. **Parity gate PASSED**: 10 ported configs
  reproduce `summary_baseline_15m.json`, `st_overnight_summary.json`,
  `overnight_summary.json` exactly (evidence: `results/parity_gate_phase1.txt`).
- Phase 2 ✅ 2026-07-11 — CA adjust + Muhurat filter + parquet cache + data
  stamping (`tests/test_data_layer.py` green; NESTLEIND −90% fake trade gone:
  −8,979bps → +241.6bps on the real move).
- Phase 3 ✅ 2026-07-11 — options P&L on real dhan premiums (`engine/options.py`)
  + walk-forward (`bt wf`). Verifies: refuted CE-momentum strategy on real
  prints → PF 0.999/t≈0/OOS −₹172/trade (iv_calibration2 direction confirmed);
  walk-forward on ST flip-to-flip reproduces the IS/OOS gap (train +16.5bps →
  forward-test +10.3, stitched OOS 2025+ +5.9bps vs st_study's 15.6→7.1).
- Phase 4 ✅ 2026-07-11 — web UI on :9100 (`bt web`): config editor → run →
  live log → report browser → registry table + 2-run compare. Full loop
  verified in the browser (incl. dedup refusal path).

## Goal

Turn the existing `backtest/` scripts into a single-user backtest application
with the workflow quality of commercial platforms (AlgoTest/Streak/QuantConnect)
while keeping the things they can't offer: backtest–live parity via shared
`indicators.py`, full Indian cost stack, liquid-50 slippage validation, and our
own validated data archive.

## Non-goals (explicit, to prevent scope creep)

- No multi-user / cloud / auth — single trader, single machine.
- No generic strategy DSL or drag-and-drop builder — strategies are config
  files + small Python signal functions.
- No tick-level order-book simulation — 1m bars with slippage model is the
  resolution of our data and our systems (15m signals).
- No live execution bridge — that is the paper→live phase decision, out of
  scope here.

## Current state (what already exists)

| Asset | Location | Notes |
|---|---|---|
| Engine core | `backtest/backtest.py` | loaders, resample, cost model, trade loop |
| Indicator parity | `alert-system/indicators.py` | imported by engine; guarantees live == backtest signals |
| Research scripts | `backtest/*.py` (~15 scripts) | one-off studies; logic to be absorbed, not rewritten |
| 1m spot archive | `backtest/data/1m/` + `1m_ext2021/` | 210 syms, 2021-07→2026-07, 83M+ rows, validated |
| EOD F&O archive | `backtest/data/bhav_full/` | every trading day 2022→2026, options+futures, OI |
| Options 1m archive | `backtest/data/dhan_options_1m/` | 5 indices (WEEK/MONTH/±NEXT, ATM±10) + 210 stocks (MONTH, ATM±3), IV+OI+spot, validated |
| Index/VIX 1m | `backtest/data/idx_1m/`, `idx/` | NIFTY/BANKNIFTY/FINNIFTY/INDIAVIX, 2021-07→2026-07 |
| CA factors | `backtest/data/ca_factors.csv` | 81 events, 0 unresolved |
| NIFTY options 1m (3rd party) | `backtest/data/nifty_options_1m/` | HF dataset, cross-check only, grey license |
| Harvest/validation scripts | `backtest/scripts/` | resumable; portable paths; token in `~/.dhan_token.txt` |
| **Data schemas + conventions** | **`docs/DATA-INVENTORY.md`** | **required reading before any loader code** |
| Results | `backtest/results/` | flat files; to become a registry |
| Prior findings | `docs/RESEARCH-LOG.md` | refuted ideas — engine must make these queryable |

## Build-session bootstrap (for a fresh session)

Read, in order: `CLAUDE.md` (house rules) → this plan → `docs/DATA-INVENTORY.md`
(schemas; esp. rolling-series + CA sections) → `backtest/backtest.py` +
`alert-system/indicators.py` (code to refactor around) → `docs/RESEARCH-LOG.md`
(what's already refuted — port 2-3 of these as parity tests, don't "improve"
them). Data is on this machine only (bulk archives are gitignored — see
inventory §portability). Start at Phase 1; verify gate = ported configs
reproduce old scripts' numbers exactly.

## Prerequisites (data collection — the current workstream)

Build starts when ALL of these are done:

- [x] Dhan index options harvest complete + validated vs `bhav_full`
      (2026-07-08: 168 series, 100% matched, close diff median 2.13%, OI 1.011)
- [x] Dhan stock options harvest complete (210 syms, ATM±3, monthly) + validated
      (2026-07-10: 2,940 series, 97.7% matched; unmatched = CA-adjusted strike
      grid on split symbols + untraded strikes absent from that day's bhav.
      NOTE: Dhan history is CA-ADJUSTED — pre-split strikes/premiums in
      post-split units; consistent with adjusted spot, multiply by ca_factor
      to compare vs raw NSE)
- [x] Corporate-action adjustment table built (`ca_factors.csv`, 81 events,
      0 unresolved) — loader application still pending (Phase 2)
- [x] `fut_oi` rebuilt 2022→2026 from `bhav_full` (100% exact on overlap)
- [x] 2024-11-01 Muhurat glitch documented (`DATA-INVENTORY.md` §1) — the
      actual filter is Phase-2 loader work, not a data-collection blocker
- [x] Data inventory doc written: **`docs/DATA-INVENTORY.md`** — schemas,
      rolling-series semantics, CA conventions, provenance, known holes,
      refresh playbook. **Read it before writing any loader.**

**Status 2026-07-10: ALL PREREQUISITES MET — build may start.**

## Architecture

```
┌─────────────────────────────────────────────────────┐
│ Web UI (FastAPI + single HTML page, localhost:9100)  │  Phase 4
│  run launcher · equity curves · run comparison       │
├─────────────────────────────────────────────────────┤
│ Runner & Registry                                    │  Phase 1
│  strategy config (YAML) → engine → report + SQLite   │
├─────────────────────────────────────────────────────┤
│ Engine core (existing backtest.py, refactored)       │  Phase 1-2
│  loaders · CA adjustment · resample · signal API ·   │
│  fill/cost model · portfolio loop · options P&L      │
├─────────────────────────────────────────────────────┤
│ Data layer (already built)                           │  done
│  1m spot · dhan_options_1m · bhav_full · fut_oi      │
└─────────────────────────────────────────────────────┘
```

### Strategy interface

A strategy = one YAML + one signal function:

```yaml
# strategies/orb_avwap.yaml
name: orb_avwap_v1
universe: liquid50          # or all210, or explicit list
timeframe: 15               # minutes
side: long                  # long-only is a house rule
signal: signals/orb_avwap.py::entries   # returns entry events on CLOSED bars
exit: {type: eod}           # or {type: sl_tp, sl_pct: 3, tp_pct: 6} or {type: flip}
costs: {route: futures}     # or intraday_equity / delivery — sets bps stack
slippage_bp: 3
window: {is: [2022-01, 2024-12], oos: [2025-01, 2026-07]}
```

Signal functions receive resampled OHLCV (+ optional options chain accessor)
and return entry events. They import from `alert-system/indicators.py` —
parity invariant unchanged. No signal may look at bar `t` before `t` closes.

### Report card (auto-generated per run)

Every run emits one self-contained HTML + one JSON:

- Headline: net-bps/trade, PF, trade count, max DD, turnover, exposure
- **Per-year table** (the regime-robustness view — house rule: argue
  per-year, not aggregate)
- IS vs OOS side-by-side; OOS numbers rendered in a different color, always
- t-stat of mean trade return; bootstrap CI on PF
- Equity curve (net), per-symbol contribution top/bottom 10
- Config hash + data-version stamp (which archives, which CA table)

### Results registry (SQLite)

`backtest/results/registry.db` — one row per run: timestamp, config hash,
full config JSON, headline metrics, report path.

- Same config hash → engine refuses to re-run, points at prior result
  ("already tested" — RESEARCH-LOG automation).
- CLI: `bt runs list`, `bt runs compare <id> <id>`, `bt runs search vwap`.

### Options P&L module (Phase 3)

- Entry/exit premiums from `dhan_options_1m` (real traded prices, IV, OI)
- Fallback chain: dhan → bhav_full close (EOD strategies) → refuse
  (never silently synthesize; `iv_calibration` synthetics allowed only with
  explicit `allow_synthetic: true` flag in config)
- Costs: options bps stack (STT on sell, exchange charges per premium)
- Strike selection helpers: ATM±n at signal time from spot; contract from
  rolling series (expiryCode-1 semantics documented in data inventory)

### Walk-forward harness (Phase 3)

- Rolling windows: tune on N months, test on next M, roll forward
- Grid runner with per-window winner selection; guards: max parameter count
  warning, min-trades-per-window floor
- Output: stitched OOS-only equity curve — the only curve that matters

## Phases

### Phase 1 — Runner, report card, registry (build first)
Refactor `backtest.py` into `engine/` package (loaders / signals / fills /
costs / portfolio). YAML runner. HTML report card. SQLite registry with
config-hash dedup. Port 2-3 existing studies (supertrend 15m, overnight) as
the first configs to prove parity with old results.
**Verify:** ported configs reproduce the old scripts' numbers exactly.

### Phase 2 — Data-layer hardening
CA-adjustment in loader (from prerequisite table). Muhurat filter. Data
version stamping. Loader-level caching (parquet convert of 1m gz — 10×
faster loads; keep gz as source of truth).
**Verify:** validation suite green; NESTLEIND overnight backtest no longer
shows -90% fake trade.

### Phase 3 — Options P&L + walk-forward
As specced above.
**Verify:** option-leg backtest of an existing refuted strategy matches the
iv_calibration2 study direction; walk-forward on supertrend reproduces
known IS/OOS gap.

### Phase 4 — Web UI
FastAPI on :9100 (pattern copied from alert-system server). Run launcher
(pick YAML, edit params, run), live log tail, report browser, 2-run
comparison view. No build tooling — one HTML file, vanilla JS, same as the
existing dashboards.
**Verify:** full loop — edit config in browser → run → report renders →
registry row appears.

### Effort estimate

| Phase | Estimate |
|---|---|
| 1 | 2-3 days |
| 2 | 1-2 days |
| 3 | 3-4 days |
| 4 | 1-2 days |

Sequential, each phase ships usable value; stop after any phase and the tool
is still better than today.

## House rules the engine enforces mechanically

1. All results net of costs — engine has no "gross" output mode.
2. IS/OOS windows in config; tuning scripts physically cannot read OOS
   (loader raises if a grid-search run requests OOS data).
3. Signals on closed candles only — signal API receives bars up to t-1.
4. Long-only default; shorts require explicit `allow_short: true` + warning.
5. Liquid-50 + ≥3bp slip is the promotion gate: report card stamps
   "VALIDATED" only on liquid-50 runs.
6. Registry dedup — no re-running dead ends (RESEARCH-LOG rule, automated).

## Open questions — DECIDED at build time (2026-07-11)

- Parquet-convert the 1m archive or keep gz + cache? **Benchmarked: parquet
  22× faster (1.10s → 0.05s/symbol read). Adopted loader-level cache
  `data/cache_1m/` [not in git], gz stays source of truth, cache invalidated
  on gz mtime.**
- Registry: ingest historical `results/*.json` retroactively? **No — one-off
  heterogeneous formats already indexed by RESEARCH-LOG. Registry starts
  fresh; the 10 Phase-1 parity runs re-encode the three key studies anyway.**
- Per-symbol dynamic slippage vs flat 3bp? **Flat, per-config `slippage_bp`
  (sweepable). A volume-derived model has nothing to validate against until
  the paper phase produces real fills — revisit then.**
- Report card per-regime table (NIFTY 200EMA)? **Skipped — per-year table
  already carries the regime-robustness argument; a NIFTY-state join adds an
  idx-data dependency to every report. Add later if paper phase wants it.**
