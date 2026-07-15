# Strategy Registry

Named candidates that survived research (see RESEARCH-LOG.md for the full
graveyard). IDs are stable handles for the paper/orchestrator phases.
None has earned capital yet.

| ID | name | vehicle | horizon | OOS net | OOS t | ₹50L sized (comp) | status |
|---|---|---|---|---|---|---|---|
| I1 | RSI-F4 dip-buy | stock futures | 1–8d swing | +50.5 bps/trade | 1.59 | +₹57.6L, CAGR 24.3%, DD 12.3% (2% risk) | NEAR-PASS, paper-log |
| I2 | SMC s25 CHoCH long | stock futures | overnight | +32.6 bps/trade | 3.34 | +₹1.43Cr, 35.7%/yr, DD 8.4% (2% risk) | paper-log (best OOS t in repo) |
| I3 | ITM expiry-day pm momentum | NIFTY ITM weekly options | intraday (expiry pm) | +₹550/lot/trade | 1.06 | +₹21.9L, CAGR 7.5%, DD 30.8% (2% risk) | WATCHLIST (weak) |

---

## I1 — RSI-F4 dip-buy (`F4_refined_alt`, RESEARCH-LOG §8)

- **Entry (daily):** RSI(3, Wilder) < 10 AND close > SMA200 AND VIX > SMA10(VIX);
  limit fill next day at prior close −0.5% (no touch → no trade; gap-through → open).
- **Exit:** target entry +0.75×ATR14 (touch) · stop −5% · time-stop 8 trading
  days at close · stop-first on same-day ambiguity.
- **Universe/vehicle:** liquid-50, futures-listing-gated; stock futures ₹1L
  notional, 3bp/side slip.
- **Numbers:** IS n=171 PF 2.20 +95.5bps t 4.25 · OOS n=71 PF 1.59 +50.5bps
  t 1.59 · pooled n=242 PF 2.01 +82.2bps t 4.46 · every year net>0, WR≥60%.
- **Fragility:** OOS t<2, n small; drop-top-3-symbols → +32bps t 0.98;
  5bp slip → +47.7bps t 1.51.
- **All-210 breadth (2026-07-15): does NOT generalize** — other-160 OOS
  +3.8bps t 0.15 (n=229, slip optimistic there); pooled all-210 OOS +14.9bps
  t 0.76. Entire OOS edge is liquid-50. `results/mr_rsi2_f4_all210.md`.
- **₹50L @ 2% risk/trade** (₹20L notional/trade, fixed 5% stop):
  non-compounding +₹39.8L (79.7%, CAGR 18.1%, maxDD −8.8%); compounding
  +₹57.6L (115.2%, CAGR 24.3%, maxDD −12.3%); 4×-gross cap skips only 2
  trades (≈ same P&L) but peak margin 110–192% of ₹50L — funding is the
  binding constraint. Worst trade −₹2.9L (ADANIENT gap).
  `results/mr_rsi2_f4_portfolio_50L_risk2.md`. (1% risk replay:
  `results/mr_rsi2_f4_portfolio_50L.md` — non-comp +₹19.9L, comp +₹23.9L,
  CAGR 11.7%.)
- **Files:** `backtest/mr_rsi2_final_bt.py` (+ v2/verify/portfolio scripts),
  `results/mr_rsi2_final_report.json`, `results/mr_rsi2_f4_portfolio_50L.md`,
  Pine `indicators/mr-rsi3-f4.pine`.

## I2 — SMC s25 CHoCH long (`s25_CHoCH_L_mkt_swing_rr1.5_o1_vr1.5_adx20`, RESEARCH-LOG §10)

- **Entry (15m, liquid-50):** CHoCH bullish break of size-25 structure
  (pivot confirmed 25 bars, no repaint) · break-bar volume ≥1.5× 20-bar SMA ·
  ADX(14) ≥ 20 · entry window 10:00–14:30 · market at next bar open.
- **Exit:** stop at opposite swing pivot · target 1.5R · else next day's open
  (overnight hold).
- **Numbers:** IS n=509 PF 1.81 +31.6bps t 4.34 · OOS n=234 PF 1.90 +32.6bps
  t 3.34 · all 5 years positive. Futures costs, 3bp/side slip.
- **Breadth (all-210 run, 2026-07-14):** n=3,551; OOS +22.9bps t 4.8 (n=1,115);
  every year positive on every subset — strongest breadth evidence in repo.
  Exits: 96% next-day-open time-exits; bracket nearly decorative.
- **₹50L @ 2% risk/trade** (notional = risk ÷ stop-dist, median stop 3.55%,
  caps 1× position / 4× gross): liquid-50 fixed-base +₹69.2L (138%);
  **compounding +₹1.43Cr (285%, 35.7%/yr, maxDD 8.4%, worst trade −2.7%)** —
  realistic OOS run-rate 22–29%/yr. All-210 compounding (+₹48.3Cr) is
  economically fictional (slippage/capacity). Fixed-slice alternatives and
  per-year tables in the chat log. Capital: ₹50L comfortable (lot size binds,
  not margin; risk-consistent minimum ~₹35–40L).
- **Files:** `backtest/smc_bt.py`, `backtest/smc_core.py`,
  `results/smc_phase{3,4}_liquid50_15m.json`; all-210 + ₹50L sizing session:
  `docs/chats/2026-07-14-smc-all210-50L-sizing.md`.

## I3 — ITM expiry-day pm momentum (RESEARCH-LOG §11b)

- **Entry (1m, NIFTY weekly options, expiry day only — Thu ≤2025-08, Tue
  ≥2025-09):** window 13:00–14:30 · buy ITM CE/PE with LTP 200–300 whose
  %-move from day open beats index %-move by ≥8pp (no own-move floor) ·
  CE precedence, one position, re-entry allowed.
- **Exit:** SL −25% premium · TP +75% · square-off 15:15.
- **Numbers (₹0.25/side slip, lot 75):** IS n=227 +₹276/lot PF 1.15 t 0.86 ·
  OOS n=93 +₹550/lot PF 1.32 t 1.06 · ALL n=320 +₹356/lot PF 1.20 t 1.30 ·
  survives ₹1/side slip (+₹243, PF 1.13). Years: 2022 −9.8k, 2023 −2.4k
  negative; other four strongly positive.
- **₹50L @ 2% risk/trade (~22 lots):** non-compounding +₹21.6L (+43.2%,
  CAGR 7.4%, maxDD −29.1%); compounding +₹21.9L (+43.7%, CAGR 7.5%,
  maxDD −30.8%). Compounding adds nothing (2022–23 DD shrinks size into the
  recovery). Slippage at 22 lots untested — upper bound.
- **Fragility:** t 1.3 < house bar; found via ~340-config search (plateau-
  robust, IS-selected/OOS-confirmed, but multiple-testing risk stays).
- **All-210: N/A** — single-index strategy (NIFTY weekly options only); a
  cross-index test (BANKNIFTY/FINNIFTY/SENSEX, data on disk) would be the
  breadth analogue, not run yet.
- **Files:** `backtest/itm_divergence.py` (logic), `itm_divergence_bt.py`
  (harness), `itm_divergence_sweep.py` (engine), `itm_div_capital.py` (sizing),
  `results/itm_div_expiry_results.md`, `results/itm_div_final_trades.csv`;
  ₹50L @ 2% risk tables: `results/itm_div_capital_50L.csv` (+`_trades.csv`).
