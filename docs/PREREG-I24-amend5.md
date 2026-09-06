# PREREG-I24 — Amendment #5 (locked 2026-08-24, before any amended run)

## 0. State and diagnosis

Amend4: K4 (rank-carry + bucket vol-targeting) reached IS Sharpe **0.92** with every
year positive (+316/+221/+608 bps/slot); K3 0.80. The amend4 lock said two misses
close the track — but its own diagnosis section identified the real defect: with a
3-year sample the Sharpe estimate's standard error is ~0.5+, so a locked 1.0 bar
cannot distinguish "real premium" from noise either way. The binding constraint is
SAMPLE LENGTH, not mechanism. Parameter changes remain forbidden; DATA EXTENSION is
infrastructure.

## 1. Data extension

`fetch_fx_1m.py` backfills all 10 pairs to **2015-01-01** (same source, same schema,
monthly incremental cache). fx_1m history for Dukascopy majors extends well before
2015; 2015+ is chosen to keep the sample modern (post-FX-crisis microstructure,
negative-CHF-rates era included) while multiplying usable years by ~2.3×.

## 2. Locked re-run protocol

- **IS becomes 2018-01-01 .. 2024-12-31** (7 years: includes the 2018 chop, 2019
  range grind, COVID crash + V-shape 2020, 2021 range, then the full 2022–24 USD
  cycle). Strictly HARDER than the 2022–24 IS it replaces.
- **OOS unchanged:** entries ≥ 2025-01-01. Never touched in this amendment.
- Cells re-scored under their ORIGINAL locked specs — zero new parameters:
  CARRY1, CARRY2 (amend3), K3, K4 (amend4), D_sma_d (base §3), R1 (amend1),
  G1 (amend2). Warm-up periods (SMA200, gates, σ windows) now consume 2015–17 data
  instead of eating IS years — an additional honesty gain.
- Gates E1–E5 verbatim from base §5. Judge metrics verbatim. Selection: top eligible
  by judge; ties → fewer parameters → larger n.
- THE winner takes the single OOS read as I24-a under base §6's OOS pass bar.

If ZERO cells are eligible on 7 years of IS data, the track closes permanently at
the IS stage: refutation recorded in RESEARCH-LOG with the full table, and no
further FX-spot amendments without new data or a vehicle change (NSE currency
derivatives route would be a NEW track with its own ID).

## 3. Predictions (pre-registered)

- Carry family: K4/CARRY1 clear Sharpe ≥ 1.0 on 7 years IF the premium is real;
  they must survive 2018–19 (flat carry, CHF negative rates) and 2020 (COVID
  carry unwind — the single hardest test in the sample). My honest prior: ~50/50.
- G1/R1/D_sma_d: reversion cells likely IMPROVE (2018–19 and 2021 are chop-heavy);
  G1 has a real shot at t ≥ 2 with n ≈ 1800+ on 7 years.
- Any cell that passes BOTH the longer IS and later OOS earns registration; none is
  entitled to it.
