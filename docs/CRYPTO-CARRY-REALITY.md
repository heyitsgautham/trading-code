# Crypto carry reality check: the cost/constraint/return stack I9 and I12 did not model

Date of this research: 2026-09-21.
Scope: what a Binance delta-neutral long-spot / short-perp (or perp/quarterly)
carry book actually costs and earns once fees, margin rules, collateral
yield, funding mechanics, and Indian tax law are counted.
I9 and I12 (`docs/RESEARCH-LOG.md` sections 18 and 23) found a real,
delta-neutral, OOS-positive funding edge that failed on capital efficiency:
unlevered CAGR ceiling ~2.0-2.5%/yr, below cash.
This document establishes the true stack so the backtest can re-test with
correct parameters, not to re-litigate the signal itself.

All external numbers below carry a source URL and the date the search or
fetch returned that number.
Binance changes fee schedules and promotions often, so treat anything not
pulled from `binance.com/en/fee/*` or `developers.binance.com` as
representative, not exact.

---

## 1. Fees, per leg, 2026

### 1a. Spot

| Tier | Maker/taker | With BNB (25% off) |
|---|---|---|
| VIP0 | 0.100% / 0.100% | 0.075% / 0.075% |
| VIP1 (30d volume >= $1,000,000 OR >=5 BNB held) | 0.090% / 0.100% | 0.0675% / 0.075% |

Source: Binance fee schedule page, fetched 2026-09-21.
https://www.binance.com/en/fee/schedule

Zero-fee or reduced-fee spot promotions exist and rotate.
Binance has run recurring zero-fee campaigns on FDUSD pairs, USDC pairs
(for VIP2-9 and spot liquidity providers), BFUSD pairs, and newly-listed
pairs like RLUSD.
These are promotional, tier-gated (several require VIP2+), and have expired
and been renewed multiple times through 2026.
Do not build a backtest assumption on a promo rate without checking the live
announcement page for the specific pair and date; treat 0.075% BNB-discounted
VIP0 as the reliable spot floor, and log a promo rate only as a disclosed
upside case.
Source: Binance Square/announcement search results, 2026-09-21.
https://www.binance.com/en/square/post/01-15-2026-vip-fdusd-35107442260138
https://www.binance.com/en/support/announcement/detail/91640281ce2541e18c5e6d80aa68c28e

### 1b. USDS-M perpetual futures

| Tier | Maker/taker | With BNB (10% off) |
|---|---|---|
| VIP0 | 0.020% / 0.050% | 0.018% / 0.045% |

This matches the repo's existing `backtest/crypto_costs.py` constants
(PERP_MAKER=2.0bp, PERP_TAKER=5.0bp, 10% BNB discount), confirmed again here.
Source: search aggregation of Binance futures fee guides, 2026-09-21;
official page https://www.binance.com/en/fee/futureFee did not render a
public rate table without login, so the VIP0 figures are corroborated from
secondary sources, not a first-party table read directly.
Treat this row as reliable (matches repo's already-verified 2026-08-24
constants) but re-verify by logging into a real account before sizing capital
on it.

### 1c. USDS-M quarterly / delivery futures

Same commission schedule as perpetuals: VIP0 maker 0.020%, taker 0.050%,
same BNB discount structure.
**Settlement at expiry charges the same rate as a taker close, roughly
0.015% per the delivery/settlement FAQ** (one secondary source states
0.015% flat regardless of VIP tier, which does not fully square with the
"same as taker fee" language in Binance's own FAQ; the two claims may refer
to different historical fee versions).
The important structural fact, confirmed by Binance's own FAQ: **if you hold
to delivery, you are NOT charged an extra round-trip taker fee on top of a
close.**
Settlement IS the close, charged once, at approximately the taker rate.
So holding a quarterly to expiry removes one full active-close leg versus
manually closing early and does not add a separate "delivery fee" stacked on
top of a normal exit.
Source: Binance quarterly futures delivery/settlement FAQ, fetched
2026-09-21.
https://www.binance.com/en/support/faq/delivery-and-settlement-of-quarterly-futures-a3401595e1734084959c61491bc0dbe3

### 1d. COIN-M futures

VIP0 maker 0.020%, taker 0.050%, same as USDS-M.
**The BNB fee discount does NOT apply to COIN-M contracts.**
This matters if a corrected strategy uses COIN-M instead of USDS-M for any
reason (e.g. avoiding stablecoin de-peg exposure in the margin currency):
COIN-M loses the 10% BNB discount lever entirely.
Source: search aggregation, 2026-09-21.
https://www.binance.com/en/fee/deliveryFee

