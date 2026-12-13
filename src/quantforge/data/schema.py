"""Schema validation for OHLCV bar data.

Every data source (CSV, Yahoo Finance, ...) must pass its bars through
:func:`validate_bars` before they reach the engine. Catching bad data here
means the rest of the system can assume clean, sorted, consistent bars.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

PRICE_COLUMNS: tuple[str, ...] = ("open", "high", "low", "close")
REQUIRED_COLUMNS: tuple[str, ...] = (*PRICE_COLUMNS, "volume")


def _describe(df: pd.DataFrame, mask: pd.Series) -> str:
    """Summarise offending rows: how many, and the first timestamp."""
    count = int(mask.sum())
    first = df.index[mask.to_numpy()][0]
    return f"{count} row(s), first at {first}"


def validate_bars(df: pd.DataFrame) -> pd.DataFrame:
    """Validate OHLCV bars for a single symbol and return a clean copy.

    The input frame is never modified. Extra columns are preserved.

    Args:
        df: Bars indexed by timestamp with columns ``open``, ``high``, ``low``,
            ``close`` and ``volume``.

    Returns:
        A copy of ``df`` that has passed every check.

    Raises:
        TypeError: If ``df`` is not a pandas DataFrame.
        ValueError: If the frame is empty, a required column is missing or
            non-numeric, the index is not a sorted, unique ``DatetimeIndex``
            without missing values, any value is NaN or infinite, any price is
            not positive, volume is negative, or a bar is internally
            inconsistent (``high`` below ``low``, ``open`` or ``close``, or
            ``low`` above ``open`` or ``close``).
    """
    if not isinstance(df, pd.DataFrame):
        raise TypeError(f"expected a pandas DataFrame, got {type(df).__name__}")

    missing = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing:
        raise ValueError(f"missing required column(s): {', '.join(missing)}")

    if not isinstance(df.index, pd.DatetimeIndex):
        raise ValueError(  # noqa: TRY004 - a bad index is a data problem, not a type bug
            f"index must be a DatetimeIndex, got {type(df.index).__name__}"
        )

    if df.empty:
        raise ValueError("bar data is empty")

    if df.index.hasnans:
        raise ValueError("index contains missing timestamps (NaT)")
    if not df.index.is_monotonic_increasing:
        raise ValueError("index must be sorted in ascending order")
    if not df.index.is_unique:
        duplicated = df.index[df.index.duplicated()]
        raise ValueError(
            f"index contains duplicate timestamps ({len(duplicated)} duplicate(s), "
            f"first at {duplicated[0]})"
        )

    values = df[list(REQUIRED_COLUMNS)]
    non_numeric = [
        col for col in REQUIRED_COLUMNS if not pd.api.types.is_numeric_dtype(values[col])
    ]
    if non_numeric:
        raise ValueError(f"column(s) must be numeric: {', '.join(non_numeric)}")

    nan_columns = [col for col in REQUIRED_COLUMNS if values[col].isna().any()]
    if nan_columns:
        raise ValueError(f"NaN values found in column(s): {', '.join(nan_columns)}")

    numbers = values.to_numpy(dtype=float)
    if not np.isfinite(numbers).all():
        raise ValueError("infinite values found in bar data")

    for col in PRICE_COLUMNS:
        bad = values[col] <= 0
        if bad.any():
            raise ValueError(f"{col} must be greater than 0 ({_describe(df, bad)})")

    bad = values["volume"] < 0
    if bad.any():
        raise ValueError(f"volume must not be negative ({_describe(df, bad)})")

    bad = values["high"] < values["low"]
    if bad.any():
        raise ValueError(f"high is below low ({_describe(df, bad)})")

    bad = values["high"] < values[["open", "close"]].max(axis=1)
    if bad.any():
        raise ValueError(f"high is below open or close ({_describe(df, bad)})")

    bad = values["low"] > values[["open", "close"]].min(axis=1)
    if bad.any():
        raise ValueError(f"low is above open or close ({_describe(df, bad)})")

    result: pd.DataFrame = df.copy()
    return result
