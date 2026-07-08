# trading — NSE F&O research & live-scanner monorepo

Personal algo-trading workbench: three live dashboards + a 4.5-year/210-stock
1-minute backtest lab, building in phases toward an automated pipeline
(backtest → paper → live).

| Component | Port | What |
|---|---|---|
| [`alert-system/`](alert-system/) | 9000 | 15m confluence alerts + cleaned Supertrend boards (Alice Blue a3) |
| [`buildup-scanner/`](buildup-scanner/) | 8001 | Stock-level F&O OI buildup table (NSE) |
| [`option-chain-dashboard/`](option-chain-dashboard/) | 8000 | Live option chain + OI analytics (NSE) |
| [`backtest/`](backtest/) | — | Own engine, research scripts, 1m data archive, results |
| [`indicators/`](indicators/) | — | TradingView Pine mirrors of the live logic |

**Start here:**
- [`docs/RESEARCH-LOG.md`](docs/RESEARCH-LOG.md) — every strategy tested + verdicts (read before any new idea)
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — how it all fits together
- [`docs/SETUP.md`](docs/SETUP.md) — run it on a fresh machine (one manual step: `config.json`)

Everything except credentials is in git — clone and continue anywhere.
Informational/research only, not trading advice.
