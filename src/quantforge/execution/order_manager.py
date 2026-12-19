"""Keeps track of every order submitted to the simulated broker."""

from __future__ import annotations

from quantforge.events import FillEvent, OrderEvent
from quantforge.execution.orders import Order


class OrderManager:
    """Creates orders from requests and looks them up by id.

    Ids are whole numbers starting at 1 and are never reused. The manager holds
    live :class:`Order` objects, so an order that is cancelled or filled directly
    is seen as such by every manager method.
    """

    def __init__(self) -> None:
        self._orders: dict[int, Order] = {}
        self._next_id = 1

    def submit(self, event: OrderEvent) -> Order:
        """Record a new ``PENDING`` order for ``event`` and return it.

        Raises:
            TypeError: If ``event`` is not an :class:`OrderEvent`.
        """
        if not isinstance(event, OrderEvent):
            raise TypeError(f"expected an OrderEvent, got {type(event).__name__}")
        order = Order.from_event(self._next_id, event)
        self._orders[order.id] = order
        self._next_id += 1
        return order

    def get(self, order_id: int) -> Order:
        """Return the order with this id.

        Raises:
            KeyError: If there is no such order.
        """
        try:
            return self._orders[order_id]
        except KeyError:
            raise KeyError(f"no order with id {order_id}") from None

    def all_orders(self) -> list[Order]:
        """Every order ever submitted, oldest first."""
        return list(self._orders.values())

    def active_orders(self, symbol: str | None = None) -> list[Order]:
        """Orders that can still be filled, oldest first, optionally for one symbol."""
        return [
            order
            for order in self._orders.values()
            if order.is_active and (symbol is None or order.symbol == symbol)
        ]

    def apply_fill(self, order_id: int, fill: FillEvent) -> Order:
        """Apply ``fill`` to the named order and return it."""
        order = self.get(order_id)
        order.apply_fill(fill)
        return order

    def cancel(self, order_id: int) -> Order:
        """Cancel the named order and return it."""
        order = self.get(order_id)
        order.cancel()
        return order

    def reject(self, order_id: int, reason: str) -> Order:
        """Reject the named order and return it."""
        order = self.get(order_id)
        order.reject(reason)
        return order

    def cancel_all(self, symbol: str | None = None) -> list[Order]:
        """Cancel every active order (optionally for one symbol); return those cancelled."""
        cancelled = self.active_orders(symbol)
        for order in cancelled:
            order.cancel()
        return cancelled

    def __len__(self) -> int:
        return len(self._orders)