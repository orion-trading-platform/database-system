"""Persistence for the Orders Bigtable table."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from database.bigtable import (
    TABLE_ORDERS,
    create_row_key,
    decode_float,
    decode_string,
    delete_row,
    parse_row_key,
    prefix_scan,
    read_row,
    write_row,
)
from models.schemas import OrderCreate, OrderRead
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
    is_active_status,
    order_row_payload,
    order_status_prefix,
)


@runtime_checkable
class OrdersRepository(Protocol):
    """Orders table: insert, list active, resolve row, replace on status change."""

    def insert_pending(self, data: OrderCreate, timestamp: int) -> None: ...

    def list_active(
        self, ticker: str | None, limit: int
    ) -> list[tuple[bytes, dict[str, bytes]]]: ...

    def resolve_pending_or_partial(
        self, ticker: str, ts: int
    ) -> tuple[bytes | None, dict[str, bytes] | None]: ...

    def replace_row(
        self, old_key: bytes, new_key: bytes, payload: dict[str, object]
    ) -> None: ...

    def read(self, row_key: bytes) -> dict[str, bytes] | None: ...

    def delete(self, row_key: bytes) -> None: ...


def read_order_model(row_key: bytes, data: dict[str, bytes]) -> OrderRead:
    """Decode a stored order row into OrderRead."""
    key_parts = parse_row_key(row_key)
    ts = int(key_parts[2]) if len(key_parts) >= 3 else 0
    st = key_parts[1] if len(key_parts) >= 2 else ""
    tkr = key_parts[0] if len(key_parts) >= 1 else ""
    avg_fp_bytes = data.get(COL_AVG_FILL_PRICE)
    return OrderRead(
        ticker=tkr,
        status=st,
        timestamp=ts,
        user_id=decode_string(data.get(COL_USER_ID, b"")),
        account_id=decode_string(data.get(COL_ACCOUNT_ID, b"")),
        side=decode_string(data.get(COL_SIDE, b"")),
        order_type=decode_string(data.get(COL_ORDER_TYPE, b"")),
        quantity=decode_float(data.get(COL_QTY, b"\x00" * 8)),
        limit_price=decode_float(data.get(COL_LIMIT_PRICE, b"\x00" * 8)),
        filled_qty=decode_float(data.get(COL_FILLED_QTY, b"\x00" * 8)),
        avg_fill_price=decode_float(avg_fp_bytes) if avg_fp_bytes is not None else None,
    )


def _merge_scan_rows(
    a: list[tuple[bytes, dict[str, bytes]]],
    b: list[tuple[bytes, dict[str, bytes]]],
    limit: int,
) -> list[tuple[bytes, dict[str, bytes]]]:
    merged = list(a) + list(b)
    merged.sort(key=lambda x: x[0])
    return merged[:limit]


class BigtableOrdersRepository:
    """Store implementation using TABLE_ORDERS and the shared Bigtable mock/client."""

    def insert_pending(self, data: OrderCreate, timestamp: int) -> None:
        row_key = create_row_key(data.ticker, OrderStatus.PENDING, timestamp)
        write_row(
            TABLE_ORDERS,
            row_key,
            order_row_payload(
                user_id=data.user_id,
                account_id=data.account_id,
                side=data.side,
                order_type=data.order_type,
                quantity=data.quantity,
                limit_price=data.limit_price,
                filled_qty=0.0,
            ),
        )

    def list_active(
        self, ticker: str | None, limit: int
    ) -> list[tuple[bytes, dict[str, bytes]]]:
        rows: list[tuple[bytes, dict[str, bytes]]] = []
        if ticker:
            r1 = prefix_scan(
                TABLE_ORDERS,
                order_status_prefix(ticker, OrderStatus.PARTIALLY_FILLED),
                limit=limit,
            )
            r2 = prefix_scan(
                TABLE_ORDERS,
                order_status_prefix(ticker, OrderStatus.PENDING),
                limit=limit,
            )
            return _merge_scan_rows(r1, r2, limit)
        raw = prefix_scan(TABLE_ORDERS, b"", limit=limit)
        for rk, dat in raw:
            key_parts = parse_row_key(rk)
            if len(key_parts) >= 3 and is_active_status(key_parts[1]):
                rows.append((rk, dat))
                if len(rows) >= limit:
                    break
        return rows

    def resolve_pending_or_partial(
        self, ticker: str, ts: int
    ) -> tuple[bytes | None, dict[str, bytes] | None]:
        k_pending = create_row_key(ticker, OrderStatus.PENDING, ts)
        data = read_row(TABLE_ORDERS, k_pending)
        if data is not None:
            return k_pending, data
        k_pf = create_row_key(ticker, OrderStatus.PARTIALLY_FILLED, ts)
        data = read_row(TABLE_ORDERS, k_pf)
        if data is not None:
            return k_pf, data
        return None, None

    def replace_row(
        self, old_key: bytes, new_key: bytes, payload: dict[str, object]
    ) -> None:
        delete_row(TABLE_ORDERS, old_key)
        write_row(TABLE_ORDERS, new_key, payload)

    def read(self, row_key: bytes) -> dict[str, bytes] | None:
        return read_row(TABLE_ORDERS, row_key)
    
    def delete(self, row_key: bytes) -> None:
        delete_row(TABLE_ORDERS, row_key)


_default_orders_repository = BigtableOrdersRepository()


def get_orders_repository() -> BigtableOrdersRepository:
    """FastAPI dependency: one process-wide repository instance."""
    return _default_orders_repository
