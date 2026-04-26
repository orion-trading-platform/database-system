"""Ledger row keys, column names, and helpers shared by ledger and transactions routers."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from database.bigtable import (
    TABLE_LEDGER,
    create_row_key,
    decode_float,
    decode_string,
    parse_row_key,
    reverse_timestamp,
    write_row,
)

COL_PK = "pk"
COL_TS = "ts_iso"
COL_LEDGER_TYPE = "ledger_type"
COL_SUBTYPE = "subtype"
COL_SYMBOL = "symbol"
COL_QUANTITY = "quantity"
COL_PRICE = "price"
COL_AMOUNT = "amount"
COL_FEE = "fee"
COL_STATUS = "status"
COL_NOTES = "notes"
COL_ORDER_ID = "order_id"
COL_TRANSFER_ID = "transfer_id"
COL_FILLED_QTY = "filled_qty"
COL_AVG_FILL = "avg_fill_price"
COL_ORDER_TYPE = "order_type"
COL_FAILURE = "failure_reason"
COL_NET_PL = "net_pl"
COL_REALIZED = "realized_pl"
COL_UNREALIZED = "unrealized_pl"
COL_CASH = "cash_balance"
COL_ACCT_VAL = "account_value"
COL_BUYING = "buying_power"
COL_SOURCE = "source"

TRANSACTIONS_API_SOURCE = "transactions_api"

MAX_ACTIVITY_SCAN_ROWS = 50_000


def salt_prefix(account_id: str) -> str:
    # Ensure account_id is padded to 20 digits if numeric to match create_row_key logic
    fmt_id = f"{int(account_id):020d}" if account_id.isdigit() else account_id
    return hashlib.sha256(fmt_id.encode("utf-8")).hexdigest()[:4]


def summary_key(account_id: str, start_date: str, end_date: str) -> bytes:
    # Use create_row_key for consistent padding of account_id
    return create_row_key(
        "S", salt_prefix(account_id), account_id, start_date, end_date
    )


def activity_prefix(account_id: str) -> bytes:
    return create_row_key("L", salt_prefix(account_id), account_id) + b"#"


def activity_row_key(account_id: str, rev_ts: int, activity_id: str) -> bytes:
    return create_row_key("L", salt_prefix(account_id), account_id, rev_ts, activity_id)


def index_key(activity_id: str) -> bytes:
    return f"I#{activity_id}".encode("utf-8")


def write_transaction_ledger_row(
    account_id: str,
    timestamp_us: int,
    tx_type: str,
    amount: float,
    transaction_id: str,
    failure_reason: str | None = None,
    *,
    status: str | None = None,
    symbol: str | None = None,
    quantity: float | None = None,
    price: float | None = None,
    order_id: str | None = None,
    transfer_id: str | None = None,
    order_type: str | None = None,
) -> None:
    rev_ts = reverse_timestamp(timestamp_us)
    pk = activity_row_key(account_id, rev_ts, transaction_id)
    ts_iso = datetime.fromtimestamp(timestamp_us / 1_000_000, tz=UTC).isoformat()
    status_value = "REJECTED" if tx_type == "REJECTED" else "COMPLETED"
    if status and str(status).strip():
        status_value = str(status).strip()
    row: dict[str, str | float] = {
        COL_TS: ts_iso,
        COL_LEDGER_TYPE: tx_type,
        COL_AMOUNT: amount,
        COL_FEE: 0.0,
        COL_STATUS: status_value,
        COL_SOURCE: TRANSACTIONS_API_SOURCE,
    }
    if failure_reason:
        row[COL_FAILURE] = failure_reason
    if symbol is not None and str(symbol).strip():
        row[COL_SYMBOL] = str(symbol).strip()
    if quantity is not None:
        row[COL_QUANTITY] = quantity
    if price is not None:
        row[COL_PRICE] = price
    if order_id is not None and str(order_id).strip():
        row[COL_ORDER_ID] = str(order_id).strip()
    if transfer_id is not None and str(transfer_id).strip():
        row[COL_TRANSFER_ID] = str(transfer_id).strip()
    if order_type is not None and str(order_type).strip():
        row[COL_ORDER_TYPE] = str(order_type).strip()
    write_row(TABLE_LEDGER, pk, row)
    write_row(
        TABLE_LEDGER,
        index_key(transaction_id),
        {COL_PK: pk.decode("utf-8")},
    )


def ledger_row_is_transactions_api(row_key: bytes, data: dict[str, bytes]) -> bool:
    return (
        decode_string(data.get(COL_SOURCE, b"")) == TRANSACTIONS_API_SOURCE
        and len(parse_row_key(row_key)) == 5
        and parse_row_key(row_key)[0] == "L"
    )


def transaction_read_from_ledger_row(
    row_key: bytes, data: dict[str, bytes]
) -> tuple[str, int, str, float, str] | None:
    if not ledger_row_is_transactions_api(row_key, data):
        return None
    parts = parse_row_key(row_key)
    account_id = parts[2]
    rev_ts = int(parts[3])
    transaction_id = parts[4]
    timestamp_us = reverse_timestamp(rev_ts)
    tx_type = decode_string(data.get(COL_LEDGER_TYPE, b""))
    amount = decode_float(data.get(COL_AMOUNT, b"\x00" * 8))
    return account_id, timestamp_us, tx_type, amount, transaction_id
