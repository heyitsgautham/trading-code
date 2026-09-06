"""Binance cost constants for the crypto (Ix) strategies.

Two schedules live here and they are NOT interchangeable:

1. The HOUSE model, a flat instrument-blind 8.0 bps/leg (5 taker + 3 slip),
   used by every crypto backtest from I7 to I23. Keep using it as the primary
   basis so new results stay comparable with the registered ones.
2. The REAL Binance VIP0 schedule, verified against published rates
   2026-08-24. Commission only, no slippage bundled. Use it for the
   mandatory sensitivity rows, never as the headline number.

Existing scripts (i8/i9/i10/i11/i12/i13/i23) keep their own local 8.0
constants on purpose: repointing them here would silently move published
numbers already in results/registry.db. New scripts should import from here.

See docs/ARCHITECTURE.md cross-cutting invariant 5 for the full rationale.
"""

# --- house model (primary basis; matches every registered crypto result) ---
HOUSE_PER_LEG = 8.0        # bps/leg one way = HOUSE_TAKER + HOUSE_SLIP
HOUSE_TAKER = 5.0          # Binance USDS-M VIP0 taker, no BNB
HOUSE_SLIP = 3.0           # repo slippage assumption, not an exchange rate

# --- real Binance VIP0, commission only, verified 2026-08-24 ---
# BNB discount is 10% on futures and 25% on spot. Different rates: do not
# apply one to the other.
PERP_MAKER = 2.0
PERP_TAKER = 5.0
PERP_MAKER_BNB = 1.8       # 2.0 * 0.90
PERP_TAKER_BNB = 4.5       # 5.0 * 0.90
SPOT_MAKER = 10.0
SPOT_TAKER = 10.0
SPOT_BNB = 7.5             # 10.0 * 0.75, same for maker and taker at VIP0

# Every maker figure in this repo assumes 100% fill at quote with zero
# adverse selection. There is no maker-fill model anywhere here, so a maker
# row is a disclosed upper bound, never a capital-credible basis.
MAKER_IS_UNVALIDATED = True


def directional_round_trip(per_leg_bps):
    """bps per unit of notional for one round trip of a single instrument.

    Two legs: in and out. This is the I7/I11/I23 shape.
    """
    return 2.0 * per_leg_bps


def pair_round_trip(leg_a_bps, leg_b_bps):
    """bps per unit of GROSS notional for one round trip of a two-leg
    delta-neutral pair (a in, b in, a out, b out).

    Four legs over a gross book of 2x notional, so (2a + 2b) / 2 = a + b.
    Same /2 convention as i9_basis_bt.py:221 and i12_carry_bt.py:296.
    This is the I9/I12/I15 shape.
    """
    return leg_a_bps + leg_b_bps


def fee_rows(kind, use_bnb=True):
    """The three mandatory cost rows for a crypto results table.

    kind: "perp" (directional), "spot_perp" (cash-and-carry), or
    "perp_perp" (futures-only pair, e.g. quarterly vs perpetual).

    Returns [(label, bps_per_unit_gross, is_unvalidated), ...] ordered
    house / maker / taker, per PREREG-I15 section 4. Report all three;
    decide on the taker row.
    """
    perp_m = PERP_MAKER_BNB if use_bnb else PERP_MAKER
    perp_t = PERP_TAKER_BNB if use_bnb else PERP_TAKER
    spot = SPOT_BNB if use_bnb else SPOT_TAKER

    if kind == "perp":
        rt = directional_round_trip
        rows = [("house 8bp/leg", rt(HOUSE_PER_LEG)),
                ("maker", rt(perp_m)),
                ("taker", rt(perp_t))]
    elif kind == "spot_perp":
        rows = [("house 8bp/leg", pair_round_trip(HOUSE_PER_LEG, HOUSE_PER_LEG)),
                ("maker", pair_round_trip(spot, perp_m)),
                ("taker", pair_round_trip(spot, perp_t))]
    elif kind == "perp_perp":
        rows = [("house 8bp/leg", pair_round_trip(HOUSE_PER_LEG, HOUSE_PER_LEG)),
                ("maker", pair_round_trip(perp_m, perp_m)),
                ("taker", pair_round_trip(perp_t, perp_t))]
    else:
        raise ValueError(f"unknown kind {kind!r}")

    suffix = " +BNB" if use_bnb else ""
    return [(lab + (suffix if lab != "house 8bp/leg" else ""),
             round(bps, 4),
             lab != "house 8bp/leg" and lab.startswith("maker"))
            for lab, bps in rows]


def _selfcheck():
    close = lambda a, b: abs(a - b) < 1e-9

    # BNB discounts: 10% futures, 25% spot.
    assert close(PERP_MAKER_BNB, PERP_MAKER * 0.90), "perp maker BNB"
    assert close(PERP_TAKER_BNB, PERP_TAKER * 0.90), "perp taker BNB"
    assert close(SPOT_BNB, SPOT_TAKER * 0.75), "spot BNB"
    assert close(HOUSE_PER_LEG, HOUSE_TAKER + HOUSE_SLIP), "house decomposition"

    # House model reproduces the identity asserted in i9_basis_bt.py:221 and
    # the 16bp round trip every registered crypto result was scored against.
    assert close(directional_round_trip(HOUSE_PER_LEG), 16.0), "directional house RT"
    assert close(pair_round_trip(HOUSE_PER_LEG, HOUSE_PER_LEG), 16.0), "pair house RT"

    # Published figures from PREREG-I15 sections 1 and 3.
    assert close(pair_round_trip(SPOT_BNB, PERP_MAKER_BNB), 9.3), "I15 spot-perp maker+BNB"
    assert close(pair_round_trip(PERP_MAKER_BNB, PERP_MAKER_BNB), 3.6), "I15 perp-perp maker+BNB"
    assert close(pair_round_trip(SPOT_TAKER, PERP_TAKER), 15.0), "I15 spot-perp real taker"
    assert close(pair_round_trip(PERP_TAKER, PERP_TAKER), 10.0), "I15 perp-perp real taker"

    for kind in ("perp", "spot_perp", "perp_perp"):
        rows = fee_rows(kind)
        assert len(rows) == 3, kind
        assert close(rows[0][1], 16.0), f"{kind} house row must be 16bp"
        assert rows[1][2] is True and rows[2][2] is False, f"{kind} unvalidated flags"

    # Maker must never be silently cheaper-looking than it is: the real rows
    # carry no slippage, the house row bundles 3bp.
    assert MAKER_IS_UNVALIDATED, "maker rows are an upper bound, not a basis"

    print("[selfcheck] crypto_costs: PASS")
    for kind in ("perp", "spot_perp", "perp_perp"):
        print(f"  {kind:10s} " + " | ".join(
            f"{lab} {bps}bp{' (unvalidated)' if unval else ''}"
            for lab, bps, unval in fee_rows(kind)))


if __name__ == "__main__":
    _selfcheck()
