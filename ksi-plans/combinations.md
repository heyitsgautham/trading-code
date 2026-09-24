# Combining the six single-strategy plans

Most of what follows is a filter bolted onto a trigger.
RESEARCH-LOG cross-cutting lesson 29 says filters raise bps per trade and do not raise t, three times over on this repo's data (I4, I5, I17 in §14B and §28b).
A filter buys edge with sample size, it does not add information.
Assume that wall applies to every entry below unless the pairing changes the market exposure itself, not just which trades pass a gate.

§41's lesson is separate and applies just as hard.
A random-entry null controls for entry timing, not for market exposure.
Any pairing that produces a directional book, long or short NIFTY futures or stock futures, has to be measured against the equal-weight universe move (or buy-and-hold NIFTY for the VIX book) before a positive read means anything.

Three of the six singles are weak going in: fvg.md is close to a refuted dead end, pead.md runs on a self-referential surprise proxy with a predecessor rejected at the IS gate, and opening-range-bracket.md's own prior art (`orb_vwap_rsi`) is net-negative on gross edge in every cell tested, -4.80 to +0.88 bps before costs, across liquid50 5m/15m and two single-name reads.
That last number means ORB as a trigger inherits a signal with no gross edge, and no filter downstream can rescue a trigger that carries no information.
ORB as context, the range as a level rather than the entry, is a different claim and survives that result.
No combination below stacks two of the three weak singles as trigger plus trigger.

## 1. VIX-gated VWAP fade

Trigger plus regime switch.
Joins vwap-mean-reversion.md (trigger) with vix-mean-reversion.md (regime switch).

Rule: only take the VWAP k-sigma fade when India VIX sits below its own SMA20, the calm-regime state where a stretch is more likely to be noise than the start of a real move.
When VIX is above its SMA20, skip the fade entirely rather than flip its side.
Exit stays the VWAP-touch target and sigma stop from vwap-mean-reversion.md unchanged.

Why it could beat both parents: VIX level is a genuine regime variable, not another cut on the same intraday price series the VWAP signal is already built from, so this is closer to a real conditioning variable than a same-information filter.

Why it probably will not: this is still a filter on trade count, and lesson 29 says filters raise bps per trade and stall t by cutting n, exactly the mechanism that killed I6's delivery veto and I17's arm A.
The VWAP fade also has no established standalone edge yet to filter in the first place.

## 2. IFVG side-switched by VIX regime

Trigger plus regime switch.
Joins ifvg.md (trigger) with vix-mean-reversion.md (regime switch).

Rule: take the inversion-FVG trigger long-only when VIX is below its trailing SMA20, and short-only when VIX is above it, instead of trading both sides unconditionally.
Entry, stop, and target stay exactly as specified in ifvg.md.
VIX supplies the side, not a go/no-go gate, so sample size does not shrink the way a pure filter would.

