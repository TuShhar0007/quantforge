"""Tests for quantforge.engine.engine."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import FrozenInstanceError
from datetime import datetime
from typing import Any

import pandas as pd
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from quantforge.data import DataHandler
from quantforge.engine import Engine, RunStats
from quantforge.events import (
    Event,
    FillEvent,
    MarketEvent,
    OrderEvent,
    Side,
    SignalDirection,
    SignalEvent,
)

SENTINEL = 999_999_999.0
TS = datetime(2024, 1, 2, 9, 15)


def make_bars(n: int = 5, sentinel_from: int | None = None) -> pd.DataFrame:
    """``n`` valid daily bars; rows from ``sentinel_from`` on get a huge volume."""
    index = pd.date_range("2024-01-01", periods=n, freq="D")
    close = [100.0 + i for i in range(n)]
    volume = [1_000.0 + i for i in range(n)]
    if sentinel_from is not None:
        volume = [SENTINEL if i >= sentinel_from else v for i, v in enumerate(volume)]
    return pd.DataFrame(
        {
            "open": [c - 0.5 for c in close],
            "high": [c + 1.0 for c in close],
            "low": [c - 1.0 for c in close],
            "close": close,
            "volume": volume,
        },
        index=index,
    )


def make_engine(n: int = 5, **kwargs: Any) -> Engine:
    sentinel_from = kwargs.pop("sentinel_from", None)
    return Engine(DataHandler(make_bars(n, sentinel_from), symbol="AAPL"), **kwargs)


def signal(at: datetime = TS) -> SignalEvent:
    return SignalEvent("AAPL", at, SignalDirection.LONG)


def order(at: datetime = TS) -> OrderEvent:
    return OrderEvent("AAPL", at, Side.BUY, 1)


def fill(at: datetime = TS) -> FillEvent:
    return FillEvent("AAPL", at, Side.BUY, 1, 100.0)


# --------------------------------------------------------------------------
# Running with and without handlers
# --------------------------------------------------------------------------


class TestRunWithoutHandlers:
    def test_every_bar_is_processed_and_counted_as_unhandled(self) -> None:
        stats = make_engine(5).run()
        assert stats == RunStats(
            bars_processed=5,
            events_processed=5,
            events_by_type={"MarketEvent": 5},
            unhandled=5,
        )

    def test_strict_mode_raises_for_unhandled_events(self) -> None:
        with pytest.raises(LookupError, match="MarketEvent"):
            make_engine(3, strict=True).run()

    def test_strict_mode_is_fine_when_everything_is_handled(self) -> None:
        engine = make_engine(3, strict=True)
        engine.register(MarketEvent, lambda event: None)
        assert engine.run().unhandled == 0

    def test_strict_mode_catches_unhandled_follow_up_events(self) -> None:
        engine = make_engine(3, strict=True)
        engine.register(MarketEvent, lambda event: [signal()])
        with pytest.raises(LookupError, match="SignalEvent"):
            engine.run()

    def test_run_stats_are_immutable(self) -> None:
        stats = make_engine(2).run()
        with pytest.raises(FrozenInstanceError):
            stats.bars_processed = 99  # type: ignore[misc]

    def test_run_after_exhaustion_processes_nothing(self) -> None:
        engine = make_engine(4)
        assert engine.run().bars_processed == 4
        second = engine.run()
        assert second == RunStats(0, 0, {}, 0)


class TestMarketEventHandler:
    def test_called_once_per_bar_in_time_order_with_the_right_values(self) -> None:
        seen: list[MarketEvent] = []
        engine = make_engine(5)
        engine.register(MarketEvent, lambda event: seen.append(event))
        stats = engine.run()
        assert len(seen) == 5
        assert [e.timestamp for e in seen] == sorted(e.timestamp for e in seen)
        assert [e.close for e in seen] == [100.0, 101.0, 102.0, 103.0, 104.0]
        assert all(e.symbol == "AAPL" for e in seen)
        assert stats.events_by_type == {"MarketEvent": 5}
        assert stats.unhandled == 0

    def test_handlers_may_return_any_iterable_or_none(self) -> None:
        engine = make_engine(2)
        engine.register(MarketEvent, lambda event: None)
        engine.register(MarketEvent, lambda event: ())
        engine.register(MarketEvent, lambda event: iter([signal()]))  # generator-like
        engine.register(MarketEvent, lambda event: (s for s in [signal()]))
        stats = engine.run()
        assert stats.events_by_type["SignalEvent"] == 4  # two per bar


# --------------------------------------------------------------------------
# Ordering of events
# --------------------------------------------------------------------------


class TestEventOrdering:
    def test_follow_ups_are_processed_before_the_next_bar(self) -> None:
        log: list[str] = []
        engine = make_engine(3)

        def on_market(event: MarketEvent) -> list[Event]:
            log.append("market")
            return [signal()]

        def on_signal(event: SignalEvent) -> list[Event]:
            log.append("signal")
            return [order()]

        def on_order(event: OrderEvent) -> list[Event]:
            log.append("order")
            return [fill()]

        def on_fill(event: FillEvent) -> None:
            log.append("fill")

        engine.register(MarketEvent, on_market)
        engine.register(SignalEvent, on_signal)
        engine.register(OrderEvent, on_order)
        engine.register(FillEvent, on_fill)
        stats = engine.run()

        assert log == ["market", "signal", "order", "fill"] * 3
        assert stats.bars_processed == 3
        assert stats.events_processed == 12
        assert stats.events_by_type == {
            "MarketEvent": 3,
            "SignalEvent": 3,
            "OrderEvent": 3,
            "FillEvent": 3,
        }

    def test_follow_ups_are_first_in_first_out_not_depth_first(self) -> None:
        # market -> [signal, order]; the signal handler returns [fill].
        # FIFO: the order (queued earlier) is processed before the new fill.
        log: list[str] = []
        engine = make_engine(1)
        engine.register(MarketEvent, lambda e: (log.append("market"), [signal(), order()])[1])
        engine.register(SignalEvent, lambda e: (log.append("signal"), [fill()])[1])
        engine.register(OrderEvent, lambda e: log.append("order"))
        engine.register(FillEvent, lambda e: log.append("fill"))
        engine.run()
        assert log == ["market", "signal", "order", "fill"]

    def test_handlers_for_one_type_run_in_registration_order(self) -> None:
        log: list[str] = []
        engine = make_engine(2)
        engine.register(MarketEvent, lambda e: log.append("first"))
        engine.register(MarketEvent, lambda e: log.append("second"))
        engine.register(MarketEvent, lambda e: log.append("third"))
        engine.run()
        assert log == ["first", "second", "third"] * 2

    def test_events_from_several_handlers_are_queued_in_registration_order(self) -> None:
        log: list[str] = []
        engine = make_engine(1)
        engine.register(MarketEvent, lambda e: [signal()])
        engine.register(MarketEvent, lambda e: [order()])
        engine.register(SignalEvent, lambda e: log.append("signal"))
        engine.register(OrderEvent, lambda e: log.append("order"))
        engine.run()
        assert log == ["signal", "order"]

    def test_handlers_are_matched_on_the_exact_event_type(self) -> None:
        called: list[str] = []
        engine = make_engine(2)
        engine.register(SignalEvent, lambda e: called.append("signal"))
        stats = engine.run()
        assert called == []
        assert stats.unhandled == 2

    def test_events_are_timestamped_by_their_own_bar(self) -> None:
        stamps: list[datetime] = []
        engine = make_engine(3)
        engine.register(MarketEvent, lambda e: [signal(e.timestamp)])
        engine.register(SignalEvent, lambda e: stamps.append(e.timestamp))
        engine.run()
        assert stamps == [datetime(2024, 1, 1), datetime(2024, 1, 2), datetime(2024, 1, 3)]


# --------------------------------------------------------------------------
# Feedback-loop guard
# --------------------------------------------------------------------------


class TestFeedbackLoopGuard:
    def test_handler_that_keeps_returning_its_own_type_is_stopped(self) -> None:
        engine = make_engine(3, max_events_per_bar=10)
        engine.register(SignalEvent, lambda e: [signal()])
        engine.register(MarketEvent, lambda e: [signal()])
        with pytest.raises(RuntimeError, match="feedback loop"):
            engine.run()

    def test_limit_counts_every_event_of_the_bar_including_follow_ups(self) -> None:
        def chain(extra: int) -> Engine:
            engine = make_engine(2, max_events_per_bar=3)
            engine.register(MarketEvent, lambda e: [signal() for _ in range(extra)])
            return engine

        # market + 2 follow-ups = 3 events per bar: exactly at the limit, allowed
        assert chain(2).run().events_processed == 6
        # market + 3 follow-ups = 4 events: one over the limit
        with pytest.raises(RuntimeError, match="more than 3 events"):
            chain(3).run()

    def test_limit_applies_per_bar_not_over_the_whole_run(self) -> None:
        engine = make_engine(50, max_events_per_bar=2)
        engine.register(MarketEvent, lambda e: [signal()])
        assert engine.run().events_processed == 100

    def test_error_names_the_bar(self) -> None:
        engine = make_engine(4, max_events_per_bar=2)
        engine.register(MarketEvent, lambda e: [signal(), signal()])
        with pytest.raises(RuntimeError, match="bar 1"):
            engine.run()

    @pytest.mark.parametrize("bad", [0, -1, 1.5, "10", True, None])
    def test_rejects_invalid_limits(self, bad: Any) -> None:
        with pytest.raises(ValueError, match="positive integer"):
            make_engine(3, max_events_per_bar=bad)


# --------------------------------------------------------------------------
# No lookahead through the engine
# --------------------------------------------------------------------------


class TestNoLookahead:
    def test_history_inside_handlers_only_covers_bars_processed_so_far(self) -> None:
        engine = make_engine(8)
        observed: list[tuple[int, pd.Timestamp, pd.Timestamp]] = []

        def on_market(event: MarketEvent) -> None:
            history = engine.history()
            observed.append((len(history), history.index[-1], pd.Timestamp(event.timestamp)))

        engine.register(MarketEvent, on_market)
        engine.run()
        assert [length for length, _, _ in observed] == list(range(1, 9))
        assert all(last == current for _, last, current in observed)

    def test_future_sentinel_is_never_visible_before_its_bar(self) -> None:
        sentinel_row = 5
        engine = make_engine(10, sentinel_from=sentinel_row)
        bars_seen = 0
        leaks: list[int] = []

        def on_market(event: MarketEvent) -> None:
            nonlocal bars_seen
            bars_seen += 1
            history = engine.history()
            window = engine.history(3)
            visible_early = bars_seen <= sentinel_row and (
                (history["volume"] >= SENTINEL).any() or (window["volume"] >= SENTINEL).any()
            )
            if visible_early:
                leaks.append(bars_seen)

        engine.register(MarketEvent, on_market)
        engine.run()
        assert leaks == []
        assert bars_seen == 10

    def test_follow_up_handlers_see_the_same_bar_as_the_market_handler(self) -> None:
        engine = make_engine(5)
        lengths: list[int] = []
        engine.register(MarketEvent, lambda e: [signal()])
        engine.register(SignalEvent, lambda e: lengths.append(len(engine.history())))
        engine.run()
        assert lengths == [1, 2, 3, 4, 5]

    def test_engine_does_not_expose_its_data_source(self) -> None:
        engine = make_engine(3)
        for name in dir(engine):
            if name.startswith("_"):
                continue
            value = getattr(engine, name)
            assert not isinstance(value, DataHandler | pd.DataFrame), name

    def test_history_cannot_be_used_to_modify_the_engine_data(self) -> None:
        engine = make_engine(4)
        closes: list[float] = []

        def on_market(event: MarketEvent) -> None:
            history = engine.history()
            history["close"] = -1.0
            closes.append(float(engine.history()["close"].iloc[-1]))

        engine.register(MarketEvent, on_market)
        engine.run()
        assert closes == [100.0, 101.0, 102.0, 103.0]


# --------------------------------------------------------------------------
# Errors and validation
# --------------------------------------------------------------------------


class TestErrors:
    def test_handler_exceptions_propagate_unchanged(self) -> None:
        boom = KeyError("boom")

        def on_market(event: MarketEvent) -> None:
            raise boom

        engine = make_engine(3)
        engine.register(MarketEvent, on_market)
        with pytest.raises(KeyError) as excinfo:
            engine.run()
        assert excinfo.value is boom

    def test_exception_stops_the_run_at_that_bar(self) -> None:
        calls: list[float] = []

        def on_market(event: MarketEvent) -> None:
            calls.append(event.close)
            if len(calls) == 2:
                raise RuntimeError("stop")

        engine = make_engine(5)
        engine.register(MarketEvent, on_market)
        with pytest.raises(RuntimeError, match="stop"):
            engine.run()
        assert calls == [100.0, 101.0]

    def test_handler_returning_a_single_event_is_rejected_clearly(self) -> None:
        engine = make_engine(1)
        engine.register(MarketEvent, lambda e: signal())  # type: ignore[arg-type,return-value]
        with pytest.raises(TypeError, match="return an iterable"):
            engine.run()

    def test_handler_returning_a_non_event_is_rejected(self) -> None:
        engine = make_engine(1)
        engine.register(MarketEvent, lambda e: ["not an event"])  # type: ignore[list-item]
        with pytest.raises(TypeError, match="expected one of"):
            engine.run()


class TestRegister:
    @pytest.mark.parametrize("bad", [str, int, "MarketEvent", None, Event, signal()])
    def test_rejects_unknown_event_types(self, bad: Any) -> None:
        with pytest.raises(TypeError, match="event_type"):
            make_engine(2).register(bad, lambda e: None)

    @pytest.mark.parametrize("bad", [None, "handler", 42])
    def test_rejects_non_callable_handlers(self, bad: Any) -> None:
        with pytest.raises(TypeError, match="callable"):
            make_engine(2).register(MarketEvent, bad)

    def test_registering_after_construction_but_before_run_is_enough(self) -> None:
        seen: list[float] = []
        engine = make_engine(3)
        engine.register(MarketEvent, lambda e: seen.append(e.close))
        engine.run()
        assert seen == [100.0, 101.0, 102.0]


# --------------------------------------------------------------------------
# Property test
# --------------------------------------------------------------------------


@st.composite
def bar_frames(draw: st.DrawFn) -> pd.DataFrame:
    n = draw(st.integers(min_value=1, max_value=25))
    price = st.floats(min_value=1.0, max_value=1_000.0, allow_nan=False, allow_infinity=False)
    rows: list[dict[str, float]] = []
    for _ in range(n):
        open_, close = draw(price), draw(price)
        rows.append(
            {
                "open": open_,
                "high": max(open_, close) + draw(st.floats(min_value=0.0, max_value=10.0)),
                "low": min(open_, close) * draw(st.floats(min_value=0.5, max_value=1.0)),
                "close": close,
                "volume": draw(st.floats(min_value=0.0, max_value=1e9)),
            }
        )
    return pd.DataFrame(rows, index=pd.date_range("2020-01-01", periods=n, freq="D"))


class TestProperties:
    @settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])
    @given(bars=bar_frames())
    def test_pass_through_run_processes_every_bar_exactly_once(self, bars: pd.DataFrame) -> None:
        engine = Engine(DataHandler(bars, symbol="XYZ"))
        seen: list[datetime] = []
        engine.register(MarketEvent, lambda e: seen.append(e.timestamp))
        stats = engine.run()
        assert stats.bars_processed == len(bars)
        assert stats.events_processed == len(bars)
        assert stats.unhandled == 0
        assert seen == [ts.to_pydatetime() for ts in bars.index]

    @settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])
    @given(bars=bar_frames(), extra=st.integers(min_value=0, max_value=4))
    def test_follow_ups_multiply_the_event_count_and_history_stays_a_prefix(
        self, bars: pd.DataFrame, extra: int
    ) -> None:
        engine = Engine(DataHandler(bars, symbol="XYZ"))
        lengths: list[int] = []

        def on_market(event: MarketEvent) -> Iterable[Event]:
            lengths.append(len(engine.history()))
            return [signal(event.timestamp) for _ in range(extra)]

        engine.register(MarketEvent, on_market)
        stats = engine.run()
        assert stats.events_processed == len(bars) * (1 + extra)
        assert lengths == list(range(1, len(bars) + 1))
        