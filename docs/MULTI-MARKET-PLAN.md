# Multi-Market Expansion — Plan (not started)

Status: **PLANNING ONLY — no code or doc changes made yet.**
Drafted 2026-08-12. Owner: Gautham.

Trigger: the repo already holds data for four markets (NSE F&O, NSE cash,
crypto perps, BSE index options) but the engine, cost model, holdout
convention, and every doc/prompt are hardcoded to NSE F&O only. This plan
scopes what it takes to make the backtest side genuinely multi-market, and
what to do to the docs so research stays queryable per-market and comparable
across markets.

## Goal

One engine that can price, cost, and hold-out-split a strategy correctly
regardless of which market it trades, without silently borrowing another
market's assumptions (NSE session hours, NSE cost formula, NSE regime dates).
NSE F&O stays the reference implementation — proven, parity-tested, nothing
about it should change numerically.

## Non-goals (explicit, to prevent scope creep)

- **Not building live/paper execution for new markets.** `alert-system`,
  `buildup-scanner`, `option-chain-dashboard` are NSE-broker-specific
  (Alice Blue a3, NSE scraping). A crypto or forex live pipeline is separate
  new infra against a different broker/exchange API — its own future plan,
  not part of this one. This plan is backtest-architecture only.
- **Not sourcing forex data as part of this plan.** No forex data exists in
  the repo today (confirmed — zero references anywhere). Which pairs, which
  vendor, what a "tick" even means for cost purposes are open questions that
  need a separate scoping conversation before any forex code gets written.
  Forex is included below as a phase placeholder, not a committed workstream.
- **Not inventing a currency/FX layer speculatively.** Real cross-market ₹
  P&L comparison needs true USDINR (and eventually other pairs) conversion.
  Build that only when a second non-INR market (crypto) actually needs its
  numbers compared to NSE in the same currency — see Decisions Needed below.
- **Not forking `docs/RESEARCH-LOG.md` / `docs/STRATEGY-REGISTRY.md` into
  per-market files.** Reasoning is in the Docs Plan section — this is a
  direct pushback on the "separate research md per market" idea in the
  original ask.

## Current state — what the code actually does today

Verified via CodeGraph against `backtest/engine/` and the one existing
crypto script, not assumed from the docs:

| Component | File | NSE-only assumption baked in |
|---|---|---|
| `universe()` | `engine/data.py:110` | Resolves `all210`/`liquidN` from `data/1m/*.csv.gz` only. 36 call sites across the repo depend on this returning NSE symbols. |
| `load_1m()` / `_load_raw()` | `engine/data.py:61-92` | `DATA_DIR` hardcoded to `data/1m`. CA-adjust and Muhurat-glitch filtering are NSE-specific corrections; meaningless (and silently wrong if misapplied) on crypto or forex. |
| `resample()` | `engine/data.py:95` | `session_filter` option assumes NSE's 09:15-15:25 window. 24/7 and 24/5 markets need `session_filter=False`, which already required the crypto script to bypass the shared loader entirely rather than parametrize it. |
| `ROUTES` / `route()` | `engine/costs.py:70-82` | 5 cost routes, all Indian (brokerage, STT, stamp duty, GST). `route()` raises `ValueError` on anything else — by design ("no gross-only mode exists"), so a non-Indian trade cannot cost itself through this module at all today. |
| `oos_lockout` / IS-OOS convention | `engine/data.py:122`, CLAUDE.md rule 3 | 2022-24/2025-26 split is a *content* decision from the NSE midcap-bull regime study (`DATA-INVENTORY.md` §10), not a mechanical default. Reusing it for crypto or forex would repeat the exact "tuned on the wrong regime" trap the rule exists to prevent. |
| `ict_capital.py` capital sizer | `backtest/ict_capital.py:26` | Hardcodes `route("futures")` (NSE) as `FUT`, ₹ `CAPITAL`, INR risk sizing. |
| `crypto_ic_capital.py` | `backtest/crypto_ic_capital.py` | Already had to work around the above: reuses `ict_capital.run()` unmodified but must remember to pass `cost_mode="scale"` on every call, or it silently defaults toward the Indian futures cost function. Comment-only safeguard today, not enforced — see Risks. USDT is treated as "1 USDT ≈ 1 INR", explicitly *not* real FX (own docstring says so). |
| `news_alert.py:129` `build_system_prompt()` | `news-alerts/news_alert.py` | Literally `"You are a news classifier for an Indian retail NSE F&O trader"`, universe injected from `liquid_universe.json` (NSE-only). |
| Registry / report / webui | `engine/registry.py`, `report.py`, `webui.py` | No `market` dimension in the SQLite dedup key or the VALIDATED-stamp rule (liquid-50 ≥3bp is an NSE liquidity concept — crypto has 4 symbols, no tiering). |

Data readiness by market (what already exists in `backtest/data/`, from
`docs/DATA-INVENTORY.md`):

