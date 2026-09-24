# Fair value gap fill

Detect a classic 3-bar imbalance (fair value gap) and enter when price returns to fill it, trading from the gap back in the direction the gap implies.

## The setup

A fair value gap forms on 3 consecutive closed bars when bar 1's high sits below bar 3's low (bullish gap) or bar 1's low sits above bar 3's high (bearish gap).
The gap is the untraded price range between bar 1's extreme and bar 3's extreme.
Once price trades back into that range on a later closed bar, this plan enters in the direction the gap was pointing, treating the gap as support (bullish) or resistance (bearish).
No structural precondition, no CHoCH, no liquidity sweep, no higher-timeframe bias.
Just the gap and the return to it.

## Rules

### Universe

Liquid-50 stock futures (`backtest/results/liquid_universe.json`), per the house validation convention.
IS selection can run on the full 210 for sample size, but the liquid-50 read is the one that counts.

### Entry

Three tunable numbers, nothing else:

| parameter | meaning |
|---|---|
| min gap size | minimum gap width, in multiples of ATR14, before it counts as tradeable |
| max age | how many bars after formation the gap stays live before it's considered stale and dropped |
| fill depth | how far into the gap price must trade before the entry triggers, from the near edge (0%) to full fill (100%) |

Entry fires on the close of the bar that first trades into the gap by at least `fill depth`, using only closed bars, so nothing repaints.

### Exit

Target level and stop-loss, matching the owner's stated style, not a clock exit.

- Stop-loss: beyond the gap's far edge, the side away from the fill direction, plus a small ATR buffer.
- Target: a fixed R multiple of the stop distance.
- Every position still gets force-flattened at 15:20 under the NSE square-off rule if neither leg has hit.

The gap's two edges give this design a real stop and a real target level, so unlike the repo's clock-exit winners this one can plausibly run mostly on TP/SL.
That still needs to be measured and reported, because §15 found every SMC-family bracket "decorative" against a clock exit that ended up carrying the P&L, and this design should not be assumed innocent of that failure mode until the exit mix is counted.

### Sizing

Fixed notional per trade, one futures lot or the house ₹1L convention, no volatility scaling for a first pass.

## Data needed

`backtest/data/1m/{SYM}.csv.gz`, resampled to the test timeframe, liquid-50 futures universe, 2022-01-03 onward, CA-adjusted per `docs/DATA-INVENTORY.md`, Muhurat date filtered.
Stock futures per `docs/VEHICLE-DECISION.md`, so the spot 1m series proxies futures price and carries the same basis-correction caveat documented there for I6.

## Prior art in this repo

This is close to a known dead end, and the honest read says so plainly.
"Return to the gap, then enter" as an entry style has been refuted three separate times in three separate signal contexts:

- RESEARCH-LOG §10 (SMC CHoCH family): every retracement entry style tested, including FVG and order-block edges, scored worse than taking the next open. The break that doesn't pull back is the good one.
- RESEARCH-LOG §39b (ICT sweep fade): waiting for the displacement FVG and entering on a limit at its proximal edge turned a strongly positive market-entry signal negative (FX fwd15 +0.108 bps market entry vs −0.081 bps limit-at-gap-edge). The FVG-fill step is edge-destroying, not a neutral filter.
- RESEARCH-LOG §12 (`ab110`, MTF POI tap with no trigger, which is a plain retest/pullback entry): −2.79 bps, independently reproducing §10 in a different harness.

What's different this time: none of those three tests ran the gap as a fully standalone signal.
Each conditioned the gap-fill entry on something else first, a CHoCH break, a liquidity sweep, or an MTF POI tap, so the gap itself was never isolated and never tested short as well as long on the house convention.
That is a real gap in the record, but it is a thin one against three independent refutations of the same mechanical idea.
Treat this as one cheap, final check that closes the standalone case, not as a promising new angle.

## What would kill it

Reproducing the same result as §10 and §39b: gross edge from the fill is flat or negative, and a matched market-entry control (skip the wait, enter on gap formation) beats it, which would mean the gap fill is once again removing edge rather than adding it.
Also fails if the liquid-50 OOS read doesn't clear the futures round-trip (roughly 10-13 bps at 3bp+ slip), if either side or any year is broadly negative, or if the direction is index beta rather than a real level effect once checked cross-sectionally per §41c's methodology lesson.

## Cheapest first test

Before building the full entry/exit engine, run the diagnostic §39b already used: gross forward return from the gap-fill bar at a few holding horizons (5/15/60 bars), IS-only, liquid-50, no cost model yet, compared against a matched market-entry-on-formation control with the same horizons.
If the fill entry doesn't beat the no-wait control on this cheap read, stop there.
That is exactly the comparison that killed the idea twice already, and it costs one forward-return table, not an OOS read.
