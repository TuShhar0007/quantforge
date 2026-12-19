"""Tests for quantforge.execution.orders."""

from __future__ import annotations

import itertools
import math
from datetime import datetime

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from quantforge.events import FillEvent, MarketEvent, OrderEvent, OrderType, Side
from quantforge.execution import (
    FINAL_STATUSES,
    Order,
    OrderStateError,
    OrderStatus,
    limit_fill_price,
)

TS = datetime(2024, 1, 2, 9, 15)


def market_order(quantity: float = 10, side: Side = Side.BUY) -> Order:
    return Order.from_event(1, OrderEvent("AAPL", TS, side, quantity))


def limit_order(limit: float = 100.0, quantity: float = 10, side: Side = Side.BUY) -> Order:
    event = OrderEvent("AAPL", TS, side, quantity, OrderType.LIMIT, limit)
    return Order.from_event(1, event)


def fill_for(
    order: Order, quantity: float, price: float = 100.0, commission: float = 0.0
) -> FillEvent:
    return FillEvent(order.symbol, TS, order.side, quantity, price, commission)


def bar(open_: float, high: float, low: float, close: float, symbol: str = "AAPL") -> MarketEvent:
    return MarketEvent(symbol, TS, open_, high, low, close, 1_000.0)


# --------------------------------------------------------------------------
# Creation
# --------------------------------------------------------------------------


class TestCreation:
    def test_new_order_is_pending_and_untouched(self) -> None:
        order = market_order(10)
        assert order.status is OrderStatus.PENDING
        assert order.filled_quantity == 0.0
        assert order.remaining_quantity == 10
        assert order.average_fill_price is None
        assert order.commission_paid == 0.0
        assert order.fills == ()
        assert order.reject_reason is None
        assert order.is_active and not order.is_done

    def test_from_event_copies_every_field(self) -> None:
        event = OrderEvent("MSFT", TS, Side.SELL, 5, OrderType.LIMIT, 250.5)
        order = Order.from_event(7, event)
        assert (order.id, order.symbol, order.side, order.quantity) == (7, "MSFT", Side.SELL, 5)
        assert order.order_type is OrderType.LIMIT
        assert order.limit_price == 250.5
        assert order.created_at == TS

    def test_market_order_has_no_limit_price(self) -> None:
        assert market_order().limit_price is None
        assert market_order().order_type is OrderType.MARKET

    @pytest.mark.parametrize("quantity", [0, -1, math.nan])
    def test_invalid_quantity_is_rejected_at_creation(self, quantity: float) -> None:
        with pytest.raises(ValueError, match="quantity"):
            Order(1, "AAPL", Side.BUY, quantity)

    def test_limit_order_needs_a_limit_price(self) -> None:
        with pytest.raises(ValueError, match="limit_price"):
            Order(1, "AAPL", Side.BUY, 1, OrderType.LIMIT)

    def test_market_order_cannot_have_a_limit_price(self) -> None:
        with pytest.raises(ValueError, match="market orders"):
            Order(1, "AAPL", Side.BUY, 1, OrderType.MARKET, 100.0)

    def test_state_cannot_be_assigned_from_outside(self) -> None:
        order = market_order()
        for name in ("status", "filled_quantity", "quantity", "id", "average_fill_price"):
            with pytest.raises(AttributeError):
                setattr(order, name, 1)

    def test_repr_is_readable(self) -> None:
        text = repr(market_order(10))
        assert "PENDING" in text and "AAPL" in text and "BUY" in text


# --------------------------------------------------------------------------
# Fills
# --------------------------------------------------------------------------


