"""Tests for quantforge.data.yahoo.

No test touches the network: ``yfinance`` is replaced by a fake module that
returns canned frames and records how it was called.
"""

from __future__ import annotations

import sys
import types
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from quantforge.data import load_yahoo

INDEX = pd.DatetimeIndex(["2024-01-02", "2024-01-03", "2024-01-04"])


def yahoo_frame(multi: bool = False, **overrides: list[Any]) -> pd.DataFrame:
    """Three clean bars laid out the way Yahoo Finance returns them."""
    data: dict[str, list[Any]] = {
        "Open": [100.0, 102.0, 101.0],
        "High": [105.0, 106.0, 104.0],
        "Low": [99.0, 101.0, 100.0],
        "Close": [103.0, 102.5, 103.5],
        "Volume": [1000, 1500, 900],
    }
    data.update(overrides)
    frame = pd.DataFrame(data, index=INDEX)
    if multi:
        frame.columns = pd.MultiIndex.from_product(
            [list(frame.columns), ["AAPL"]], names=["Price", "Ticker"]
        )
    return frame


class FakeYFinance(types.ModuleType):
    """Stand-in for the yfinance module that records every download call."""

    def __init__(self, result: pd.DataFrame | None) -> None:
        super().__init__("yfinance")
        self.result = result
        self.calls: list[dict[str, Any]] = []

    def download(self, symbol: str, **kwargs: Any) -> pd.DataFrame | None:
        self.calls.append({"symbol": symbol, **kwargs})
        return None if self.result is None else self.result.copy()


@pytest.fixture
def fake_yf(monkeypatch: pytest.MonkeyPatch) -> FakeYFinance:
    fake = FakeYFinance(yahoo_frame(multi=True))
    monkeypatch.setitem(sys.modules, "yfinance", fake)
    return fake


def load(tmp_path: Path, symbol: str = "AAPL", **kwargs: Any) -> pd.DataFrame:
    return load_yahoo(symbol, "2024-01-01", "2024-01-10", cache_dir=tmp_path, **kwargs)


