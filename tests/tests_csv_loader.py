"""Tests for quantforge.data.csv_loader."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from quantforge.data import load_csv

FIXTURES = Path(__file__).parent / "fixtures"

EXPECTED_INDEX = pd.DatetimeIndex(["2024-01-02", "2024-01-03", "2024-01-04"])


def write_csv(tmp_path: Path, text: str, name: str = "bars.csv") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


class TestLoadingValidFiles:
    def test_loads_a_clean_file(self) -> None:
        df = load_csv(FIXTURES / "valid.csv")
        assert list(df.columns) == ["open", "high", "low", "close", "volume"]
        assert isinstance(df.index, pd.DatetimeIndex)
        pd.testing.assert_index_equal(df.index, EXPECTED_INDEX, check_names=False)
        assert df.loc["2024-01-03", "high"] == 106.0

    def test_accepts_str_and_path(self) -> None:
        as_path = load_csv(FIXTURES / "valid.csv")
        as_str = load_csv(str(FIXTURES / "valid.csv"))
        pd.testing.assert_frame_equal(as_path, as_str)

    def test_normalises_capitalised_headers_and_keeps_extra_columns(self) -> None:
        df = load_csv(FIXTURES / "yahoo_style.csv")
        assert list(df.columns) == ["open", "high", "low", "close", "adj_close", "volume"]
        assert df.loc["2024-01-02", "adj_close"] == 102.5

    def test_sorts_rows_by_time(self) -> None:
        df = load_csv(FIXTURES / "unsorted.csv")
        pd.testing.assert_index_equal(df.index, EXPECTED_INDEX, check_names=False)
        assert df.loc["2024-01-02", "close"] == 103.0
        assert df.index.is_monotonic_increasing

    @pytest.mark.parametrize("header", ["date", "Date", " DATE ", "datetime", "Timestamp"])
    def test_accepts_any_supported_date_column_name(self, tmp_path: Path, header: str) -> None:
        path = write_csv(
            tmp_path,
            f"{header},open,high,low,close,volume\n2024-01-02,100,105,99,103,1000\n",
        )
        df = load_csv(path)
        assert df.index[0] == pd.Timestamp("2024-01-02")

    def test_parses_intraday_timestamps(self, tmp_path: Path) -> None:
        path = write_csv(
            tmp_path,
            "datetime,open,high,low,close,volume\n"
            "2024-01-02 09:15:00,100,101,99.5,100.5,10\n"
            "2024-01-02 09:16:00,100.5,101.5,100,101,12\n",
        )
        df = load_csv(path)
        assert (df.index[1] - df.index[0]).total_seconds() == 60

    def test_handles_byte_order_mark(self, tmp_path: Path) -> None:
        path = tmp_path / "excel.csv"
        path.write_bytes(
            b"\xef\xbb\xbfDate,Open,High,Low,Close,Volume\n2024-01-02,100,105,99,103,1000\n"
        )
        assert list(load_csv(path).columns) == ["open", "high", "low", "close", "volume"]

    def test_integer_columns_are_accepted(self) -> None:
        df = load_csv(FIXTURES / "valid.csv")
        assert pd.api.types.is_numeric_dtype(df["volume"])


class TestSymbol:
    def test_defaults_to_file_stem(self) -> None:
        assert load_csv(FIXTURES / "valid.csv").attrs["symbol"] == "valid"

    def test_explicit_symbol_is_stored(self) -> None:
        assert load_csv(FIXTURES / "valid.csv", symbol="AAPL").attrs["symbol"] == "AAPL"


class TestFileProblems:
    def test_missing_file_raises_file_not_found(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError, match="not found"):
            load_csv(tmp_path / "nope.csv")

    def test_directory_is_not_a_file(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError):
            load_csv(tmp_path)

    def test_empty_file_raises_value_error(self, tmp_path: Path) -> None:
        path = tmp_path / "empty.csv"
        path.write_text("")
        with pytest.raises(ValueError, match="empty"):
            load_csv(path)

    def test_header_only_file_is_rejected(self, tmp_path: Path) -> None:
        path = write_csv(tmp_path, "date,open,high,low,close,volume\n")
        with pytest.raises(ValueError, match="empty"):
            load_csv(path)

    def test_error_messages_include_the_file_path(self) -> None:
        with pytest.raises(ValueError, match="missing_volume.csv"):
            load_csv(FIXTURES / "missing_volume.csv")


class TestHeaderProblems:
    def test_missing_required_column(self) -> None:
        with pytest.raises(ValueError, match="missing required column.*volume"):
            load_csv(FIXTURES / "missing_volume.csv")

    def test_no_date_column(self) -> None:
        with pytest.raises(ValueError, match="no date column"):
            load_csv(FIXTURES / "no_date_column.csv")

    def test_two_date_columns_is_ambiguous(self, tmp_path: Path) -> None:
        path = write_csv(
            tmp_path,
            "date,timestamp,open,high,low,close,volume\n"
            "2024-01-02,2024-01-02,100,105,99,103,1000\n",
        )
        with pytest.raises(ValueError, match="more than one date column"):
            load_csv(path)

    def test_duplicate_headers_after_normalising(self, tmp_path: Path) -> None:
        path = write_csv(
            tmp_path,
            "date,Close,close,open,high,low,volume\n2024-01-02,1,1,1,1,1,1\n",
        )
        with pytest.raises(ValueError, match="duplicate column"):
            load_csv(path)


class TestDataProblems:
    def test_unparseable_dates(self) -> None:
        with pytest.raises(ValueError, match="could not parse dates"):
            load_csv(FIXTURES / "bad_dates.csv")

    def test_missing_dates(self, tmp_path: Path) -> None:
        path = write_csv(
            tmp_path,
            "date,open,high,low,close,volume\n"
            "2024-01-02,100,105,99,103,1000\n"
            ",102,106,101,102.5,1500\n",
        )
        with pytest.raises(ValueError, match="NaT"):
            load_csv(path)

    def test_inconsistent_bar_is_rejected_with_validator_message(self) -> None:
        with pytest.raises(ValueError, match="high is below"):
            load_csv(FIXTURES / "bad_bar.csv")

    def test_duplicate_timestamps_are_rejected(self) -> None:
        with pytest.raises(ValueError, match="duplicate timestamps"):
            load_csv(FIXTURES / "duplicate_dates.csv")

    def test_non_numeric_prices_are_rejected(self, tmp_path: Path) -> None:
        path = write_csv(
            tmp_path,
            "date,open,high,low,close,volume\n2024-01-02,abc,105,99,103,1000\n",
        )
        with pytest.raises(ValueError, match="numeric"):
            load_csv(path)

    def test_nan_prices_are_rejected(self, tmp_path: Path) -> None:
        path = write_csv(
            tmp_path,
            "date,open,high,low,close,volume\n2024-01-02,100,,99,103,1000\n",
        )
        with pytest.raises(ValueError, match="NaN"):
            load_csv(path)


class TestUnreadableFiles:
    def test_binary_garbage_is_rejected(self, tmp_path: Path) -> None:
        path = tmp_path / "garbage.csv"
        path.write_bytes(b"\xff\xfe\x00\x01\x02\x03\xff\xff")
        with pytest.raises(ValueError, match="garbage.csv"):
            load_csv(path)

    @pytest.mark.filterwarnings("ignore::FutureWarning")
    def test_mixed_timezones_are_rejected(self, tmp_path: Path) -> None:
        path = write_csv(
            tmp_path,
            "date,open,high,low,close,volume\n"
            "2024-01-02 09:00:00+00:00,100,105,99,103,1000\n"
            "2024-01-03 09:00:00+05:30,102,106,101,102.5,1500\n",
        )
        with pytest.raises(ValueError, match="bars.csv"):
            load_csv(path)