"""Tests for quantforge.engine.queue."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest

from quantforge.engine import EventQueue
from quantforge.events import (
    FillEvent,
    MarketEvent,
    OrderEvent,
    Side,
    SignalDirection,
    SignalEvent,
)

TS = datetime(2024, 1, 2, 9, 15)


def one_of_each() -> list[Any]:
    return [
        MarketEvent("AAPL", TS, 100.0, 105.0, 99.0, 103.0, 1000.0),
        SignalEvent("AAPL", TS, SignalDirection.LONG),
        OrderEvent("AAPL", TS, Side.BUY, 10),
        FillEvent("AAPL", TS, Side.BUY, 10, 103.0),
    ]


class TestOrdering:
    def test_events_come_out_in_the_order_they_went_in(self) -> None:
        queue = EventQueue()
        events = one_of_each()
        for event in events:
            queue.put(event)
        assert [queue.get() for _ in events] == events

    def test_interleaved_puts_and_gets_stay_first_in_first_out(self) -> None:
        queue = EventQueue()
        a, b, c, d = one_of_each()
        queue.put(a)
        queue.put(b)
        assert queue.get() is a
        queue.put(c)
        queue.put(d)
        assert [queue.get(), queue.get(), queue.get()] == [b, c, d]

    def test_equal_events_are_kept_separately(self) -> None:
        queue = EventQueue()
        event = one_of_each()[0]
        queue.put(event)
        queue.put(event)
        assert len(queue) == 2


class TestSizeAndEmptiness:
    def test_new_queue_is_empty(self) -> None:
        queue = EventQueue()
        assert queue.empty()
        assert len(queue) == 0

    def test_length_tracks_puts_and_gets(self) -> None:
        queue = EventQueue()
        for i, event in enumerate(one_of_each(), start=1):
            queue.put(event)
            assert len(queue) == i
            assert not queue.empty()
        for remaining in (3, 2, 1, 0):
            queue.get()
            assert len(queue) == remaining
        assert queue.empty()

    def test_get_on_empty_queue_raises_index_error(self) -> None:
        with pytest.raises(IndexError, match="empty"):
            EventQueue().get()

    def test_get_after_draining_raises_index_error(self) -> None:
        queue = EventQueue()
        queue.put(one_of_each()[0])
        queue.get()
        with pytest.raises(IndexError, match="empty"):
            queue.get()


class TestValidation:
    @pytest.mark.parametrize("event", one_of_each(), ids=lambda e: type(e).__name__)
    def test_accepts_every_event_class(self, event: Any) -> None:
        queue = EventQueue()
        queue.put(event)
        assert queue.get() is event

    @pytest.mark.parametrize(
        "bad",
        ["MarketEvent", 1, 1.5, None, {"symbol": "AAPL"}, (1, 2), MarketEvent, object()],
        ids=["str", "int", "float", "None", "dict", "tuple", "class-not-instance", "object"],
    )
    def test_rejects_anything_that_is_not_an_event(self, bad: Any) -> None:
        queue = EventQueue()
        with pytest.raises(TypeError, match="expected one of"):
            queue.put(bad)
        assert queue.empty()  # a rejected put must not change the queue