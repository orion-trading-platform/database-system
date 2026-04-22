"""Orders HTTP API backed by Bigtable."""

import time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from database.bigtable import create_row_key, decode_float, decode_string, parse_row_key
from models.schemas import ActiveOrdersList, OrderCreate, OrderRead, OrderStatusPatch
from orderdomain import (
    COL_ACCOUNT_ID,
    COL_AVG_FILL_PRICE,
    COL_FILLED_QTY,
    COL_LIMIT_PRICE,
    COL_ORDER_TYPE,
    COL_QTY,
    COL_SIDE,
    COL_USER_ID,
    OrderStatus,
    order_row_payload,
    patch_transition_error,
)
from dependencies import require_auth_or_service_key
from repositories.order_repository import (
    BigtableOrdersRepository,
    get_orders_repository,
    read_order_model,
)

router = APIRouter(prefix="/orders", tags=["Orders"])

OrdersRepoDep = Annotated[BigtableOrdersRepository, Depends(get_orders_repository)]


def _clamp_limit(limit: int) -> int:
    if limit < 1:
        return 1
    if limit > 1000:
        return 1000
    return limit


@router.post(
    "",
    response_model=OrderRead,
    status_code=status.HTTP_201_CREATED,
    summary="Place new order",
    description=(
        "Place a new buy or sell order. Orders are stored with TICKER#STATUS#TS row key pattern "
        "for efficient matching engine polling."
    ),
)
async def create_order(
    data: OrderCreate,
    repo: OrdersRepoDep,
    caller_user_id: str | None = Depends(require_auth_or_service_key),
) -> OrderRead:
    if caller_user_id is not None and data.user_id != caller_user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    timestamp = int(time.time() * 1000000)
    repo.insert_pending(data, timestamp)
    return OrderRead(
        ticker=data.ticker,
        status=OrderStatus.PENDING,
        timestamp=timestamp,
        user_id=data.user_id,
        account_id=data.account_id,
        side=data.side,
        order_type=data.order_type,
        quantity=data.quantity,
        limit_price=data.limit_price,
        filled_qty=0.0,
    )


@router.get(
    "/active",
    response_model=ActiveOrdersList,
    summary="Get active orders",
    description=(
        "Retrieve pending and partially filled orders for the matching engine. "
        "Can be filtered by ticker for specific order book queries."
    ),
)
async def get_active_orders(
    repo: OrdersRepoDep,
    ticker: str | None = Query(
        None, max_length=10, description="Filter by ticker symbol"
    ),
    limit: int = Query(
        100, ge=1, le=1000, description="Maximum number of orders to return"
    ),
) -> ActiveOrdersList:
    lim = _clamp_limit(limit)
    rows = repo.list_active(ticker, lim)
    orders = [read_order_model(rk, dat) for rk, dat in rows]
    return ActiveOrdersList(orders=orders, total=len(orders))


@router.patch(
    "/{ticker}/{timestamp}/status",
    response_model=OrderRead,
    summary="Update order fill status",
    description="Transition order between PENDING, PARTIALLY_FILLED, and FILLED for the matching engine.",
)
async def patch_order_status(
    ticker: str,
    timestamp: int,
    body: OrderStatusPatch,
    repo: OrdersRepoDep,
) -> OrderRead:
    if ticker == "" or timestamp <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="ticker and timestamp are required",
        )
    old_key, data = repo.resolve_pending_or_partial(ticker, timestamp)
    if old_key is None or data is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Order not found"
        )
    key_parts = parse_row_key(old_key)
    current = key_parts[1] if len(key_parts) >= 2 else ""
    qty = decode_float(data.get(COL_QTY, b"\x00" * 8))
    stored_filled = decode_float(data.get(COL_FILLED_QTY, b"\x00" * 8))
    err = patch_transition_error(
        current, body.new_status, qty, stored_filled, body.filled_qty
    )
    if err:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=err)
    new_key = create_row_key(ticker, body.new_status, timestamp)
    existing_avg = data.get(COL_AVG_FILL_PRICE)
    payload = order_row_payload(
        user_id=decode_string(data.get(COL_USER_ID, b"")),
        account_id=decode_string(data.get(COL_ACCOUNT_ID, b"")),
        side=decode_string(data.get(COL_SIDE, b"")),
        order_type=decode_string(data.get(COL_ORDER_TYPE, b"")),
        quantity=qty,
        limit_price=decode_float(data.get(COL_LIMIT_PRICE, b"\x00" * 8)),
        filled_qty=body.filled_qty,
        avg_fill_price=body.avg_fill_price
        if body.avg_fill_price is not None
        else (decode_float(existing_avg) if existing_avg is not None else None),
    )
    repo.replace_row(old_key, new_key, payload)
    read_back = repo.read(new_key)
    if read_back is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="failed to read updated order",
        )
    return read_order_model(new_key, read_back)


@router.get(
    "/{ticker}/{timestamp}",
    response_model=OrderRead,
    summary="Get order by ticker and timestamp",
    description="Retrieve a single active order by ticker and timestamp.",
)
async def get_order(
    ticker: str,
    timestamp: int,
    repo: OrdersRepoDep,
    caller_user_id: str | None = Depends(require_auth_or_service_key),
) -> OrderRead:
    if ticker == "" or timestamp <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="ticker and timestamp are required",
        )

    row_key, data = repo.resolve_pending_or_partial(ticker, timestamp)
    if row_key is None or data is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found",
        )
    if (
        caller_user_id is not None
        and decode_string(data.get(COL_USER_ID, b"")) != caller_user_id
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Not your order"
        )

    return read_order_model(row_key, data)


@router.delete(
    "/{ticker}/{timestamp}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete order by ticker and timestamp",
    description="Delete a single active order by ticker and timestamp.",
)
async def delete_order(
    ticker: str,
    timestamp: int,
    repo: OrdersRepoDep,
    caller_user_id: str | None = Depends(require_auth_or_service_key),
) -> None:
    if ticker == "" or timestamp <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="ticker and timestamp are required",
        )

    row_key, data = repo.resolve_pending_or_partial(ticker, timestamp)
    if row_key is None or data is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found",
        )
    if (
        caller_user_id is not None
        and decode_string(data.get(COL_USER_ID, b"")) != caller_user_id
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Not your order"
        )

    repo.delete(row_key)
