"""Order columns, statuses, and PATCH transition rules for Bigtable."""

from __future__ import annotations

from enum import StrEnum
from typing import Callable, NamedTuple

ORDER_QTY_EPS = 1e-9


class OrderStatus(StrEnum):
    PENDING = "PENDING"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"


class OrderSide(StrEnum):
    BUY = "BUY"
    SELL = "SELL"


class OrderType(StrEnum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"


COL_USER_ID = "u_id"
COL_ACCOUNT_ID = "acc_id"
COL_SIDE = "side"
COL_ORDER_TYPE = "order_type"
COL_QTY = "qty"
COL_LIMIT_PRICE = "limit_price"
COL_FILLED_QTY = "filled_qty"
COL_AVG_FILL_PRICE = "avg_fill_price"

ACTIVE_ORDER_STATUSES = frozenset({OrderStatus.PENDING, OrderStatus.PARTIALLY_FILLED})


def order_status_prefix(ticker: str, status: str | OrderStatus) -> bytes:
    s = status if isinstance(status, str) else status.value
    return f"{ticker}#{s}#".encode("utf-8")


def is_active_status(status: str) -> bool:
    return status in ACTIVE_ORDER_STATUSES


class _PatchCtx(NamedTuple):
    qty: float
    stored: float
    new: float


def _pending_to_partial(c: _PatchCtx) -> str | None:
    if c.new + ORDER_QTY_EPS >= c.qty:
        return "PARTIALLY_FILLED requires filled_qty strictly less than quantity"
    return None


def _partial_to_partial(c: _PatchCtx) -> str | None:
    if c.new + ORDER_QTY_EPS < c.stored or abs(c.new - c.stored) < ORDER_QTY_EPS:
        return "PARTIALLY_FILLED update requires increased filled_qty"
    if c.new + ORDER_QTY_EPS >= c.qty:
        return "PARTIALLY_FILLED requires filled_qty strictly less than quantity"
    return None


def _to_filled(c: _PatchCtx) -> str | None:
    if abs(c.new - c.qty) > ORDER_QTY_EPS:
        return "FILLED requires filled_qty equal to quantity"
    return None


_TransitionFn = Callable[[_PatchCtx], str | None]

_PATCH_RULES: dict[tuple[str, str], _TransitionFn] = {
    (
        OrderStatus.PENDING.value,
        OrderStatus.PARTIALLY_FILLED.value,
    ): _pending_to_partial,
    (OrderStatus.PENDING.value, OrderStatus.FILLED.value): _to_filled,
    (
        OrderStatus.PARTIALLY_FILLED.value,
        OrderStatus.PARTIALLY_FILLED.value,
    ): _partial_to_partial,
    (OrderStatus.PARTIALLY_FILLED.value, OrderStatus.FILLED.value): _to_filled,
}


def patch_transition_error(
    current: str,
    target: str,
    qty: float,
    stored_filled: float,
    new_filled: float,
) -> str | None:
    if target not in (
        OrderStatus.PARTIALLY_FILLED.value,
        OrderStatus.FILLED.value,
    ):
        return "new_status must be PARTIALLY_FILLED or FILLED"
    if new_filled <= 0:
        return "filled_qty must be greater than 0"
    if new_filled > qty + ORDER_QTY_EPS:
        return "filled_qty cannot exceed quantity"
    if new_filled + ORDER_QTY_EPS < stored_filled:
        return "filled_qty cannot decrease"
    fn = _PATCH_RULES.get((current, target))
    if fn is None:
        return "invalid status transition"
    return fn(_PatchCtx(qty, stored_filled, new_filled))


def order_row_payload(
    *,
    user_id: str,
    account_id: str,
    side: str,
    order_type: str,
    quantity: float,
    limit_price: float,
    filled_qty: float,
    avg_fill_price: float | None = None,
) -> dict[str, object]:
    payload: dict[str, object] = {
        COL_USER_ID: user_id,
        COL_ACCOUNT_ID: account_id,
        COL_SIDE: side,
        COL_ORDER_TYPE: order_type,
        COL_QTY: quantity,
        COL_LIMIT_PRICE: limit_price,
        COL_FILLED_QTY: filled_qty,
    }
    if avg_fill_price is not None:
        payload[COL_AVG_FILL_PRICE] = avg_fill_price
    return payload
