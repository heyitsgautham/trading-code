# CLAUDE.md — read this first

Personal NSE F&O trading research monorepo. Owner: Gautham — an informed
retail algo trader building toward an automated buy/sell pipeline in explicit
phases: **backtest → fine-tune → paper trade → live** (currently: paper/monitor
phase; no strategy has earned capital yet).

## Code navigation

- This repo is indexed by **CodeGraph** (`.codegraph/` at root). Use
  `codegraph explore "<symbol or question>"` (or the `codegraph_explore`
  MCP tool) BEFORE grep/find or reading files to locate and understand code —
  it returns verbatim line-numbered source plus call paths in one shot.

## Required reading (in `docs/`)

- **`docs/RESEARCH-LOG.md` — MANDATORY before proposing or backtesting any
  strategy idea.** 4.5 years × 210 stocks of 1m data has already been ground
  through; most obvious ideas (and several user-suggested filters) are tested
  and REFUTED there with numbers. Never re-run a dead end.
- `docs/STRATEGY-REGISTRY.md` — the **`Ix`** namespace (I1, I2, ...): every
  registered strategy, its vehicle, and its honest numbers. "Ix strats" = this
  set. IDs are allocated there and nowhere else; read its ID-convention section
  before naming, renumbering, or registering anything.
- `docs/VEHICLE-DECISION.md` — **which instrument the Ix strategies trade, and
  why.** Stock futures, settled 2026-08-20 with numbers. Also carries the basis
  correction to I6 and the ₹50L lot-size sizing. Read before proposing a
  strategy on cash equity, options, or any new vehicle.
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
  - results.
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
- **Exit style (stated 2026-08-20): he trades target-level / stop-loss /
  trailing-SL, NOT clock exits.** Every strategy proposal must report its exit mix
  (TP / SL / time) up front, because the repo's winners contradict this style: the
  whole SMC family (I2/I4/I5/I6) takes 94–96% next-day-open time exits with TP and
  SL legs that cancel, so ~100% of their P&L comes from the clock (RESEARCH-LOG
  §15). Trailing stops have been refuted twice (§8b chandelier trails, §11 options
  step-trails). Converting a time-exit strategy to TL/SL/trailing-SL removes its
  P&L mechanism — treat any such variant as a NEW strategy needing full IS-only
  selection plus one OOS read, never as a re-parameterisation.

  
