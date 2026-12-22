"""Cash and position accounting for filled trades."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from numbers import Real
from typing import TYPE_CHECKING

from quantforge.events import FillEvent, MarketEvent, Side
from quantforge.portfolio.position import FLAT_TOLERANCE, Position

if TYPE_CHECKING:
    from quantforge.engine import Engine


@dataclass(slots=True)
class _PositionState:
    quantity: float
    average_cost: float
    realised_pnl: float
    last_price: float


class Portfolio:
    """Accounting-only portfolio with signed quantities."""

    def __init__(self, initial_cash: float) -> None:
        if (
            isinstance(initial_cash, bool)
            or not isinstance(initial_cash, Real)
            or not math.isfinite(float(initial_cash))
            or float(initial_cash) <= 0
        ):
            raise ValueError(
                f"initial_cash must be finite and greater than 0, got {initial_cash!r}"
            )
        self._initial_cash: float = float(initial_cash)
        self._cash: float = self._initial_cash
        self._positions: dict[str, _PositionState] = {}
        self._latest_prices: dict[str, float] = {}
        self._realised_by_symbol: dict[str, float] = {}
        self._commission_paid: float = 0.0
        self.equity_curve: list[tuple[datetime, float]] = []

    @property
    def cash(self) -> float:
        """Cash available under this portfolio."""
        return self._cash

    @property
    def initial_cash(self) -> float:
        """Cash at portfolio construction."""
        return self._initial_cash

    @property
    def realised_pnl(self) -> float:
        """Gross realised profit or loss across every symbol."""
        return sum(self._realised_by_symbol.values())

    @property
    def unrealised_pnl(self) -> float:
        """Unrealised profit or loss across open positions."""
        return sum(
            state.quantity * (state.last_price - state.average_cost)
            for state in self._positions.values()
            if abs(state.quantity) > FLAT_TOLERANCE
        )

    @property
    def commission_paid(self) -> float:
        """Total commission paid on fills."""
        return self._commission_paid

    @property
    def market_value(self) -> float:
        """Marked value across open positions."""
        return sum(state.quantity * state.last_price for state in self._positions.values())

    @property
    def equity(self) -> float:
        """Cash plus marked position value."""
        return self._cash + self.market_value

    def apply_fill(self, fill: FillEvent) -> None:
        """Apply one fill to cash and the symbol's signed position."""
        if not isinstance(fill, FillEvent):
            raise TypeError(f"fill must be a FillEvent, got {type(fill).__name__}")

        quantity = float(fill.quantity)
        signed_fill = quantity if fill.side is Side.BUY else -quantity
        state = self._positions.get(fill.symbol)

        if state is None:
            state = _PositionState(
                quantity=0.0,
                average_cost=0.0,
                realised_pnl=self._realised_by_symbol.get(fill.symbol, 0.0),
                last_price=self._latest_prices.get(fill.symbol, fill.fill_price),
            )

        if abs(state.quantity) <= FLAT_TOLERANCE:
            state.quantity = 0.0
            state.average_cost = 0.0
            state.realised_pnl = self._realised_by_symbol.get(fill.symbol, 0.0)
            if fill.symbol not in self._positions:
                state.last_price = self._latest_prices.get(fill.symbol, fill.fill_price)
        else:
            state.last_price = state.last_price

        if abs(state.quantity) <= FLAT_TOLERANCE:
            if quantity <= FLAT_TOLERANCE:
                state.quantity = 0.0
                state.average_cost = 0.0
            else:
                state.quantity = signed_fill
                state.average_cost = fill.fill_price
        elif (state.quantity > 0 and signed_fill > 0) or (
            state.quantity < 0 and signed_fill < 0
        ):
            old_quantity = abs(state.quantity)
            new_quantity = old_quantity + quantity
            state.average_cost = (
                state.average_cost * old_quantity + fill.fill_price * quantity
            ) / new_quantity
            state.quantity += signed_fill
        else:
            closed_quantity = min(quantity, abs(state.quantity))
            if state.quantity > 0:
                realised = (fill.fill_price - state.average_cost) * closed_quantity
            else:
                realised = (state.average_cost - fill.fill_price) * closed_quantity

            state.realised_pnl += realised
            self._realised_by_symbol[fill.symbol] = state.realised_pnl
            new_quantity = state.quantity + signed_fill

            if abs(new_quantity) <= FLAT_TOLERANCE:
                state.quantity = 0.0
                state.average_cost = 0.0
            elif (state.quantity > 0 > new_quantity) or (state.quantity < 0 < new_quantity):
                state.quantity = new_quantity
                state.average_cost = fill.fill_price
            else:
                state.quantity = new_quantity

        if fill.side is Side.BUY:
            self._cash -= quantity * fill.fill_price + fill.commission
        else:
            self._cash += quantity * fill.fill_price - fill.commission
        self._commission_paid += fill.commission
        self._realised_by_symbol.setdefault(fill.symbol, state.realised_pnl)

        if abs(state.quantity) <= FLAT_TOLERANCE:
            state.quantity = 0.0
            state.average_cost = 0.0
            self._positions.pop(fill.symbol, None)
            self._realised_by_symbol[fill.symbol] = state.realised_pnl
        else:
            self._positions[fill.symbol] = state

        self._update_latest_equity_curve()

    def mark(self, symbol: str, price: float) -> None:
        """Set a symbol's latest price."""
        if not isinstance(symbol, str) or not symbol.strip():
            raise ValueError("symbol must be a non-empty string")
        if (
            isinstance(price, bool)
            or not isinstance(price, Real)
            or not math.isfinite(float(price))
            or float(price) <= 0
        ):
            raise ValueError(
                f"price must be finite and greater than 0, got {price!r}"
            )
        marked_price = float(price)
        self._latest_prices[symbol] = marked_price
        state = self._positions.get(symbol)
        if state is not None:
            state.last_price = marked_price

    def position(self, symbol: str) -> Position | None:
        """Return an immutable snapshot of an open position."""
        state = self._positions.get(symbol)
        if state is None or abs(state.quantity) <= FLAT_TOLERANCE:
            return None
        return Position(
            symbol=symbol,
            quantity=state.quantity,
            average_cost=state.average_cost,
            realised_pnl=state.realised_pnl,
            last_price=state.last_price,
        )

    def positions(self) -> dict[str, Position]:
        """Return a copy of all open position snapshots."""
        return {
            symbol: Position(
                symbol=symbol,
                quantity=state.quantity,
                average_cost=state.average_cost,
                realised_pnl=state.realised_pnl,
                last_price=state.last_price,
            )
            for symbol, state in self._positions.items()
            if abs(state.quantity) > FLAT_TOLERANCE
        }

    def quantity(self, symbol: str) -> float:
        """Return signed quantity for a symbol, or zero when unknown/flat."""
        state = self._positions.get(symbol)
        if state is None or abs(state.quantity) <= FLAT_TOLERANCE:
            return 0.0
        return state.quantity

    def attach(self, engine: Engine) -> None:
        """Register portfolio handlers with an engine-like object."""
        engine.register(FillEvent, self._on_fill)
        engine.register(MarketEvent, self._on_market)

    def _on_fill(self, fill: FillEvent) -> None:
        self.apply_fill(fill)

    def _on_market(self, bar: MarketEvent) -> None:
        self.mark(bar.symbol, bar.close)
        timestamp = bar.timestamp
        if self.equity_curve and self.equity_curve[-1][0] == timestamp:
            self.equity_curve[-1] = (timestamp, self.equity)
        else:
            self.equity_curve.append((timestamp, self.equity))

    def _update_latest_equity_curve(self) -> None:
        if not self.equity_curve:
            return
        timestamp, _ = self.equity_curve[-1]
        self.equity_curve[-1] = (timestamp, self.equity)
