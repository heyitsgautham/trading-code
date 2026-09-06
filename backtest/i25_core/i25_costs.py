"""I25 cost model -- one honest round-trip number per market, in bps of notional.

Screening costs (used for the whole IS grid):

    nse_stock   10.35 bps fees (engine/costs.futures_rt @ Rs1L) + 2 x 8 bp slip
                = 26.35 bps RT.  8 bp/side is the mid-band of the PIT tiered
                schedule (i6_costs.TIERS) over the liquid-50, so this is a
                screen, not the final price.
    nse_index   10.35 bps fees + 2 x 2 bp slip = 14.35 bps RT.  Index futures
                books are an order deeper than single stocks (VEHICLE-DECISION
                section 4), so the tiered stock schedule does not apply.
    crypto      16.0 bps RT -- crypto_costs.HOUSE_PER_LEG 8.0 x 2, the model
                every crypto backtest from I7 to I23 used.
    fx          per-pair round-trip pips from PREREG-I24's locked PAIRS table,
                converted to bps at the traded price.  ~1.2 bps on EURUSD.

ponytail: flat mid-band slip for the NSE screen instead of per-trade PIT ranks.
`reprice_nse_pit` does the real tiered pricing and is run on the winner only --
running it across a 36-cell grid buys nothing when the screen already kills or
clears a cell by 10+ bps.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from engine import costs as ecosts  # noqa: E402

NOTIONAL = 1e5

FEES_FUT_BPS = ecosts.futures_rt(NOTIONAL, NOTIONAL) / NOTIONAL * 1e4  # 10.35

FX_PAIRS = {  # pair -> (round-trip pips, pip size)  -- PREREG-I24 section 4, locked
    "EURUSD": (1.2, 1e-4), "GBPUSD": (1.5, 1e-4), "USDJPY": (1.2, 1e-2),
    "USDCHF": (1.4, 1e-4), "AUDUSD": (1.5, 1e-4), "USDCAD": (1.6, 1e-4),
    "NZDUSD": (2.0, 1e-4), "EURJPY": (2.0, 1e-2), "EURGBP": (1.8, 1e-4),
    "GBPJPY": (2.5, 1e-2),
}

CRYPTO_RT_BPS = 16.0          # crypto_costs.directional_round_trip(HOUSE_PER_LEG)
NSE_STOCK_SLIP_BPS = 8.0      # per side, mid-band of i6_costs.TIERS
NSE_INDEX_SLIP_BPS = 2.0      # per side


def rt_bps(market, sym, price):
    """Round-trip cost in bps of notional for one trade."""
    if market == "fx":
        pips, pip = FX_PAIRS[sym]
        return pips * pip / price * 1e4
    if market == "crypto":
        return CRYPTO_RT_BPS
    if market == "nse_index":
        return FEES_FUT_BPS + 2 * NSE_INDEX_SLIP_BPS
    if market == "nse_stock":
        return FEES_FUT_BPS + 2 * NSE_STOCK_SLIP_BPS
    raise ValueError(market)


def stress_mult(market):
    """Cost multiplier the eligibility read uses (I24 convention for FX)."""
    return 1.5


def _demo():
    assert 10.0 < FEES_FUT_BPS < 11.0, FEES_FUT_BPS
    assert abs(rt_bps("fx", "EURUSD", 1.10) - 1.09) < 0.02
    assert abs(rt_bps("fx", "USDJPY", 150.0) - 0.80) < 0.02
    assert rt_bps("crypto", "BTCUSDT", 60000) == 16.0
    assert 26.0 < rt_bps("nse_stock", "RELIANCE", 2500) < 26.6
    assert 14.0 < rt_bps("nse_index", "NIFTY", 22000) < 14.6
    print(f"fees_fut={FEES_FUT_BPS:.2f}bps  "
          f"nse_stock={rt_bps('nse_stock','X',2500):.2f}  "
          f"nse_index={rt_bps('nse_index','NIFTY',22000):.2f}  "
          f"crypto=16.00  fx(EURUSD@1.10)={rt_bps('fx','EURUSD',1.10):.2f}")
    print("i25_costs ok")


if __name__ == "__main__":
    _demo()
