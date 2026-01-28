"""Orders API endpoints (Bigtable)."""

import time

from fastapi import APIRouter, Query, status

from api.database.bigtable import (
    TABLE_ORDERS,
    create_row_key,
    decode_float,
    decode_string,
    parse_row_key,
    prefix_scan,
    write_row,
)
from api.models.schemas import ActiveOrdersList, OrderCreate, OrderRead

router = APIRouter(prefix="/orders", tags=["Orders"])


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
async def create_order(data: OrderCreate) -> OrderRead:
    """Place a new order."""
    timestamp = int(time.time() * 1000000)  # Microseconds

    # Create row key: TICKER#STATUS#TS (new orders are PENDING)
    row_key = create_row_key(data.ticker, "PENDING", timestamp)

    # Write to Bigtable
    write_row(
        TABLE_ORDERS,
        row_key,
        {
            "u_id": data.user_id,
            "side": data.side,
            "qty": data.quantity,
            "limit_price": data.limit_price,
        },
    )

    return OrderRead(
        ticker=data.ticker,
        status="PENDING",
        timestamp=timestamp,
        user_id=data.user_id,
        side=data.side,
        quantity=data.quantity,
        limit_price=data.limit_price,
    )


@router.get(
    "/active",
    response_model=ActiveOrdersList,
    summary="Get active orders",
    description=(
        "Retrieve pending orders for the matching engine. "
        "Can be filtered by ticker for specific order book queries."
    ),
)
async def get_active_orders(
    ticker: str | None = Query(
        None, max_length=10, description="Filter by ticker symbol"
    ),
    limit: int = Query(
        100, ge=1, le=1000, description="Maximum number of orders to return"
    ),
) -> ActiveOrdersList:
    """Get active (pending) orders."""
    if ticker:
        # Scan for specific ticker's pending orders
        prefix = f"{ticker}#PENDING#".encode("utf-8")
    else:
        # This would need a different approach in production
        # For now, we'll scan with an empty prefix (not ideal for large datasets)
        prefix = b""

    rows = prefix_scan(TABLE_ORDERS, prefix, limit=limit)

    orders = []
    for row_key, data in rows:
        key_parts = parse_row_key(row_key)

        # Only include PENDING orders
        if len(key_parts) >= 3 and key_parts[1] == "PENDING":
            order = OrderRead(
                ticker=key_parts[0],
                status=key_parts[1],
                timestamp=int(key_parts[2]),
                user_id=decode_string(data.get("u_id", b"")),
                side=decode_string(data.get("side", b"")),
                quantity=decode_float(data.get("qty", b"\x00" * 8)),
                limit_price=decode_float(data.get("limit_price", b"\x00" * 8)),
            )
            orders.append(order)

    return ActiveOrdersList(orders=orders, total=len(orders))
