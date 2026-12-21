"""Tests for quantforge.execution.costs."""

from __future__ import annotations

import math
from dataclasses import FrozenInstanceError
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from quantforge.events import Side
from quantforge.execution import (
    BpsSlippage,
    FixedFee,
    NoSlippage,
    PercentageFee,
    ZeroFee,
)

BAD_NUMBERS = [-0.01, -1.0, math.nan, math.inf, -math.inf]


class TestFees:
    def test_zero_fee_is_always_zero(self) -> None:
        assert ZeroFee().commission(100, 50.0) == 0.0

    def test_fixed_fee_ignores_size_and_price(self) -> None:
        fee = FixedFee(2.5)
        assert fee.commission(1, 10.0) == 2.5
        assert fee.commission(10_000, 999.0) == 2.5

    def test_fixed_fee_may_be_zero(self) -> None:
        assert FixedFee(0.0).commission(5, 5.0) == 0.0

    def test_percentage_fee_is_basis_points_of_traded_value(self) -> None:
        # 10 bps of (100 units * 50.0) = 5000 * 0.001 = 5.0
        assert PercentageFee(10).commission(100, 50.0) == pytest.approx(5.0)
        # 100 bps is 1%
        assert PercentageFee(100).commission(10, 20.0) == pytest.approx(2.0)

    def test_percentage_fee_minimum_applies_to_small_trades(self) -> None:
        fee = PercentageFee(10, minimum=1.0)
        assert fee.commission(1, 100.0) == 1.0  # 0.1 would be below the minimum
        assert fee.commission(100, 100.0) == pytest.approx(10.0)  # above it

    def test_percentage_fee_minimum_defaults_to_zero(self) -> None:
        assert PercentageFee(10).minimum == 0.0
        assert PercentageFee(0).commission(10, 10.0) == 0.0

    def test_percentage_fee_with_zero_bps_charges_the_minimum(self) -> None:
        assert PercentageFee(0, minimum=3.0).commission(10, 10.0) == 3.0

    @pytest.mark.parametrize("bad", BAD_NUMBERS)
    def test_invalid_fee_arguments_are_rejected(self, bad: float) -> None:
        with pytest.raises(ValueError, match="per_order"):
            FixedFee(bad)
        with pytest.raises(ValueError, match="bps"):
            PercentageFee(bad)
        with pytest.raises(ValueError, match="minimum"):
            PercentageFee(10, minimum=bad)

    @pytest.mark.parametrize(
        "model", [ZeroFee(), FixedFee(1.0), PercentageFee(10)], ids=lambda m: type(m).__name__
    )
    @pytest.mark.parametrize("bad", [0.0, -1.0, math.nan, math.inf])
    def test_every_fee_model_rejects_invalid_quantity_or_price(
        self, model: Any, bad: float
    ) -> None:
        with pytest.raises(ValueError, match="quantity"):
            model.commission(bad, 10.0)
        with pytest.raises(ValueError, match="price"):
            model.commission(10, bad)

    def test_fee_models_are_immutable_and_comparable(self) -> None:
        fee = PercentageFee(10, minimum=1.0)
        with pytest.raises(FrozenInstanceError):
            fee.bps = 99  # type: ignore[misc]
        assert fee == PercentageFee(10, minimum=1.0)
        assert fee != PercentageFee(11, minimum=1.0)
        assert hash(fee) == hash(PercentageFee(10, minimum=1.0))

    @given(
        quantity=st.floats(min_value=1e-3, max_value=1e6),
        price=st.floats(min_value=1e-3, max_value=1e5),
        bps=st.floats(min_value=0, max_value=1_000),
        minimum=st.floats(min_value=0, max_value=100),
    )
    def test_percentage_fee_is_never_negative_and_never_below_the_minimum(
        self, quantity: float, price: float, bps: float, minimum: float
    ) -> None:
        charged = PercentageFee(bps, minimum).commission(quantity, price)
        assert charged >= minimum >= 0


class TestSlippage:
    def test_no_slippage_returns_the_quoted_price(self) -> None:
        assert NoSlippage().adjust(100.0, Side.BUY) == 100.0
        assert NoSlippage().adjust(100.0, Side.SELL) == 100.0

    def test_buys_pay_more(self) -> None:
        assert BpsSlippage(50).adjust(100.0, Side.BUY) == pytest.approx(100.5)

    def test_sells_receive_less(self) -> None:
        assert BpsSlippage(50).adjust(100.0, Side.SELL) == pytest.approx(99.5)

    def test_zero_bps_changes_nothing(self) -> None:
        assert BpsSlippage(0).adjust(123.45, Side.BUY) == 123.45
        assert BpsSlippage(0).adjust(123.45, Side.SELL) == 123.45

    def test_large_slippage_below_the_limit_is_allowed_and_stays_positive(self) -> None:
        assert BpsSlippage(9_999).adjust(100.0, Side.SELL) > 0

    @pytest.mark.parametrize("bad", [*BAD_NUMBERS, 10_000.0, 10_001.0, 50_000.0])
    def test_invalid_bps_is_rejected(self, bad: float) -> None:
        with pytest.raises(ValueError, match="bps"):
            BpsSlippage(bad)

    @pytest.mark.parametrize(
        "model", [NoSlippage(), BpsSlippage(10)], ids=lambda m: type(m).__name__
    )
    @pytest.mark.parametrize("bad", [0.0, -5.0, math.nan, math.inf])
    def test_invalid_price_is_rejected(self, model: Any, bad: float) -> None:
        with pytest.raises(ValueError, match="price"):
            model.adjust(bad, Side.BUY)

    def test_slippage_models_are_immutable(self) -> None:
        model = BpsSlippage(10)
        with pytest.raises(FrozenInstanceError):
            model.bps = 99  # type: ignore[misc]

    @given(
        price=st.floats(min_value=1e-3, max_value=1e6),
        bps=st.floats(min_value=0, max_value=9_999),
    )
    def test_slippage_always_works_against_the_trader(self, price: float, bps: float) -> None:
        model = BpsSlippage(bps)
        assert model.adjust(price, Side.BUY) >= price
        assert 0 < model.adjust(price, Side.SELL) <= price