# PREREG-I24-b — multi-market 1-minute sweep (locked 2026-08-24, BEFORE any code ran)

Owner directive: try every strategy family across every market with 1m data; find
something materially better than the standing best (USDINR U0v, IS Sharpe ~1.14–1.30).
Letter scheme: this attempt is **I24-b** regardless of internal grid size; sub-ideas
keep b-suffixes. Never give up = iterate mechanisms until honest exhaustion.

## 1. Markets

- **M-CRYPTO (primary):** 52 Binance USDT-M perp symbols, `data/crypto_1m/`,
  2022-01-01..2026-08-18, 1m OHLCV. Resampled to 5-minute decision bars (~394k/symbol).
  I23 covered this market at DAILY bars only (RESEARCH-LOG §34: trend/regime dead);
  intraday horizons are untested. Costs: **16 bps RT taker** baseline (I23's
  convention), ×1.5 stress = 24 bps for all eligibility. Funding not modeled for
  intraday holds ≤ 1 day (declared approximation; most holds never cross a funding
  timestamp).
- **M-FX:** 10 pairs, `fx_1m`, 2015–2026, same 5m machinery, costs 1.2–2.5 pips RT
  as base PREREG-I24 §4.
- **M-NSE: EXCLUDED with citation.** Cash-equity intraday is the repo's most
  refuted arena (RESEARCH-LOG §§1–18, gap fades/opening range/VWAP-MAC/SMC/RSI
  families all dead at 8–11 bps RT); Hard-rules forbid re-running dead ends.

## 2. Families (all fixed-hold, vectorizable, no repainting; signals on closed 5m
bars, fill at NEXT bar, one position per symbol at a time)

- **A micro-TSMOM:** dir = sign(return over lookback L); hold H bars.
  L ∈ {3, 12, 48} bars (15m/1h/4h) × H ∈ {3, 12, 48} = 9 cells/market.
- **B micro-reversion:** z = L-bar return / rolling σ of that return; |z| ≥ 2
  fades; L ∈ {12, 48} × H ∈ {3, 12} = 4 cells/market.
- **C Donchian breakout:** close beyond prior-N-bar extreme ± 0.25·ATR(N);
  N ∈ {48, 192} × H ∈ {12, 48} = 4 cells/market.
- **E burst-continuation:** |z(L=12)| ≥ 2 CONTINUES (mirror of B); H ∈ {3, 12}
  = 2 cells/market.
- **D cross-sectional rotation (portfolio, crypto only):** rank 52 symbols by
  trailing L-bar return; long top-5 / short bottom-5, rebalance every R bars.
  L ∈ {12, 48, 288} × R ∈ {12, 48} = 6 portfolio cells.

Event-cell count: crypto 19 + fx 19; portfolio 6. **44 cells total.**

## 3. Gates (locked)

- Event cells (pooled across symbols): n_IS ≥ 2000, per-trade net-bps **t ≥ 2 at
  ×1.5 stress**, E3 yearly positivity 2022/23/24 (pooled bps), drop-top-symbol
  aggregate stays positive, side decomposition reported (both-sides rule).
- Portfolio cells: daily-slot Sharpe ≥ 1.0 (IS), every-year-positive, drop-top-5
  symbols positive, ×1.5 stress throughout.
- Selection: highest judge among eligible (t for events, Sharpe for D); ties →
  fewer params → larger n. THE winner spends THE single OOS read (2025-01-01+,
  never touched in sweeps) as variant I24-b. Fail ⇒ consumed; next mechanism gets
  a fresh locked amendment under I24-c.

## 4. Predictions (pre-registered)

- Most cells die at the 24 bps stress wall — expected, that is what 16 bps RT does
  to minutes-scale edges. Holds of 48 bars (4h) survive costs far better than 3.
- Best honest shots: crypto D-family short-horizon XS-momentum (documented in
  academic crypto lit at weekly horizon; untested intraday here) and A-family
  4h-lookback/4h-hold TSMOM on FX (bridges toward the known-daily TSMOM decay).
- Anything beating USDINR U0v's Sharpe 1.3 would be exceptional; the realistic
  success bar is ANY cell clearing its gates cleanly.
