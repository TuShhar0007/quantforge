"""Hand-calculated and property tests for portfolio accounting."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import datetime

import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from quantforge.data import DataHandler
from quantforge.engine import Engine
from quantforge.events import (
    Event,
    FillEvent,
    MarketEvent,
    OrderEvent,
    Side,
)
from quantforge.execution import FixedFee, SimulatedBroker
from quantforge.portfolio import Portfolio

TS = datetime(2024, 1, 1)


def fill(
    side: Side,
    quantity: float,
    price: float,
    commission: float = 0.0,
    timestamp: datetime = TS,
) -> FillEvent:
    return FillEvent("AAPL", timestamp, side, quantity, price, commission)


def reconcile(portfolio: Portfolio) -> None:
    market_sum = sum(p.quantity * p.last_price for p in portfolio.positions().values())
    assert portfolio.market_value == pytest.approx(market_sum)
    assert portfolio.equity == pytest.approx(
        portfolio.initial_cash
        + portfolio.realised_pnl
        + portfolio.unrealised_pnl
        - portfolio.commission_paid
    )
    assert portfolio.equity == pytest.approx(portfolio.cash + market_sum)


class TestExamples:
    def test_buy_then_sell_for_profit(self) -> None:
        # Buy 10 at 100, sell 10 at 120: gross profit is 200.
        portfolio = Portfolio(1_000.0)
        portfolio.apply_fill(fill(Side.BUY, 10, 100))
        portfolio.apply_fill(fill(Side.SELL, 10, 120))
        assert portfolio.realised_pnl == pytest.approx(200.0)
        assert portfolio.quantity("AAPL") == 0.0
        assert portfolio.position("AAPL") is None
        reconcile(portfolio)

    def test_buy_then_sell_for_loss_and_commissions(self) -> None:
        # Buy 10 at 100 for 1 fee, sell 10 at 90 for 2 fee: gross loss -100.
        portfolio = Portfolio(1_000.0)
        portfolio.apply_fill(fill(Side.BUY, 10, 100, 1))
        portfolio.apply_fill(fill(Side.SELL, 10, 90, 2))
        assert portfolio.realised_pnl == pytest.approx(-100.0)
        assert portfolio.commission_paid == 3.0
        reconcile(portfolio)

    def test_short_is_covered(self) -> None:
        # Sell 10 at 120, cover 10 at 100: profit is 200.
        portfolio = Portfolio(1_000.0)
        portfolio.apply_fill(fill(Side.SELL, 10, 120))
        portfolio.apply_fill(fill(Side.BUY, 10, 100))
        assert portfolio.realised_pnl == pytest.approx(200.0)
        assert portfolio.quantity("AAPL") == 0.0
        reconcile(portfolio)

    def test_adding_to_position_updates_average_cost(self) -> None:
        # 10 at 100 plus 10 at 120 gives average cost 110.
        portfolio = Portfolio(1_000.0)
        portfolio.apply_fill(fill(Side.BUY, 10, 100))
        portfolio.apply_fill(fill(Side.BUY, 10, 120))
        position = portfolio.position("AAPL")
        assert position is not None
        assert position.quantity == 20.0
        assert position.average_cost == 110.0
        reconcile(portfolio)

    def test_partial_close_keeps_average_and_realises(self) -> None:
        # Buy 10 at 100, sell 4 at 130: 120 realised; 6 remain at cost 100.
        portfolio = Portfolio(1_000.0)
        portfolio.apply_fill(fill(Side.BUY, 10, 100))
        portfolio.apply_fill(fill(Side.SELL, 4, 130))
        position = portfolio.position("AAPL")
        assert position is not None
        assert position.quantity == 6.0
        assert position.average_cost == 100.0
        assert position.realised_pnl == 120.0
        reconcile(portfolio)

    def test_long_to_short_flip_and_back(self) -> None:
        # 10 at 100 closes and 4 short at 130, then 4 covers at 120.
        portfolio = Portfolio(1_000.0)
        portfolio.apply_fill(fill(Side.BUY, 10, 100))
        portfolio.apply_fill(fill(Side.SELL, 14, 130))
        position = portfolio.position("AAPL")
        assert position is not None
        assert position.quantity == -4.0
        assert position.average_cost == 130.0
        assert position.realised_pnl == pytest.approx(300.0)

        portfolio.apply_fill(fill(Side.BUY, 4, 120))
        assert portfolio.quantity("AAPL") == 0.0
        assert portfolio.realised_pnl == pytest.approx(340.0)
        reconcile(portfolio)


class TestPropertiesAndCopies:
    def test_initial_state_and_invalid_arguments(self) -> None:
        portfolio = Portfolio(1_000.0)
        assert portfolio.cash == 1_000.0
        assert portfolio.initial_cash == 1_000.0
        assert portfolio.positions() == {}
        assert portfolio.equity == 1_000.0
        assert portfolio.realised_pnl == 0.0
        assert portfolio.unrealised_pnl == 0.0
        assert portfolio.commission_paid == 0.0

        for bad in (0.0, -1.0, float("inf"), float("nan")):
            with pytest.raises(ValueError):
                Portfolio(bad)
        with pytest.raises(ValueError):
            portfolio.mark("AAPL", 0.0)
        with pytest.raises(ValueError):
            portfolio.mark("AAPL", float("nan"))

    def test_marking_changes_unrealised_and_equity(self) -> None:
        portfolio = Portfolio(1_000.0)
        portfolio.apply_fill(fill(Side.BUY, 10, 100))
        portfolio.mark("AAPL", 110.0)
        position = portfolio.position("AAPL")
        assert position is not None
        assert position.unrealised_pnl == 100.0
        assert portfolio.unrealised_pnl == 100.0
        assert portfolio.equity == 1_100.0
        reconcile(portfolio)

    def test_returned_values_cannot_mutate_portfolio(self) -> None:
        portfolio = Portfolio(1_000.0)
        portfolio.apply_fill(fill(Side.BUY, 10, 100))
        position = portfolio.position("AAPL")
        positions = portfolio.positions()
        assert position is not None
        positions.clear()
        assert portfolio.quantity("AAPL") == 10.0
        with pytest.raises(FrozenInstanceError):
            position.quantity = 99.0  # type: ignore[misc]


@settings(deadline=None, max_examples=100)
@given(
    fills=st.lists(
        st.tuples(
            st.sampled_from(["AAPL", "MSFT"]),
            st.sampled_from([Side.BUY, Side.SELL]),
            st.floats(min_value=0.01, max_value=20.0, allow_nan=False, allow_infinity=False),
            st.floats(min_value=1.0, max_value=200.0, allow_nan=False, allow_infinity=False),
            st.floats(min_value=0.0, max_value=5.0, allow_nan=False, allow_infinity=False),
        ),
        max_size=50,
    )
)
def test_random_fill_sequences_reconcile(
    fills: list[tuple[str, Side, float, float, float]],
) -> None:
    portfolio = Portfolio(10_000.0)
    signed_sum: dict[str, float] = {}
    for symbol, side, quantity, price, commission in fills:
        event = FillEvent(symbol, TS, side, quantity, price, commission)
        portfolio.apply_fill(event)
        signed_sum[symbol] = signed_sum.get(symbol, 0.0) + (
            quantity if side is Side.BUY else -quantity
        )
        reconcile(portfolio)
        assert portfolio.quantity(symbol) == pytest.approx(signed_sum[symbol], abs=1e-7)
    for symbol, position in portfolio.positions().items():
        assert abs(position.quantity) > 1e-9
        assert position.average_cost != 0.0


def test_real_engine_fill_updates_the_fill_bars_equity() -> None:
    rows = pd.DataFrame(
        {
            "open": [100.0, 103.0, 106.0, 104.0],
            "high": [102.0, 105.0, 108.0, 106.0],
            "low": [99.0, 102.0, 105.0, 100.0],
            "close": [101.0, 104.0, 107.0, 101.0],
            "volume": [1_000.0] * 4,
        },
        index=pd.date_range("2024-01-01", periods=4, freq="D"),
    )
    engine = Engine(DataHandler(rows, symbol="AAPL"))
    broker = SimulatedBroker(fee_model=FixedFee(1.0))
    portfolio = Portfolio(1_000.0)

    broker.attach(engine)
    portfolio.attach(engine)
    stamps = {timestamp.to_pydatetime(): i for i, timestamp in enumerate(rows.index)}

    def strategy(bar: MarketEvent) -> list[Event]:
        if stamps[bar.timestamp] == 0:
            return [OrderEvent(bar.symbol, bar.timestamp, Side.BUY, 10)]
        if stamps[bar.timestamp] == 1:
            return [OrderEvent(bar.symbol, bar.timestamp, Side.SELL, 10)]
        return []

    engine.register(MarketEvent, strategy)
    engine.run()

    assert portfolio.quantity("AAPL") == 0.0
    assert portfolio.realised_pnl == pytest.approx(30.0)
    assert portfolio.commission_paid == pytest.approx(2.0)
    assert portfolio.cash == pytest.approx(1_028.0)
    assert len(portfolio.equity_curve) == 4
    assert [equity for _, equity in portfolio.equity_curve] == pytest.approx(
        [1_000.0, 1_009.0, 1_028.0, 1_028.0]
    )

