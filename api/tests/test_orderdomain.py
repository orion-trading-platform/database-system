"""Unit tests for orderdomain.py (focusing on logic only)"""

import pytest

from orderdomain import (
    ACTIVE_ORDER_STATUSES,
    ORDER_QTY_EPS,
    OrderSide,
    OrderStatus,
    OrderType,
    is_active_status,
    order_status_prefix,
    patch_transition_error,
)


class TestEnums:
    def test_order_status_values(self):
        assert OrderStatus.PENDING == "PENDING"
        assert OrderStatus.PARTIALLY_FILLED == "PARTIALLY_FILLED"
        assert OrderStatus.FILLED == "FILLED"

    def test_order_side_values(self):
        assert OrderSide.BUY == "BUY"
        assert OrderSide.SELL == "SELL"

    def test_order_type_values(self):
        assert OrderType.MARKET == "MARKET"
        assert OrderType.LIMIT == "LIMIT"

    def test_active_order_statuses(self):
        assert OrderStatus.PENDING in ACTIVE_ORDER_STATUSES
        assert OrderStatus.PARTIALLY_FILLED in ACTIVE_ORDER_STATUSES
        assert OrderStatus.FILLED not in ACTIVE_ORDER_STATUSES


class TestIsActiveStatus:
    def test_pending_is_active(self):
        assert is_active_status("PENDING") is True

    def test_partially_filled_is_active(self):
        assert is_active_status("PARTIALLY_FILLED") is True

    def test_filled_is_not_active(self):
        assert is_active_status("FILLED") is False

    def test_unknown_status_is_not_active(self):
        assert is_active_status("CANCELLED") is False
        assert is_active_status("") is False


class TestOrderStatusPrefix:
    def test_prefix_with_string_status(self):
        result = order_status_prefix("AAPL", "PENDING")
        assert result == b"AAPL#PENDING#"

    def test_prefix_with_enum_status(self):
        result = order_status_prefix("TSLA", OrderStatus.PARTIALLY_FILLED)
        assert result == b"TSLA#PARTIALLY_FILLED#"

    def test_prefix_returns_bytes(self):
        result = order_status_prefix("GOOG", "FILLED")
        assert isinstance(result, bytes)


class TestPatchTransitionError:
    """Tests for patch_transition_error covering all valid and invalid transitions."""

    def test_invalid_target_status(self):
        err = patch_transition_error("PENDING", "PENDING", 10.0, 0.0, 5.0)
        assert err is not None
        assert "PARTIALLY_FILLED or FILLED" in err

    def test_cancelled_target_rejected(self):
        err = patch_transition_error("PENDING", "CANCELLED", 10.0, 0.0, 5.0)
        assert err is not None

    def test_zero_filled_qty_rejected(self):
        err = patch_transition_error("PENDING", "PARTIALLY_FILLED", 10.0, 0.0, 0.0)
        assert err is not None
        assert "greater than 0" in err

    def test_negative_filled_qty_rejected(self):
        err = patch_transition_error("PENDING", "PARTIALLY_FILLED", 10.0, 0.0, -1.0)
        assert err is not None

    def test_filled_qty_exceeds_quantity(self):
        err = patch_transition_error("PENDING", "PARTIALLY_FILLED", 10.0, 0.0, 11.0)
        assert err is not None
        assert "cannot exceed quantity" in err

    def test_filled_qty_cannot_decrease(self):
        err = patch_transition_error(
            "PARTIALLY_FILLED", "PARTIALLY_FILLED", 10.0, 5.0, 3.0
        )
        assert err is not None

    def test_pending_to_partial_valid(self):
        err = patch_transition_error("PENDING", "PARTIALLY_FILLED", 10.0, 0.0, 5.0)
        assert err is None

    def test_pending_to_partial_filled_qty_equals_quantity_rejected(self):
        # filled_qty == qty is not valid for PARTIALLY_FILLED
        err = patch_transition_error("PENDING", "PARTIALLY_FILLED", 10.0, 0.0, 10.0)
        assert err is not None
        assert "strictly less than quantity" in err

    def test_pending_to_partial_min_fill(self):
        err = patch_transition_error("PENDING", "PARTIALLY_FILLED", 10.0, 0.0, 0.001)
        assert err is None

    def test_pending_to_filled_exact_qty(self):
        err = patch_transition_error("PENDING", "FILLED", 10.0, 0.0, 10.0)
        assert err is None

    def test_pending_to_filled_wrong_qty(self):
        err = patch_transition_error("PENDING", "FILLED", 10.0, 0.0, 9.0)
        assert err is not None
        assert "equal to quantity" in err

    def test_pending_to_filled_within_eps(self):
        # Should pass when within floating-point epsilon
        err = patch_transition_error(
            "PENDING", "FILLED", 10.0, 0.0, 10.0 + ORDER_QTY_EPS / 2
        )
        assert err is None

    def test_partial_to_partial_valid_increase(self):
        err = patch_transition_error(
            "PARTIALLY_FILLED", "PARTIALLY_FILLED", 10.0, 3.0, 6.0
        )
        assert err is None

    def test_partial_to_partial_same_qty_rejected(self):
        err = patch_transition_error(
            "PARTIALLY_FILLED", "PARTIALLY_FILLED", 10.0, 5.0, 5.0
        )
        assert err is not None
        assert "increased filled_qty" in err

    def test_partial_to_partial_reaches_full_rejected(self):
        err = patch_transition_error(
            "PARTIALLY_FILLED", "PARTIALLY_FILLED", 10.0, 3.0, 10.0
        )
        assert err is not None

    def test_partial_to_filled_valid(self):
        err = patch_transition_error("PARTIALLY_FILLED", "FILLED", 10.0, 5.0, 10.0)
        assert err is None

    def test_partial_to_filled_wrong_qty(self):
        err = patch_transition_error("PARTIALLY_FILLED", "FILLED", 10.0, 5.0, 8.0)
        assert err is not None

    def test_filled_to_any_rejected(self):
        err = patch_transition_error("FILLED", "FILLED", 10.0, 10.0, 10.0)
        assert err is not None
        assert "invalid status transition" in err

    def test_unknown_source_rejected(self):
        err = patch_transition_error("UNKNOWN", "FILLED", 10.0, 0.0, 10.0)
        assert err is not None
