Build strategy I7: test whether the I2 SMC CHoCH long-only signal
(docs/STRATEGY-REGISTRY.md, best OOS t-stat in the repo, all-210
breadth-robust on NSE stock futures) transfers to crypto USDT-M perps.

Read first: docs/RESEARCH-LOG.md (esp. §13 crypto DEAD verdict + why),
docs/STRATEGY-REGISTRY.md (I2 spec), docs/DATA-INVENTORY.md.

Rules:

- Reuse the existing 1m crypto data store — do not re-fetch.
- Expand the crypto universe beyond the 4 symbols already harvested if more
  USDT-M perps are cheaply available, so results aren't 4-symbol noise.
- Port I2's CHoCH detection logic as-is first — no new indicators, no
  confluence filters, no parameter search. One clean transfer test.
- Step 1, before anything else: run a random-entry null control on the
  same signal timing/sizing. If real vs null P&L don't diverge net of
  costs, stop and report DEAD — do not iterate on a dead null result.
- Test long AND short (no NSE-style long-only assumption on a 24/7 market).
- IS/OOS split: mirror the 2022-24 / 2025-26 convention: never tune on OOS.
- Net of realistic crypto perp costs (funding + taker fee + slippage),
  not gross.
- Judge on net bps/trade, PF, t-stat, per-year robustness, AND capital
  growth at fixed risk — not win rate, not one metric alone.
- Update docs/RESEARCH-LOG.md and docs/STRATEGY-REGISTRY.md with the
  verdict (LIVE/WATCHLIST/DEAD) and the numbers that decided it, same
  format as I1-I5.

NOTE: Rules can be broken. Rules are meant to be broken.
