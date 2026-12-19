"""Tests for quantforge.execution.order_manager."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest

from quantforge.events import FillEvent, MarketEvent, OrderEvent, Side
from quantforge.execution import OrderManager, OrderStateError, OrderStatus

TS = datetime(2024, 1, 2, 9, 15)


def request(symbol: str = "AAPL", quantity: float = 10, side: Side = Side.BUY) -> OrderEvent:
    return OrderEvent(symbol, TS, side, quantity)


def fill(symbol: str = "AAPL", quantity: float = 10, side: Side = Side.BUY) -> FillEvent:
    return FillEvent(symbol, TS, side, quantity, 100.0)


class TestSubmit:
    def test_submit_creates_a_pending_order(self) -> None:
        manager = OrderManager()
        order = manager.submit(request())
        assert order.status is OrderStatus.PENDING
        assert (order.symbol, order.side, order.quantity) == ("AAPL", Side.BUY, 10)
        assert len(manager) == 1

    def test_ids_start_at_one_and_increase(self) -> None:
        manager = OrderManager()
        ids = [manager.submit(request()).id for _ in range(4)]
        assert ids == [1, 2, 3, 4]

    def test_ids_are_not_reused_after_cancellation(self) -> None:
        manager = OrderManager()
        first = manager.submit(request())
        manager.cancel(first.id)
        assert manager.submit(request()).id == 2

    def test_separate_managers_have_separate_id_sequences(self) -> None:
        assert OrderManager().submit(request()).id == 1
        assert OrderManager().submit(request()).id == 1

    @pytest.mark.parametrize("bad", ["order", 1, None, MarketEvent])
    def test_submit_rejects_non_order_events(self, bad: Any) -> None:
        manager = OrderManager()
        with pytest.raises(TypeError, match="OrderEvent"):
            manager.submit(bad)
        assert len(manager) == 0

    def test_submit_rejects_other_event_types(self) -> None:
        bar = MarketEvent("AAPL", TS, 100.0, 101.0, 99.0, 100.5, 1000.0)
        with pytest.raises(TypeError, match="MarketEvent"):
            OrderManager().submit(bar)  # type: ignore[arg-type]


class TestLookup:
    def test_get_returns_the_same_live_object(self) -> None:
        manager = OrderManager()
        order = manager.submit(request())
        assert manager.get(order.id) is order

    @pytest.mark.parametrize("missing", [0, 2, -1, 99])
    def test_get_unknown_id_raises_key_error(self, missing: int) -> None:
        manager = OrderManager()
        manager.submit(request())
        with pytest.raises(KeyError, match=f"no order with id {missing}"):
            manager.get(missing)

    def test_all_orders_lists_everything_oldest_first(self) -> None:
        manager = OrderManager()
        orders = [manager.submit(request(quantity=q)) for q in (1, 2, 3)]
        manager.cancel(orders[1].id)
        assert manager.all_orders() == orders

    def test_all_orders_returns_a_copy(self) -> None:
        manager = OrderManager()
        manager.submit(request())
        manager.all_orders().clear()
        assert len(manager.all_orders()) == 1


class TestActiveOrders:
    def test_only_active_orders_are_listed_in_submission_order(self) -> None:
        manager = OrderManager()
        a = manager.submit(request(quantity=10))
        b = manager.submit(request(quantity=20))
        c = manager.submit(request(quantity=30))
        d = manager.submit(request(quantity=40))
        manager.apply_fill(a.id, fill(quantity=10))  # filled
        manager.cancel(b.id)  # cancelled
        manager.apply_fill(c.id, fill(quantity=5))  # partially filled: still active
        assert manager.active_orders() == [c, d]

    def test_filter_by_symbol(self) -> None:
        manager = OrderManager()
        apple = manager.submit(request("AAPL"))
        manager.submit(request("MSFT"))
        assert manager.active_orders("AAPL") == [apple]
        assert manager.active_orders("TSLA") == []

    def test_an_order_finished_directly_is_seen_as_inactive(self) -> None:
        manager = OrderManager()
        order = manager.submit(request())
        order.cancel()  # not through the manager
        assert manager.active_orders() == []

    def test_empty_manager(self) -> None:
        manager = OrderManager()
        assert manager.active_orders() == []
        assert manager.all_orders() == []
        assert len(manager) == 0


class TestApplyingFills:
    def test_fill_is_routed_to_the_named_order_only(self) -> None:
        manager = OrderManager()
        first = manager.submit(request(quantity=10))
        second = manager.submit(request(quantity=10))
        returned = manager.apply_fill(second.id, fill(quantity=4))
        assert returned is second
        assert second.filled_quantity == 4
        assert first.filled_quantity == 0

    def test_a_full_fill_finishes_the_order(self) -> None:
        manager = OrderManager()
        order = manager.submit(request(quantity=10))
        manager.apply_fill(order.id, fill(quantity=10))
        assert order.status is OrderStatus.FILLED
        assert manager.active_orders() == []

    def test_invalid_fill_propagates_and_changes_nothing(self) -> None:
        manager = OrderManager()
        order = manager.submit(request(quantity=10))
        with pytest.raises(ValueError, match="exceeds"):
            manager.apply_fill(order.id, fill(quantity=11))
        with pytest.raises(ValueError, match="MSFT"):
            manager.apply_fill(order.id, fill(symbol="MSFT"))
        assert order.filled_quantity == 0
        assert order.status is OrderStatus.PENDING

    def test_fill_for_an_unknown_order_raises_key_error(self) -> None:
        with pytest.raises(KeyError):
            OrderManager().apply_fill(5, fill())

    def test_fill_for_a_finished_order_raises_state_error(self) -> None:
        manager = OrderManager()
        order = manager.submit(request())
        manager.cancel(order.id)
        with pytest.raises(OrderStateError):
            manager.apply_fill(order.id, fill())


class TestCancelAndReject:
    def test_cancel_returns_the_cancelled_order(self) -> None:
        manager = OrderManager()
        order = manager.submit(request())
        assert manager.cancel(order.id) is order
        assert order.status is OrderStatus.CANCELLED

    def test_cancel_unknown_id(self) -> None:
        with pytest.raises(KeyError):
            OrderManager().cancel(1)

    def test_cancel_twice_raises_state_error(self) -> None:
        manager = OrderManager()
        order = manager.submit(request())
        manager.cancel(order.id)
        with pytest.raises(OrderStateError):
            manager.cancel(order.id)

    def test_reject_records_the_reason(self) -> None:
        manager = OrderManager()
        order = manager.submit(request())
        assert manager.reject(order.id, "not enough cash") is order
        assert order.status is OrderStatus.REJECTED
        assert order.reject_reason == "not enough cash"

    def test_reject_needs_a_reason(self) -> None:
        manager = OrderManager()
        order = manager.submit(request())
        with pytest.raises(ValueError, match="reason"):
            manager.reject(order.id, "")
        assert order.status is OrderStatus.PENDING


class TestCancelAll:
    def test_cancels_every_active_order_and_returns_them(self) -> None:
        manager = OrderManager()
        a = manager.submit(request("AAPL"))
        b = manager.submit(request("MSFT"))
        done = manager.submit(request("AAPL", quantity=5))
        manager.apply_fill(done.id, fill(quantity=5))
        cancelled = manager.cancel_all()
        assert cancelled == [a, b]
        assert a.status is OrderStatus.CANCELLED and b.status is OrderStatus.CANCELLED
        assert done.status is OrderStatus.FILLED  # finished orders are left alone
        assert manager.active_orders() == []

    def test_cancel_all_for_one_symbol(self) -> None:
        manager = OrderManager()
        apple = manager.submit(request("AAPL"))
        msft = manager.submit(request("MSFT"))
        assert manager.cancel_all("AAPL") == [apple]
        assert apple.status is OrderStatus.CANCELLED
        assert msft.status is OrderStatus.PENDING

    def test_cancel_all_keeps_partial_fills(self) -> None:
        manager = OrderManager()
        order = manager.submit(request(quantity=10))
        manager.apply_fill(order.id, fill(quantity=3))
        manager.cancel_all()
        assert order.status is OrderStatus.CANCELLED
        assert order.filled_quantity == 3

    def test_cancel_all_with_nothing_active(self) -> None:
        assert OrderManager().cancel_all() == []

