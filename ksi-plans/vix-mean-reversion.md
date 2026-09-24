# India VIX mean reversion

India VIX spikes above its own recent range and reverts, and the position
that harvests the reversion sits on NIFTY futures, not on VIX itself.

## The setup

India VIX rises sharply on shocks and decays back toward its trailing range
over days to a few weeks.
That reversion pattern is the signal.

The crux is the vehicle.
India VIX futures exist on paper but trade almost no volume on NSE, so a
position cannot actually be built in the index itself.
The only way to monetize a VIX view is to translate it into a NIFTY
position, long futures when VIX is extreme high, on the theory that the
spike and the index drawdown that usually accompanies it revert together.
This plan uses the futures leg only, and is honest that the signal captures
index direction correlated with a vol regime, not a pure vol trade.

## Rules

### Universe

NIFTY futures, front month, continuous roll.
Single instrument, no cross-sectional selection step.

### Entry

Compute India VIX's percentile rank against its own trailing lookback
window.
Enter long NIFTY futures on a closed daily bar where VIX prints at or above
the entry percentile, filled on the next bar's open.

### Exit

Target: exit when VIX closes back below its own trailing SMA20, read as the
spike having resolved.
Stop-loss: a fixed ATR multiple of NIFTY.
Trailing SL: once in profit past one ATR, trail the stop by the same
multiple.
No clock exit, a target-level and stop design end to end, matching the
owner's stated trading style.

### Sizing

One futures lot per signal, capped concurrency of one open position, since
VIX spikes cluster and are not independent within a short lookback.

Three tunable numbers:

```
1. lookback window for the VIX percentile rank (days)
2. entry percentile threshold
3. ATR multiple for the stop (trailing distance reuses the same multiple)
```

## Data needed

India VIX daily history already exists in this repo at
`data/idx/INDIAVIX_daily.csv.gz`, 1,238 rows, 2021-07-08 through 2026-07-08,
and `idx_1m/{SYM}.parquet` carries INDIAVIX at 1-minute resolution over the
same span.
DATA-INVENTORY.md flags date-shifted rows in the daily file, so derive daily
VIX bars from the 1m parquet instead of trusting the daily file as shipped.
There is no external data gap here, contrary to the assumption that VIX
history would need sourcing outside the repo.

## Prior art in this repo

VIX has never been tested as a standalone spike-and-revert trigger traded
through NIFTY futures, only as a conditioning filter elsewhere, with a mixed
record: RESEARCH-LOG §8 found INDIAVIX>SMA10 load-bearing and positive in
the RSI2 dip-buy family's winning config, §10's SMC family found the same
gate harmful out of sample, and §11b's ITM option work found VIX filters to
be noise.
Treat this as open, not dead, but approach it knowing VIX has cut both ways
here before.

A closely related idea is dead: §8's index overnight dip-conditioned test
found gross drift of 6 to 8bps against an ~11bps futures round trip, zero
net-positive arms.
This plan must prove it is not that dead idea with a VIX filter bolted on.

## What would kill it

The futures leg carries index beta by construction, so the first check is
whether the signal beats simply holding NIFTY futures long over the same
calendar windows, not a random-entry null.
If plain buy-and-hold matches it, there is no edge, only market beta timed
by VIX.
It also dies if gross drift does not clear the futures round trip, the same
failure mode that killed the plain dip-buy test in §8.

## Cheapest first test

Derive clean VIX daily bars from `idx_1m`, compute the percentile rank, and
backtest single-instrument NIFTY futures long entries against the ATR stop
and SMA20 exit, IS 2022-24, net of futures costs at 3bp slip.
Compare against buy-and-hold NIFTY futures over the same signal dates before
touching anything else.
One script, a few hours of work, no new data infrastructure.
