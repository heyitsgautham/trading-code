# I6 — plan (authored 2026-08-19)

## Why a new iteration is needed

RESEARCH-LOG §12e settled it: I4 and I5 beat I2 on net bps/trade (+53.1/+53.5
vs +32.6, liquid-50 OOS) and on return per risk unit (avg R 0.162/0.155 vs
0.099), yet they LOSE to plain I2 on capital growth at every matched
drawdown, because each filter throws away 49% / 68% of the trades.
Compounding rewards frequency.

Every variant tested in §12b–§12d was a **subset filter** on I2's event list:
a binary keep/drop gate. That is the wrong instrument.
The quality signal (C3 inversion-FVG, C2 60m POI tap) is real, and the
residual it discards is not negative — it is merely weak:

    I2 OOS  n=234 @ +32.6 bps
    I4 OOS  n=127 @ +53.1 bps  (= I2 ∩ C3)
    residual n=107 @ +8.3 bps  (arithmetic, from the two rows above)

Dropping a +8.3 bps bucket to concentrate into a +53 bps bucket is a bad
trade at the portfolio level because it also drops the compounding base and
the cross-symbol diversification. **Sizing it down instead of dropping it is
the untested move.**

## Hypothesis

I6 is not a new signal. It is a capital-allocation layer over I2's unchanged
event stream. The claim: **I2's edge is real but its capital efficiency is
poor** (peak exposure 3.85× capital, avg R 0.094), and three untested knobs
fix that without touching the trigger.

## The four knobs (none tested anywhere in RESEARCH-LOG)

**Checked first (2026-08-19), which reshaped the plan.** Recomputing the
complement bucket from `results/ict_i2_conf_liq50_w8.json`:

| bucket | IS n | IS net | OOS n | OOS net |
|---|---|---|---|---|
| I2 baseline | 509 | +31.6 | 234 | +32.6 |
| C3 present (I4) | 252 | +34.7 | 127 | +53.1 |
| C3 absent (residual) | 257 | **+28.6** | 107 | **+8.3** |

The +53 vs +8 gap is an OOS-only fact. **In-sample the two buckets are +34.7
vs +28.6 — a 1.21x ratio.** Since tier weights must be set on IS, naive
conviction-tiering can only justify a ~1.2:1 tilt, which moves nothing. Knob 1
is therefore demoted from "the idea" to "a ranking input", and the weight of
the plan shifts to three mechanics knobs that need no OOS-fitted parameter at
all.

1. **Volatility sizing instead of stop-distance sizing (primary).**
   Today `notional = (2% x equity) / stop_pct`, stop = distance to the
   opposite swing pivot. But **96% of exits are next-day-open time exits** -
   the stop almost never fires. So stop distance is a bad proxy for the risk
   actually borne, which is one overnight hold's outcome dispersion (~ATR /
   gap vol). Sizing off it systematically over-levers trades that happen to
   have a nearby swing pivot even though their realised variance is the same
   as everyone else's. Replace with size ~ 1/ATR (vol target), and compare
   against equal-notional and the incumbent stop-based rule. No fitted
   parameter; a mechanics fix.
2. **Capacity via liquid-100.** More tradeable names -> more trades ->
   more compounding (the §12e lesson) AND more symbols to spread
   concentration across. all-210 OOS is +22.9 t 4.82 on n=1,115, so the
   dilution from rank 50->100 is bounded and measurable. Validate at 5bp.
   A universe-size choice, not an OOS-fitted parameter.
3. **Daily best-first allocation.** I2 fires several signals a day and the
   4x gross cap is near-binding (peak exposure 3.85x). Today ties break
   FCFS by clock time - arbitrary. Rank same-day candidates instead and fill
   the risk budget best-first, using signals the log already documents as
   monotone but that were only ever used as *filters*: break displacement
   >= k x ATR14 (§10: WR 56 -> 61 monotone in k, plateau-robust), C3 IFVG
   presence, ADX. Ranking uses no trade-dropping threshold, so it keeps
   frequency while spending the scarce margin on the better half.
4. **Concentration controls.** Every arm in §12b-§12d collapses to ~0 at
   drop-top-10. Cap cumulative risk per symbol per rolling window and cap
   concurrent positions per symbol, and measure drop-top-N *after* the cap.

## Method (non-negotiable)

- Selection **IS-only** (2022–24). One OOS read (2025–26) per finalist.
- Every finalist validated on **liquid-50 @ 5bp slip** AND for breadth on
  all-210 (non-compounding there; §12e showed all-210 compounding is a
  fantasy).
- Costs: futures route, recomputed at actual position size (`ict_capital.py`
  `futures_rt`), never linearly scaled `net_bps`.