class TestFills:
    def test_full_fill_completes_the_order(self) -> None:
        order = market_order(10)
        order.apply_fill(fill_for(order, 10, 101.0, commission=1.5))
        assert order.status is OrderStatus.FILLED
        assert order.filled_quantity == 10
        assert order.remaining_quantity == 0
        assert order.average_fill_price == 101.0
        assert order.commission_paid == 1.5
        assert order.is_done and not order.is_active

    def test_partial_fill_then_completion(self) -> None:
        order = market_order(10)
        order.apply_fill(fill_for(order, 4, 100.0))
        assert order.status is OrderStatus.PARTIALLY_FILLED
        assert order.filled_quantity == 4
        assert order.remaining_quantity == 6
        assert order.is_active
        order.apply_fill(fill_for(order, 6, 100.0))
        assert order.status is OrderStatus.FILLED

    def test_average_price_is_quantity_weighted(self) -> None:
        order = market_order(10)
        order.apply_fill(fill_for(order, 2, 100.0))
        order.apply_fill(fill_for(order, 8, 105.0))
        assert order.average_fill_price == pytest.approx((2 * 100 + 8 * 105) / 10)

    def test_commission_accumulates_across_fills(self) -> None:
        order = market_order(10)
        order.apply_fill(fill_for(order, 5, commission=1.0))
        order.apply_fill(fill_for(order, 5, commission=2.5))
        assert order.commission_paid == pytest.approx(3.5)

    def test_fills_are_recorded_in_order(self) -> None:
        order = market_order(10)
        first, second = fill_for(order, 3), fill_for(order, 7)
        order.apply_fill(first)
        order.apply_fill(second)
        assert order.fills == (first, second)

    def test_fills_tuple_is_a_copy(self) -> None:
        order = market_order(10)
        order.apply_fill(fill_for(order, 3))
        snapshot = order.fills
        order.apply_fill(fill_for(order, 7))
        assert len(snapshot) == 1
        assert len(order.fills) == 2

    def test_many_small_fills_complete_exactly_despite_float_dust(self) -> None:
        order = market_order(1.0)
        for _ in range(10):
            order.apply_fill(fill_for(order, 0.1))
        assert order.status is OrderStatus.FILLED
        assert order.filled_quantity == 1.0
        assert order.remaining_quantity == 0.0

    def test_fill_larger_than_remaining_is_rejected(self) -> None:
        order = market_order(10)
        order.apply_fill(fill_for(order, 6))
        with pytest.raises(ValueError, match="exceeds"):
            order.apply_fill(fill_for(order, 4.5))
        assert order.filled_quantity == 6  # a rejected fill changes nothing
        assert order.status is OrderStatus.PARTIALLY_FILLED

    def test_wrong_symbol_is_rejected(self) -> None:
        order = market_order()
        with pytest.raises(ValueError, match="MSFT"):
            order.apply_fill(FillEvent("MSFT", TS, Side.BUY, 1, 100.0))
        assert order.filled_quantity == 0

    def test_wrong_side_is_rejected(self) -> None:
        order = market_order(side=Side.BUY)
        with pytest.raises(ValueError, match="side"):
            order.apply_fill(FillEvent("AAPL", TS, Side.SELL, 1, 100.0))
        assert order.filled_quantity == 0


class TestLimitPriceOnFills:
    def test_buy_fill_at_or_below_the_limit_is_allowed(self) -> None:
        order = limit_order(100.0, 10, Side.BUY)
        order.apply_fill(fill_for(order, 5, 100.0))  # at the limit
        order.apply_fill(fill_for(order, 5, 99.0))  # price improvement
        assert order.status is OrderStatus.FILLED

    def test_buy_fill_above_the_limit_is_rejected(self) -> None:
        order = limit_order(100.0, 10, Side.BUY)
        with pytest.raises(ValueError, match="above the limit"):
            order.apply_fill(fill_for(order, 5, 100.01))
        assert order.filled_quantity == 0

    def test_sell_fill_at_or_above_the_limit_is_allowed(self) -> None:
        order = limit_order(100.0, 10, Side.SELL)
        order.apply_fill(fill_for(order, 5, 100.0))
        order.apply_fill(fill_for(order, 5, 101.0))
        assert order.status is OrderStatus.FILLED

    def test_sell_fill_below_the_limit_is_rejected(self) -> None:
        order = limit_order(100.0, 10, Side.SELL)
        with pytest.raises(ValueError, match="below the limit"):
            order.apply_fill(fill_for(order, 5, 99.99))

    def test_market_orders_accept_any_price(self) -> None:
        order = market_order(10)
        order.apply_fill(fill_for(order, 10, 1_000_000.0))
        assert order.status is OrderStatus.FILLED


# --------------------------------------------------------------------------
# Cancel and reject
# --------------------------------------------------------------------------


