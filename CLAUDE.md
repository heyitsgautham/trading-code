# CLAUDE.md — read this first

Personal NSE F&O trading research monorepo. Owner: Gautham — an informed
retail algo trader building toward an automated buy/sell pipeline in explicit
phases: **backtest → fine-tune → paper trade → live** (currently: paper/monitor
phase; no strategy has earned capital yet).

## Required reading (in `docs/`)

- **`docs/RESEARCH-LOG.md` — MANDATORY before proposing or backtesting any
  strategy idea.** 4.5 years × 210 stocks of 1m data has already been ground
  through; most obvious ideas (and several user-suggested filters) are tested
  and REFUTED there with numbers. Never re-run a dead end.
- `docs/ARCHITECTURE.md` — what each directory/script is, how systems connect,
  cross-cutting invariants.
- `docs/SETUP.md` — new-machine bootstrap (secrets, runs, data refresh).
- `docs/DATA-INVENTORY.md` — data schemas/conventions (rolling-series
  semantics, CA adjustment). MANDATORY before touching any data loader.
- `docs/BACKTEST-ENGINE-PLAN.md` — engine build plan; prerequisites met
  2026-07-10, has a build-session bootstrap section.

## Map (details in ARCHITECTURE.md)

- `alert-system/` :9000 — live 15m scanner (4-cond confluence + cleaned
  Supertrend boards), Alice Blue a3 open-api. Protocol notes:
  `alert-system/ALICEBLUE_API.md`.
- `backtest/` — own engine (imports alert-system `indicators.py` for
  backtest–live parity) + all research scripts + 1m archive (committed, ~950MB)
  + results.
- `buildup-scanner/` :8001, `option-chain-dashboard/` :8000 — NSE OI dashboards.
- `indicators/` — Pine mirrors; `tsm_s3_supertrend_labels.pine` must stay in
  sync with `supertrend_flips()` in alert-system/indicators.py.

## Hard rules (violating these has cost real time/money)

1. **Never commit `config.json`, `session.json`, or any credential.** Repo is
   private but secrets stay out of git regardless.
2. **All backtests net of Indian costs** (intraday 8–11bps RT; delivery +20bps
   STT; futures = only viable route for thin edges). Gross numbers are noise.
3. **Holdout convention: IS 2022–24, OOS 2025–26.** Never tune on OOS. The
   2022–24 midcap bull makes IS-only results worthless (see swing trap).
4. **Validate winners on the liquid-50 universe with ≥3bp slip**
   (`backtest/results/liquid_universe.json`) — full-210 results inflate edges
   via untradeable illiquid names.
5. **Both sides in scope.** Test long AND short. (Historically every short-side
   variant lost OOS — 4-cond SELL, PE options, short ST flips — so treat short
   edges skeptically and hold them to the same OOS + liquid-50 bar; but shorts
   are no longer excluded a priori.)
6. **Nothing repaints**: signals on closed candles only, live and backtest.
7. **Don't delete/rewrite the flywheel files** (`signals_history.jsonl`,
   `buildup-scanner/history/`) — irreplaceable captured data; commit them
   regularly from the capture machine.
8. Kill stale `server.py` processes before restarting (orphans serve old code
   on :9000).

## Working with the user

- **Phase-scoped questions only**: ask what changes the CURRENT phase's work;
  defer later-phase decisions (e.g. capital sizing = live phase) and say so.
- He knows the retail algo landscape (AlgoTest etc.) — verify alignment,
  don't over-explain basics. Win-rate is the wrong metric; argue in
  net-bps/trade, PF, per-year robustness, t-stats.
- Current standing decisions: own backtester (AlgoTest rejected), three live
  systems stay separate (trigger / OI-confirm / veto) until a future
  orchestrator, execution autonomy decided after paper results.
