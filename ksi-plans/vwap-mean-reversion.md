# VWAP mean reversion

Fade an intraday stretch away from the session VWAP, entering when price is some multiple of intraday sigma past VWAP and targeting a return to VWAP.

## The setup

Session VWAP resets at 09:15 each day and is computed only from bars already closed, volume-weighted price to date.
Intraday sigma is a rolling standard deviation of price (or of price minus VWAP) computed the same way, closed bars only.
When the close-to-VWAP distance exceeds k sigma, sell if price is above VWAP or buy if price is below VWAP, betting on reversion back toward the VWAP line.
This is a fade, the opposite bet to the opening range plan.

## Rules

### Universe

Liquid-50 stock futures (`backtest/results/liquid_universe.json`), per the house validation convention.
IS selection can run on the full 210 for sample size, liquid-50 is the number that decides anything.

### Entry

Three tunable numbers, nothing else:

| parameter | meaning |
|---|---|
| k | sigma multiple that triggers the fade (candidates: 1.5, 2, 2.5) |
| sigma window | lookback in minutes for the rolling stdev (candidates: 30, 60, session-to-date) |
| entry window | time-of-day band the strategy is allowed to fire in, e.g. 09:30-14:30, to keep clear of the open and the 15:20 square-off |

Entry fires on the close of the bar that first crosses the k-sigma band, using only that bar's closed value and the VWAP/sigma computed from bars up to and including it.
No repaint, no intrabar trigger.

### Exit

Target level and stop-loss, not a clock exit, matching the owner's stated style.

- Target: VWAP itself. Close the trade when price closes back at or through the current session VWAP.
- Stop-loss: a further k' sigma beyond entry (k' > k), or a fixed bps stop, whichever the sweep prefers. Counts as one of the three tunables if used in place of the sigma window.
- Every position still gets force-flattened at 15:20 under the NSE square-off rule.

Expected exit mix: mean-reversion setups that work tend to resolve fast, so if the VWAP-touch target is real, TP should dominate and the clock should take a small share, plausibly under 15%.
If the clock ends up taking a large share instead, that is itself a sign the stretch doesn't actually revert within the session, which would undercut the whole premise and should be reported explicitly, the same way §15 reports exit mix for I1-I6.

### Sizing

Fixed notional per trade, house convention (₹1L notional or one futures lot), no vol-scaling for a first pass.

## Data needed

`backtest/data/1m/{SYM}.csv.gz`, the spot 1-minute archive, 210 F&O symbols, 2022-01-03 onward, IST naive timestamps, volume column needed for VWAP.
Not corporate-action-adjusted as stored, apply `ca_factors.csv` at the loader level.
Filter the 2024-11-01 Muhurat glitch date.
Trades stock futures per `docs/VEHICLE-DECISION.md`, spot 1m is a proxy for futures prices with the basis-correction caveat documented there.

## Prior art in this repo

`docs/RESEARCH-LOG.md` has no dedicated VWAP mean-reversion study, but VWAP has been tested twice, both times as a component of another strategy rather than as a standalone reversion signal.
§5c (line ~176) found that a close-above-VWAP confirmation gate on the existing 4-condition live board was anti-predictive, a high-volume push above VWAP at a flip was often the blow-off top, and the summary table (§lesson 6, line ~3600) lists VWAP+volume among the filters that hurt when they select the obvious trend.
Separately, `backtest/orb_bt.py` uses session VWAP as a directional filter inside its ORB+VWAP+RSI port (see `opening-range-bracket.md`'s prior-art section for those numbers), and that VWAP-gated design is net-negative in every liquid-50 and BANKNIFTY cell tested, gross edge flat to slightly negative.
Neither prior use is a reversion fade, so neither directly refutes this idea, but both are a signal that VWAP-relative price action in this repo has so far favored fading strength over confirming it, or has added nothing at all, which is at least consistent with fading rather than confirming.
`backtest/orb_bt.py:53` already has a working `session_vwap` implementation, daily reset, typical-price times volume cumulated per session and divided by cumulative volume, and this plan should reuse that function directly rather than reimplementing VWAP from scratch.
Nothing in the repo tests VWAP as a standalone reversion signal with a sigma-band trigger.
Trailing stops are refuted twice (§8b, §11), so this plan uses a fixed VWAP target and a fixed sigma stop instead of a trail.

## What would kill it

RESEARCH-LOG cross-cutting lesson #1: any gross edge under about 10 bps is noise once 8-11 bps of Indian intraday round-trip cost is applied, and lesson #5 records that this repo's signal families have no edge at intraday horizon, only overnight does.
This plan is intraday by construction, since the target is same-session VWAP, so both lessons apply directly and set a low prior before any bar is loaded.
The closest measured analog, `orb_bt.py`'s VWAP-gated ORB port, is flat to slightly negative gross across every universe and timeframe tried (see `opening-range-bracket.md`), which does not test reversion but does show that VWAP-relative signals in this repo have not produced gross edge on their own so far.
A pairs-style mean reversion strategy also already failed here (I20-k market-neutral pairs reversion, anti-predictive, STRATEGY-REGISTRY ID-convention block), a caution flag for reversion ideas generally, though not the same mechanism.
Fails if the every-year-positive gate fails on either side, if the liquid-50 read at 3bp+ slip doesn't hold, or if a beta-neutral read shows the P&L is index beta rather than genuine reversion, per the §41 methodology lesson that a directional book must be checked beta-neutral before anything else.
Also fails if raising k to control for false triggers pushes trade count too low to get a usable t-stat, which is the usual failure mode of sigma-band mean reversion.

## Cheapest first test

IS-only (2022-24), full 210 universe, k=2, sigma window = session-to-date, entry window 09:30-14:30, target = VWAP touch, stop = 3 sigma.
Report the TP/SL/clock exit mix first, before anything else, since a strategy whose exits are already clock-dominated in this cheap pass contradicts its own premise and should stop there.
If TP dominates and net-of-cost edge is positive IS, proceed to the liquid-50 sweep across k and window before spending an OOS read.
