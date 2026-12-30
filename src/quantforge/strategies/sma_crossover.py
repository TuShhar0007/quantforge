"""Simple moving-average crossover strategy."""

from __future__ import annotations

import math
from numbers import Real

from quantforge.events import Event, MarketEvent, OrderEvent, Side
from quantforge.strategies.strategy import Strategy, StrategyContext


class SMACrossover(Strategy):
    """Trade long on bullish close-price SMA crosses and exit on bearish crosses."""

    def __init__(self, fast_window: int, slow_window: int, quantity: float) -> None:
        if (
            isinstance(fast_window, bool)
            or not isinstance(fast_window, int)
            or fast_window <= 0
        ):
            raise ValueError("fast_window must be a positive integer")
        if (
            isinstance(slow_window, bool)
            or not isinstance(slow_window, int)
            or slow_window <= 0
        ):
            raise ValueError("slow_window must be a positive integer")
        if fast_window >= slow_window:
            raise ValueError("fast_window must be less than slow_window")
        if (
            isinstance(quantity, bool)
            or not isinstance(quantity, Real)
            or not math.isfinite(float(quantity))
            or float(quantity) <= 0
        ):
            raise ValueError(f"quantity must be finite and greater than 0, got {quantity!r}")

        self._fast_window: int = fast_window
        self._slow_window: int = slow_window
        self._quantity: float = float(quantity)
        self._is_long: bool = False

    def on_market(self, bar: MarketEvent, context: StrategyContext) -> list[Event]:
        """Evaluate confirmed current/prior SMA crosses and emit market orders."""
        if context.current_bar != bar:
            raise ValueError("strategy context must end with the current market event")

        closes: tuple[float, ...] = tuple(item.close for item in context.history)
        if len(closes) < self._slow_window + 1:
            return []

        previous_fast = sum(closes[-self._fast_window - 1 : -1], 0.0) / self._fast_window
        previous_slow = sum(closes[-self._slow_window - 1 : -1], 0.0) / self._slow_window
        current_fast = sum(closes[-self._fast_window :], 0.0) / self._fast_window
        current_slow = sum(closes[-self._slow_window :], 0.0) / self._slow_window

        if previous_fast <= previous_slow and current_fast > current_slow and not self._is_long:
            self._is_long = True
            return [OrderEvent(bar.symbol, bar.timestamp, Side.BUY, self._quantity)]
        if previous_fast >= previous_slow and current_fast < current_slow and self._is_long:
            self._is_long = False
            return [OrderEvent(bar.symbol, bar.timestamp, Side.SELL, self._quantity)]
        return []