### 1e. Round-trip cost table, bps of GROSS notional

Using `pair_round_trip(leg_a, leg_b) = leg_a + leg_b` (repo's existing
convention: 4 legs over 2x gross notional nets to a+b), and
`directional_round_trip = 2x` for a single-instrument round trip.

| Structure | Taker | Taker + BNB | Maker (unvalidated fill) | Maker + BNB (unvalidated fill) |
|---|---|---|---|---|
| Spot + perp (I9/I12 shape) | 15.0 bps | 11.3 bps | 12.0 bps | 9.3 bps |
| Perp + quarterly (rolled, both closed actively) | 10.0 bps | 9.0 bps | 4.0 bps | 3.6 bps |
| Quarterly held to delivery (spot open + quarterly settle, no active perp close) | ~7.5-10.0 bps | ~6.5-9.0 bps | n/a, quarterly settlement is not a maker fill | n/a |

The quarterly-held-to-delivery row is a structural estimate, not a verified
published number: it assumes the spot leg is opened once and closed once
(taker/maker as chosen) and the futures leg is opened once (taker/maker) and
then settles at ~0.015-0.05% with no separate closing trade.
This is the single largest fee lever available and was NOT modeled by either
I9 or I12, both of which charged a full 4-leg round trip.
**Caveat: rolling to a fresh quarterly on delivery reintroduces the closed
leg**, so this benefit is a one-shot per contract lifetime, not a recurring
discount on every 3-month roll.
Maker rows repeat the repo's existing `MAKER_IS_UNVALIDATED = True` flag:
`backtest/crypto_costs.py` line 38 already disclaims 100% fill assumption at
zero adverse selection; nothing found in this research changes that, see
section 6 below for fill-probability discussion.

---

## 2. Margin and collateral: the capital-efficiency crux

### 2a. Can spot collateral cover a perp short?

Yes, through **Multi-Assets Mode**, a Cross Margin-only feature on USDS-M
Futures.
It lets you post BTC, ETH, BNB, USDT, and USDC as collateral for USDS-M
futures positions from one unified futures wallet.
BTC, ETH, and BNB collateral receive a **5% value haircut** (a $1,000 BTC
holding counts as $950 of margin); USDT and USDC are not disclosed as
haircut in the sources found, consistent with being the settlement currency
itself.
Source: Binance Multi-Assets Mode FAQ, fetched 2026-09-21.
https://www.binance.com/en/support/faq/what-is-multi-assets-mode-and-which-assets-are-supported-29b45c485d664028b9ca1cdf90b24f6f

There is a second, separate product: **Portfolio Margin**, which unifies
margin across spot, margin, and USDS-M/COIN-M futures and explicitly
recognises delta-neutral hedges by netting the risk of correlated positions
across products, not just within futures.
Portfolio Margin is the product that actually reduces total margin for a
long-spot/short-perp pair, because it prices the combined position's net
risk rather than requiring full margin on each leg independently.
Multi-Assets Mode by contrast only lets futures margin be posted in more
asset types; it does not net spot exposure held outside the futures wallet
against a futures position.

**Eligibility for Portfolio Margin: reporting is inconsistent across
sources.**
One 2024 Binance announcement states the non-VIP minimum is 100,000 USDT
combined across cross margin and futures wallets; another describes a later
reduction to a 10,000 USDT minimum.
Both are dated 2024, and no 2026-dated confirmation was found in this pass.
**This number needs a direct account-level check before being used as a
backtest parameter.**
The gap between 10,000 and 100,000 USDT changes whether this is accessible
to a small account at all.
Sources:
https://www.investing.com/news/cryptocurrency-news/binance-extends-portfolio-margin-to-users-with-100000-usdt-minimum--sources-3363288
https://www.binance.com/en/support/announcement/binance-extends-portfolio-margin-to-regular-users-1da54b85ed174f87ba164e59ec2a9b7a

### 2b. Total capital required per $1 hedged notional

For Multi-Assets Mode (no cross-product netting): spot leg is fully funded
at 1.0x (you own the BTC outright), PLUS separate perp initial margin on the
short leg, computed on notional at whatever leverage tier is selected.
**This confirms, does not correct, the I9/I12 assumption** ("spot leg fully
funded at 1.0x plus perp initial margin", per `docs/RESEARCH-LOG.md` section
18) for the Multi-Assets Mode product.
At 5%/10%/20% perp IM, total capital is 1.05x / 1.10x / 1.20x notional, and
I9's own section-18 numbers (3.15% / 3.01% / 2.76% CAGR at those three IM
levels) are internally consistent with this.

