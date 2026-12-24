"""Tests for built-in strategies."""

from __future__ import annotations

from datetime import datetime

import pytest

from quantforge.events import MarketEvent, Side
from quantforge.strategies import BuyAndHold


def market_event(symbol: str = "AAPL") -> MarketEvent:
    return MarketEvent(
        symbol,
        datetime(2024, 1, 1),
        100.0,
        102.0,
        99.0,
        101.0,
        1_000.0,
    )


def test_buy_and_hold_emits_one_buy_order_then_stops() -> None:
    strategy = BuyAndHold(2.5)

    orders = strategy.on_market(market_event())
    assert len(orders) == 1
    assert orders[0].symbol == "AAPL"
    assert orders[0].side is Side.BUY
    assert orders[0].quantity == 2.5
    assert strategy.submitted
    assert strategy.on_market(market_event()) == []


@pytest.mark.parametrize("quantity", [0.0, -1.0, float("inf"), float("nan"), True])
def test_buy_and_hold_rejects_invalid_quantity(quantity: float) -> None:
    with pytest.raises(ValueError, match="quantity"):
        BuyAndHold(quantity)
