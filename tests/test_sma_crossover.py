"""Tests for the close-price simple moving-average crossover strategy."""

from __future__ import annotations

from datetime import datetime

import pandas as pd
import pytest

from quantforge.data import DataHandler
from quantforge.engine import Engine
from quantforge.events import Event, MarketEvent, OrderEvent, Side
from quantforge.execution import SimulatedBroker
from quantforge.portfolio import Portfolio
from quantforge.strategies import SMACrossover, StrategyContext


def bars_for_closes(closes: list[float]) -> list[MarketEvent]:
    return [
        MarketEvent(
            "AAPL",
            datetime(2024, 1, index + 1),
            close,
            close + 1.0,
            close * 0.5,
            close,
            1_000.0,
        )
        for index, close in enumerate(closes)
    ]


def evaluate(closes: list[float]) -> list[list[Event]]:
    strategy = SMACrossover(fast_window=2, slow_window=3, quantity=2.0)
    bars = bars_for_closes(closes)
    return [
        strategy.on_market(bar, StrategyContext(tuple(bars[: index + 1])))
        for index, bar in enumerate(bars)
    ]


@pytest.mark.parametrize(
    ("fast_window", "slow_window"),
    [(0, 3), (-1, 3), (2, 0), (2, -1), (2, 2), (3, 2), (True, 3), (2, False)],
)
def test_rejects_invalid_windows(fast_window: int, slow_window: int) -> None:
    with pytest.raises(ValueError):
        SMACrossover(fast_window, slow_window, 1.0)


@pytest.mark.parametrize("quantity", [0.0, -1.0, float("inf"), float("nan"), True])
def test_rejects_invalid_quantity(quantity: float) -> None:
    with pytest.raises(ValueError, match="quantity"):
        SMACrossover(2, 3, quantity)


def test_waits_until_current_and_prior_smas_are_available() -> None:
    assert evaluate([5.0, 4.0, 3.0]) == [[], [], []]


def test_bullish_cross_uses_hand_calculated_smas_and_buys_once() -> None:
    # Prior fast/slow are 3.5/4; current fast/slow are 6.5/(17/3).
    results = evaluate([5.0, 4.0, 3.0, 10.0, 11.0, 12.0])

    orders = [event for result in results for event in result]
    assert len(orders) == 1
    assert isinstance(orders[0], OrderEvent)
    assert (orders[0].side, orders[0].quantity, orders[0].timestamp) == (
        Side.BUY,
        2.0,
        datetime(2024, 1, 4),
    )


def test_bearish_cross_sells_held_quantity_and_does_not_open_short() -> None:
    results = evaluate([5.0, 4.0, 3.0, 10.0, 9.0, 1.0, 2.0])

    orders = [event for result in results for event in result]
    assert [(order.side, order.quantity, order.timestamp) for order in orders] == [
        (Side.BUY, 2.0, datetime(2024, 1, 4)),
        (Side.SELL, 2.0, datetime(2024, 1, 6)),
    ]


def test_bearish_cross_while_flat_emits_no_sell_order() -> None:
    assert evaluate([3.0, 4.0, 5.0, 1.0])[-1] == []


def test_registered_strategy_is_constructible() -> None:
    from quantforge.strategies import STRATEGY_REGISTRY

    strategy = STRATEGY_REGISTRY.create(
        "sma_crossover", fast_window=2, slow_window=3, quantity=1.5
    )
    assert isinstance(strategy, SMACrossover)


def test_engine_strategy_context_is_copied_and_contains_no_future_bars() -> None:
    closes = [5.0, 4.0, 3.0, 10.0, 11.0]
    frame = pd.DataFrame(
        {
            "open": closes,
            "high": [value + 1 for value in closes],
            "low": [value * 0.5 for value in closes],
            "close": closes,
            "volume": [1_000.0] * len(closes),
        },
        index=pd.date_range("2024-01-01", periods=len(closes), freq="D"),
    )
    captured: list[StrategyContext] = []

    class ContextRecorder(SMACrossover):
        def on_market(
            self, bar: MarketEvent, context: StrategyContext
        ) -> list[Event]:
            captured.append(context)
            return []

    engine = Engine(DataHandler(frame, symbol="AAPL"))
    engine.register_strategy(ContextRecorder(2, 3, 1.0))
    engine.run()

    assert [len(context.history) for context in captured] == [1, 2, 3, 4, 5]
    for index, context in enumerate(captured):
        assert context.current_bar.timestamp == frame.index[index].to_pydatetime()
        assert [event.close for event in context.history] == closes[: index + 1]
    with pytest.raises((AttributeError, TypeError)):
        captured[0].history[0].close = 500.0  # type: ignore[misc]
    assert engine.history().iloc[0]["close"] == closes[0]


def test_engine_fills_crossover_order_on_next_bar_and_reconciles_portfolio() -> None:
    closes = [5.0, 4.0, 3.0, 10.0, 9.0]
    frame = pd.DataFrame(
        {
            "open": closes,
            "high": [value + 1 for value in closes],
            "low": [value * 0.5 for value in closes],
            "close": closes,
            "volume": [1_000.0] * len(closes),
        },
        index=pd.date_range("2024-01-01", periods=len(closes), freq="D"),
    )
    engine = Engine(DataHandler(frame, symbol="AAPL"))
    broker = SimulatedBroker()
    portfolio = Portfolio(1_000.0)
    broker.attach(engine)
    portfolio.attach(engine)
    engine.register_strategy(SMACrossover(2, 3, 2.0))

    engine.run()

    order = broker.orders.get(1)
    assert order.created_at == datetime(2024, 1, 4)
    assert order.fills[0].timestamp == datetime(2024, 1, 5)
    assert order.fills[0].timestamp > order.created_at
    assert portfolio.quantity("AAPL") == 2.0
    market_value = sum(
        position.quantity * position.last_price
        for position in portfolio.positions().values()
    )
    assert portfolio.equity == pytest.approx(portfolio.cash + market_value)
    assert portfolio.equity == pytest.approx(
        portfolio.initial_cash
        + portfolio.realised_pnl
        + portfolio.unrealised_pnl
        - portfolio.commission_paid
    )