For **Portfolio Margin**, if the product recognises the spot-long +
perp-short pair as a genuinely net-flat risk position, capital required
could in principle be much closer to the futures maintenance-margin
requirement on the *net* (near-zero) exposure rather than the sum of two
gross legs.
No source found in this pass gives a concrete margin-multiple number for a
hedged spot+perp book specifically under Portfolio Margin; Binance's own
collateral-ratio and leverage tables for Portfolio Margin exist
(referenced by search results) but were not fetched with enough detail to
extract a number.
**This is the single highest-value unknown in this whole report**: if
Portfolio Margin genuinely nets a delta-neutral book down to ~1.05-1.1x
capital instead of I9's 1.0x-spot-plus-separate-IM, the CAGR ceiling
computed in section 18 could be understated by a meaningful multiple.
Flag this for direct account verification (paper Portfolio Margin account,
open a $1,000 BTC spot + $1,000 BTC-perp-short pair, read the margin used)
before trusting any number here.

### 2c. Liquidation distance of a hedged book

A genuinely delta-neutral book (spot long fully offsetting perp short in
size) has near-zero directional liquidation risk from price movement itself.
The liquidation risk in a carry trade is **basis risk**, not price risk: if
the perp price diverges sharply from the spot price (a basis blowout), the
short perp leg alone can be marked against you even though the paired spot
position is unaffected mark-to-market by the same amount (spot has no
"liquidation", only the perp leg can be force-closed).
At 1x/2x/3x effective leverage on the perp leg (i.e., posting perp IM
of ~100%/50%/33% of perp notional), the basis move that liquidates the perp
leg is roughly the maintenance-margin fraction of notional (before
maintenance-margin-tier deductions): a rough order of magnitude is that at
3x effective leverage the perp leg is liquidated by roughly a 25-33% basis
move against the short, at 2x by roughly 40-50%, at 1x effectively never
under normal market conditions.
No source-backed precise basis-move-to-liquidation number for a hedged book
specifically was found in this pass; this is an order-of-magnitude estimate
from standard perp maintenance-margin mechanics, not a cited Binance figure,
and should be computed exactly from Binance's published maintenance margin
tier table for the specific symbol and notional size before being used in a
backtest liquidation model.

---

## 3. Yield on the collateral: corrected, structure-dependent, not a flat addition

**Correction to this report's first pass.**
The earlier version of this section added roughly 5-6% USDT collateral
yield on top of the funding-carry CAGR for a spot+perp book.
That addition is wrong for spot+perp.
Walk the cash flow: on 100 USDT of capital, roughly 85 converts into BTC to
fund the spot leg, and only the remaining 15 sits as USDT-denominated perp
margin.
The 85 is no longer USDT, it is BTC, so it earns BTC Simple Earn yield, not
USDT Simple Earn yield.
Worse, the USDT yield the 85 would have earned had it stayed in USDT form
is the trade's opportunity cost, not a return the trade generates.
It has to be subtracted, not added.

### 3a. Simple Earn Flexible APR by asset, corrected

| Asset | APR | Date / source |
|---|---|---|
| USDT | up to 6% (promotional headline) | June 2026 announcement, https://www.binance.com/en/support/announcement/detail/7c272e07830b47fa9378827c5b15de81 |
| USDC | 5.5% to 7% (promotional headline) | Feb-July 2026 announcements |
| BTC | 0.9% to 2.7% | end-of-2024 data point, no 2026-dated figure found in this pass; treat as representative of the low-single-digit range this product structurally pays, re-verify live before sizing |
| ETH | same order of magnitude as BTC, low single digits, no specific 2026 number found | flagged, unverified |
| LDUSDT (Simple-Earn-USDT-as-margin token) | roughly 1.5% real-time APR | search aggregation, 2026, https://www.binance.com/en/support/faq/what-is-multi-assets-mode-and-which-assets-are-supported-29b45c485d664028b9ca1cdf90b24f6f |
| BFUSD | 4.77% as of 2026-01-02 | https://www.theblock.co/post/328216/binance-bfusd-launch-apy |

The USDT/USDC "up to 6-7%" figures used in the first pass were promotional
headline rates on limited quotas.
LDUSDT and BFUSD, the two products that actually let yield accrue while
margin is posted, pay materially less: roughly 1.5% and 4.77% respectively.
LDUSDT's rate is notably below the headline USDT Simple Earn rate, likely
because it reflects the blended rate Binance actually pays rather than a
promotional teaser.
Use 1.5% to 4.8% as the realistic collateral-yield range for capital that
stays USDT-denominated, not 5-7%.