class TestCancel:
    def test_cancel_a_pending_order(self) -> None:
        order = market_order(10)
        order.cancel()
        assert order.status is OrderStatus.CANCELLED
        assert order.is_done
        assert order.remaining_quantity == 10

    def test_cancel_after_a_partial_fill_keeps_the_fill(self) -> None:
        order = market_order(10)
        order.apply_fill(fill_for(order, 4, 102.0))
        order.cancel()
        assert order.status is OrderStatus.CANCELLED
        assert order.filled_quantity == 4
        assert order.average_fill_price == 102.0
        assert order.remaining_quantity == 6

    def test_cannot_cancel_twice(self) -> None:
        order = market_order()
        order.cancel()
        with pytest.raises(OrderStateError, match="CANCELLED"):
            order.cancel()

    def test_cannot_cancel_a_filled_order(self) -> None:
        order = market_order(5)
        order.apply_fill(fill_for(order, 5))
        with pytest.raises(OrderStateError, match="FILLED"):
            order.cancel()
        assert order.status is OrderStatus.FILLED


class TestReject:
    def test_reject_a_pending_order(self) -> None:
        order = market_order()
        order.reject("  insufficient cash ")
        assert order.status is OrderStatus.REJECTED
        assert order.reject_reason == "insufficient cash"
        assert order.is_done

    @pytest.mark.parametrize("reason", ["", "   "])
    def test_rejection_needs_a_reason(self, reason: str) -> None:
        order = market_order()
        with pytest.raises(ValueError, match="reason"):
            order.reject(reason)
        assert order.status is OrderStatus.PENDING

    def test_cannot_reject_a_partially_filled_order(self) -> None:
        order = market_order(10)
        order.apply_fill(fill_for(order, 3))
        with pytest.raises(OrderStateError, match="PARTIALLY_FILLED"):
            order.reject("too late")
        assert order.status is OrderStatus.PARTIALLY_FILLED

    @pytest.mark.parametrize("final", ["cancel", "fill", "reject"])
    def test_cannot_reject_a_finished_order(self, final: str) -> None:
        order = market_order(5)
        if final == "cancel":
            order.cancel()
        elif final == "fill":
            order.apply_fill(fill_for(order, 5))
        else:
            order.reject("first")
        with pytest.raises(OrderStateError):
            order.reject("second")


class TestFinalStatesAreFinal:
    @staticmethod
    def finished(kind: str) -> Order:
        order = market_order(5)
        if kind == "FILLED":
            order.apply_fill(fill_for(order, 5))
        elif kind == "CANCELLED":
            order.cancel()
        else:
            order.reject("no")
        return order

    @pytest.mark.parametrize("kind", ["FILLED", "CANCELLED", "REJECTED"])
    def test_nothing_can_change_a_final_order(self, kind: str) -> None:
        order = self.finished(kind)
        assert order.status in FINAL_STATUSES
        before = (order.status, order.filled_quantity, order.commission_paid, len(order.fills))
        with pytest.raises(OrderStateError):
            order.apply_fill(fill_for(order, 1))
        with pytest.raises(OrderStateError):
            order.cancel()
        with pytest.raises(OrderStateError):
            order.reject("again")
        after = (order.status, order.filled_quantity, order.commission_paid, len(order.fills))
        assert before == after

    def test_final_statuses_set(self) -> None:
        assert {
            OrderStatus.FILLED,
            OrderStatus.CANCELLED,
            OrderStatus.REJECTED,
        } == FINAL_STATUSES


# --------------------------------------------------------------------------
# limit_fill_price
# --------------------------------------------------------------------------


