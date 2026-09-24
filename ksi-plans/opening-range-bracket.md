# Opening range bracket

Trade the first N minutes of the NSE session as a range, then bracket the breakout with a buy stop above the high and a sell stop below the low, and let the fill cancel the other side.

## The setup

The opening range is the high and low of the first N minutes from 09:15.
Once the range closes, place two resting stop orders, one buy stop a tick above the range high and one sell stop a tick below the range low.
Whichever one fills first is the entry.
The other order cancels immediately (an OCO bracket, not two live positions).
This is a pure breakout, no confluence filter, no indicator gate.

## Rules

### Universe

Liquid-50 stock futures (`backtest/results/liquid_universe.json`), per the house validation convention.
IS selection can run on the full 210 to get sample size, but the number that matters is the liquid-50 read.

### Entry

Three tunable numbers, nothing else:

| parameter | meaning |
|---|---|
| N | opening range length in minutes (candidates: 15, 30, 60) |
| buffer | ticks or bps beyond the range high/low before the stop triggers, to cut false breaks |
| max entries/day/symbol | 1, since the OCO structure already retires both sides on first fill |

Entry fires only on the stop-order fill, which by construction happens after the opening range's closed bars.
No bar is used before it closes.

### Exit

Target level and stop-loss, not a clock exit, matching the owner's stated style.

- Stop-loss: the opposite side of the range (the buy stop's SL is the range low, the sell stop's SL is the range high). This is also the bracket's own OCO leg before fill, then becomes the post-fill stop.
- Target: a fixed multiple of the range width (candidates: 1x, 1.5x, 2x range).
- Every position still gets force-flattened at 15:20 under the NSE square-off rule, regardless of TP/SL status.

Expected exit mix: for a breakout that hasn't hit TP or SL by 15:20, the clock exit will still take a meaningful share of trades, plausibly 20-40%, because a range-width target several times the entry buffer will often not resolve inside one session.
This needs to be measured, not assumed, but it should be reported alongside TP and SL counts the same way §15 reports them for I1-I6, since the owner's exit-mix requirement applies here too.

### Sizing

Fixed notional per trade, same house convention as prior Ix work (₹1L notional or one futures lot, matching whichever the test script defaults to), no scaling by range width or volatility for a first pass.

## Data needed

`backtest/data/1m/{SYM}.csv.gz`, the spot 1-minute archive, 210 F&O symbols, 2022-01-03 onward, IST naive timestamps.
Not corporate-action-adjusted as stored, apply `ca_factors.csv` at the loader level per `docs/DATA-INVENTORY.md`.
Filter the 2024-11-01 Muhurat glitch date.
This strategy trades stock futures per `docs/VEHICLE-DECISION.md`, so the spot 1m series is a proxy for futures prices, carrying the same basis-correction caveat documented there for I6.

## Prior art in this repo

ORB is not written up in `docs/RESEARCH-LOG.md`, which is why the earlier grep came up empty, but it has been backtested.
`backtest/orb_bt.py` (committed in 0808ed2) is a faithful NSE port of `indicators/orb-vwap-rsi.pine`: ORB window 09:15-09:30, session VWAP with daily reset, retest of the ORB edge required before entry, one signal per direction per day, RSI(14) bias filter plus RSI(9) entry filter, SL at the opposite ORB edge, TP at entry plus or minus risk times R, fills at the next bar open.
Five runs exist in `backtest/results/`: a liquid-50 report at 5m and at 15m, a BANKNIFTY 15m run, and a two-stock (RELIANCE, HDFCBANK) 15m run, each with four TP multiples plus an EOD-hold variant, both sides.
Every cell in every file is net-negative.
The liquid-50 5m run, the closest match to this plan's universe and convention, ranges from long tp1 at -11.90 bps/trade (t -19.68, n 27,565) to the least-bad cell, short tp2, at -6.21 bps/trade (t -9.47, n 29,636).
Gross edge sits within about 5 bps of zero in every cell (range -4.80 to +0.88 bps gross), so costs are not what kills this, the signal itself is flat to slightly negative before costs, and costs then push every cell decisively negative.
The 15m liquid-50 run, BANKNIFTY, and the RELIANCE/HDFCBANK run all show the same pattern: near-zero gross, net-negative everywhere, t-stats from -3.4 to -18.
The `orb_bt.py` docstring cites RESEARCH-LOG cross-cutting lessons #1 and #5 directly: intraday has no edge in any family tested here, measured rather than assumed.
This plan's bracket differs from that port in three ways: no RSI bias or entry filter, no retest requirement before the stop order goes live, and immediate stop-order entry on the first touch rather than a confirmed retest-and-go.
Those are real mechanism differences, but the existing runs show gross edge near zero under every filter combination tried, including the looser ones (no VWAP filter on BANKNIFTY), so there is no evidence that removing filters designed to raise trade quality would turn a flat signal into a positive one.
The honest read is that the existing results do not formally kill this exact variant, since the plain bracket has never itself been run, but they are a strong headwind against it, and the cheapest first test below should be treated as a quick kill-check, not a promising lead.

## What would kill it

RESEARCH-LOG cross-cutting lesson #1: any gross edge under about 10 bps is noise once 8-11 bps of Indian intraday round-trip cost is applied, and lesson #5 records that this repo's signal families have no edge at intraday horizon, only overnight does.
Both lessons already apply here before a single new bar is loaded, and the ORB+VWAP+RSI results above are exactly that pattern playing out on a close cousin of this design: flat gross, decisively negative net.
The single honest number beyond that: an intraday round trip costs 8-11 bps plus slippage, call it 10-13 bps all-in on the liquid-50 at 3bp+ slip.
A stop-order breakout entry pays extra slippage over a market-on-close entry because it fills into momentum, so treat the real cost as closer to the top of that range or above it.
The range must clear that cost on average across all fills, winners and losers combined, before the stop-loss and target legs even get evaluated.
If gross edge per trade doesn't clear roughly 12-15 bps after slippage, the range-scalp structure cannot pay regardless of win rate.
Also fails if: the every-year-positive gate fails on either side, the liquid-50 read doesn't hold at 3bp+ slip, or a beta-neutral read (per §41's methodology lesson) shows the edge is direction-blind index beta rather than a real breakout signal.

## Cheapest first test

IS-only (2022-24), full 210 universe, N=15 minutes, no buffer, target = 1x range width, on stock futures cost model.
Report gross edge/trade before applying the stop-loss/target legs, purely to see whether the raw breakout clears the ~12-15 bps hurdle above.
If gross doesn't clear it, stop, this design is dead before an OOS read is spent.