### 3b. Corrected spot+perp total return

Restated correctly, on 100 USDT of capital for a spot+perp book, the return
has three terms, not two:

```
total return = funding collected on perp notional
             + USDT-equivalent yield on the ~15% margin portion (LDUSDT/BFUSD, 1.5%-4.8%)
             - USDT yield forgone on the ~85% spot-converted portion,
               partly offset by whatever BTC Simple Earn pays on that
               same BTC while it is held (0.9%-2.7%)
```

Using representative midpoints (BFUSD 4.8% on the margin portion, BTC
Simple Earn 1.8% midpoint on the spot portion, USDT Simple Earn 4.8% as the
forgone-yield baseline for the spot-converted 85%):

- Margin-portion contribution: 0.15 x 4.8% = +0.7 points.
- Spot-portion net: 0.85 x (1.8% - 4.8%) = -2.6 points.
- Net collateral term: roughly -1.9 points.

**Corrected spot+perp unlevered ceiling: I9's 2.0-2.5% funding-carry CAGR,
minus roughly 1.9 points of net collateral drag, i.e. roughly 0.1% to 0.6%
per year before fees.**
This is worse than the original "below cash" verdict, not better, and it
is the opposite conclusion of this report's first pass.
It is the number to carry into the backtest for the spot+perp structure.
The exact drag depends on which specific USDT/BTC APRs apply at trade time,
so treat 0.1-0.6% as a range driven by rates that move, not a fixed
constant.

### 3c. The structure that can actually capture collateral yield: futures-only

A book with no spot leg (long quarterly + short perpetual, or the reverse,
both on the same underlying) keeps all capital USDT-denominated throughout,
because both legs are USDS-M futures positions margined in USDT, LDUSDT, or
BFUSD, never converted into BTC or ETH.
This structure can add collateral yield on top of funding/basis carry,
because none of the capital ever leaves yield-eligible USDT form.
Verified: LDUSDT and BFUSD can both serve as USDS-M futures margin under
Multi-Assets Mode while continuing to accrue their respective yield.
BFUSD carries a 100% collateral ratio with no haircut applied under
Multi-Assets Mode, unlike BTC/ETH/BNB's 5% haircut.
Source: search aggregation, 2026-09-21.
https://coingape.com/binance-introduces-high-yield-bfusd-stablecoin/
https://www.binance.com/en/support/faq/what-is-bfusd-and-how-to-use-it-as-margin-in-futures-trading-98e52d2bf2db4e0c963fb41004080826

**BFUSD's yield source is disclosed, and it is the same trade, run
wholesale by Binance.**
BFUSD generates its 4.77% return through delta hedging between spot and
futures markets to collect funding fees, plus ETH staking.
Binance is running the same long-spot/short-perp funding-carry mechanism
this report evaluates, at institutional scale and presumably at
near-zero internal fees, and passing 4.77% through to BFUSD holders.
This is a genuine dominance question and the numbers found here answer it
plainly: buying and holding BFUSD nets a known 4.77% with zero execution
effort, zero retail fee drag, and zero fill risk, against a retail-run
spot+perp replication whose corrected net return (section 3b) is roughly
0.1% to 0.6% before the retail trader's own fees, margin costs, and
operational risk.
On the numbers found in this pass, **BFUSD dominates a retail spot+perp
carry replication.**
The only way retail execution beats BFUSD is by running the futures-only
structure (3d) with lower total friction than Binance's own internal
execution, which is not evidenced by anything found here and should be
treated as unlikely by default rather than assumed.

### 3d. Margin netting for a quarterly-vs-perpetual hedge: existence confirmed, size not found

Binance's own COIN-M documentation states that quarterly and perpetual
futures on the same underlying can have margin offset against each other
when held as a hedge, and Portfolio Margin more generally nets unrealized
P&L and margin requirements across correlated positions rather than
requiring full margin on each leg independently.
No source found in this pass gives an exact percentage or margin multiple
for a long-quarterly / short-perpetual hedge specifically.
The Binance COIN-M quarterly-futures guide fetched in this pass confirmed
the existence of margin offset for quarterly-vs-perpetual hedges but did
not state its size; a Portfolio Margin explainer confirmed cross-product
P&L netting as a general mechanism but likewise gave no percentage for this
pair.
Sources: https://www.binance.com/en/support/articles/d33f37e2c7fe4da3b35ffc904e8fbab5
(confirms offset exists, no percentage), and
https://www.binance.com/en/blog/futures/multiassets-mode-how-it-works-and-what-you-need-to-know-421499824684902116
(confirms general netting mechanism, no percentage for this pair).
**This is now the top open unknown for the futures-only structure**: the
capital multiple it needs (how much USDT collateral supports how much
notional) cannot be stated with confidence until this number is pulled from
a live Portfolio Margin account holding a real long-quarterly/short-perp
pair.

