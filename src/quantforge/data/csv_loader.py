"""Load OHLCV bars from CSV files.

CSV exports differ in small ways (capitalised headers, a ``Date`` or
``Timestamp`` column, rows in any order, a byte-order mark from Excel). This
module smooths those differences over and hands the result to
:func:`quantforge.data.schema.validate_bars`, so every frame it returns is
clean, sorted and consistent.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quantforge.data.schema import validate_bars

DATE_COLUMNS: tuple[str, ...] = ("date", "datetime", "timestamp")


def _normalise_column(name: object) -> str:
    """Lowercase a header, trim it, and turn inner spaces into underscores."""
    return "_".join(str(name).strip().lower().split())


def load_csv(path: str | Path, symbol: str | None = None) -> pd.DataFrame:
    """Read an OHLCV CSV file into a validated, time-indexed DataFrame.

    Headers are matched case-insensitively and trimmed (``Close`` becomes
    ``close``, ``Adj Close`` becomes ``adj_close``). The time column may be
    called ``date``, ``datetime`` or ``timestamp``. It becomes the index, and
    rows are sorted by time. Extra columns are kept.

    Args:
        path: Location of the CSV file.
        symbol: Ticker for the data. Stored in ``df.attrs["symbol"]``; defaults
            to the file name without its extension.

    Returns:
        A frame that has passed :func:`validate_bars`.

    Raises:
        FileNotFoundError: If ``path`` does not point to a file.
        ValueError: If the file is empty or unreadable as CSV, has no (or more
            than one) date column, has duplicate headers, contains dates that
            cannot be parsed, or fails bar validation. Validation errors are
            prefixed with the file path.
    """
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"CSV file not found: {file_path}")

    try:
        raw = pd.read_csv(file_path, encoding="utf-8-sig")
    except pd.errors.EmptyDataError as exc:
        raise ValueError(f"{file_path}: file is empty") from exc
    except (pd.errors.ParserError, UnicodeDecodeError) as exc:
        raise ValueError(f"{file_path}: could not read as CSV ({exc})") from exc

    raw.columns = pd.Index([_normalise_column(col) for col in raw.columns])
    if raw.columns.has_duplicates:
        duplicated = sorted(set(raw.columns[raw.columns.duplicated()]))
        raise ValueError(f"{file_path}: duplicate column name(s): {', '.join(duplicated)}")

    date_columns = [col for col in DATE_COLUMNS if col in raw.columns]
    if not date_columns:
        raise ValueError(
            f"{file_path}: no date column found, expected one of: {', '.join(DATE_COLUMNS)}"
        )
    if len(date_columns) > 1:
        raise ValueError(
            f"{file_path}: more than one date column found ({', '.join(date_columns)})"
        )
    date_column = date_columns[0]

    try:
        timestamps = pd.to_datetime(raw[date_column])
    except (ValueError, TypeError) as exc:
        raise ValueError(
            f"{file_path}: could not parse dates in column '{date_column}' ({exc})"
        ) from exc
    if not pd.api.types.is_datetime64_any_dtype(timestamps):
        raise ValueError(
            f"{file_path}: dates in column '{date_column}' are not a single consistent "
            "format or timezone"
        )

    frame = raw.drop(columns=[date_column])
    frame.index = pd.DatetimeIndex(timestamps)
    frame = frame.sort_index(kind="stable")

    try:
        bars = validate_bars(frame)
    except ValueError as exc:
        raise ValueError(f"{file_path}: {exc}") from exc

    bars.attrs["symbol"] = symbol if symbol is not None else file_path.stem
    return bars