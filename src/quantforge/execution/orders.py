"""Orders and their lifecycle.

An :class:`~quantforge.events.OrderEvent` is a *request*. An :class:`Order` is the
engine's record of what happened to that request: how much of it has been filled,
at what average price, and whether it is still open.

Lifecycle::

    PENDING ──fill──► PARTIALLY_FILLED ──fill──► FILLED
       │                    │
       ├──cancel───────────►├──cancel──► CANCELLED
       └──reject──► REJECTED

``FILLED``, ``CANCELLED`` and ``REJECTED`` are final: nothing can change an order
once it reaches one of them. A rejected order never received any fill, so an
order that has been partly filled can only be cancelled, not rejected.

Events carry no order id, so the order a fill belongs to is named explicitly by
whoever applies it (the broker, or :class:`~quantforge.execution.OrderManager`).
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum

from quantforge.events import FillEvent, MarketEvent, OrderEvent, OrderType, Side

#: Quantities within this distance of each other count as equal, so that a sum of
#: many small float fills still completes an order exactly.
QUANTITY_TOLERANCE = 1e-9


class OrderStatus(Enum):
    """Where an order is in its lifecycle."""

    PENDING = "PENDING"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"


FINAL_STATUSES = frozenset({OrderStatus.FILLED, OrderStatus.CANCELLED, OrderStatus.REJECTED})


class OrderStateError(Exception):
    """Raised when an order is asked to make a transition its status does not allow."""


class Order:
    """One order and everything that has happened to it.

    Create orders with :meth:`from_event`. The state can only change through
    :meth:`apply_fill`, :meth:`cancel` and :meth:`reject`, which enforce the
    lifecycle above.
    """

    __slots__ = (
        "_commission",
        "_created_at",
        "_filled_quantity",
        "_fills",
        "_id",
        "_limit_price",
        "_notional",
        "_order_type",
        "_quantity",
        "_reject_reason",
        "_side",
        "_status",
        "_symbol",
    )

    def __init__(
        self,
        order_id: int,
        symbol: str,
        side: Side,
        quantity: float,
        order_type: OrderType = OrderType.MARKET,
        limit_price: float | None = None,
        created_at: datetime | None = None,
    ) -> None:
        # Reuse OrderEvent's validation instead of repeating its rules here.
        template = OrderEvent(
            symbol,
            created_at if created_at is not None else datetime.min,
            side,
            quantity,
            order_type,
            limit_price,
        )
        self._id = order_id
        self._symbol = template.symbol
        self._side = template.side
        self._quantity = template.quantity
        self._order_type = template.order_type
        self._limit_price = template.limit_price
        self._created_at = template.timestamp
        self._status = OrderStatus.PENDING
        self._filled_quantity = 0.0
        self._notional = 0.0
        self._commission = 0.0
        self._reject_reason: str | None = None
        self._fills: list[FillEvent] = []

    @classmethod
    def from_event(cls, order_id: int, event: OrderEvent) -> Order:
        """Create a new ``PENDING`` order from an order request."""
        return cls(
            order_id,
            event.symbol,
            event.side,
            event.quantity,
            event.order_type,
            event.limit_price,
            event.timestamp,
        )

    # ---- read-only state -------------------------------------------------

    @property
    def id(self) -> int:
        return self._id

    @property
    def symbol(self) -> str:
        return self._symbol

    @property
    def side(self) -> Side:
        return self._side

    @property
    def quantity(self) -> float:
        """Total quantity requested."""
        return self._quantity

    @property
    def order_type(self) -> OrderType:
        return self._order_type

    @property
    def limit_price(self) -> float | None:
        return self._limit_price

    @property
    def created_at(self) -> datetime:
        return self._created_at

    @property
    def status(self) -> OrderStatus:
        return self._status

    @property
    def filled_quantity(self) -> float:
        return self._filled_quantity

    @property
    def remaining_quantity(self) -> float:
        """Quantity not yet filled. For a cancelled order this is what never executed."""
        return self._quantity - self._filled_quantity

    @property
    def average_fill_price(self) -> float | None:
        """Quantity-weighted average price of the fills so far, or ``None``."""
        if self._filled_quantity <= 0:
            return None
        return self._notional / self._filled_quantity

    @property
    def commission_paid(self) -> float:
        return self._commission

    @property
    def reject_reason(self) -> str | None:
        return self._reject_reason

    @property
    def fills(self) -> tuple[FillEvent, ...]:
        """Every fill applied to this order, in the order they happened."""
        return tuple(self._fills)

    @property
    def is_active(self) -> bool:
        """Whether the order can still receive fills."""
        return self._status not in FINAL_STATUSES

    @property
    def is_done(self) -> bool:
        return not self.is_active

    # ---- transitions -----------------------------------------------------

    def apply_fill(self, fill: FillEvent) -> None:
        """Record an execution against this order.

        Raises:
            OrderStateError: If the order is already filled, cancelled or rejected.
            ValueError: If the fill is for a different symbol or side, is larger
                than the remaining quantity, or breaks the order's limit price
                (a buy above it, or a sell below it).
        """
        if self._status in FINAL_STATUSES:
            raise OrderStateError(
                f"order {self._id} is {self._status.value} and cannot receive a fill"
            )
        if fill.symbol != self._symbol:
            raise ValueError(f"fill is for {fill.symbol}, order {self._id} is for {self._symbol}")
        if fill.side is not self._side:
            raise ValueError(
                f"fill side {fill.side.value} does not match order {self._id} side "
                f"{self._side.value}"
            )
        remaining = self._quantity - self._filled_quantity
        if fill.quantity > remaining + QUANTITY_TOLERANCE:
            raise ValueError(
                f"fill quantity {fill.quantity} exceeds the {remaining} remaining on "
                f"order {self._id}"
            )
        if self._order_type is OrderType.LIMIT and self._limit_price is not None:
            if self._side is Side.BUY and fill.fill_price > self._limit_price:
                raise ValueError(
                    f"buy fill at {fill.fill_price} is above the limit price {self._limit_price}"
                )
            if self._side is Side.SELL and fill.fill_price < self._limit_price:
                raise ValueError(
                    f"sell fill at {fill.fill_price} is below the limit price {self._limit_price}"
                )

        executed = min(fill.quantity, remaining)
        self._filled_quantity += executed
        self._notional += executed * fill.fill_price
        self._commission += fill.commission
        self._fills.append(fill)

        if self._quantity - self._filled_quantity <= QUANTITY_TOLERANCE:
            self._filled_quantity = self._quantity  # remove float dust
            self._status = OrderStatus.FILLED
        else:
            self._status = OrderStatus.PARTIALLY_FILLED

    def cancel(self) -> None:
        """Cancel the unfilled part of the order.

        Raises:
            OrderStateError: If the order is already filled, cancelled or rejected.
        """
        if self._status in FINAL_STATUSES:
            raise OrderStateError(
                f"order {self._id} is {self._status.value} and cannot be cancelled"
            )
        self._status = OrderStatus.CANCELLED

    def reject(self, reason: str) -> None:
        """Reject an order that has not been filled at all.

        Raises:
            OrderStateError: If the order is not ``PENDING``.
            ValueError: If ``reason`` is empty.
        """
        if not reason or not reason.strip():
            raise ValueError("a rejection needs a reason")
        if self._status is not OrderStatus.PENDING:
            raise OrderStateError(
                f"order {self._id} is {self._status.value}; only a PENDING order can be rejected"
            )
        self._status = OrderStatus.REJECTED
        self._reject_reason = reason.strip()

    def __repr__(self) -> str:
        return (
            f"Order(id={self._id}, {self._side.value} {self._quantity} {self._symbol} "
            f"{self._order_type.value}, status={self._status.value}, "
            f"filled={self._filled_quantity})"
        )


def limit_fill_price(order: Order, bar: MarketEvent) -> float | None:
    """Price at which a resting limit order would fill during ``bar``, or ``None``.

    Rules (deliberately simple and conservative):

    * A **buy** limit fills if the bar traded at or below the limit
      (``bar.low <= limit``). If the bar *opened* at or below the limit it fills at
      the open, which is better than the limit; otherwise it fills at the limit.
    * A **sell** limit is the mirror image (``bar.high >= limit``; fills at the
      open if the bar opened at or above the limit, otherwise at the limit).

    The bar's intra-bar path, traded volume and queue position are ignored, so
    this can be somewhat optimistic about large orders.

    Raises:
        ValueError: If ``order`` is not a limit order or the bar is for another symbol.
    """
    if order.order_type is not OrderType.LIMIT or order.limit_price is None:
        raise ValueError(f"order {order.id} is not a limit order")
    if bar.symbol != order.symbol:
        raise ValueError(f"bar is for {bar.symbol}, order {order.id} is for {order.symbol}")
    limit = order.limit_price
    if order.side is Side.BUY:
        if bar.low > limit:
            return None
        return min(bar.open, limit)
    if bar.high < limit:
        return None
    return max(bar.open, limit)