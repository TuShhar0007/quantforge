"""The engine's main loop: replay bars and dispatch events to handlers.

The loop is deliberately small. For every bar it puts one ``MarketEvent`` on a
queue and then drains the queue completely, calling the handlers registered for
each event's type. Handlers never touch the queue; they *return* any follow-up
events, which the engine appends in order. Draining before moving on means that
everything caused by bar ``t`` (signals, orders, fills) is processed before bar
``t + 1`` is read.

Handlers read market data only through :meth:`Engine.history`, which is backed
by :meth:`DataHandler.history` and therefore can never return a future bar.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, TypeVar, cast

import pandas as pd

from quantforge.data.handler import DataHandler
from quantforge.engine.queue import EVENT_TYPES, EventQueue
from quantforge.events import Event, FillEvent, MarketEvent, OrderEvent, SignalEvent

if TYPE_CHECKING:
    from quantforge.strategies.strategy import Strategy

#: Any of the four event classes. A handler receives one event of the type it was
#: registered for and may return follow-up events (an iterable) or ``None``.
E = TypeVar("E", MarketEvent, SignalEvent, OrderEvent, FillEvent)


@dataclass(frozen=True, slots=True)
class RunStats:
    """Summary of a completed :meth:`Engine.run`.

    Attributes:
        bars_processed: Number of bars replayed.
        events_processed: Every event taken off the queue, handled or not.
        events_by_type: ``events_processed`` split by event class name.
        unhandled: How many of those events had no registered handler.
    """

    bars_processed: int
    events_processed: int
    events_by_type: dict[str, int]
    unhandled: int


class Engine:
    """Replays a :class:`DataHandler` and dispatches events to handlers.

    Args:
        data: Source of bars. The engine keeps it private; handlers get data
            only through :meth:`history`.
        max_events_per_bar: Safety limit on events processed for a single bar.
            Exceeding it means handlers are feeding each other forever.
        strict: If true, an event with no registered handler raises
            ``LookupError`` instead of being counted as unhandled.

    Raises:
        ValueError: If ``max_events_per_bar`` is not a positive integer.
    """

    def __init__(
        self,
        data: DataHandler,
        max_events_per_bar: int = 1000,
        strict: bool = False,
    ) -> None:
        if (
            isinstance(max_events_per_bar, bool)
            or not isinstance(max_events_per_bar, int)
            or max_events_per_bar <= 0
        ):
            raise ValueError(
                f"max_events_per_bar must be a positive integer, got {max_events_per_bar!r}"
            )
        self._data = data
        self._max_events_per_bar = max_events_per_bar
        self._strict = strict
        self._handlers: defaultdict[type, list[Callable[[Any], Iterable[Event] | None]]] = (
            defaultdict(list)
        )

    def register(self, event_type: type[E], handler: Callable[[E], Iterable[Event] | None]) -> None:
        """Register ``handler`` for events of exactly ``event_type``.

        Handlers for one type run in registration order.

        Raises:
            TypeError: If ``event_type`` is not one of the four event classes, or
                ``handler`` is not callable.
        """
        if event_type not in EVENT_TYPES:
            names = ", ".join(t.__name__ for t in EVENT_TYPES)
            raise TypeError(f"event_type must be one of ({names}), got {event_type!r}")
        if not callable(handler):
            raise TypeError(f"handler must be callable, got {type(handler).__name__}")
        self._handlers[event_type].append(handler)

    def register_strategy(self, strategy: Strategy) -> None:
        """Register a strategy with an immutable, current-bar history snapshot."""
        from quantforge.strategies.strategy import Strategy, StrategyContext

        if not isinstance(strategy, Strategy):
            raise TypeError(f"strategy must be a Strategy, got {type(strategy).__name__}")

        def handle_market(bar: MarketEvent) -> Iterable[Event] | None:
            history = self.history()
            snapshots = tuple(
                MarketEvent(
                    symbol=bar.symbol,
                    timestamp=cast(pd.Timestamp, timestamp).to_pydatetime(),
                    open=float(row["open"]),
                    high=float(row["high"]),
                    low=float(row["low"]),
                    close=float(row["close"]),
                    volume=float(row["volume"]),
                )
                for timestamp, row in history.iterrows()
            )
            return strategy.on_market(bar, StrategyContext(snapshots))

        self.register(MarketEvent, handle_market)

    def history(self, n: int | None = None) -> pd.DataFrame:
        """Bars seen so far, up to and including the current bar.

        This is the only way handlers may read market data. See
        :meth:`DataHandler.history` for the exact guarantees.
        """
        return self._data.history(n)

    def run(self) -> RunStats:
        """Replay every remaining bar and return summary statistics.

        Raises:
            LookupError: In strict mode, for an event with no handler.
            RuntimeError: If one bar causes more than ``max_events_per_bar`` events.
            TypeError: If a handler returns something other than ``None`` or an
                iterable of events.
        """
        queue = EventQueue()
        bars = 0
        events = 0
        unhandled = 0
        by_type: dict[str, int] = {}

        while self._data.has_next():
            queue.put(next(self._data))
            bars += 1
            processed_this_bar = 0

            while not queue.empty():
                if processed_this_bar >= self._max_events_per_bar:
                    raise RuntimeError(
                        f"more than {self._max_events_per_bar} events were processed for one "
                        f"bar (bar {bars}); handlers are probably feeding each other in a "
                        "feedback loop"
                    )
                event = queue.get()
                processed_this_bar += 1
                events += 1
                name = type(event).__name__
                by_type[name] = by_type.get(name, 0) + 1

                handlers = self._handlers.get(type(event))
                if not handlers:
                    if self._strict:
                        raise LookupError(f"no handler registered for {name}")
                    unhandled += 1
                    continue

                for handler in handlers:
                    produced = handler(event)
                    if produced is None:
                        continue
                    if isinstance(produced, EVENT_TYPES):
                        raise TypeError(
                            f"a {name} handler returned a single {type(produced).__name__}; "
                            "return an iterable of events (for example a list) or None"
                        )
                    for follow_up in produced:
                        queue.put(follow_up)

        return RunStats(
            bars_processed=bars,
            events_processed=events,
            events_by_type=dict(by_type),
            unhandled=unhandled,
        )