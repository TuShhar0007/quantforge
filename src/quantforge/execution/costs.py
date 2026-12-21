"""Trading cost models: commissions and slippage.

Both kinds of model are small immutable objects that are checked when they are
created and are pure functions afterwards, so they are easy to test and to swap.

* A **fee model** answers "what commission does a fill of this size and price pay?"
* A **slippage model** answers "how much worse than the quoted price do I trade?"
  Slippage always works against the trader: buys pay more, sells receive less.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Protocol

from quantforge.events import Side

BPS_PER_UNIT = 10_000.0


def _require_non_negative(name: str, value: float) -> None:
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be a finite number >= 0, got {value!r}")


def _require_positive(name: str, value: float) -> None:
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a finite number greater than 0, got {value!r}")


class FeeModel(Protocol):
    """Anything that can price the commission for one fill."""

    def commission(self, quantity: float, price: float) -> float:
        """Commission for filling ``quantity`` units at ``price``. Never negative."""
        ...


class SlippageModel(Protocol):
    """Anything that can move a quoted price to the price actually traded."""

    def adjust(self, price: float, side: Side) -> float:
        """Price after slippage for an order on ``side``."""
        ...


@dataclass(frozen=True, slots=True)
class ZeroFee:
    """No commission."""

    def commission(self, quantity: float, price: float) -> float:
        _require_positive("quantity", quantity)
        _require_positive("price", price)
        return 0.0


@dataclass(frozen=True, slots=True)
class FixedFee:
    """A flat commission charged on every fill, whatever its size.

    Raises:
        ValueError: If ``per_order`` is negative or not finite.
    """

    per_order: float

    def __post_init__(self) -> None:
        _require_non_negative("per_order", self.per_order)

    def commission(self, quantity: float, price: float) -> float:
        _require_positive("quantity", quantity)
        _require_positive("price", price)
        return self.per_order


@dataclass(frozen=True, slots=True)
class PercentageFee:
    """A commission of ``bps`` basis points of the traded value, with a minimum.

    Traded value is ``quantity * price``; 100 basis points is 1%.

    Raises:
        ValueError: If ``bps`` or ``minimum`` is negative or not finite.
    """

    bps: float
    minimum: float = 0.0

    def __post_init__(self) -> None:
        _require_non_negative("bps", self.bps)
        _require_non_negative("minimum", self.minimum)

    def commission(self, quantity: float, price: float) -> float:
        _require_positive("quantity", quantity)
        _require_positive("price", price)
        return max(self.minimum, quantity * price * self.bps / BPS_PER_UNIT)


@dataclass(frozen=True, slots=True)
class NoSlippage:
    """Trade exactly at the quoted price."""

    def adjust(self, price: float, side: Side) -> float:
        _require_positive("price", price)
        return price


@dataclass(frozen=True, slots=True)
class BpsSlippage:
    """Trade ``bps`` basis points worse than the quoted price.

    A buy pays ``price * (1 + bps / 10000)`` and a sell receives
    ``price * (1 - bps / 10000)``.

    Raises:
        ValueError: If ``bps`` is negative, not finite, or 10000 or more (which
            could push a sell price to zero or below).
    """

    bps: float

    def __post_init__(self) -> None:
        _require_non_negative("bps", self.bps)
        if self.bps >= BPS_PER_UNIT:
            raise ValueError(f"bps must be below {BPS_PER_UNIT:g}, got {self.bps!r}")

    def adjust(self, price: float, side: Side) -> float:
        _require_positive("price", price)
        fraction = self.bps / BPS_PER_UNIT
        return price * (1 + fraction) if side is Side.BUY else price * (1 - fraction)