"""Replay bars one at a time so a strategy can never see the future.

:class:`DataHandler` is the only way market data reaches the engine. It hands
out one :class:`~quantforge.events.MarketEvent` per call and answers history
queries from a cursor, so at step ``t`` only bars ``0..t`` are reachable.
There is deliberately no public accessor for the full frame.

Python cannot truly hide attributes: code that reaches into ``handler._bars``
bypasses the guarantee. The engine must therefore give strategies the output
of :meth:`DataHandler.history`, never the handler's internals.
"""

from __future__ import annotations

from collections.abc import Iterator

import pandas as pd

from quantforge.data.schema import validate_bars
from quantforge.events import MarketEvent


class DataHandler:
    """Iterator over one symbol's bars that exposes only the past.

    Args:
        bars: OHLCV bars for a single symbol (see :func:`validate_bars`). The
            frame is validated and copied, so later changes to the caller's
            frame do not affect the handler.
        symbol: Ticker for the emitted events. Defaults to
            ``bars.attrs["symbol"]``, which the loaders set.

    Raises:
        ValueError: If the bars fail validation, or no non-empty symbol is
            available from either argument.
    """

    def __init__(self, bars: pd.DataFrame, symbol: str | None = None) -> None:
        resolved = symbol if symbol is not None else bars.attrs.get("symbol")
        if not isinstance(resolved, str) or not resolved.strip():
            raise ValueError(
                "a symbol is required: pass symbol=... or set bars.attrs['symbol'] "
                "(the CSV and Yahoo loaders do this)"
            )
        self._symbol = resolved.strip()
        self._bars = validate_bars(bars)  # validate_bars returns a private copy
        self._cursor = 0  # number of bars handed out so far

    @property
    def symbol(self) -> str:
        """Ticker attached to every emitted event."""
        return self._symbol

    @property
    def bars_seen(self) -> int:
        """How many bars have been handed out so far."""
        return self._cursor

    @property
    def current_timestamp(self) -> pd.Timestamp | None:
        """Timestamp of the latest bar handed out, or ``None`` before the first."""
        if self._cursor == 0:
            return None
        latest: pd.Timestamp = pd.Timestamp(self._bars.index[self._cursor - 1])
        return latest

    def has_next(self) -> bool:
        """Whether another bar is available."""
        return self._cursor < len(self._bars)

    def reset(self) -> None:
        """Rewind to before the first bar."""
        self._cursor = 0

    def __iter__(self) -> Iterator[MarketEvent]:
        return self

    def __next__(self) -> MarketEvent:
        if not self.has_next():
            raise StopIteration
        row = self._bars.iloc[self._cursor]
        timestamp = pd.Timestamp(self._bars.index[self._cursor]).to_pydatetime()
        event = MarketEvent(
            symbol=self._symbol,
            timestamp=timestamp,
            open=float(row["open"]),
            high=float(row["high"]),
            low=float(row["low"]),
            close=float(row["close"]),
            volume=float(row["volume"]),
        )
        self._cursor += 1
        return event

    def history(self, n: int | None = None) -> pd.DataFrame:
        """Return the bars seen so far, up to and including the current bar.

        Args:
            n: If given, return only the last ``n`` of those bars.

        Returns:
            A new frame each call; changing it never affects the handler. Before
            the first bar has been handed out it is empty but keeps the columns.

        Raises:
            ValueError: If ``n`` is not a positive integer.
        """
        if n is not None and (isinstance(n, bool) or not isinstance(n, int) or n <= 0):
            raise ValueError(f"n must be a positive integer or None, got {n!r}")
        end = self._cursor  # exclusive, so row `cursor` (the next bar) is never included
        start = 0 if n is None else max(0, end - n)
        seen: pd.DataFrame = self._bars.iloc[start:end].copy()
        return seen