Why it could beat both parents: ifvg.md is the one ICT primitive in the repo with a genuine positive prior (§12's `ab001`, IS +4.11 bps at t 3.61, OOS +4.72 bps at t 2.05), and a side switch does not cut trade count the way a filter does, so this sidesteps lesson 29's specific failure mode.

Why it probably will not: §10's SMC family already found a VIX gate harmful out of sample, so the sign of this conditioning variable has cut both ways in this repo before.
It also inherits ifvg.md's own open risk, that §12/§12b's positive numbers were earned under a clock exit, and converting to TP/SL per §15 may remove the mechanism that produced them in the first place.

## 3. VWAP fade inside the opening range's context

Signal plus exit overlay, using the range as a level rather than a trigger.
Joins vwap-mean-reversion.md (signal) with opening-range-bracket.md's range (context, not the trigger it was scored on).

Rule: take the VWAP k-sigma fade as usual, but only when the entry price sits outside the day's opening range, so the fade is betting on a return toward both VWAP and the range it broke from.
The range high/low doubles as an extra reference for the stop distance sanity check, not as a second entry signal.
Exit is still VWAP-touch target and sigma stop, unchanged from the single.

Why it could beat both parents: this uses the range purely as a level, the survives-the-result use the coordinator flagged, not as the trigger that scored gross-negative in the `orb_vwap_rsi` port (-4.80 to +0.88 bps gross across five result files).

Why it probably will not: it is still a filter on which VWAP-fade trades to take, one more cut that lesson 29 predicts raises bps and stalls t, and the VWAP fade itself has no established edge yet for the range to filter.

## 4. PEAD with an intraday trigger inside the drift window

Trigger plus filter, in the sense that the intraday signal decides entry timing within an event PEAD already selected.
Joins pead.md (event selector) with ifvg.md (intraday trigger).

Rule: on the surprise-ranked top/bottom decile names from pead.md, do not enter at the next bar's open unconditionally.
Wait for an inversion-FVG print in the direction of the surprise, long side for top-decile names, short side for bottom-decile, within the first N bars of the drift window, and enter on that trigger instead of the open.
If no inversion fires within the window, fall back to the plain next-open entry so the event is not simply dropped.

Why it could beat both parents: this could improve fill price and give the trade a real stop level (the gap's near edge) instead of pead.md's disaster-stop-only design, without touching the surprise ranking that is PEAD's actual selection mechanism.

Why it probably will not: pead.md's predecessor I20-b already failed at the IS gate on the plain entry (best arm +40.9 bps at t 1.49, below t>=2), and this is one more filter on an already-thin sample of ranked announcement days, exactly the n-cutting mechanism lesson 29 warns against.
It also does not touch pead.md's real open problem, the surprise measure is a self-referential proxy with no consensus data behind it.

## 5. Opening range as context for an IFVG inversion

Trigger plus filter, range as context.
Joins ifvg.md (trigger) with opening-range-bracket.md's range (context).

Rule: take the inversion-FVG trigger only when the gap and its inversion sit outside the day's opening range, treating the range as the day's baseline rather than as the entry signal.
An inversion that happens inside the range is skipped.
Entry, exit, and stop stay exactly as specified in ifvg.md.

Why it could beat both parents: same logic as #3, the range supplies a level of context rather than the trigger that scored gross-negative in `orb_vwap_rsi`, so it does not inherit that signal's zero-gross-edge problem the way an ORB-as-trigger design would.

Why it probably will not: this is a straightforward filter on ifvg.md's own trade count, and lesson 29's pattern (I4, I5, I17) says a filter like this raises bps per trade while stalling t as n falls, the same failure mode already hit three times in this repo on unrelated signal families.

## What not to combine

- FVG fill plus opening range bracket as trigger plus trigger: stacks two refuted retracement-shaped ideas, fvg.md refuted three times (§10, §39b, §12's `ab110`) and ORB scored gross-negative in every `orb_vwap_rsi` cell. Neither parent has edge to combine.
- PEAD plus opening range bracket as trigger plus trigger: same problem, ORB's own prior art shows no gross edge to trigger from, and PEAD's edge is a multi-day drift with no reason to route through an intraday breakout level.
- FVG fill plus IFVG as two independent signals sharing a book: they are opposite reads of the same 3-bar gap, one betting the gap holds, the other betting it fails. Running both is not diversification, it is betting on both sides of the same coin with two different cost tolls.
- VIX mean reversion plus PEAD as two independent signals sharing a book: both trade NIFTY-correlated directional exposure through different vehicles (index futures vs. single-stock futures), so a shared book mostly doubles beta exposure rather than diversifying signal sources, and §41's lesson says that exposure has to be measured out before either is trusted alone.

## Ranking

| rank | combination | role | biggest open question |
|---|---|---|---|
| 1 | IFVG side-switched by VIX regime | trigger plus regime switch | does §12's clock-exit edge survive the TP/SL conversion per §15, independent of the VIX side switch |
| 2 | IFVG plus opening range context | trigger plus filter (range as level) | does filtering to outside-range inversions raise t or just bps, per lesson 29 |
| 3 | PEAD with intraday trigger inside drift window | trigger plus filter | can the surprise proxy clear the IS gate I20-b already failed, before the intraday trigger even matters |
| 4 | VWAP fade inside opening range context | signal plus exit overlay (range as level) | vwap-mean-reversion.md has no standalone edge established yet for the range to condition |
| 5 | VIX-gated VWAP fade | trigger plus regime switch | same missing standalone VWAP edge, plus VIX gating cut both ways in §8 and §10 |

Rank 1 goes first because ifvg.md is the only single of the six with a real positive prior in this repo (§12's `ab001`), a side switch does not cut sample size the way a filter does, and its main open risk (the exit-conversion question) is the same risk the standalone ifvg.md plan already has to answer on its own, so this combination adds a regime read without adding a new way to fail.