class TestLimitFillPrice:
    # buy limit 100
    def test_buy_not_triggered_when_the_bar_stays_above_the_limit(self) -> None:
        assert limit_fill_price(limit_order(100.0), bar(105, 108, 101, 106)) is None

    def test_buy_fills_at_the_limit_when_price_dips_to_it(self) -> None:
        assert limit_fill_price(limit_order(100.0), bar(105, 108, 100, 106)) == 100.0

    def test_buy_fills_at_the_limit_when_price_trades_through_it(self) -> None:
        assert limit_fill_price(limit_order(100.0), bar(105, 108, 95, 96)) == 100.0

    def test_buy_gets_the_better_open_when_the_bar_opens_below_the_limit(self) -> None:
        assert limit_fill_price(limit_order(100.0), bar(97, 99, 95, 98)) == 97.0

    def test_buy_opening_exactly_at_the_limit_fills_at_it(self) -> None:
        assert limit_fill_price(limit_order(100.0), bar(100, 103, 98, 101)) == 100.0

    # sell limit 100
    def test_sell_not_triggered_when_the_bar_stays_below_the_limit(self) -> None:
        order = limit_order(100.0, side=Side.SELL)
        assert limit_fill_price(order, bar(95, 99, 94, 98)) is None

    def test_sell_fills_at_the_limit_when_price_rises_to_it(self) -> None:
        order = limit_order(100.0, side=Side.SELL)
        assert limit_fill_price(order, bar(95, 100, 94, 98)) == 100.0

    def test_sell_gets_the_better_open_when_the_bar_opens_above_the_limit(self) -> None:
        order = limit_order(100.0, side=Side.SELL)
        assert limit_fill_price(order, bar(103, 106, 102, 104)) == 103.0

    def test_sell_trading_through_the_limit_fills_at_the_limit(self) -> None:
        order = limit_order(100.0, side=Side.SELL)
        assert limit_fill_price(order, bar(95, 110, 94, 108)) == 100.0

    def test_result_is_always_acceptable_to_the_order(self) -> None:
        for side, bars in (
            (Side.BUY, [bar(97, 99, 95, 98), bar(105, 108, 95, 96), bar(100, 103, 98, 101)]),
            (Side.SELL, [bar(103, 106, 102, 104), bar(95, 110, 94, 108)]),
        ):
            order = limit_order(100.0, 10, side)
            for b in bars:
                price = limit_fill_price(order, b)
                assert price is not None
                order.apply_fill(fill_for(order, 1, price))  # would raise on a bad price

    def test_market_order_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="not a limit order"):
            limit_fill_price(market_order(), bar(100, 101, 99, 100))

    def test_other_symbol_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="MSFT"):
            limit_fill_price(limit_order(), bar(100, 101, 99, 100, symbol="MSFT"))


# --------------------------------------------------------------------------
# Property tests
# --------------------------------------------------------------------------

Operation = tuple[str, float]


@st.composite
def operations(draw: st.DrawFn) -> list[Operation]:
    kinds = st.sampled_from(["fill", "fill", "fill", "cancel", "reject"])
    steps = draw(st.lists(st.tuples(kinds, st.floats(min_value=0.01, max_value=1.0)), max_size=12))
    return [(kind, fraction) for kind, fraction in steps]


class TestProperties:
    @settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
    @given(ops=operations(), quantity=st.floats(min_value=1.0, max_value=1_000.0))
    def test_random_operations_never_break_the_invariants(
        self, ops: list[Operation], quantity: float
    ) -> None:
        order = market_order(quantity)
        for kind, fraction in ops:
            previous = order.status
            try:
                if kind == "fill":
                    order.apply_fill(fill_for(order, order.remaining_quantity * fraction))
                elif kind == "cancel":
                    order.cancel()
                else:
                    order.reject("test")
            except (OrderStateError, ValueError):
                pass

            assert 0 <= order.filled_quantity <= order.quantity
            assert order.remaining_quantity == pytest.approx(order.quantity - order.filled_quantity)
            if order.status is OrderStatus.FILLED:
                assert order.filled_quantity == order.quantity
            if order.status is OrderStatus.PENDING:
                assert order.filled_quantity == 0
            if order.status is OrderStatus.PARTIALLY_FILLED:
                assert 0 < order.filled_quantity < order.quantity
            if order.status is OrderStatus.REJECTED:
                assert order.filled_quantity == 0 and order.reject_reason
            if previous in FINAL_STATUSES:
                assert order.status is previous  # final states never change

    @settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
    @given(
        quantity=st.floats(min_value=1.0, max_value=1_000.0),
        cuts=st.lists(st.floats(min_value=0.01, max_value=0.99), min_size=1, max_size=8),
        prices=st.lists(st.floats(min_value=1.0, max_value=500.0), min_size=9, max_size=9),
    )
    def test_fills_that_sum_to_the_quantity_complete_the_order(
        self, quantity: float, cuts: list[float], prices: list[float]
    ) -> None:
        # split `quantity` into len(cuts)+1 positive pieces that add up exactly
        points = sorted(cuts)
        edges = [0.0, *points, 1.0]
        pieces = [quantity * (b - a) for a, b in itertools.pairwise(edges)]
        pieces = [p for p in pieces if p > 1e-6]
        order = market_order(quantity)
        used: list[float] = []
        for piece, price in zip(pieces, prices, strict=False):
            order.apply_fill(fill_for(order, min(piece, order.remaining_quantity), price))
            used.append(price)
        if order.status is OrderStatus.FILLED:
            assert order.remaining_quantity == 0
        average = order.average_fill_price
        assert average is not None
        assert min(used) - 1e-9 <= average <= max(used) + 1e-9
        assert order.filled_quantity <= order.quantity