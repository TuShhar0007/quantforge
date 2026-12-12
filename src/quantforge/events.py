"""Event types that flow through the quantforge engine.

The engine is event-driven: market data arrives as :class:`MarketEvent`,
strategies emit :class:`SignalEvent`, the portfolio turns signals into
:class:`OrderEvent`, and the broker reports executions as :class:`FillEvent`.

All events are immutable (frozen) and validate their fields on construction,
so an invalid event can never enter the engine.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class Side(Enum):
    """Direction of an order or fill."""

    BUY = "BUY"
    SELL = "SELL"


class OrderType(Enum):
    """Supported order types."""

    MARKET = "MARKET"
    LIMIT = "LIMIT"


class SignalDirection(Enum):
    """Target position direction expressed by a strategy."""

    LONG = "LONG"
    SHORT = "SHORT"
    FLAT = "FLAT"


def _require_symbol(symbol: str) -> None:
    if not symbol or not symbol.strip():
        raise ValueError("symbol must be a non-empty string")


def _require_positive(name: str, value: float) -> None:
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a finite number greater than 0, got {value!r}")


def _require_non_negative(name: str, value: float) -> None:
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be a finite number >= 0, got {value!r}")


@dataclass(frozen=True, slots=True)
class MarketEvent:
    """One OHLCV bar for a single symbol.

    Raises:
        ValueError: If the symbol is empty, any price is not a positive finite
            number, volume is negative or non-finite, or the bar is internally
            inconsistent (``high`` below ``low``, ``open`` or ``close``).
    """

    symbol: str
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float

    def __post_init__(self) -> None:
        _require_symbol(self.symbol)
        _require_positive("open", self.open)
        _require_positive("high", self.high)
        _require_positive("low", self.low)
        _require_positive("close", self.close)
        _require_non_negative("volume", self.volume)
        if self.high < self.low:
            raise ValueError(f"high ({self.high}) must not be below low ({self.low})")
        if self.high < max(self.open, self.close):
            raise ValueError(
                f"high ({self.high}) must be >= open ({self.open}) and close ({self.close})"
            )
        if self.low > min(self.open, self.close):
            raise ValueError(
                f"low ({self.low}) must be <= open ({self.open}) and close ({self.close})"
            )


@dataclass(frozen=True, slots=True)
class SignalEvent:
    """A strategy's desired position for a symbol.

    Attributes:
        direction: Whether the strategy wants to be long, short or flat.
        strength: Conviction between 0 and 1 (inclusive). Used by the portfolio
            to size the position; defaults to full conviction.

    Raises:
        ValueError: If the symbol is empty or ``strength`` is outside [0, 1].
    """

    symbol: str
    timestamp: datetime
    direction: SignalDirection
    strength: float = 1.0

    def __post_init__(self) -> None:
        _require_symbol(self.symbol)
        if not math.isfinite(self.strength) or not 0.0 <= self.strength <= 1.0:
            raise ValueError(f"strength must be between 0 and 1, got {self.strength!r}")


@dataclass(frozen=True, slots=True)
class OrderEvent:
    """A request to buy or sell, sent from the portfolio to the broker.

    Attributes:
        quantity: Number of units, always positive; ``side`` carries direction.
        limit_price: Required for limit orders, forbidden for market orders.

    Raises:
        ValueError: If the symbol is empty, quantity is not positive, a limit
            order has no positive limit price, or a market order has one.
    """

    symbol: str
    timestamp: datetime
    side: Side
    quantity: float
    order_type: OrderType = OrderType.MARKET
    limit_price: float | None = None

    def __post_init__(self) -> None:
        _require_symbol(self.symbol)
        _require_positive("quantity", self.quantity)
        if self.order_type is OrderType.LIMIT:
            if self.limit_price is None:
                raise ValueError("limit orders require a limit_price")
            _require_positive("limit_price", self.limit_price)
        elif self.limit_price is not None:
            raise ValueError("market orders must not have a limit_price")


@dataclass(frozen=True, slots=True)
class FillEvent:
    """A completed (or partially completed) execution reported by the broker.

    Attributes:
        quantity: Units executed, always positive; ``side`` carries direction.
        fill_price: Actual execution price, after slippage.
        commission: Total fees paid for this fill, never negative.

    Raises:
        ValueError: If the symbol is empty, quantity or price is not positive,
            or commission is negative.
    """

    symbol: str
    timestamp: datetime
    side: Side
    quantity: float
    fill_price: float
    commission: float = 0.0

    def __post_init__(self) -> None:
        _require_symbol(self.symbol)
        _require_positive("quantity", self.quantity)
        _require_positive("fill_price", self.fill_price)
        _require_non_negative("commission", self.commission)


Event = MarketEvent | SignalEvent | OrderEvent | FillEvent
"""Union of every event type the engine's queue can carry."""