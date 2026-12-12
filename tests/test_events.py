"""Tests for quantforge.events."""

from __future__ import annotations

import math
from dataclasses import FrozenInstanceError
from datetime import datetime
from typing import Any

import pytest

from quantforge.events import (
    FillEvent,
    MarketEvent,
    OrderEvent,
    OrderType,
    Side,
    SignalDirection,
    SignalEvent,
)

TS = datetime(2024, 1, 2, 9, 15)


def make_bar(**overrides: Any) -> MarketEvent:
    fields: dict[str, Any] = {
        "symbol": "AAPL",
        "timestamp": TS,
        "open": 100.0,
        "high": 105.0,
        "low": 99.0,
        "close": 103.0,
        "volume": 1_000.0,
    }
    fields.update(overrides)
    return MarketEvent(**fields)


# --------------------------------------------------------------------------
# MarketEvent
# --------------------------------------------------------------------------


class TestMarketEvent:
    def test_valid_bar(self) -> None:
        bar = make_bar()
        assert bar.symbol == "AAPL"
        assert bar.timestamp == TS
        assert (bar.open, bar.high, bar.low, bar.close) == (100.0, 105.0, 99.0, 103.0)
        assert bar.volume == 1_000.0

    def test_zero_volume_allowed(self) -> None:
        assert make_bar(volume=0.0).volume == 0.0

    def test_flat_bar_allowed(self) -> None:
        bar = make_bar(open=50.0, high=50.0, low=50.0, close=50.0)
        assert bar.high == bar.low == 50.0

    def test_is_frozen(self) -> None:
        bar = make_bar()
        with pytest.raises(FrozenInstanceError):
            bar.close = 1.0  # type: ignore[misc]

    def test_equal_bars_are_equal_and_hashable(self) -> None:
        assert make_bar() == make_bar()
        assert hash(make_bar()) == hash(make_bar())

    @pytest.mark.parametrize("symbol", ["", "   "])
    def test_rejects_empty_symbol(self, symbol: str) -> None:
        with pytest.raises(ValueError, match="symbol"):
            make_bar(symbol=symbol)

    @pytest.mark.parametrize("field", ["open", "high", "low", "close"])
    @pytest.mark.parametrize("bad", [0.0, -1.0, math.nan, math.inf])
    def test_rejects_non_positive_or_non_finite_prices(self, field: str, bad: float) -> None:
        with pytest.raises(ValueError, match=field):
            make_bar(**{field: bad})

    @pytest.mark.parametrize("bad", [-0.01, -1_000.0, math.nan, math.inf])
    def test_rejects_invalid_volume(self, bad: float) -> None:
        with pytest.raises(ValueError, match="volume"):
            make_bar(volume=bad)

    def test_rejects_high_below_low(self) -> None:
        with pytest.raises(ValueError, match="high"):
            make_bar(high=98.0, low=99.0, open=98.5, close=98.5)

    def test_rejects_high_below_open_or_close(self) -> None:
        with pytest.raises(ValueError, match="high"):
            make_bar(high=102.0)  # close is 103
        with pytest.raises(ValueError, match="high"):
            make_bar(high=99.5, low=99.0, open=100.0, close=99.2)

    def test_rejects_low_above_open_or_close(self) -> None:
        with pytest.raises(ValueError, match="low"):
            make_bar(low=101.0)  # open is 100


# --------------------------------------------------------------------------
# SignalEvent
# --------------------------------------------------------------------------


class TestSignalEvent:
    def test_defaults_to_full_strength(self) -> None:
        signal = SignalEvent("AAPL", TS, SignalDirection.LONG)
        assert signal.strength == 1.0

    @pytest.mark.parametrize("strength", [0.0, 0.5, 1.0])
    def test_valid_strength_bounds(self, strength: float) -> None:
        assert SignalEvent("AAPL", TS, SignalDirection.FLAT, strength).strength == strength

    @pytest.mark.parametrize("strength", [-0.1, 1.1, math.nan, math.inf])
    def test_rejects_invalid_strength(self, strength: float) -> None:
        with pytest.raises(ValueError, match="strength"):
            SignalEvent("AAPL", TS, SignalDirection.SHORT, strength)

    def test_rejects_empty_symbol(self) -> None:
        with pytest.raises(ValueError, match="symbol"):
            SignalEvent("", TS, SignalDirection.LONG)

    def test_is_frozen(self) -> None:
        signal = SignalEvent("AAPL", TS, SignalDirection.LONG)
        with pytest.raises(FrozenInstanceError):
            signal.strength = 0.1  # type: ignore[misc]


