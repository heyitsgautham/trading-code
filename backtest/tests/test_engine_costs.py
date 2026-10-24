"""Cost routes in backtest/engine/costs.py.

These are parity-critical ports of the old scripts, so the tests pin the
formulas to hand-computed rupee amounts rather than re-deriving them.
"""

import pytest

from engine import costs


def test_intraday_equity_fill_charges_stt_on_sell_and_stamp_on_buy():
    v = 100_000.0
    buy = costs.intraday_equity_fill(v, is_buy=True)
    sell = costs.intraday_equity_fill(v, is_buy=False)
    txn = v * (costs.EXCH_TXN + costs.SEBI_FEE)
    gst = costs.GST_RATE * (costs.BROKERAGE_FLAT + txn)
    assert buy == pytest.approx(15 + txn + v * costs.STAMP_BUY + gst)
    assert sell == pytest.approx(15 + txn + v * costs.STT_SELL + gst)
    assert sell - buy == pytest.approx(v * (costs.STT_SELL - costs.STAMP_BUY))


def test_futures_rt_on_one_lakh_is_about_ten_bps():
    # i25_costs quotes 10.35 bps for a Rs 1L round trip; keep the two in step
    rt = costs.futures_rt(1e5, 1e5)
    assert rt / 1e5 * 1e4 == pytest.approx(10.35, abs=0.01)


def test_futures_rt_caps_brokerage_at_twenty_per_order():
    small = costs.futures_rt(10_000, 10_000)  # 0.03% = Rs 3 per order
    big = costs.futures_rt(1e7, 1e7)  # 0.03% would be Rs 3000, capped at 20
    stt_small, stt_big = 0.0005 * 10_000, 0.0005 * 1e7
    assert small - stt_small < 20
    assert big - stt_big < 40 + 0.0001 * 2e7  # brokerage capped, rest is pro-rata


@pytest.mark.parametrize(
    "fn",
    [costs.futures_rt, costs.futures_flat15_rt, costs.delivery_btst_rt, costs.options_premium_rt],
)
def test_roundtrip_costs_grow_with_traded_value(fn):
    assert 0 < fn(1e4, 1e4) < fn(1e5, 1e5) < fn(1e6, 1e6)


def test_delivery_is_dearer_than_futures():
    assert costs.delivery_btst_rt(1e5, 1e5) > costs.futures_flat15_rt(1e5, 1e5)


def test_route_lookup_and_style():
    assert costs.route("futures")["style"] == "roundtrip"
    assert costs.route("intraday_equity")["style"] == "fill"
    with pytest.raises(ValueError, match="unknown cost route"):
        costs.route("gross_only")
