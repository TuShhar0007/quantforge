"""Immutable position snapshots."""

from __future__ import annotations

from dataclasses import dataclass

FLAT_TOLERANCE = 1e-9


@dataclass(frozen=True, slots=True)
class Position:
    """A read-only snapshot of one symbol's position."""

    symbol: str
    quantity: float
    average_cost: float
    realised_pnl: float
    last_price: float

    @property
    def market_value(self) -> float:
        """Current marked value of the position."""
        return self.quantity * self.last_price

    @property
    def unrealised_pnl(self) -> float:
        """Unrealised profit or loss at the latest marked price."""
        if self.is_flat:
            return 0.0
        return self.quantity * (self.last_price - self.average_cost)

    @property
    def is_flat(self) -> bool:
        """Whether quantity is zero within the portfolio's flat tolerance."""
        return abs(self.quantity) <= FLAT_TOLERANCE