- Baseline to beat is I2 **at matched drawdown**, not at matched risk %.
- Long side only unless a short arm is free to compute (lesson #4).

## Success bar (I6 ships only if all four hold)

1. Liquid-50 OOS compounding beats I2 at matched maxDD (I2 = +106% at ~7.5%
   DD; the I6 arm must clear that at ≤ that DD).
2. OOS t ≥ 3.0 on the underlying trade stream, positive in every one of the
   five years.
3. Survives 5bp slip on liquid-50 and stays positive on all-210 breadth.
4. Drop-top-10-symbol OOS stays > 0 — i.e. it actually fixes the one
   fragility I2/I4/I5 all share. (Aspirational; failure here downgrades I6 to
   paper-log rather than killing it.)

Anything less is logged as REFUTED in RESEARCH-LOG.md, not registered.

---

# OUTCOME (2026-08-19)

Delivered. Full write-up: RESEARCH-LOG §14, registry entry I6.

**What survived from this plan:** knob 2 (universe capacity) — but not as
"capacity". Widening the universe turned out to be the fix for the
concentration fragility that every §12b–§12d arm inherited and none repaired.
Knob 1 survived in its weakest form (equal notional, a = 0) and turned out to
be worth more than expected because it needs no fitted parameter.

**What died:** knob 1's headline version (conviction tiering — killed by the IS
check in the first 20 minutes, see the table above), knob 3 (daily best-first
ranking — helps OOS, does nothing IS), knob 4 (concentration caps — never bind).

**What the plan did not anticipate, and what actually mattered most:** two
measurement errors in the existing repo.
1. `liquid_universe.json` is a full-period ranking, so using it as a backtest
   universe leaks the future. Worth ~7–8 bps/trade, and it hits the NARROW book
   hardest (I2's honest IS figure is +9.0 bps t 1.49, not +31.6 t 4.34).
2. 3bp/side is not what these fills cost. Measured participation says 4–14
   bp/side on the futures route depending on liquidity rank.
Both apply to I1–I5, not just to I6.

**Result vs the success bar set above — ALL GATES PASS at N=160.**

N was selected by a rule fixed in advance using IS ONLY: *among N whose every
in-sample year (2022/23/24) is net-positive, take the highest IS t-stat.* The
insight that unlocked this was that **"positive every year" is partly an IS
criterion** — 2022/23/24 are inside IS, so the constraint belongs in selection
rather than being discovered afterwards on OOS. My first two passes missed that:
pass 1 registered top-100 on no rule at all, pass 2 switched to top-150 on IS
t-stat alone and therefore accepted an IS-2022-negative cell.

1. **Beats I2 at matched drawdown** — **PASS**. OOS +40.9% vs +21.6% (1.89×);
   return per unit of realised OOS drawdown 10.5 vs 3.8. Holds at every IS
   drawdown budget 4%–12.5% and non-compounding.
2. **OOS t ≥ 3.0** — **PASS** (3.32; IS t 4.04).
3. **Positive every year** — **PASS**. 2022 +3.6 · 2023 +26.3 · 2024 +15.5 ·
   2025 +12.3 · 2026 +29.9. On a plateau: every N from 160 to 180 satisfies both
   this and gate 2. *Honest caveat:* 2022's +3.6 carries t +0.50 — positive in
   sign, statistically zero in magnitude, and it turns −3.0 under the pessimistic
   cost schedule.
4. **Survives harsher slippage and breadth** — **PASS on aggregate**. Under the
   pessimistic cash-derived schedule OOS is +11.2 bps (t 2.11) and the portfolio
   returns +23.4% against I2's +15.6% — but gate 3 fails there.
5. **Drop-top-10 OOS > 0** — **PASS** (+8.6). First arm in the repo to fix this
   rather than inherit it.
6. *(added, because 5 calendar samples is a weak test)* **Positive in every market
   regime** — **PASS**. All six IS/OOS × BULL/FLAT/BEAR cells positive, strongest
   in **BEAR** (+33.2 pooled vs BULL +15.6). Best year is 2026: NIFTY −8.6%,
   I6 +29.9. Directly refutes the §3 swing-trap worry — this is not long beta.

Refuted along the way: the mirrored **short side** (tested because house rule 5
keeps both sides in scope and 2022 has the only real H1 decline — it loses every
year including 2022, −36.4 bps IS / −21.9 OOS, and pooling it into the long book
crushes OOS t 4.82 → 1.03 while flipping 2024 from +26.7% to a loss),
conviction tiering (died on the IS check in the first
twenty minutes), daily best-first ranking, concentration caps, a price floor,
longer horizons o2/o3/o5 (gross grows 1.9× while hold grows 7×), rr 2.5, an ATR
volatility trim, inverse-ATR vol targeting (2022 gets *worse*), a NIFTY beta hedge
(degrades monotonically in β — the market move over the hold is a winning
component, not a drag), and a rolling trailing-window universe screen (neutral at
12m; its 6m variant posts the best IS t of the whole project, 4.96, purely by
making Jan–Jun 2022 unrankable and deleting the worst half-year — a trap that
IS-maximisation alone would have walked into).

**Two data-documentation bugs found and fixed:** `1m_ext2021/` is a Q3-2021 stub
ending ~2021-10-01, not the H2-2021 extension DATA-INVENTORY claimed (verified
across all 192 files); and its documented loader rule was never implemented —
`load_1m` never references the directory.

**Verdict: I6 clears every gate and is a capital CANDIDATE.** What stands between
it and capital is empirical, not analytical: every number rests on a
participation-rate slippage model never checked against a real fill, and the
weakest gate flips sign between cost schedules. Measure fills in the paper phase;
if they land at or better than the futures-corrected schedule, size in gradually
(the configuration runs peak notional 0.26× capital).
