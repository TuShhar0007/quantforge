"""Tests for quantforge.data.handler.

The core question these tests answer: can a strategy ever see a bar that has
not been handed out yet? They check it with exact-size histories, a sentinel
planted in the future, copy-safety in both directions, and a property test.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from quantforge.data import DataHandler
from quantforge.events import MarketEvent

SENTINEL = 999_999_999.0
COLUMNS = ["open", "high", "low", "close", "volume"]


def make_bars(n: int = 10, sentinel_from: int | None = None) -> pd.DataFrame:
    """``n`` valid daily bars. Rows at or after ``sentinel_from`` get a huge volume."""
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


@st.composite
def bar_frames(draw: st.DrawFn) -> pd.DataFrame:
    """Random but valid OHLCV frames of 1 to 30 daily bars."""
    n = draw(st.integers(min_value=1, max_value=30))
    price = st.floats(min_value=1.0, max_value=1_000.0, allow_nan=False, allow_infinity=False)
    rows: list[dict[str, float]] = []
    for _ in range(n):
        open_, close = draw(price), draw(price)
        high = max(open_, close) + draw(st.floats(min_value=0.0, max_value=10.0))
        low = min(open_, close) * draw(st.floats(min_value=0.5, max_value=1.0))
        volume = draw(st.floats(min_value=0.0, max_value=1e9))
        rows.append(
            {"open": open_, "high": high, "low": low, "close": close, "volume": volume}
        )
    index = pd.date_range("2020-01-01", periods=n, freq="D")
    return pd.DataFrame(rows, index=index)


# --------------------------------------------------------------------------
# The no-lookahead guarantee
# --------------------------------------------------------------------------


class TestNoLookahead:
    def test_history_grows_by_exactly_one_bar_per_step(self) -> None:
        handler = DataHandler(make_bars(8), symbol="AAPL")
        for i, event in enumerate(handler):
            history = handler.history()
            assert len(history) == i + 1
            assert history.index[-1] == pd.Timestamp(event.timestamp)
            assert (history.index <= pd.Timestamp(event.timestamp)).all()
            assert handler.bars_seen == i + 1
            assert handler.current_timestamp == pd.Timestamp(event.timestamp)

    def test_history_never_contains_future_sentinel(self) -> None:
        sentinel_row = 5
        handler = DataHandler(make_bars(10, sentinel_from=sentinel_row), symbol="AAPL")
        for i, _ in enumerate(handler):
            history = handler.history()
            if i < sentinel_row:
                assert (history["volume"] < SENTINEL).all(), f"future data leaked at step {i}"
            else:
                # sanity check: the sentinel is visible once its own bar is current
                assert history["volume"].iloc[-1] == SENTINEL

    def test_history_with_n_never_reaches_past_the_current_bar(self) -> None:
        handler = DataHandler(make_bars(10, sentinel_from=6), symbol="AAPL")
        for i, event in enumerate(handler):
            window = handler.history(3)
            assert len(window) == min(3, i + 1)
            assert window.index[-1] == pd.Timestamp(event.timestamp)
            if i < 6:
                assert (window["volume"] < SENTINEL).all()

    def test_history_before_first_bar_is_empty_but_keeps_columns(self) -> None:
        handler = DataHandler(make_bars(5), symbol="AAPL")
        history = handler.history()
        assert history.empty
        assert list(history.columns) == COLUMNS
        assert isinstance(history.index, pd.DatetimeIndex)
        assert handler.history(3).empty
        assert handler.current_timestamp is None
        assert handler.bars_seen == 0

    def test_history_after_exhaustion_is_the_full_frame(self) -> None:
        bars = make_bars(6)
        handler = DataHandler(bars, symbol="AAPL")
        list(handler)
        pd.testing.assert_frame_equal(handler.history(), bars, check_freq=False)

    @settings(
        max_examples=50,
        deadline=None,
        suppress_health_check=[HealthCheck.too_slow],
    )
    @given(bars=bar_frames())
    def test_property_history_is_always_a_prefix_of_the_data(self, bars: pd.DataFrame) -> None:
        handler = DataHandler(bars, symbol="XYZ")
        for i, event in enumerate(handler):
            history = handler.history()
            assert len(history) == i + 1
            assert history.index[-1] == pd.Timestamp(event.timestamp)
            assert (history.index <= pd.Timestamp(event.timestamp)).all()
            pd.testing.assert_frame_equal(history, bars.iloc[: i + 1], check_freq=False)
            window = handler.history(4)
            expected_window = bars.iloc[max(0, i - 3) : i + 1]
            pd.testing.assert_frame_equal(window, expected_window, check_freq=False)
            assert event.close == bars["close"].iloc[i]
        assert handler.bars_seen == len(bars)


# --------------------------------------------------------------------------
# Copy safety
# --------------------------------------------------------------------------


class TestCopySafety:
    def test_mutating_a_returned_history_does_not_affect_later_calls(self) -> None:
        handler = DataHandler(make_bars(6), symbol="AAPL")
        next(handler)
        next(handler)
        first = handler.history()
        first["close"] = -1.0
        first.loc[first.index[0], "volume"] = -5.0
        first.index = pd.date_range("2030-01-01", periods=len(first), freq="D")
        del first["high"]
        again = handler.history()
        assert len(again) == 2
        assert list(again.columns) == COLUMNS
        assert again.index[0] == pd.Timestamp("2024-01-01")
        assert (again["close"] > 0).all()
        assert (again["volume"] >= 0).all()

    def test_mutating_a_history_does_not_change_future_events(self) -> None:
        handler = DataHandler(make_bars(6), symbol="AAPL")
        next(handler)
        history = handler.history()
        history["close"] = -1.0
        assert next(handler).close == 101.0

    def test_mutating_the_input_after_construction_does_not_affect_the_handler(self) -> None:
        bars = make_bars(6)
        expected = make_bars(6)
        handler = DataHandler(bars, symbol="AAPL")
        bars["close"] = 1.0
        bars["high"] = 2.0
        bars["low"] = 0.5
        bars.index = pd.date_range("2030-01-01", periods=len(bars), freq="D")
        del bars["volume"]
        events = list(handler)
        assert len(events) == 6
        assert [e.close for e in events] == list(expected["close"])
        pd.testing.assert_frame_equal(handler.history(), expected, check_freq=False)

    def test_does_not_modify_the_callers_frame(self) -> None:
        bars = make_bars(6)
        before = bars.copy()
        list(DataHandler(bars, symbol="AAPL"))
        pd.testing.assert_frame_equal(bars, before)

    def test_history_calls_return_independent_objects(self) -> None:
        handler = DataHandler(make_bars(4), symbol="AAPL")
        next(handler)
        assert handler.history() is not handler.history()


# --------------------------------------------------------------------------
# Iteration
# --------------------------------------------------------------------------


class TestIteration:
    def test_yields_market_events_with_the_right_values(self) -> None:
        bars = make_bars(3)
        events = list(DataHandler(bars, symbol="AAPL"))
        assert all(isinstance(e, MarketEvent) for e in events)
        assert [e.symbol for e in events] == ["AAPL"] * 3
        second = events[1]
        assert (second.open, second.high, second.low, second.close, second.volume) == (
            100.5,
            102.0,
            100.0,
            101.0,
            1_001.0,
        )

    def test_event_timestamps_are_plain_datetimes_in_order(self) -> None:
        events = list(DataHandler(make_bars(4), symbol="AAPL"))
        assert all(type(e.timestamp) is datetime for e in events)
        assert [e.timestamp for e in events] == sorted(e.timestamp for e in events)
        assert events[0].timestamp == datetime(2024, 1, 1)

    def test_iter_returns_the_handler_itself(self) -> None:
        handler = DataHandler(make_bars(3), symbol="AAPL")
        assert iter(handler) is handler

    def test_exhausted_handler_keeps_raising_stop_iteration(self) -> None:
        handler = DataHandler(make_bars(2), symbol="AAPL")
        list(handler)
        assert not handler.has_next()
        with pytest.raises(StopIteration):
            next(handler)
        with pytest.raises(StopIteration):
            next(handler)
        assert handler.bars_seen == 2

    def test_has_next_tracks_progress(self) -> None:
        handler = DataHandler(make_bars(2), symbol="AAPL")
        assert handler.has_next()
        next(handler)
        assert handler.has_next()
        next(handler)
        assert not handler.has_next()

    def test_single_bar_frame(self) -> None:
        handler = DataHandler(make_bars(1), symbol="AAPL")
        assert len(list(handler)) == 1
        assert len(handler.history()) == 1

    def test_reset_rewinds_to_before_the_first_bar(self) -> None:
        handler = DataHandler(make_bars(5), symbol="AAPL")
        first_run = list(handler)
        handler.reset()
        assert handler.bars_seen == 0
        assert handler.current_timestamp is None
        assert handler.history().empty
        assert list(handler) == first_run

    def test_reset_in_the_middle_restarts_the_replay(self) -> None:
        handler = DataHandler(make_bars(5), symbol="AAPL")
        next(handler)
        next(handler)
        handler.reset()
        assert next(handler).close == 100.0
        assert len(handler.history()) == 1

    def test_works_with_timezone_aware_index(self) -> None:
        bars = make_bars(3)
        bars.index = bars.index.tz_localize("UTC")
        events = list(DataHandler(bars, symbol="AAPL"))
        assert events[0].timestamp.tzinfo is not None


# --------------------------------------------------------------------------
# Validation and symbol resolution
# --------------------------------------------------------------------------


class TestHistoryArgument:
    @pytest.mark.parametrize("bad", [0, -1, 1.5, "3", True])
    def test_rejects_invalid_n(self, bad: Any) -> None:
        handler = DataHandler(make_bars(3), symbol="AAPL")
        next(handler)
        with pytest.raises(ValueError, match="positive integer"):
            handler.history(bad)

    def test_n_larger_than_bars_seen_returns_everything_seen(self) -> None:
        handler = DataHandler(make_bars(5), symbol="AAPL")
        next(handler)
        next(handler)
        assert len(handler.history(100)) == 2


class TestSymbol:
    def test_explicit_symbol(self) -> None:
        assert DataHandler(make_bars(2), symbol="MSFT").symbol == "MSFT"

    def test_symbol_from_attrs(self) -> None:
        bars = make_bars(2)
        bars.attrs["symbol"] = "RELIANCE.NS"
        handler = DataHandler(bars)
        assert handler.symbol == "RELIANCE.NS"
        assert next(handler).symbol == "RELIANCE.NS"

    def test_argument_overrides_attrs(self) -> None:
        bars = make_bars(2)
        bars.attrs["symbol"] = "OLD"
        assert DataHandler(bars, symbol="NEW").symbol == "NEW"

    def test_symbol_is_trimmed(self) -> None:
        assert DataHandler(make_bars(2), symbol="  AAPL ").symbol == "AAPL"

    def test_missing_symbol_is_an_error(self) -> None:
        with pytest.raises(ValueError, match="symbol is required"):
            DataHandler(make_bars(2))

    @pytest.mark.parametrize("symbol", ["", "   "])
    def test_blank_symbol_is_an_error(self, symbol: str) -> None:
        with pytest.raises(ValueError, match="symbol is required"):
            DataHandler(make_bars(2), symbol=symbol)

    def test_non_string_attrs_symbol_is_an_error(self) -> None:
        bars = make_bars(2)
        bars.attrs["symbol"] = 123
        with pytest.raises(ValueError, match="symbol is required"):
            DataHandler(bars)


class TestBarValidation:
    def test_invalid_bars_are_rejected(self) -> None:
        bars = make_bars(4)
        bars.loc[bars.index[1], "high"] = 1.0
        with pytest.raises(ValueError, match="high is below"):
            DataHandler(bars, symbol="AAPL")

    def test_unsorted_bars_are_rejected(self) -> None:
        with pytest.raises(ValueError, match="sorted"):
            DataHandler(make_bars(4).iloc[::-1], symbol="AAPL")

    def test_empty_bars_are_rejected(self) -> None:
        with pytest.raises(ValueError, match="empty"):
            DataHandler(make_bars(4).iloc[0:0], symbol="AAPL")

    def test_missing_columns_are_rejected(self) -> None:
        with pytest.raises(ValueError, match="missing required column"):
            DataHandler(make_bars(4).drop(columns=["volume"]), symbol="AAPL")