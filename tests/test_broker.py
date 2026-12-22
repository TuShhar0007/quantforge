"""Tests for quantforge.execution.broker.

Most tests run a real ``Engine`` over a real ``DataHandler`` with a tiny stand-in
strategy that emits orders on chosen bars, so they exercise the same path a
backtest would.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

import pandas as pd
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from quantforge.data import DataHandler
from quantforge.engine import Engine
from quantforge.events import (
    Event,
    FillEvent,
    MarketEvent,
    OrderEvent,
    OrderType,
    Side,
)
from quantforge.execution import (
    BpsSlippage,
    FixedFee,
    OrderManager,
    OrderStatus,
    PercentageFee,
    SimulatedBroker,
)

# (open, high, low, close) for four consecutive daily bars starting 2024-01-01
ROWS: list[tuple[float, float, float, float]] = [
    (100.0, 102.0, 99.0, 101.0),  # bar 0
    (103.0, 105.0, 102.0, 104.0),  # bar 1
    (106.0, 108.0, 105.0, 107.0),  # bar 2
    (104.0, 106.0, 100.0, 101.0),  # bar 3
]

OrderFactory = Callable[[MarketEvent], OrderEvent]


def make_bars(rows: list[tuple[float, float, float, float]] = ROWS) -> pd.DataFrame:
    index = pd.date_range("2024-01-01", periods=len(rows), freq="D")
    return pd.DataFrame(
        {
            "open": [r[0] for r in rows],
            "high": [r[1] for r in rows],
            "low": [r[2] for r in rows],
            "close": [r[3] for r in rows],
            "volume": [1_000.0] * len(rows),
        },
        index=index,
    )


def market(side: Side = Side.BUY, quantity: float = 10) -> OrderFactory:
    return lambda bar: OrderEvent(bar.symbol, bar.timestamp, side, quantity)


def limit(price: float, side: Side = Side.BUY, quantity: float = 10) -> OrderFactory:
    return lambda bar: OrderEvent(
        bar.symbol, bar.timestamp, side, quantity, OrderType.LIMIT, price
    )


def limit_at_close_multiple(side: Side, quantity: float, multiple: float) -> OrderFactory:
    """A limit order priced as a multiple of the close of the bar that creates it."""

    def make(bar: MarketEvent) -> OrderEvent:
        return OrderEvent(
            bar.symbol, bar.timestamp, side, quantity, OrderType.LIMIT, bar.close * multiple
        )

    return make


def run(
    emit: dict[int, list[OrderFactory]],
    rows: list[tuple[float, float, float, float]] = ROWS,
    broker: SimulatedBroker | None = None,
    broker_first: bool = True,
) -> tuple[SimulatedBroker, list[FillEvent]]:
    """Run a backtest where a stand-in strategy emits ``emit[i]`` orders on bar ``i``."""
    bars = make_bars(rows)
    engine = Engine(DataHandler(bars, symbol="AAPL"))
    the_broker = broker if broker is not None else SimulatedBroker()
    fills: list[FillEvent] = []
    stamps = {ts.to_pydatetime(): i for i, ts in enumerate(bars.index)}

    def strategy(bar: MarketEvent) -> list[Event]:
        return [make(bar) for make in emit.get(stamps[bar.timestamp], [])]

    if broker_first:
        the_broker.attach(engine)
        engine.register(MarketEvent, strategy)
    else:
        engine.register(MarketEvent, strategy)
        the_broker.attach(engine)
    engine.register(FillEvent, fills.append)
    engine.run()
    return the_broker, fills


def day(n: int) -> datetime:
    return datetime(2024, 1, 1 + n)


# --------------------------------------------------------------------------
# Fill timing: the next bar, never the same bar
# --------------------------------------------------------------------------


class TestNextBarFills:
    def test_market_order_fills_at_the_next_bars_open(self) -> None:
        broker, fills = run({0: [market()]})
        assert len(fills) == 1
        fill = fills[0]
        assert fill.fill_price == 103.0  # bar 1's open, not bar 0's open (100) or close (101)
        assert fill.timestamp == day(1)
        assert (fill.symbol, fill.side, fill.quantity) == ("AAPL", Side.BUY, 10)
        assert broker.orders.get(1).status is OrderStatus.FILLED

    @pytest.mark.parametrize("broker_first", [True, False])
    def test_result_does_not_depend_on_handler_registration_order(
        self, broker_first: bool
    ) -> None:
        _, fills = run({1: [market()]}, broker_first=broker_first)
        assert [(f.timestamp, f.fill_price) for f in fills] == [(day(2), 106.0)]

    @pytest.mark.parametrize("bar_index", [0, 1, 2])
    def test_an_order_created_on_bar_t_fills_on_bar_t_plus_1(self, bar_index: int) -> None:
        _, fills = run({bar_index: [market()]})
        assert len(fills) == 1
        assert fills[0].timestamp == day(bar_index + 1)
        assert fills[0].fill_price == ROWS[bar_index + 1][0]

    def test_an_order_created_on_the_last_bar_stays_pending(self) -> None:
        broker, fills = run({3: [market()]})
        assert fills == []
        order = broker.orders.get(1)
        assert order.status is OrderStatus.PENDING
        assert order.filled_quantity == 0
        assert broker.orders.active_orders() == [order]  # not cancelled automatically

    def test_an_order_stamped_earlier_than_its_bar_still_waits_for_the_next_bar(self) -> None:
        # emitted while processing bar 2 but stamped with bar 0's time: going through the
        # engine, the order is submitted after bar 2's fill step, so it fills on bar 3
        def stale(bar: MarketEvent) -> OrderEvent:
            return OrderEvent(bar.symbol, day(0), Side.BUY, 10)

        _, fills = run({2: [stale]})
        assert [f.timestamp for f in fills] == [day(3)]

    def test_unit_level_same_timestamp_bar_does_not_fill(self) -> None:
        broker = SimulatedBroker()
        broker.on_order(OrderEvent("AAPL", day(1), Side.BUY, 10))
        same = MarketEvent("AAPL", day(1), 100.0, 101.0, 99.0, 100.5, 1_000.0)
        earlier = MarketEvent("AAPL", day(0), 100.0, 101.0, 99.0, 100.5, 1_000.0)
        later = MarketEvent("AAPL", day(2), 100.0, 101.0, 99.0, 100.5, 1_000.0)
        assert broker.on_market(same) == []
        assert broker.on_market(earlier) == []
        assert len(broker.on_market(later)) == 1

    def test_orders_sent_before_any_bar_wait_for_a_strictly_later_bar(self) -> None:
        broker = SimulatedBroker()
        broker.on_order(OrderEvent("AAPL", day(5), Side.SELL, 3))
        bar_at_creation = MarketEvent("AAPL", day(5), 50.0, 51.0, 49.0, 50.0, 1.0)
        assert broker.on_market(bar_at_creation) == []

    def test_a_later_order_does_not_inherit_an_earlier_fill_opportunity(self) -> None:
        # two orders on consecutive bars: each fills on its own next bar
        _, fills = run({0: [market(quantity=1)], 1: [market(quantity=2)]})
        assert [(f.timestamp, f.quantity) for f in fills] == [(day(1), 1), (day(2), 2)]


# --------------------------------------------------------------------------
# Market order prices, slippage and fees
# --------------------------------------------------------------------------


class TestMarketOrderPrices:
    def test_buys_pay_more_and_sells_receive_less_with_slippage(self) -> None:
        rows = [(100.0, 102.0, 99.0, 101.0), (103.0, 106.0, 100.0, 104.0)]
        buy_broker = SimulatedBroker(slippage_model=BpsSlippage(100))  # 1%
        sell_broker = SimulatedBroker(slippage_model=BpsSlippage(100))
        _, buys = run({0: [market(Side.BUY)]}, rows, buy_broker)
        _, sells = run({0: [market(Side.SELL)]}, rows, sell_broker)
        assert buys[0].fill_price == pytest.approx(103.0 * 1.01)
        assert sells[0].fill_price == pytest.approx(103.0 * 0.99)
        assert buys[0].fill_price > 103.0 > sells[0].fill_price

    def test_price_is_clamped_into_the_bars_range(self) -> None:
        flat = [(100.0, 100.0, 100.0, 100.0), (100.0, 100.0, 100.0, 100.0)]
        for side in (Side.BUY, Side.SELL):
            broker = SimulatedBroker(slippage_model=BpsSlippage(500))  # 5%
            _, fills = run({0: [market(side)]}, flat, broker)
            assert fills[0].fill_price == 100.0

    def test_clamping_to_the_high_for_a_buy_and_the_low_for_a_sell(self) -> None:
        rows = [(100.0, 101.0, 99.0, 100.0), (100.0, 100.5, 99.5, 100.0)]
        buy = run({0: [market(Side.BUY)]}, rows, broker_with(BpsSlippage(500)))[1]
        sell = run({0: [market(Side.SELL)]}, rows, broker_with(BpsSlippage(500)))[1]
        assert buy[0].fill_price == 100.5  # 105 clamped to the bar's high
        assert sell[0].fill_price == 99.5  # 95 clamped to the bar's low

    def test_no_slippage_by_default(self) -> None:
        _, fills = run({0: [market()]})
        assert fills[0].fill_price == 103.0

    def test_percentage_fee_is_charged_on_the_traded_value(self) -> None:
        broker = SimulatedBroker(fee_model=PercentageFee(10))  # 10 bps
        _, fills = run({0: [market(quantity=10)]}, broker=broker)
        assert fills[0].commission == pytest.approx(10 * 103.0 * 10 / 10_000)

    def test_fee_uses_the_price_after_slippage(self) -> None:
        broker = SimulatedBroker(fee_model=PercentageFee(100), slippage_model=BpsSlippage(100))
        _, fills = run({0: [market(quantity=10)]}, broker=broker)
        price = 103.0 * 1.01
        assert fills[0].fill_price == pytest.approx(price)
        assert fills[0].commission == pytest.approx(10 * price * 0.01)

    def test_fixed_fee_and_commission_totals_on_the_order(self) -> None:
        broker = SimulatedBroker(fee_model=FixedFee(2.5))
        run({0: [market()]}, broker=broker)
        assert broker.orders.get(1).commission_paid == 2.5

    def test_no_fees_by_default(self) -> None:
        _, fills = run({0: [market()]})
        assert fills[0].commission == 0.0

    def test_fill_updates_the_order(self) -> None:
        broker = SimulatedBroker(slippage_model=BpsSlippage(100))
        run({0: [market(quantity=4)]}, broker=broker)
        order = broker.orders.get(1)
        assert order.status is OrderStatus.FILLED
        assert order.filled_quantity == 4
        assert order.average_fill_price == pytest.approx(103.0 * 1.01)
        assert len(order.fills) == 1


def broker_with(slippage: BpsSlippage) -> SimulatedBroker:
    return SimulatedBroker(slippage_model=slippage)


# --------------------------------------------------------------------------
# Limit orders
# --------------------------------------------------------------------------


class TestLimitOrders:
    def test_buy_limit_fills_at_the_limit_when_price_dips_to_it(self) -> None:
        # bar 1 low is 102 (not triggered); bar 2 low is 105; bar 3 low is 100
        broker, fills = run({0: [limit(101.0)]})
        assert [(f.timestamp, f.fill_price) for f in fills] == [(day(3), 101.0)]
        assert broker.orders.get(1).status is OrderStatus.FILLED

    def test_limit_that_is_never_triggered_stays_pending(self) -> None:
        broker, fills = run({0: [limit(90.0)]})
        assert fills == []
        assert broker.orders.get(1).status is OrderStatus.PENDING

    def test_buy_limit_gets_a_better_open_after_a_gap_down(self) -> None:
        rows = [(100.0, 102.0, 99.0, 101.0), (97.0, 98.0, 95.0, 96.0)]
        _, fills = run({0: [limit(99.0)]}, rows)
        assert fills[0].fill_price == 97.0

    def test_sell_limit_fills_at_the_limit_or_a_better_open(self) -> None:
        _, fills = run({0: [limit(107.0, Side.SELL)]})
        assert [(f.timestamp, f.fill_price) for f in fills] == [(day(2), 107.0)]
        rows = [(100.0, 102.0, 99.0, 101.0), (110.0, 112.0, 108.0, 111.0)]
        _, gap = run({0: [limit(105.0, Side.SELL)]}, rows)
        assert gap[0].fill_price == 110.0

    def test_limit_order_is_not_filled_on_the_bar_it_was_created(self) -> None:
        # bar 0 trades down to 99, which would trigger a buy limit of 100 immediately
        rows = [(100.0, 102.0, 99.0, 101.0), (103.0, 105.0, 102.0, 104.0)]
        broker, fills = run({0: [limit(100.0)]}, rows)
        assert fills == []  # bar 1 never trades down to 100
        assert broker.orders.get(1).status is OrderStatus.PENDING

    def test_limit_orders_get_no_slippage(self) -> None:
        broker = SimulatedBroker(slippage_model=BpsSlippage(1_000))  # 10%
        _, fills = run({0: [limit(101.0)]}, broker=broker)
        assert fills[0].fill_price == 101.0

    def test_limit_orders_still_pay_fees(self) -> None:
        broker = SimulatedBroker(fee_model=FixedFee(1.25))
        _, fills = run({0: [limit(101.0)]}, broker=broker)
        assert fills[0].commission == 1.25

    def test_fills_never_break_the_limit_price(self) -> None:
        _, fills = run({0: [limit(101.0, Side.BUY), limit(104.0, Side.SELL)]})
        for fill in fills:
            if fill.side is Side.BUY:
                assert fill.fill_price <= 101.0
            else:
                assert fill.fill_price >= 104.0


# --------------------------------------------------------------------------
# Several orders, cancels, symbols
# --------------------------------------------------------------------------


class TestOrderHandling:
    def test_several_orders_on_one_bar_fill_in_submission_order(self) -> None:
        broker, fills = run(
            {0: [market(quantity=1), market(Side.SELL, 2), market(quantity=3)]}
        )
        assert [f.quantity for f in fills] == [1, 2, 3]
        assert [f.side for f in fills] == [Side.BUY, Side.SELL, Side.BUY]
        assert [o.id for o in broker.orders.all_orders()] == [1, 2, 3]
        assert all(o.status is OrderStatus.FILLED for o in broker.orders.all_orders())

    def test_a_cancelled_order_never_fills(self) -> None:
        broker = SimulatedBroker()
        bars = make_bars()
        engine = Engine(DataHandler(bars, symbol="AAPL"))
        fills: list[FillEvent] = []
        broker.attach(engine)
        engine.register(MarketEvent, lambda bar: [market()(bar)] if bar.timestamp == day(0) else [])

        def cancel_it(event: OrderEvent) -> None:
            broker.cancel(1)  # runs after the broker has recorded the order

        engine.register(OrderEvent, cancel_it)
        engine.register(FillEvent, fills.append)
        engine.run()
        assert fills == []
        assert broker.orders.get(1).status is OrderStatus.CANCELLED

    def test_cancel_all_cancels_every_open_order(self) -> None:
        broker = SimulatedBroker()
        broker.on_order(OrderEvent("AAPL", day(0), Side.BUY, 1))
        broker.on_order(OrderEvent("MSFT", day(0), Side.BUY, 1))
        assert len(broker.cancel_all("AAPL")) == 1
        assert len(broker.cancel_all()) == 1
        assert broker.orders.active_orders() == []

    def test_orders_for_other_symbols_are_left_alone(self) -> None:
        broker = SimulatedBroker()
        broker.on_order(OrderEvent("MSFT", day(0), Side.BUY, 5))
        bar = MarketEvent("AAPL", day(1), 100.0, 101.0, 99.0, 100.0, 1_000.0)
        assert broker.on_market(bar) == []
        assert broker.orders.get(1).status is OrderStatus.PENDING

    def test_a_partly_filled_order_only_gets_its_remaining_quantity(self) -> None:
        manager = OrderManager()
        broker = SimulatedBroker(manager)
        broker.on_order(OrderEvent("AAPL", day(0), Side.BUY, 10))
        manager.apply_fill(1, FillEvent("AAPL", day(0), Side.BUY, 4, 99.0))
        fills = broker.on_market(MarketEvent("AAPL", day(1), 103.0, 105.0, 102.0, 104.0, 1.0))
        assert [f.quantity for f in fills] == [6]
        assert manager.get(1).filled_quantity == 10

    def test_a_filled_order_is_not_filled_twice(self) -> None:
        broker, fills = run({0: [market()]})
        assert len(fills) == 1
        assert broker.on_market(MarketEvent("AAPL", day(9), 100.0, 101.0, 99.0, 100.0, 1.0)) == []


class TestPlumbing:
    def test_broker_uses_the_manager_it_is_given(self) -> None:
        manager = OrderManager()
        broker = SimulatedBroker(manager)
        assert broker.orders is manager
        broker.on_order(OrderEvent("AAPL", day(0), Side.BUY, 1))
        assert len(manager) == 1

    def test_broker_creates_its_own_manager_by_default(self) -> None:
        assert isinstance(SimulatedBroker().orders, OrderManager)

    def test_on_order_returns_nothing_and_on_market_returns_fills(self) -> None:
        broker = SimulatedBroker()
        assert broker.on_order(OrderEvent("AAPL", day(0), Side.BUY, 1)) is None  # type: ignore[func-returns-value]
        fills = broker.on_market(MarketEvent("AAPL", day(1), 10.0, 11.0, 9.0, 10.0, 1.0))
        assert len(fills) == 1 and isinstance(fills[0], FillEvent)

    def test_attach_registers_both_handlers(self) -> None:
        broker = SimulatedBroker()
        engine = Engine(DataHandler(make_bars(), symbol="AAPL"), strict=True)
        broker.attach(engine)
        engine.register(FillEvent, lambda e: None)
        stats = engine.run()  # strict mode would raise if a handler were missing
        assert stats.bars_processed == 4

    def test_fill_events_flow_through_the_engine_to_other_handlers(self) -> None:
        _, fills = run({0: [market()], 1: [market()]})
        assert len(fills) == 2


# --------------------------------------------------------------------------
# Property test
# --------------------------------------------------------------------------


@st.composite
def scenarios(draw: st.DrawFn) -> dict[str, Any]:
    n = draw(st.integers(min_value=2, max_value=15))
    price = st.floats(min_value=1.0, max_value=500.0, allow_nan=False, allow_infinity=False)
    rows = []
    for _ in range(n):
        open_, close = draw(price), draw(price)
        high = max(open_, close) + draw(st.floats(min_value=0.0, max_value=5.0))
        low = min(open_, close) * draw(st.floats(min_value=0.5, max_value=1.0))
        rows.append((open_, high, low, close))
    orders = draw(
        st.lists(
            st.tuples(
                st.integers(min_value=0, max_value=n - 1),  # bar index it is sent on
                st.sampled_from([Side.BUY, Side.SELL]),
                st.booleans(),  # limit order?
                st.floats(min_value=0.1, max_value=100.0),  # quantity
                st.floats(min_value=0.8, max_value=1.2),  # limit as a multiple of the close
            ),
            max_size=8,
        )
    )
    return {
        "rows": rows,
        "orders": orders,
        "fee_bps": draw(st.floats(min_value=0, max_value=100)),
        "slip_bps": draw(st.floats(min_value=0, max_value=500)),
    }


class TestProperties:
    @settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.too_slow])
    @given(scenario=scenarios())
    def test_every_fill_is_inside_its_bar_and_strictly_after_its_order(
        self, scenario: dict[str, Any]
    ) -> None:
        rows = scenario["rows"]
        bars = make_bars(rows)
        by_time = {ts.to_pydatetime(): rows[i] for i, ts in enumerate(bars.index)}
        times = list(by_time)

        emit: dict[int, list[OrderFactory]] = {}
        for index, side, is_limit, quantity, multiple in scenario["orders"]:
            if is_limit:
                factory = limit_at_close_multiple(side, quantity, multiple)
            else:
                factory = market(side, quantity)
            emit.setdefault(index, []).append(factory)

        broker = SimulatedBroker(
            fee_model=PercentageFee(scenario["fee_bps"]),
            slippage_model=BpsSlippage(scenario["slip_bps"]),
        )
        _, fills = run(emit, rows, broker)

        for order in broker.orders.all_orders():
            assert order.filled_quantity <= order.quantity
            assert order.commission_paid >= 0
            for fill in order.fills:
                _, high, low, _ = by_time[fill.timestamp]
                assert low <= fill.fill_price <= high
                assert fill.timestamp > order.created_at
                assert fill.commission >= 0
                if order.order_type is OrderType.LIMIT and order.limit_price is not None:
                    if order.side is Side.BUY:
                        assert fill.fill_price <= order.limit_price
                    else:
                        assert fill.fill_price >= order.limit_price
            if order.order_type is OrderType.MARKET:
                position = times.index(order.created_at)
                if position + 1 < len(times):
                    assert order.status is OrderStatus.FILLED
                    assert order.fills[0].timestamp == times[position + 1]
                else:
                    assert order.status is OrderStatus.PENDING
        assert len(fills) == sum(len(o.fills) for o in broker.orders.all_orders())