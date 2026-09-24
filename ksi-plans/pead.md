# Post-earnings announcement drift

Buy the stocks with the strongest positive earnings surprise, short the
strongest negative ones, and hold both legs for a multi-day drift window on
stock futures.

## The setup

PEAD is the observation that stock prices keep drifting in the direction of
an earnings surprise for days to weeks after the announcement, instead of
adjusting instantly.
The trade is cross-sectional: rank the F&O universe by surprise magnitude at
each results announcement, go long the top decile, short the bottom decile,
hold for a fixed window.

This plan needs an honest surprise measure, actual results against a
consensus estimate, and this repo does not have consensus data.
The data section below names that gap directly and what stands in for it.

## Rules

### Universe

F&O-listed, futures-tradeable names only, gated by `fut_oi.csv` first listing
per the RESEARCH-LOG §8 lesson on ungated futures backtests counting
unexecutable pre-listing trades.
Validate on the liquid-50 universe at 3bp slip per house convention.

### Entry

Trigger only on a confirmed NSE corporate announcement filing timestamp, the
same `attchmntText` results-detection already built for I20-b.
Enter at the next bar's open after the filing during market hours, or at the
next session's open if the filing lands after close.
No figure enters the ranking that was not in the actual filing at that
timestamp, and nothing looks past the filing to a later revision.
Rank the day's announcements by earnings surprise and take the top and
bottom decile.

### Exit

Fixed holding period, a clock exit by design, because drift plays out over
days, not off a single stop or target level.
State this conflict plainly: the owner trades target-level, stop-loss, and
trailing-SL exits, and this strategy's entire P&L mechanism is a
time-in-market drift, not a level.
Expected exit mix if run as designed: 100% clock exits at the fixed holding
day, with one disaster stop-loss added as a risk backstop, not as the source
of P&L.

### Sizing

Equal notional per leg, one futures lot per name, capped total concurrency
so the book stays roughly dollar-neutral between the long and short deciles.

Three tunable numbers:

```
1. surprise decile cut (top/bottom N%)
2. holding period in trading days
3. disaster stop-loss width (ATR multiple or % move)
```

## Data needed

The NSE corporate announcements archive already exists in this repo, about
750k events 2022-01 through 2026-07, harvested by
`scripts/backfill_announcements.py`, and gives real filing timestamps.
It does not carry analyst consensus estimates, and there is no clean free
bulk source for NSE consensus estimates.
The honest fallback is a self-referential surprise measure with no external
estimate needed: actual EPS or PAT YoY growth from the filed result, minus
the stock's own trailing four-quarter average growth rate, computed entirely
from the announcements already on disk.
That proxy is untested and may just reproduce the result below.

## Prior art in this repo

I20-b, results-drift PEAD-lite, was rejected at the IS gate.
3,256 unique results events, best arm +40.9bps at t 1.49, below the house
t>=2 bar, and every other arm turned sharply negative on drop-top-10, -32 to
-175bps, so the one cell that looked survivable was not robust to its own
biggest movers.
I20-c, an announcement-pop fade on the same event set, also died at the IS
gate.

I20-b fired on every matched announcement uniformly, with no surprise
weighting, so it tested whether drift exists after results, not whether it
exists conditional on surprise magnitude.
The honest answer to what changed: not much.
This plan swaps in a surprise filter I20-b never tried, but has no real
consensus data to build it from, only the self-referential proxy above,
which has not been tested against I20-b's dead result.

## What would kill it

Failing the IS gate the same way I20-b and I20-c already did.
A cross-sectional edge that turns out to be market beta rather than
selection skill, per RESEARCH-LOG §41's central lesson that a directional or
long/short book must be measured against the equal-weight universe move over
its own holding window, not just against a random-entry null, before any
other check matters.
A drift edge too small to clear the multi-day cost toll: this trades stock
futures, not cash delivery, at roughly 10.35bps round trip per
VEHICLE-DECISION.md's 2026 STT schedule, against 27.36bps on cash delivery,
so use the futures route from the start.
Even at the cheaper futures toll, I20-b's own numbers show the plain version
of this idea does not clear costs once the biggest movers are removed.

## Cheapest first test

Rerun the I20-b harness unchanged, but rank and filter by the
self-referential surprise proxy instead of firing on every matched
announcement, and add the beta-neutral measurement from §41 before spending
any OOS read.
If the surprise-filtered version cannot beat the equal-weight universe move
over the same holding windows IS, stop there, the proxy adds nothing over
I20-b's dead result.
