"""Load daily OHLCV bars from Yahoo Finance, with an on-disk Parquet cache.

Downloads go through :func:`quantforge.data.schema.validate_bars` before they
are returned *or cached*, so bad data never reaches the engine and never gets
saved to disk. Later calls with the same symbol and date range read the cache
instead of hitting the network, which keeps backtests fast and repeatable.

Requires the optional ``data`` dependencies (``yfinance`` and ``pyarrow``)::

    pip install -e ".[data]"
"""

from __future__ import annotations

import re
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from quantforge.data.schema import PRICE_COLUMNS, validate_bars

_INSTALL_HINT = 'install the data extras with: pip install -e ".[data]"'

DateLike = str | date | datetime | pd.Timestamp


def _normalise_column(name: object) -> str:
    """Lowercase a header, trim it, and turn inner spaces into underscores."""
    return "_".join(str(name).strip().lower().split())


def _to_date_string(value: DateLike, name: str) -> str:
    """Convert a date-like value to ``YYYY-MM-DD``."""
    try:
        return str(pd.Timestamp(value).strftime("%Y-%m-%d"))
    except (ValueError, TypeError) as exc:
        raise ValueError(f"invalid {name} date: {value!r}") from exc


def _cache_path(cache_dir: Path, symbol: str, start: str, end: str) -> Path:
    """Build a filesystem-safe cache file name such as ``RELIANCE.NS_2024-01-01_2024-06-01``."""
    safe_symbol = re.sub(r"[^A-Za-z0-9._-]", "_", symbol)
    return cache_dir / f"{safe_symbol}_{start}_{end}.parquet"


def _flatten_columns(raw: pd.DataFrame) -> pd.DataFrame:
    """Reduce yfinance's MultiIndex columns to plain field names.

    Recent yfinance versions return ``(field, ticker)`` columns even for a
    single symbol. Find the level that holds the field names (the one
    containing ``close``) and keep only that.
    """
    if not isinstance(raw.columns, pd.MultiIndex):
        return raw
    for level in range(raw.columns.nlevels):
        values = raw.columns.get_level_values(level)
        if "close" in {str(v).strip().lower() for v in values}:
            flat: pd.DataFrame = raw.copy()
            flat.columns = pd.Index(values)
            return flat
    raise ValueError("unexpected column layout from Yahoo Finance: no 'close' field found")


def _download(symbol: str, start: str, end: str) -> pd.DataFrame:
    """Fetch raw bars from Yahoo Finance and return a cleaned, unvalidated frame."""
    try:
        import yfinance as yf
    except ImportError as exc:
        raise ImportError(f"yfinance is not installed; {_INSTALL_HINT}") from exc

    raw: pd.DataFrame | None = yf.download(
        symbol,
        start=start,
        end=end,
        interval="1d",
        auto_adjust=True,
        progress=False,
    )
    if raw is None or raw.empty:
        raise ValueError(f"Yahoo Finance returned no data for {symbol} from {start} to {end}")

    frame = _flatten_columns(raw)
    frame.columns = pd.Index([_normalise_column(col) for col in frame.columns])

    index = pd.DatetimeIndex(frame.index)
    if index.tz is not None:
        index = index.tz_localize(None)
    frame.index = index
    frame.index.name = "date"

    # Yahoo sometimes returns rows with no prices at all (for example on
    # holidays). Those carry no information, so drop them; partially missing
    # rows are left for validate_bars to reject.
    present = [col for col in PRICE_COLUMNS if col in frame.columns]
    if present:
        frame = frame.dropna(how="all", subset=present)

    result: pd.DataFrame = frame.sort_index(kind="stable")
    return result


def _read_cache(path: Path) -> pd.DataFrame | None:
    """Return the cached frame, or ``None`` if it is missing or unreadable."""
    if not path.is_file():
        return None
    try:
        return pd.read_parquet(path)
    except ImportError as exc:
        raise ImportError(f"a Parquet engine (pyarrow) is not installed; {_INSTALL_HINT}") from exc
    except (OSError, ValueError):
        return None  # corrupt cache file: fall back to downloading again


def _write_cache(frame: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        frame.to_parquet(path)
    except ImportError as exc:
        raise ImportError(f"a Parquet engine (pyarrow) is not installed; {_INSTALL_HINT}") from exc


def load_yahoo(
    symbol: str,
    start: DateLike,
    end: DateLike,
    cache_dir: str | Path = "data/cache",
    refresh: bool = False,
) -> pd.DataFrame:
    """Load validated daily bars for ``symbol`` from Yahoo Finance.

    Prices are adjusted for splits and dividends (``auto_adjust=True``), so
    a stock split does not appear as a price crash in a backtest.

    Args:
        symbol: Yahoo ticker, such as ``"AAPL"``, ``"RELIANCE.NS"`` or ``"^NSEI"``.
        start: First day to include.
        end: Day to stop at. As in yfinance, this day is **excluded**.
        cache_dir: Folder for Parquet cache files. Created when first needed.
        refresh: Ignore any cached file and download again, replacing the cache.

    Returns:
        A frame that has passed :func:`validate_bars`, with columns ``open``,
        ``high``, ``low``, ``close``, ``volume``, a timezone-naive
        ``DatetimeIndex``, and the ticker in ``df.attrs["symbol"]``.

    Raises:
        ImportError: If ``yfinance`` or a Parquet engine is not installed.
        ValueError: If the symbol is empty, a date is invalid, ``start`` is not
            before ``end``, Yahoo returns no data, or the data fails validation.
    """
    symbol = symbol.strip()
    if not symbol:
        raise ValueError("symbol must be a non-empty string")

    start_text = _to_date_string(start, "start")
    end_text = _to_date_string(end, "end")
    if start_text >= end_text:
        raise ValueError(f"start ({start_text}) must be before end ({end_text})")

    path = _cache_path(Path(cache_dir), symbol, start_text, end_text)

    bars: pd.DataFrame | None = None
    if not refresh:
        cached = _read_cache(path)
        if cached is not None:
            try:
                bars = validate_bars(cached)
            except ValueError:
                bars = None  # cached data no longer passes validation: download again

    if bars is None:
        downloaded = _download(symbol, start_text, end_text)
        try:
            bars = validate_bars(downloaded)
        except ValueError as exc:
            raise ValueError(f"{symbol}: {exc}") from exc
        _write_cache(bars, path)

    bars.attrs["symbol"] = symbol
    return bars