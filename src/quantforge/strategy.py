"""Base contract for event-driven strategies."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable

from quantforge.events import Event, MarketEvent


class Strategy(ABC):
    """Handle each current market event without direct access to future bars.

    Implementations receive only the current ``MarketEvent`` and return any
    follow-up events for the engine to queue. If a strategy later needs history,
    it should be supplied through an explicit cursor-safe interface rather than
    through the engine's underlying data handler.
    """

    @abstractmethod
    def on_market(self, bar: MarketEvent) -> Iterable[Event] | None:
        """Handle the current bar and optionally return follow-up events."""