class TestDownload:
    def test_returns_clean_lowercase_frame(self, fake_yf: FakeYFinance, tmp_path: Path) -> None:
        df = load(tmp_path)
        assert list(df.columns) == ["open", "high", "low", "close", "volume"]
        assert isinstance(df.index, pd.DatetimeIndex)
        assert df.index.tz is None
        assert df.loc["2024-01-03", "high"] == 106.0

    def test_stores_symbol_in_attrs(self, fake_yf: FakeYFinance, tmp_path: Path) -> None:
        assert load(tmp_path, "MSFT").attrs["symbol"] == "MSFT"

    def test_requests_adjusted_daily_bars_without_progress_bar(
        self, fake_yf: FakeYFinance, tmp_path: Path
    ) -> None:
        load(tmp_path)
        assert fake_yf.calls == [
            {
                "symbol": "AAPL",
                "start": "2024-01-01",
                "end": "2024-01-10",
                "interval": "1d",
                "auto_adjust": True,
                "progress": False,
            }
        ]

    @pytest.mark.parametrize(
        ("start", "end"),
        [
            ("2024-01-01", "2024-01-10"),
            (date(2024, 1, 1), date(2024, 1, 10)),
            (datetime(2024, 1, 1, 15, 30), datetime(2024, 1, 10, 9, 0)),
            (pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-10")),
        ],
    )
    def test_accepts_several_date_types(
        self, fake_yf: FakeYFinance, tmp_path: Path, start: Any, end: Any
    ) -> None:
        load_yahoo("AAPL", start, end, cache_dir=tmp_path)
        assert fake_yf.calls[0]["start"] == "2024-01-01"
        assert fake_yf.calls[0]["end"] == "2024-01-10"

    def test_symbol_is_trimmed(self, fake_yf: FakeYFinance, tmp_path: Path) -> None:
        load(tmp_path, "  AAPL ")
        assert fake_yf.calls[0]["symbol"] == "AAPL"


class TestColumnLayouts:
    def test_flat_columns_work(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        monkeypatch.setitem(sys.modules, "yfinance", FakeYFinance(yahoo_frame(multi=False)))
        assert list(load(tmp_path).columns) == ["open", "high", "low", "close", "volume"]

    def test_ticker_first_multiindex_is_flattened(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        frame = yahoo_frame(multi=True).swaplevel(axis=1)  # (Ticker, Price) order
        monkeypatch.setitem(sys.modules, "yfinance", FakeYFinance(frame))
        assert list(load(tmp_path).columns) == ["open", "high", "low", "close", "volume"]

    def test_unrecognised_layout_is_rejected(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        frame = yahoo_frame().rename(columns=str.lower)
        frame.columns = pd.MultiIndex.from_product([["a", "b"], ["x"]]).append(
            pd.MultiIndex.from_product([["c"], ["y", "z", "w"]])
        )
        monkeypatch.setitem(sys.modules, "yfinance", FakeYFinance(frame))
        with pytest.raises(ValueError, match="close"):
            load(tmp_path)

    def test_extra_adj_close_column_is_kept(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        frame = yahoo_frame(**{"Adj Close": [102.0, 102.0, 103.0]})
        monkeypatch.setitem(sys.modules, "yfinance", FakeYFinance(frame))
        assert "adj_close" in load(tmp_path).columns

    def test_timezone_aware_index_becomes_naive(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        frame = yahoo_frame()
        frame.index = frame.index.tz_localize("America/New_York")
        monkeypatch.setitem(sys.modules, "yfinance", FakeYFinance(frame))
        df = load(tmp_path)
        assert df.index.tz is None
        assert df.index[0] == pd.Timestamp("2024-01-02")

    def test_rows_with_no_prices_are_dropped(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        frame = yahoo_frame()
        frame.loc[frame.index[1], ["Open", "High", "Low", "Close"]] = float("nan")
        monkeypatch.setitem(sys.modules, "yfinance", FakeYFinance(frame))
        df = load(tmp_path)
        assert len(df) == 2
        assert pd.Timestamp("2024-01-03") not in df.index

    def test_partially_missing_row_is_rejected_not_repaired(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        frame = yahoo_frame()
        frame.loc[frame.index[1], "Close"] = float("nan")
        monkeypatch.setitem(sys.modules, "yfinance", FakeYFinance(frame))
        with pytest.raises(ValueError, match="NaN"):
            load(tmp_path)


class TestCache:
    def test_first_call_writes_a_parquet_file(
        self, fake_yf: FakeYFinance, tmp_path: Path
    ) -> None:
        load(tmp_path)
        names = [p.name for p in tmp_path.glob("*.parquet")]
        assert names == ["AAPL_2024-01-01_2024-01-10.parquet"]

    def test_second_call_uses_the_cache(self, fake_yf: FakeYFinance, tmp_path: Path) -> None:
        first = load(tmp_path)
        second = load(tmp_path)
        assert len(fake_yf.calls) == 1
        pd.testing.assert_frame_equal(first, second, check_freq=False, check_index_type=False)
        assert second.attrs["symbol"] == "AAPL"

    def test_refresh_downloads_again_and_replaces_the_cache(
        self, fake_yf: FakeYFinance, tmp_path: Path
    ) -> None:
        load(tmp_path)
        fake_yf.result = yahoo_frame(multi=True, Close=[103.0, 102.5, 103.0])
        refreshed = load(tmp_path, refresh=True)
        assert len(fake_yf.calls) == 2
        assert refreshed.loc["2024-01-04", "close"] == 103.0
        assert load(tmp_path).loc["2024-01-04", "close"] == 103.0  # new data was cached
        assert len(fake_yf.calls) == 2

    def test_different_date_range_is_a_different_cache_entry(
        self, fake_yf: FakeYFinance, tmp_path: Path
    ) -> None:
        load(tmp_path)
        load_yahoo("AAPL", "2024-01-01", "2024-02-01", cache_dir=tmp_path)
        assert len(fake_yf.calls) == 2
        assert len(list(tmp_path.glob("*.parquet"))) == 2

    def test_different_symbol_is_a_different_cache_entry(
        self, fake_yf: FakeYFinance, tmp_path: Path
    ) -> None:
        load(tmp_path, "AAPL")
        load(tmp_path, "MSFT")
        assert len(fake_yf.calls) == 2

    def test_cache_directory_is_created_when_missing(
        self, fake_yf: FakeYFinance, tmp_path: Path
    ) -> None:
        nested = tmp_path / "a" / "b"
        load_yahoo("AAPL", "2024-01-01", "2024-01-10", cache_dir=nested)
        assert any(nested.glob("*.parquet"))

    @pytest.mark.parametrize("symbol", ["^NSEI", "RELIANCE.NS", "BTC-USD", "A/B"])
    def test_unusual_symbols_get_safe_cache_names(
        self, fake_yf: FakeYFinance, tmp_path: Path, symbol: str
    ) -> None:
        load(tmp_path, symbol)
        (cached,) = tmp_path.glob("*.parquet")
        assert cached.parent == tmp_path
        assert "/" not in cached.name and "^" not in cached.name

    def test_corrupt_cache_file_triggers_a_fresh_download(
        self, fake_yf: FakeYFinance, tmp_path: Path
    ) -> None:
        load(tmp_path)
        (cached,) = tmp_path.glob("*.parquet")
        cached.write_bytes(b"this is not parquet")
        df = load(tmp_path)
        assert len(fake_yf.calls) == 2
        assert len(df) == 3

    def test_cache_that_fails_validation_triggers_a_fresh_download(
        self, fake_yf: FakeYFinance, tmp_path: Path
    ) -> None:
        load(tmp_path)
        (cached,) = tmp_path.glob("*.parquet")
        stale = pd.read_parquet(cached)
        stale.loc[stale.index[0], "volume"] = -1
        stale.to_parquet(cached)
        df = load(tmp_path)
        assert len(fake_yf.calls) == 2
        assert (df["volume"] >= 0).all()

    def test_invalid_download_is_never_cached(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        bad = yahoo_frame(High=[105.0, 100.0, 104.0], Low=[99.0, 101.0, 100.0])
        monkeypatch.setitem(sys.modules, "yfinance", FakeYFinance(bad))
        with pytest.raises(ValueError, match="AAPL: high is below low"):
            load(tmp_path)
        assert not list(tmp_path.glob("*.parquet"))


class TestErrors:
    @pytest.mark.parametrize("result", [None, pd.DataFrame()])
    def test_no_data_raises_value_error(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, result: pd.DataFrame | None
    ) -> None:
        monkeypatch.setitem(sys.modules, "yfinance", FakeYFinance(result))
        with pytest.raises(ValueError, match="no data for AAPL"):
            load(tmp_path)
        assert not list(tmp_path.glob("*.parquet"))

    @pytest.mark.parametrize("symbol", ["", "   "])
    def test_rejects_empty_symbol(
        self, fake_yf: FakeYFinance, tmp_path: Path, symbol: str
    ) -> None:
        with pytest.raises(ValueError, match="symbol"):
            load(tmp_path, symbol)
        assert fake_yf.calls == []

    @pytest.mark.parametrize(
        ("start", "end"),
        [("2024-02-01", "2024-01-01"), ("2024-01-01", "2024-01-01")],
    )
    def test_start_must_be_before_end(
        self, fake_yf: FakeYFinance, tmp_path: Path, start: str, end: str
    ) -> None:
        with pytest.raises(ValueError, match="before end"):
            load_yahoo("AAPL", start, end, cache_dir=tmp_path)
        assert fake_yf.calls == []

    def test_invalid_date_string(self, fake_yf: FakeYFinance, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="invalid start date"):
            load_yahoo("AAPL", "not-a-date", "2024-01-10", cache_dir=tmp_path)

    def test_missing_yfinance_gives_a_helpful_error(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setitem(sys.modules, "yfinance", None)  # makes `import yfinance` fail
        with pytest.raises(ImportError, match=r"pip install -e \"\.\[data\]\""):
            load(tmp_path)

    def test_missing_parquet_engine_gives_a_helpful_error(
        self, fake_yf: FakeYFinance, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        def no_engine(self: pd.DataFrame, *args: Any, **kwargs: Any) -> None:
            raise ImportError("Unable to find a usable engine")

        monkeypatch.setattr(pd.DataFrame, "to_parquet", no_engine)
        with pytest.raises(ImportError, match="pyarrow"):
            load(tmp_path)

    def test_missing_parquet_engine_when_reading_cache(
        self, fake_yf: FakeYFinance, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        load(tmp_path)  # writes the cache file

        def no_engine(*args: Any, **kwargs: Any) -> None:
            raise ImportError("Unable to find a usable engine")

        monkeypatch.setattr(pd, "read_parquet", no_engine)
        with pytest.raises(ImportError, match="pyarrow"):
            load(tmp_path)