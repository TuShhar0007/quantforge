"""Small trading strategies."""

from quantforge.strategies.buy_and_hold import BuyAndHold
from quantforge.strategies.registry import StrategyRegistry
from quantforge.strategies.strategy import Strategy

STRATEGY_REGISTRY = StrategyRegistry()
STRATEGY_REGISTRY.register("buy_and_hold", BuyAndHold)

__all__ = ["STRATEGY_REGISTRY", "BuyAndHold", "Strategy", "StrategyRegistry"]