### 3e. Bottom line: one comparison table, post-fee, pre-tax, on 100 USDT

| Option | Yield component | Carry component | Total, before tax |
|---|---|---|---|
| (a) Do nothing, hold USDT in Simple Earn | ~4.8-6% (LDUSDT/promotional USDT rate) | none | ~4.8-6%/yr |
| (b) Buy and hold BFUSD | 4.77% (2026-01-02 reading) | n/a, this IS the wholesale carry trade | 4.77%/yr, zero execution effort |
| (c) Run spot+perp carry yourself | roughly -1.9 points net (section 3b) | 2.0-2.5% (I9's funding-carry ceiling, zero fees) | roughly 0.1-0.6%/yr before retail fees, before tax |
| (d) Futures-only, quarterly vs perpetual, no spot leg | full USDT-denominated collateral yield on whatever capital multiple margin-netting allows (section 3d, size unconfirmed) | funding/basis carry on notional, cheaper fee structure (section 1e) | not quantifiable yet, margin-netting size is the missing number |

Row (b) is the one number in this table that is fully sourced, dated, and
requires no execution.
Row (c) is now the corrected, worse verdict for the exact structure I9 and
I12 tested.
Row (d) is the only structure with a plausible path to beating (b), and it
is gated entirely on the unresolved margin-netting number in section 3d.
---

## 4. Funding mechanics

### 4a. Interval per symbol, and how to query it

Funding intervals are **not uniform**: most major pairs settle every 8h, but
Binance has explicitly introduced 4h and 1h intervals for select symbols,
and a rule (effective 2026-01-02) that **automatically widens the interval
from hourly to 4-hourly** for a symbol if its funding rate has stayed at or
below 0.025% absolute value for 16 consecutive periods.
Query via `GET /fapi/v1/fundingInfo`, which returns per-symbol
`fundingIntervalHours`, `adjustedFundingRateCap`, and
`adjustedFundingRateFloor`.
Source: Binance API docs and funding-rate-settlement-frequency announcements,
fetched/searched 2026-09-21.
https://developers.binance.com/docs/derivatives/usds-margined-futures/market-data/rest-api/Get-Funding-Rate-Info
https://www.binance.com/en/support/announcement/detail/3243c81a35bd4f0c86a37315c3dc96cc

**Implication for the backtest**: any strategy that assumes a fixed 8h
cadence for all 49-241 symbols in the I9/I12 universe is wrong for some
subset of symbols, and that subset's effective annualisation of a given
per-settlement funding rate differs (a 1h-interval symbol earns/pays 8x more
settlements per day than an 8h symbol at the same per-settlement rate).

### 4b. Cap/floor and interest-rate component

Funding rate = average premium index + clamp(interest rate − premium index,
±0.05%) for most standard contracts; a wider ±3% cap applies automatically
to lower-max-leverage contracts (25x or below).
The interest-rate component is fixed at 0.01% per 8h (0.03%/day) for BTC and
ETH, and 0% for other assets.
Source: search aggregation on Binance funding rate formula, 2026-09-21.
https://www.binance.com/en/support/faq/introduction-to-binance-futures-funding-rates-360033525031

### 4c. Charged on mark or notional, and can it be sniped?

Funding is charged on the position held **at the exact settlement
timestamp**, computed against notional (position size x mark price at
settlement), not charged continuously through the period.
This means holding a position only across the settlement instant, and
closing immediately after, in principle captures/pays one funding payment
while minimizing directional exposure duration, i.e. funding IS
"snipeable" in mechanism.
**Binance has an active anti-abuse control aimed at exactly this behaviour**:
the January 2026 rule that shifts a symbol from 1h to 4h settlement after 16
consecutive near-zero periods is explicitly targeted at suppressing
sniping-driven flip-flopping on hourly symbols, though it is framed as
protecting against low-value settlement noise rather than as a punitive
anti-sniper rule against a specific trader.
Independent commentary (dev.to writeup, not an official source) reports that
"harvest extreme funding" sniping strategies on small perpetuals have
degraded sharply since 2023, with bots capturing extreme-funding episodes
within 1-2 payments before slower capital can react.
That is evidence the snipeable edge on the highest-funding symbols is now
competed away in practice, independent of any explicit Binance rule
against it.
Source: dev.to community post, 2026, not verified as authoritative.
https://dev.to/stooq1/i-tested-harvest-extreme-funding-on-small-perps-on-all-658-binance-perpetuals-it-died-in-2023-46mh

No explicit Binance Terms of Service clause banning funding-sniping by name
was found in this pass; the settlement-frequency rule is the closest
mechanism-level countermeasure identified.

---

## 5. The India tax and access layer

### 5a. Legal access

Binance (operating in India via Nest Services Limited, formerly Binance
International Limited) is **FIU-IND registered as of August 2024**, paid an
₹18.82 crore penalty as part of restoring access, and was live for Indian
users again through 2026.
Full KYC (PAN, Aadhaar, live selfie, geolocation) is required.
No specific regulatory carve-out restricting futures/derivatives access for
KYC'd Indian users was found; derivatives appear available to the same
verified accounts as spot.
Source: search aggregation, 2026-09-21.
https://openrate.live/blog/is-binance-legal-india-2026
https://www.binance.com/en/square/post/360554592455515

### 5b. Section 115BBH: no loss set-off, and futures classification is unsettled

**Confirmed: losses on one VDA cannot offset gains on another VDA, or any
other income head, under Section 115BBH.**
No carry-forward of VDA losses is allowed.
This directly attacks a delta-neutral pair trade's tax economics: if the
spot leg shows a paper/realised gain and the perp leg shows a matching loss
(or vice versa, which is close to guaranteed by construction in a hedged
pair), **the loss leg does NOT net against the gain leg for tax purposes**.
The trader is taxed 30% on the gain leg in full, with no relief from the
simultaneous loss leg, which is a real, structural tax leakage specific to
delta-neutral strategies, distinct from and worse than ordinary directional
trading.

**Whether futures P&L counts as VDA income (115BBH, 30% flat, no set-off)
or business income (slab rate, but with normal expense/loss set-off) is
genuinely unsettled law**, not merely under-researched here.
Multiple 2026 sources describe active disagreement: the conservative
position treats crypto futures P&L as VDA transfer income (30% flat, no
set-off); a more aggressive but "technically defensible" position argues
INR-settled crypto futures should be taxed as speculative business income
under normal provisions.
**Binance USD-M futures are USDT-settled on a foreign exchange, not
INR-settled**, which likely pushes this trade toward the conservative VDA
classification rather than the business-income argument built for
INR-settled contracts; this repo should assume the 30%-flat, no-set-off
treatment as the base case and treat business-income classification as an
unconfirmed upside scenario requiring a CA's specific opinion before relying
on it.
Source: search aggregation, 2026-09-21.
https://www.caindelhiindia.com/blog/crypto-futures-taxation/
https://www.patronaccounting.com/blog/crypto-vda-taxation-income-tax-act-2025-rules

### 5c. Section 194S: 1% TDS, likely does NOT apply on Binance-internal trades

Section 194S requires the **buyer** to deduct 1% TDS on payment to a
**resident Indian** for transfer of a VDA, above ₹50,000/yr (specified
persons) or ₹10,000/yr threshold.
**Critically, this is a payer-to-Indian-resident-seller mechanic.**
On a foreign exchange like Binance, when you buy/sell BTC against USDT
inside Binance's own order book, the counterparty is Binance's matching
engine / liquidity, not a specific Indian resident seller, so the 194S
withholding-on-purchase-from-an-Indian-resident mechanic does not have a
natural trigger point the way it does on an Indian exchange (which itself
withholds 1% on every INR-to-crypto or crypto-to-crypto trade as a matter of
platform design).
**Conclusion: 194S is very likely NOT mechanically withheld leg-by-leg on
Binance trades**, because there is no Indian-resident counterparty and no
Indian platform acting as deductor.
This does **not** remove the underlying tax liability (115BBH's 30% still
applies on realised gains, self-assessed), it only means there is no
28x/yr TDS cash-flow drag from a foreign-exchange carry strategy the way
there would be on an Indian exchange.
This is a meaningful positive correction versus a worst-case assumption: no
TDS-related capital lockup drag on this specific structure, but the full
30% tax liability still has to be paid via advance tax / self-assessment,
so the cash-flow drag shifts from "1% per trade, ~28x/yr, refundable" to
"lumpy advance-tax payments on net realised VDA gains, non-refundable
against VDA losses."
Whether Binance's platform itself withholds anything on behalf of Indian
users as a matter of local compliance policy (distinct from the strict
194S mechanic) was not confirmed in this pass and should be checked against
Binance India's own compliance disclosures before finalizing this
assumption.
Source: search aggregation, 2026-09-21.
https://www.angelone.in/knowledge-center/income-tax/section-194s-of-income-tax-act
https://legalsuvidha.com/blog/cbdt-issues-guidelines-under-section-194s6

### 5d. On/off-ramp and bank friction

Not separately verified with a specific number in this pass beyond the
30% VDA tax and TDS analysis above.
Treat INR on/off-ramp cost (P2P spreads, bank transfer fees, possible
1% TDS on INR-to-crypto legs done via an Indian P2P counterparty rather
than Binance's own order book) as an unresearched gap; flag for a follow-up
pass if the strategy proceeds to sizing.

### 5e. Post-tax hurdle rate

| Benchmark | Rate | Source date |
|---|---|---|
| India 91-day T-bill yield | ~5.26% | 2026-09 (CEIC aggregation) |
| SBI FD (general, best tenor) | up to 6.45% | 2026-09 |
| SBI FD (senior citizen) | up to 7.05% | 2026-09 |
| Private bank FD (best case, e.g. Bandhan) | up to 7.45% | 2026 |

A carry trade taxed at 30% flat with no loss set-off needs its **gross,
pre-tax** funding-plus-collateral-yield return to clear roughly
**risk-free-rate / (1 − 0.30) ≈ 7.5%** to match a 5.26% T-bill on an
after-tax basis, and higher still to beat a 6-7% FD, since the T-bill/FD
comparison is itself often lower-taxed (debt-fund/FD interest is taxed at
slab rate, not automatically better than 30%, so the comparison is
roughly apples-to-apples at a high income slab, and worse for the crypto
trade at lower slabs where FD interest would be taxed below 30%).
**Correct hurdle rate for the backtest: pre-tax total return (funding
carry + collateral yield) needs to clear approximately 7-8%/yr just to
match a conservative Indian FD/T-bill on a post-tax basis**, materially
higher than the "below cash" framing in the original I9/I12 verdict, which
compared an unlevered nominal CAGR to an unstated cash benchmark without a
tax adjustment.

---

## 6. Other unknowns, sized

| Item | Size estimate | Notes |
|---|---|---|
| Borrow cost to short spot (reverse carry direction only) | Historically as low as ~3-9%/yr for BTC/USDT margin borrow (promotional 2021-2022 rates), current rate is dynamic hourly and must be pulled live; not directly relevant to I9/I12's long-spot/short-perp direction, only matters for a reverse-carry variant | Check `binance.com/en/margin-fee` live before sizing any reverse-carry test |
| Withdrawal/transfer fees between spot and futures wallets | Internal Binance transfers between spot and USDS-M futures wallets are free (standard Binance behaviour, not separately re-verified in this pass) | Low priority; assume 0 if using Multi-Assets Mode where no transfer is needed at all |
| ADL (auto-deleveraging) risk on the short perp | Tail risk, not a steady bps/yr cost; manifests as forced early close of the perp leg during extreme volatility, breaking the hedge and creating an unplanned directional exposure exactly when volatility (and slippage) is worst | Model as a rare, fat-tailed cost, not a bps/yr constant; higher on lower-liquidity symbols |
| Exchange counterparty risk | Not quantifiable as bps/yr; binary tail risk (exchange insolvency/freeze) | Diversification across exchanges reduces but the strategy as specified is single-exchange by construction |
| Stablecoin de-peg (USDT/USDC/FDUSD) | Historically realized in tail events (USDC's brief 2023 de-peg to ~0.87); low-probability, high-impact | Relevant to whichever stablecoin holds idle collateral/yield; diversify collateral currency if material capital is parked |
| Symbol delisting mid-hold | Forces early unwind of both legs at unfavourable pricing/liquidity, on top of whatever fee was assumed for a planned exit | Estimate: rare per-symbol event, but at N=10-25 concurrent slots across a wide universe, a non-trivial annual probability across the whole book; not currently modeled at all |
| Maker-fill probability / adverse selection | `MAKER_IS_UNVALIDATED = True` in `backtest/crypto_costs.py` line 38 is the repo's own flag; no maker-fill model exists anywhere in the repo | A patient carry trade (not needing an instant fill) plausibly achieves a HIGHER maker-fill rate than a signal-driven directional strategy, because entry/exit timing is flexible around the funding settlement window rather than reacting to a price trigger; still needs an actual fill-rate study (queue position, adverse selection cost when filled) before the maker row in section 1e is used as a real capital-planning number rather than a disclosed upper bound |

---

## What this changes for the backtest

Concrete, numeric parameters the next backtest iteration must use, replacing
or supplementing the existing `backtest/crypto_costs.py` house model.

1. **Per-leg fee constants, by structure** (bps, taker / taker+BNB):
   - Spot+perp round trip: 15.0 / 11.3 (was: implicitly 20.0 house model
     for a 2-leg pair, already 15.0/11.3 in the repo's existing
     `SPOT_TAKER`/`PERP_TAKER` "real" rows, i.e. no change from what's
     already coded, but confirmed correct).
   - Perp+quarterly (both actively closed): 10.0 / 9.0.
   - Quarterly held to delivery: use ~7.5-9.0 bps as a new, cheaper
     structure not currently modeled anywhere in the repo; add a new
     `fee_rows("spot_quarterly_delivery", ...)` case to
     `backtest/crypto_costs.py`.

2. **Capital denominator multiple**: keep 1.0x spot + separate perp IM
   (1.05-1.20x total, matching I9's own section-18 arithmetic) as the base
   case for Multi-Assets Mode.
   **Do not assume Portfolio Margin netting reduces this** until the
   unresolved eligibility threshold (10,000 vs 100,000 USDT, section 2a)
   and the actual net-margin-on-a-hedge number (section 2b) are verified
   against a live account.
   Flag this as the top open item before any leverage-based re-test.

3. **Collateral yield: structure-dependent, corrected from the first pass of
   this report.**
   For spot+perp (I9/I12's shape), do NOT add a flat collateral yield.
   Apply the net collateral term from section 3b instead: roughly **-1.9
   points/yr**, on top of the funding-carry CAGR, computed as
   (0.15 x margin-portion yield) minus (0.85 x [USDT yield forgone minus
   BTC Simple Earn yield earned]).
   This makes spot+perp's corrected unlevered ceiling roughly **0.1% to
   0.6%/yr before fees**, worse than I9's original zero-fee 2.0-2.5%
   figure, not better.
   For a futures-only book (long quarterly / short perpetual, no spot
   leg), full LDUSDT/BFUSD-style collateral yield (1.5% to 4.8%/yr,
   section 3a) applies additively on top of funding/basis carry, because
   no capital ever converts out of USDT form; this is the one structure
   where an additive collateral-yield term is actually correct, but its
   capital multiple depends on the unresolved margin-netting number in
   section 3d.
   **Before running spot+perp again, compare it against simply holding
   BFUSD** (section 3e row (b), 4.77% as of 2026-01-02, zero execution
   effort): on the numbers in this report, BFUSD dominates a retail
   spot+perp replication, and the backtest should report this comparison
   explicitly rather than scoring spot+perp against a zero benchmark.

4. **Tax haircut**: 30% flat on realised VDA gains, applied leg-by-leg with
   **no netting between the gain leg and the loss leg** of a hedged pair
   (Section 115BBH, section 5b).
   Model this explicitly in any post-tax P&L calculation, not as a single
   30% haircut on net strategy P&L, which would understate the true tax
   drag on a delta-neutral structure by ignoring the asymmetric,
   no-set-off treatment of the losing leg.

5. **Hurdle rate to beat**: pre-tax total return needs to clear
   approximately **7-8%/yr** to match a conservative Indian FD/T-bill
   benchmark on a post-tax basis (section 5e).
   Given the corrected section 3 findings, **no structure evaluated in
   this report clears that hurdle with verified numbers**: spot+perp
   lands at roughly 0.1-0.6%/yr before fees and tax, BFUSD alone pays
   4.77% pre-tax, and the futures-only structure's return cannot be
   computed until the margin-netting number in section 3d is found.
   Do not size capital into any of these structures on the assumption
   that the hurdle is cleared; the backtest's job now is to price the
   futures-only structure once section 3d is resolved, not to re-test
   spot+perp with a bigger universe or more leverage.

Open items requiring direct account verification before the backtest's
corrected numbers can be trusted as capital-credible (not just directionally
right), in priority order: (1) the long-quarterly/short-perpetual
margin-netting percentage under Portfolio Margin (section 3d), the single
number that decides whether the futures-only structure can beat BFUSD's
4.77%; (2) Portfolio Margin eligibility and actual margin-multiple on a
hedged spot+perp book (section 2); (3) COIN-M vs USDS-M availability of BNB
discount, already confirmed different, section 1d; (4) current live Simple
Earn / LDUSDT / BFUSD APR at the account's actual VIP tier, since section 3
used 2026-01-02 and search-aggregated figures, not a live read; (5) a
maker-fill-rate study for the patient-carry-trade case (section 6).