# --------------------------------------------------------------------------
# OrderEvent
# --------------------------------------------------------------------------


class TestOrderEvent:
    def test_market_order_defaults(self) -> None:
        order = OrderEvent("AAPL", TS, Side.BUY, 10)
        assert order.order_type is OrderType.MARKET
        assert order.limit_price is None

    def test_valid_limit_order(self) -> None:
        order = OrderEvent("AAPL", TS, Side.SELL, 5, OrderType.LIMIT, limit_price=101.5)
        assert order.limit_price == 101.5

    @pytest.mark.parametrize("quantity", [0.0, -5.0, math.nan, math.inf])
    def test_rejects_invalid_quantity(self, quantity: float) -> None:
        with pytest.raises(ValueError, match="quantity"):
            OrderEvent("AAPL", TS, Side.BUY, quantity)

    def test_limit_order_requires_limit_price(self) -> None:
        with pytest.raises(ValueError, match="limit_price"):
            OrderEvent("AAPL", TS, Side.BUY, 1, OrderType.LIMIT)

    @pytest.mark.parametrize("price", [0.0, -1.0, math.nan])
    def test_limit_order_rejects_bad_limit_price(self, price: float) -> None:
        with pytest.raises(ValueError, match="limit_price"):
            OrderEvent("AAPL", TS, Side.BUY, 1, OrderType.LIMIT, price)

    def test_market_order_rejects_limit_price(self) -> None:
        with pytest.raises(ValueError, match="market orders"):
            OrderEvent("AAPL", TS, Side.BUY, 1, OrderType.MARKET, 100.0)

    def test_rejects_empty_symbol(self) -> None:
        with pytest.raises(ValueError, match="symbol"):
            OrderEvent(" ", TS, Side.BUY, 1)

    def test_is_frozen(self) -> None:
        order = OrderEvent("AAPL", TS, Side.BUY, 1)
        with pytest.raises(FrozenInstanceError):
            order.quantity = 2  # type: ignore[misc]


# --------------------------------------------------------------------------
# FillEvent
# --------------------------------------------------------------------------


class TestFillEvent:
    def test_valid_fill_defaults_to_zero_commission(self) -> None:
        fill = FillEvent("AAPL", TS, Side.BUY, 10, 100.25)
        assert fill.commission == 0.0

    def test_valid_fill_with_commission(self) -> None:
        fill = FillEvent("AAPL", TS, Side.SELL, 10, 100.25, commission=1.5)
        assert fill.commission == 1.5

    @pytest.mark.parametrize("quantity", [0.0, -1.0, math.nan])
    def test_rejects_invalid_quantity(self, quantity: float) -> None:
        with pytest.raises(ValueError, match="quantity"):
            FillEvent("AAPL", TS, Side.BUY, quantity, 100.0)

    @pytest.mark.parametrize("price", [0.0, -100.0, math.nan, math.inf])
    def test_rejects_invalid_fill_price(self, price: float) -> None:
        with pytest.raises(ValueError, match="fill_price"):
            FillEvent("AAPL", TS, Side.BUY, 1, price)

    @pytest.mark.parametrize("commission", [-0.01, math.nan, math.inf])
    def test_rejects_invalid_commission(self, commission: float) -> None:
        with pytest.raises(ValueError, match="commission"):
            FillEvent("AAPL", TS, Side.BUY, 1, 100.0, commission)

    def test_rejects_empty_symbol(self) -> None:
        with pytest.raises(ValueError, match="symbol"):
            FillEvent("", TS, Side.BUY, 1, 100.0)

    def test_is_frozen(self) -> None:
        fill = FillEvent("AAPL", TS, Side.BUY, 1, 100.0)
        with pytest.raises(FrozenInstanceError):
            fill.fill_price = 1.0  # type: ignore[misc]
            