| Market | Data | Engine support today |
|---|---|---|
| NSE F&O (stock fut/opt) | Full — 1m spot, options 1m (Dhan), bhav_full, fut_oi | Full — reference implementation, I1-I5 registered |
| NSE cash equity | `sec_bhavdata` (delivery%, all series), 1m spot | Partial — cost routes (`intraday_equity`, `delivery_btst`) exist but only used by legacy `backtest.py`, not the engine/registry |
| Crypto perps (51 USDⓈ-M symbols, Binance) | `crypto_1m/` + `crypto_funding/`, 2022-01→2026-08 (40 with full history; see DATA-INVENTORY §14) | None — one standalone script (`crypto_ic_bt.py`) proves the shape works, explicitly bypasses the engine (`"Do NOT use engine.data.load_1m, which is hardcoded to the NSE store"` — its own docstring) |
| BSE index options (SENSEX) | `dhan_options_1m/SENSEX/`, 2023-05→2026-07 | None — data harvested as part of the NIFTY/BANKNIFTY pull, zero loader/strategy/doc references it since |
| Forex | None | None — not in scope until sourced |

## Decisions needed from you

Proceeding under the stated assumption in each row unless you say otherwise;
none of these block starting Phase A.

| Question | Assumption I'm proceeding under |
|---|---|
| Real USDINR conversion for cross-market ₹ comparison, or is normalized bps/trade + t-stat comparison sufficient for now? | Normalized comparison only (bps/trade, t-stat, CAGR-at-equal-risk) — skip building an FX layer until a strategy actually needs real fiat conversion |
| Rollout order after the engine refactor — crypto next (data ready, one script already proves it) or something else? | Crypto next, since it is the only market with data + a working reference script and zero engine support |
| Is forex a near-term priority or aspirational? | Aspirational — flagged as blocked-on-sourcing, not scheduled |
| Any interest in NSE cash equity as its own registered strategy line (separate from F&O), given the data is already sitting mostly-unused? | Worth a cheap Phase C slot since the cost routes already exist |

## Phase A — Engine market abstraction (the core refactor)

Everything downstream depends on this. Ponytail take: a dict-based market
registry, not a class hierarchy — one new small module, not a framework.

