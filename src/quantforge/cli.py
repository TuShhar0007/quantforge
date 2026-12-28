"""Command-line interface for QuantForge."""

from __future__ import annotations

import argparse
import math
from collections.abc import Sequence
from pathlib import Path

from quantforge.data import DataHandler, load_csv
from quantforge.engine import Engine
from quantforge.events import MarketEvent
from quantforge.execution import SimulatedBroker
from quantforge.portfolio import Portfolio
from quantforge.strategies import STRATEGY_REGISTRY


def _positive_finite(value: str) -> float:
    try:
        parsed = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"must be a number, got {value!r}") from exc
    if not math.isfinite(parsed) or parsed <= 0:
        raise argparse.ArgumentTypeError(f"must be finite and greater than 0, got {value!r}")
    return parsed


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="quantforge")
    subparsers = parser.add_subparsers(dest="command", required=True)
    backtest = subparsers.add_parser("backtest", help="run a buy-and-hold CSV backtest")
    backtest.add_argument("--csv", required=True, type=Path, help="path to an OHLCV CSV file")
    backtest.add_argument("--symbol", required=True, help="symbol to attach to each bar")
    backtest.add_argument(
        "--initial-cash", required=True, type=_positive_finite, help="starting cash"
    )
    backtest.add_argument(
        "--quantity", required=True, type=_positive_finite, help="buy-and-hold order quantity"
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return a process exit code."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command != "backtest":
        parser.error(f"unsupported command: {args.command}")
    if not args.symbol.strip():
        parser.error("--symbol must be a non-empty string")
    symbol = args.symbol.strip()

    try:
        bars = load_csv(args.csv, symbol=symbol)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    engine = Engine(DataHandler(bars, symbol=symbol))
    broker = SimulatedBroker()
    portfolio = Portfolio(args.initial_cash)
    strategy = STRATEGY_REGISTRY.create("buy_and_hold", quantity=args.quantity)

    broker.attach(engine)
    portfolio.attach(engine)
    engine.register(MarketEvent, strategy.on_market)
    stats = engine.run()

    positions = portfolio.positions()
    open_position = positions.get(symbol)
    quantity = open_position.quantity if open_position is not None else 0.0
    active_orders = broker.orders.active_orders(symbol)
    submitted_orders = [
        order for order in broker.orders.all_orders() if order.symbol == symbol
    ]

    print("QuantForge backtest summary")
    print(f"Symbol: {symbol}")
    print(f"Bars processed: {stats.bars_processed}")
    print(f"Cash: {portfolio.cash:.6f}")
    print(f"Position quantity: {quantity:.6f}")
    print(f"Realised PnL: {portfolio.realised_pnl:.6f}")
    print(f"Unrealised PnL: {portfolio.unrealised_pnl:.6f}")
    print(f"Commissions: {portfolio.commission_paid:.6f}")
    print(f"Equity: {portfolio.equity:.6f}")
    if active_orders:
        print("Order status: PENDING (no later bar was available to fill the order)")
    else:
        print("Order status: FILLED" if submitted_orders else "Order status: NO ORDER")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
