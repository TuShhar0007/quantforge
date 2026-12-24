"""Integration tests for the QuantForge command-line interface."""

from __future__ import annotations

from pathlib import Path

import pytest

from quantforge.cli import main


def summary_value(output: str, label: str) -> float:
    line = next(line for line in output.splitlines() if line.startswith(f"{label}: "))
    return float(line.split(": ", maxsplit=1)[1])


def write_bars(path: Path, rows: str) -> Path:
    path.write_text(
        "date,open,high,low,close,volume\n" + rows,
        encoding="utf-8",
    )
    return path


def cli_args(path: Path, *extra: str) -> list[str]:
    return [
        "backtest",
        "--csv",
        str(path),
        "--symbol",
        "AAPL",
        "--initial-cash",
        "1000",
        "--quantity",
        "10",
        *extra,
    ]


def test_backtest_runs_real_engine_and_reports_accounting(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_bars(
        tmp_path / "bars.csv",
        "2024-01-01,100,102,99,101,1000\n"
        "2024-01-02,103,105,102,104,1000\n",
    )

    assert main(cli_args(path)) == 0

    output = capsys.readouterr().out
    assert "Symbol: AAPL" in output
    assert "Bars processed: 2" in output
    assert "Cash: -30.000000" in output
    assert "Position quantity: 10.000000" in output
    assert "Realised PnL: 0.000000" in output
    assert "Unrealised PnL: 10.000000" in output
    assert "Commissions: 0.000000" in output
    assert "Equity: 1010.000000" in output
    assert "Order status: FILLED" in output
    cash = summary_value(output, "Cash")
    quantity = summary_value(output, "Position quantity")
    realised = summary_value(output, "Realised PnL")
    unrealised = summary_value(output, "Unrealised PnL")
    commissions = summary_value(output, "Commissions")
    equity = summary_value(output, "Equity")
    assert equity == pytest.approx(cash + quantity * 104.0)
    assert equity == pytest.approx(1_000.0 + realised + unrealised - commissions)


def test_one_bar_leaves_order_pending(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_bars(tmp_path / "one-bar.csv", "2024-01-01,100,102,99,101,1000\n")

    assert main(cli_args(path)) == 0

    output = capsys.readouterr().out
    assert "Cash: 1000.000000" in output
    assert "Position quantity: 0.000000" in output
    assert "Equity: 1000.000000" in output
    assert "Order status: PENDING" in output
    assert "no later bar was available" in output


def test_malformed_csv_uses_argparse_error_path(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "bad.csv"
    path.write_text("date,open\n2024-01-01,100\n", encoding="utf-8")

    with pytest.raises(SystemExit) as error:
        main(cli_args(path))

    assert error.value.code == 2
    assert "missing required column" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("option", "value"),
    [
        ("--quantity", "0"),
        ("--quantity", "-1"),
        ("--quantity", "nan"),
        ("--quantity", "inf"),
        ("--quantity", "not-a-number"),
        ("--initial-cash", "0"),
        ("--initial-cash", "-1"),
        ("--initial-cash", "nan"),
    ],
)
def test_invalid_positive_numeric_argument_uses_argparse_error_path(
    tmp_path: Path,
    option: str,
    value: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = write_bars(tmp_path / "bars.csv", "2024-01-01,100,102,99,101,1000\n")

    with pytest.raises(SystemExit) as error:
        main(cli_args(path, option, value))

    assert error.value.code == 2
    assert option in capsys.readouterr().err
