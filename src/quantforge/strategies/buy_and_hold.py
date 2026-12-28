"""A minimal strategy that buys once and then holds."""

from __future__ import annotations

import math
from numbers import Real

from quantforge.events import Event, MarketEvent, OrderEvent, Side
from quantforge.strategies.strategy import Strategy


class BuyAndHold(Strategy):
    """Submit one buy market order on the first bar, then hold the position."""

    def __init__(self, quantity: float) -> None:
        if (
            isinstance(quantity, bool)
            or not isinstance(quantity, Real)
            or not math.isfinite(float(quantity))
            or float(quantity) <= 0
        ):
            raise ValueError(f"quantity must be finite and greater than 0, got {quantity!r}")
        self._quantity: float = float(quantity)
        self._submitted: bool = False

    @property
    def submitted(self) -> bool:
        """Whether this strategy has emitted its buy order."""
        return self._submitted

    def on_market(self, bar: MarketEvent) -> list[Event]:
        """Return the first buy order once, and no further orders."""
        if self._submitted:
            return []
        self._submitted = True
        return [OrderEvent(bar.symbol, bar.timestamp, Side.BUY, self._quantity)]
