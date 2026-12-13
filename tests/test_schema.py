"""Tests for quantforge.data.schema."""

from __future__ import annotations

import math
from typing import Any

import pandas as pd
import pytest

from quantforge.data import REQUIRED_COLUMNS, validate_bars


def make_df(**overrides: list[Any]) -> pd.DataFrame:
    """Three clean daily bars; override any column with a list of three values."""
    data: dict[str, list[Any]] = {
        "open": [100.0, 102.0, 101.0],
        "high": [105.0, 106.0, 104.0],
        "low": [99.0, 101.0, 100.0],
        "close": [103.0, 102.5, 103.5],
        "volume": [1_000.0, 1_500.0, 900.0],
    }
    data.update(overrides)
    index = pd.date_range("2024-01-02", periods=3, freq="D")
    return pd.DataFrame(data, index=index)


class TestValidFrames:
    def test_valid_frame_is_returned_unchanged(self) -> None:
        df = make_df()
        result = validate_bars(df)
        pd.testing.assert_frame_equal(result, df)

    def test_returns_a_copy_not_the_same_object(self) -> None:
        df = make_df()
        result = validate_bars(df)
        assert result is not df
        result.loc[result.index[0], "close"] = 101.0
        assert df.loc[df.index[0], "close"] == 103.0

    def test_input_is_not_modified(self) -> None:
        df = make_df()
        before = df.copy()
        validate_bars(df)
        pd.testing.assert_frame_equal(df, before)

    def test_extra_columns_are_preserved(self) -> None:
        df = make_df()
        df["adj_close"] = [103.0, 102.5, 103.5]
        assert "adj_close" in validate_bars(df).columns

    def test_integer_columns_are_accepted(self) -> None:
        df = make_df(open=[100, 102, 101], high=[105, 106, 104], low=[99, 101, 100])
        df["volume"] = [1000, 1500, 900]
        validate_bars(df)

    def test_timezone_aware_index_is_accepted(self) -> None:
        df = make_df()
        df.index = df.index.tz_localize("UTC")
        validate_bars(df)

    def test_zero_volume_and_flat_bar_are_accepted(self) -> None:
        df = make_df(
            open=[50.0, 50.0, 50.0],
            high=[50.0, 50.0, 50.0],
            low=[50.0, 50.0, 50.0],
            close=[50.0, 50.0, 50.0],
            volume=[0.0, 0.0, 0.0],
        )
        validate_bars(df)

    def test_single_row_is_accepted(self) -> None:
        validate_bars(make_df().iloc[:1])


class TestStructure:
    def test_rejects_non_dataframe(self) -> None:
        with pytest.raises(TypeError, match="DataFrame"):
            validate_bars([1, 2, 3])  # type: ignore[arg-type]

    @pytest.mark.parametrize("column", REQUIRED_COLUMNS)
    def test_rejects_missing_column(self, column: str) -> None:
        with pytest.raises(ValueError, match=f"missing required column.*{column}"):
            validate_bars(make_df().drop(columns=[column]))

    def test_lists_all_missing_columns(self) -> None:
        with pytest.raises(ValueError, match="open, volume"):
            validate_bars(make_df().drop(columns=["open", "volume"]))

    def test_column_names_are_case_sensitive(self) -> None:
        with pytest.raises(ValueError, match="close"):
            validate_bars(make_df().rename(columns={"close": "Close"}))

    def test_rejects_non_datetime_index(self) -> None:
        df = make_df().reset_index(drop=True)
        with pytest.raises(ValueError, match="DatetimeIndex"):
            validate_bars(df)

    def test_rejects_empty_frame(self) -> None:
        with pytest.raises(ValueError, match="empty"):
            validate_bars(make_df().iloc[0:0])


class TestIndex:
    def test_rejects_unsorted_index(self) -> None:
        df = make_df().iloc[[1, 0, 2]]
        with pytest.raises(ValueError, match="sorted"):
            validate_bars(df)

    def test_rejects_descending_index(self) -> None:
        with pytest.raises(ValueError, match="sorted"):
            validate_bars(make_df().iloc[::-1])

    def test_rejects_duplicate_timestamps(self) -> None:
        df = make_df()
        df.index = pd.DatetimeIndex(["2024-01-02", "2024-01-03", "2024-01-03"])
        with pytest.raises(ValueError, match="duplicate"):
            validate_bars(df)

    def test_rejects_missing_timestamps(self) -> None:
        df = make_df()
        df.index = pd.DatetimeIndex(["2024-01-02", "2024-01-03", pd.NaT])
        with pytest.raises(ValueError, match="NaT"):
            validate_bars(df)


class TestValues:
    @pytest.mark.parametrize("column", REQUIRED_COLUMNS)
    def test_rejects_nan(self, column: str) -> None:
        df = make_df()
        df[column] = df[column].astype(float)
        df.loc[df.index[1], column] = math.nan
        with pytest.raises(ValueError, match=f"NaN.*{column}"):
            validate_bars(df)

    @pytest.mark.parametrize("column", REQUIRED_COLUMNS)
    def test_rejects_infinity(self, column: str) -> None:
        df = make_df()
        df.loc[df.index[0], column] = math.inf
        with pytest.raises(ValueError, match="infinite"):
            validate_bars(df)

    @pytest.mark.parametrize("column", ["open", "high", "low", "close"])
    @pytest.mark.parametrize("bad", [0.0, -1.0])
    def test_rejects_non_positive_prices(self, column: str, bad: float) -> None:
        df = make_df()
        df.loc[df.index[2], column] = bad
        with pytest.raises(ValueError, match=f"{column} must be greater than 0"):
            validate_bars(df)

    def test_rejects_negative_volume(self) -> None:
        with pytest.raises(ValueError, match="volume must not be negative"):
            validate_bars(make_df(volume=[1_000.0, -1.0, 900.0]))

    def test_rejects_non_numeric_column(self) -> None:
        df = make_df()
        df["volume"] = ["a", "b", "c"]
        with pytest.raises(ValueError, match="numeric.*volume"):
            validate_bars(df)

    def test_error_reports_count_and_first_offending_timestamp(self) -> None:
        df = make_df(volume=[-1.0, 1_500.0, -2.0])
        with pytest.raises(ValueError, match=r"2 row\(s\), first at 2024-01-02"):
            validate_bars(df)


class TestBarConsistency:
    def test_rejects_high_below_low(self) -> None:
        df = make_df(high=[105.0, 100.0, 104.0], low=[99.0, 101.0, 100.0])
        with pytest.raises(ValueError, match="high is below low"):
            validate_bars(df)

    def test_rejects_high_below_close(self) -> None:
        df = make_df(high=[105.0, 106.0, 103.0])  # close on row 3 is 103.5
        with pytest.raises(ValueError, match="high is below open or close"):
            validate_bars(df)

    def test_rejects_high_below_open(self) -> None:
        df = make_df(
            open=[100.0, 107.0, 101.0],  # open above high of 106 on row 2
            close=[103.0, 105.0, 103.5],
        )
        with pytest.raises(ValueError, match="high is below open or close"):
            validate_bars(df)

    def test_rejects_low_above_open(self) -> None:
        df = make_df(low=[99.0, 101.0, 102.0])  # open on row 3 is 101
        with pytest.raises(ValueError, match="low is above open or close"):
            validate_bars(df)

    def test_rejects_low_above_close(self) -> None:
        df = make_df(low=[99.0, 103.0, 100.0])  # close on row 2 is 102.5
        with pytest.raises(ValueError, match="low is above open or close"):
            validate_bars(df)