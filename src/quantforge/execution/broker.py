"""A simulated broker that turns order requests into fills.

The broker listens to two kinds of event:

* ``OrderEvent``: the request is recorded as a pending order. Nothing fills yet.
* ``MarketEvent``: pending orders are tried against the new bar, and any fills are
  *returned* as ``FillEvent``s for the engine to queue.

**Fill timing.** A strategy sees bar ``t``'s close before it decides, so its order
can never trade on bar ``t``. The broker only fills an order on a bar whose timestamp
is strictly later than the order's ``created_at``. This is checked explicitly here,
and the engine adds a second, structural protection: an order returned from a handler
is submitted only after every handler for the current bar has finished, so the
broker's fill step for that bar has already run.

This relies on orders being stamped with the time of the bar that produced them. An
order stamped with an *earlier* time and handed to :meth:`SimulatedBroker.on_order`
directly, before the broker's own ``on_market`` for that bar, would be filled on that
bar. Going through the engine's event flow avoids this.

**Prices.**

* A market order fills in full at the bar's open, moved by the slippage model and
  then clamped into the bar's ``[low, high]`` range (a trade cannot happen outside
  the range the bar actually traded in).
* A limit order fills at the price given by
  :func:`~quantforge.execution.orders.limit_fill_price` when the bar triggers it.
  No slippage is applied, because a limit order never fills worse than its limit.
* Traded volume is not modelled: orders fill in full.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from quantforge.events import FillEvent, MarketEvent, OrderEvent, OrderType
from quantforge.execution.costs import FeeModel, NoSlippage, SlippageModel, ZeroFee
from quantforge.execution.order_manager import OrderManager
from quantforge.execution.orders import Order, limit_fill_price

if TYPE_CHECKING:
    from quantforge.engine import Engine


class SimulatedBroker:
    """Fills orders against later bars, charging fees and slippage.

    Args:
        orders: Where orders live. A new :class:`OrderManager` is created if omitted.
            The manager is the single source of truth for order state.
        fee_model: Commission model (default: no fees).
        slippage_model: Slippage model for market orders (default: none).
    """

    def __init__(
        self,
        orders: OrderManager | None = None,
        fee_model: FeeModel | None = None,
        slippage_model: SlippageModel | None = None,
    ) -> None:
        self._orders = orders if orders is not None else OrderManager()
        self._fee_model: FeeModel = fee_model if fee_model is not None else ZeroFee()
        self._slippage_model: SlippageModel = (
            slippage_model if slippage_model is not None else NoSlippage()
        )

    @property
    def orders(self) -> OrderManager:
        """The order manager holding every order this broker has received."""
        return self._orders

    def attach(self, engine: Engine) -> None:
        """Register this broker's handlers with ``engine``."""
        engine.register(OrderEvent, self.on_order)
        engine.register(MarketEvent, self.on_market)

    def on_order(self, event: OrderEvent) -> None:
        """Record a new order request. It can only fill on a bar later than ``created_at``."""
        self._orders.submit(event)

    def on_market(self, bar: MarketEvent) -> list[FillEvent]:
        """Try to fill pending orders on ``bar``; return the resulting fills."""
        fills: list[FillEvent] = []
        for order in self._orders.active_orders(bar.symbol):
            if not self._may_fill_on(order, bar):
                continue
            price = self._execution_price(order, bar)
            if price is None:
                continue
            quantity = order.remaining_quantity
            fill = FillEvent(
                order.symbol,
                bar.timestamp,
                order.side,
                quantity,
                price,
                self._fee_model.commission(quantity, price),
            )
            self._orders.apply_fill(order.id, fill)
            fills.append(fill)
        return fills

    def cancel(self, order_id: int) -> Order:
        """Cancel the named order."""
        return self._orders.cancel(order_id)

    def cancel_all(self, symbol: str | None = None) -> list[Order]:
        """Cancel every open order (optionally for one symbol)."""
        return self._orders.cancel_all(symbol)

    # ---- internals -------------------------------------------------------

    @staticmethod
    def _may_fill_on(order: Order, bar: MarketEvent) -> bool:
        """An order can only trade on a bar strictly later than its creation time."""
        return bar.timestamp > order.created_at

    def _execution_price(self, order: Order, bar: MarketEvent) -> float | None:
        if order.order_type is OrderType.LIMIT:
            return limit_fill_price(order, bar)
        slipped = self._slippage_model.adjust(bar.open, order.side)
        return min(max(slipped, bar.low), bar.high)