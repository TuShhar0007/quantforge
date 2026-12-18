"""First-in, first-out queue of engine events."""

from __future__ import annotations

from collections import deque
from typing import get_args

from quantforge.events import Event

#: The concrete event classes the engine understands, taken from the ``Event`` union.
EVENT_TYPES: tuple[type, ...] = get_args(Event)


class EventQueue:
    """A FIFO queue that only accepts :data:`~quantforge.events.Event` objects.

    Events come out in exactly the order they went in. The engine relies on this
    to process the follow-up events of one bar in a predictable order.
    """

    def __init__(self) -> None:
        self._items: deque[Event] = deque()

    def put(self, event: Event) -> None:
        """Add an event to the back of the queue.

        Raises:
            TypeError: If ``event`` is not one of the engine's event classes.
        """
        if not isinstance(event, EVENT_TYPES):
            names = ", ".join(t.__name__ for t in EVENT_TYPES)
            raise TypeError(f"expected one of ({names}), got {type(event).__name__}")
        self._items.append(event)

    def get(self) -> Event:
        """Remove and return the event at the front of the queue.

        Raises:
            IndexError: If the queue is empty.
        """
        if not self._items:
            raise IndexError("cannot get from an empty EventQueue")
        return self._items.popleft()

    def empty(self) -> bool:
        """Whether the queue holds no events."""
        return not self._items

    def __len__(self) -> int:
        return len(self._items)