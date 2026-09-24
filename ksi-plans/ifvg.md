# Inverse fair value gap

Detect a fair value gap that fails, meaning price closes a full bar body through it, and trade from the opposite side of the gap once that close happens.

## The setup

Start from the same 3-bar imbalance as `fvg.md`: bar 1's high below bar 3's low (bullish gap) or bar 1's low above bar 3's high (bearish gap).
An inversion happens when a later closed bar's body closes fully through the gap's far edge, the side opposite to where the gap was pointing.
That close is read as the gap failing to hold, and this plan trades in the new direction, the opposite of what the original gap implied.
No CHoCH precondition, no MTF point-of-interest tap, no higher-timeframe bias, just the gap and its failure.

## Rules

### Universe

Liquid-50 stock futures (`backtest/results/liquid_universe.json`), per the house validation convention.
IS selection can run on the full 210 for sample size, but the liquid-50 read is the one that counts.

### Entry

Three tunable numbers, nothing else:

| parameter | meaning |
|---|---|
| min gap size | minimum original gap width, in multiples of ATR14, before it counts as tradeable |
| max age | how many bars after formation the gap stays live before an inversion no longer counts |
| confirm depth | how far past the far edge the body must close, in ATR units, before the inversion triggers |

Entry fires on the close of the bar that satisfies `confirm depth`, using only closed bars, so nothing repaints.

### Exit

Target level and stop-loss, matching the owner's stated style, not a clock exit.

- Stop-loss: back inside the gap, beyond the near edge, plus a small ATR buffer, so a false inversion cuts the trade fast.
- Target: a fixed R multiple of the stop distance.
- Every position still gets force-flattened at 15:20 under the NSE square-off rule if neither leg has hit.

## Sizing

Fixed notional per trade, one futures lot or the house ₹1L convention, no volatility scaling for a first pass.

## Data needed

`backtest/data/1m/{SYM}.csv.gz`, resampled to the test timeframe, liquid-50 futures universe, 2022-01-03 onward, CA-adjusted per `docs/DATA-INVENTORY.md`, Muhurat date filtered.
Stock futures per `docs/VEHICLE-DECISION.md`, so the spot 1m series proxies futures price and carries the same basis-correction caveat documented there for I6.

## Prior art in this repo

This is the one ICT primitive in the repo with a genuinely positive prior, so the starting point is better than `fvg.md`'s, but it has never been tested the way this plan proposes.

RESEARCH-LOG §12 found the inversion-FVG trigger alone (`ab001`) carried standalone positive expectancy independent of any CHoCH structure: IS +4.11 bps at t 3.61, and a date-matched cross-sectional alpha check that held OOS at +4.72 bps, t 2.05.
RESEARCH-LOG §12b then used the same trigger as a confluence filter on top of I2's CHoCH signal and got the best OOS result in the repo, +53.1 bps at t 3.61 on liquid-50, all five years positive.
Both of those runs share three things this plan drops: they used the same 3-timeframe harness's fixed next-day-open clock exit, they ran long only, and §12's "standalone" arm still sat inside the MTF study's entry window and stop rule rather than running as its own strategy.

What's different this time: this plan tests the inversion as a fully standalone signal, no CHoCH filter, no MTF tap, both long and short, with a TP/SL/stop exit instead of the clock exit that carried §12 and §12b's P&L.
That last change is the real risk.
§15 already showed that converting a clock-exit strategy to target/stop exits removes the mechanism that earned its P&L, so a positive result here has to be earned fresh under the new exit, not assumed to carry over from §12b's numbers.

## What would kill it

Failing the same way §39, §40 and §41 killed the rest of the ICT sweep-fade family: strong in-sample, sign-flipping OOS by year, or a directional read that turns out to be index beta rather than coin- or stock-selection skill once measured cross-sectionally.
§41c's methodology lesson applies directly here and should be run before trusting any positive read: measure each trade against the equal-weight move of the liquid-50 universe over its own holding window, not just against zero.
Also fails if the TP/SL exit conversion kills the edge that §12/§12b only ever measured under a clock exit, if the liquid-50 OOS read doesn't clear the futures round-trip, or if either side or most years are negative.

## Cheapest first test

Reproduce §12's `ab001` diagnostic directly, no CHoCH, no MTF tap: gross forward return and a date-matched cross-sectional alpha check at a few holding horizons, IS-only, liquid-50, no cost model yet, long and short both reported separately.
If the standalone inversion doesn't show the same sign and rough magnitude §12 found buried inside its harness, the positive prior doesn't transfer to a clean standalone signal and this stops before an OOS read is spent.
