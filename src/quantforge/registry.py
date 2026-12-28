"""Named strategy factory registry."""

from __future__ import annotations

import re
from collections.abc import Callable

from quantforge.strategies.strategy import Strategy

_VALID_NAME = re.compile(r"[a-z][a-z0-9_]*\Z")


class StrategyRegistry:
    """Map stable strategy names to factories that create Strategy instances."""

    def __init__(self) -> None:
        self._factories: dict[str, Callable[..., Strategy]] = {}

    def register(self, name: str, factory: Callable[..., Strategy]) -> None:
        """Register a strategy factory under a lowercase snake-case name."""
        if not isinstance(name, str) or _VALID_NAME.fullmatch(name) is None:
            raise ValueError(f"strategy name must be lowercase snake_case, got {name!r}")
        if name in self._factories:
            raise ValueError(f"strategy name {name!r} is already registered")
        if not callable(factory):
            raise TypeError(f"strategy factory must be callable, got {type(factory).__name__}")
        self._factories[name] = factory

    def create(self, name: str, **kwargs: object) -> Strategy:
        """Create a strategy by name, forwarding keyword arguments to its factory."""
        if not isinstance(name, str) or name not in self._factories:
            raise KeyError(f"unknown strategy {name!r}")
        strategy = self._factories[name](**kwargs)
        if not isinstance(strategy, Strategy):
            raise TypeError(
                f"factory registered as {name!r} must return a Strategy, "
                f"got {type(strategy).__name__}"
            )
        return strategy

    @property
    def names(self) -> tuple[str, ...]:
        """Registered names in registration order."""
        return tuple(self._factories)
