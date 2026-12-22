"""Tests for immutable position snapshots."""

from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

from quantforge.portfolio import Position


def test_position_is_frozen_and_is_flat_at_dust() -> None:
    position = Position("AAPL", 10.0, 100.0, 0.0, 110.0)
    assert position.market_value == 1_100.0
    assert position.unrealised_pnl == 100.0
    assert not position.is_flat

    with pytest.raises(FrozenInstanceError):
        position.quantity = 20.0  # type: ignore[misc]

    flat = Position("AAPL", 5e-10, 0.0, 0.0, 110.0)
    assert flat.is_flat
    assert flat.unrealised_pnl == 0.0