- **New `engine/markets.py`**: one `MARKETS` dict, one entry per market,
  each specifying:
  - `data_dir` (`data/1m`, `data/crypto_1m`, future `data/forex_1m`)
  - `universe_fn` (NSE keeps `all210`/`liquidN`; crypto is just its fixed
    4-symbol list — do not force NSE's liquidity-tiering concept onto a
    market that doesn't have it)
  - `session` (`nse_intraday` = CA-adjust + Muhurat filter + 09:15-15:25;
    `24_7` = none; `24_5` = forex, once it exists)
  - `cost_routes` (which entries in `costs.ROUTES` this market is allowed
    to use — makes the crypto capital-sizer's `cost_mode="scale"` workaround
    an enforced property of the market, not a caller's memory)
  - `currency` (`INR`, `USDT`, ...) — a tag for now, not a live FX layer
    (see Decisions Needed)
- **`engine/data.py`**: `load_1m(sym, market="nse")` and
  `universe(spec, market="nse")` dispatch through the registry instead of
  hardcoding `DATA_DIR`. Default arg keeps all 36 existing call sites
  working untouched.
- **`engine/costs.py`**: add `binance_perp_taker` (5bp/side flat, USDT,
  no floor — confirmed exact via `crypto_ic_capital.py`'s own reasoning for
  why `cost_mode="scale"` is correct there). Leave the module open to more
  routes per market; do not pre-build routes for markets with no data yet.
- **Strategy YAML schema**: add optional `market:` field, default `nse`.
  Every existing strategy file keeps working with zero edits.
- **`registry.py`**: dedup key gains `market` so an NSE run and a crypto run
  sharing a strategy name never collide or falsely dedup.
- **`report.py`**: VALIDATED-stamp rule becomes per-market (NSE keeps
  liquid-50 ≥3bp; crypto's equivalent — probably "all 4 symbols, no
  tiering" — gets defined when Phase B needs it, not speculatively now).
- **Parity gate**: this phase must reproduce every one of I1-I5's registered
  numbers exactly, same discipline as the original engine build
  (`results/parity_gate_phase1.txt` precedent). A market-dispatch refactor
  touching 36+ call sites is exactly the kind of change that silently breaks
  something if untested.

## Phase B — Crypto as market #2 (the proof case)

- Point `crypto_ic_bt.py`'s logic at the new `engine.data.load_1m(sym,
  market="crypto")` / `universe("all", market="crypto")` instead of its
  private `load_crypto_1m`. If the refactor is right, this is a deletion,
  not a rewrite.
- Register `binance_perp_taker` as the required cost route for
  `market="crypto"` strategies — makes the current comment-only warning in
  `crypto_ic_capital.py` structurally impossible to get wrong.
- Run crypto's own regime/holdout study (mirror `DATA-INVENTORY.md` §10's
  method: SMA-position + slope regime classification) on `crypto_1m/` before
  picking an IS/OOS split. Do not reuse 2022-24/2025-26 — that split is
  meaningful *because* of NSE's specific bull/bear history, not a generic
  default.
- This is also the phase where the docs restructuring (below) actually gets
  written, using crypto as the second real data point rather than
  speculating about a market that isn't wired up yet.

## Phase C — NSE cash equity as market #3

Cheapest slot on the list: data (`sec_bhavdata`) and cost routes
(`intraday_equity`, `delivery_btst`) already exist, just underused since
only the legacy `backtest.py` touches them. Wire into the same registry
entry pattern as crypto; no new data acquisition needed.

## Phase D — BSE index options (SENSEX)

Data already harvested (part of the `dhan_options_1m` index pull, see
`DATA-INVENTORY.md` §3). Nearest thing to free: same options pipeline as
NIFTY/BANKNIFTY, different exchange segment tag (`BSE_FNO` vs `NSE_FNO`,
already present in the harvest script). No new engine capability needed
beyond the Phase A market registry recognizing a second options venue.

## Phase E — Forex (blocked)

Do not start until: pairs list, data vendor, and a spread/pip-based cost
model are chosen. This is a scoping conversation, not an engineering task,
and should happen as its own session when you're ready to prioritize it.

## Phase F — Anything beyond these four (backlog)

US equities or other markets are not implied by any data currently in the
repo. Only take this on if/when you decide to prioritize it — no
speculative groundwork now.

## Docs plan

- **`CLAUDE.md`**: reframe the opening line from "NSE F&O trading research
  monorepo" to a multi-market framing with NSE F&O as the flagship/most
  mature system. Of the 8 hard rules, tag which are universal (1 secrets,
  6 no-repaint, 7 flywheel, 8 stale servers) vs NSE-specific (2 Indian
  costs, 3 IS/OOS dates, 4 liquid-50, 5 long/short) and add each new
  market's equivalents as that market actually gets built — not before.
- **`docs/ARCHITECTURE.md`**: new short section describing the market
  registry (once Phase A exists); directory map gains per-market data
  namespaces as they're populated.
- **`docs/DATA-INVENTORY.md`**: add a short "coverage by market" summary
  table near the top (same shape as the table two sections up in this
  plan) so market coverage is visible without reading all 300+ lines. Rest
  of the file stays as-is — it is already organized as one numbered entry
  per data source, which scales fine across markets.
- **`docs/RESEARCH-LOG.md` — recommend keeping ONE file, not forking per
  market.** Add a `[NSE]`/`[CRYPTO]`/`[FOREX]` tag to each numbered
  section's heading (§13's crypto IC study retroactively gets `[CRYPTO]`),
  and a market column on the TL;DR verdict table at the top. Reasoning:
  the log's entire job is "don't re-run a dead end," and cross-market
  pattern-matching (a filter that failed on NSE is a reason for suspicion
  on crypto too, even before running it) is exactly the kind of signal
  that disappears if research forks into separate files nobody reads
  cross-market. If the file becomes genuinely hard to navigate as markets
  multiply, revisit and split then — not preemptively.
- **New `docs/CROSS-MARKET-COMPARISON.md`** (this is the "one unified
  research to compare profits" piece from the ask): a normalized table —
  every surviving/registered strategy across every market, bps/trade,
  t-stat, CAGR-at-equal-risk-%, so NSE vs crypto vs (eventually) forex
  edges are visible side by side without unit-converting in your head.
  Additive to the research log, not a replacement.
- **`docs/STRATEGY-REGISTRY.md`**: same treatment as the research log — one
  file, add a `market` column to the top table (I1-I5 become explicitly
  `NSE`), no fork.
- **`news-alerts/news_alert.py` `build_system_prompt()`**: needs a `market`
  parameter; prompt text and universe injection are both Indian-only today.
  Deliberately sequenced late (Phase B+) — crypto's actual news-relevant
  signal (on-chain flow, exchange announcements) is a different problem
  from NSE filings, not a drop-in universe swap, so this needs its own
  small design pass when it's actually needed rather than guessed at now.

## Risks / gotchas

- **Parity risk**: Phase A touches the two most-called functions in the
  engine (`universe`: 36 callers, `load_1m`: 49 callers across the legacy
  + engine paths). Ship it behind the same parity-gate discipline as the
  original engine build, or a silent NSE regression is very plausible.
- **Cost-route contamination is a real bug class, not hypothetical**: the
  crypto capital sizer already had to dodge accidentally inheriting the
  NSE futures cost formula, via a caller-remembered flag
  (`cost_mode="scale"`). Phase A's `market.cost_routes` allowlist exists
  specifically to make this structural instead of a documentation comment.
- **Regime/holdout dates are content, not code**: each market needs its own
  regime study before its own IS/OOS split gets set (see Phase B). Resist
  the shortcut of reusing NSE's 2022-24/2025-26 anywhere else.
- **Live trading is not a byproduct of this plan.** Multi-market backtest
  capability does not imply multi-market live execution — that is new
  broker/exchange integration work per venue, scoped separately.

## Sequencing summary

```
Phase A (engine refactor, parity-gated)
   -> Phase B (crypto wired up + docs restructured using it as proof)
       -> Phase C (NSE cash equity, cheap)
       -> Phase D (BSE index options, near-free)
   -> Phase E (forex — blocked on a sourcing decision, own session)
   -> Phase F (anything else — backlog, no groundwork until prioritized)
```
