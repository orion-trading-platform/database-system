"""Transactions API endpoints (Bigtable)."""

import time

from fastapi import APIRouter, Query, status

from api.database.bigtable import (
    TABLE_TRANSACTIONS,
    create_row_key,
    decode_float,
    decode_string,
    parse_row_key,
    prefix_scan,
    reverse_timestamp,
    write_row,
)
from api.models.schemas import TransactionCreate, TransactionList, TransactionRead

router = APIRouter(prefix="/transactions", tags=["Transactions"])


@router.post(
    "",
    response_model=TransactionRead,
    status_code=status.HTTP_201_CREATED,
    summary="Record transaction",
    description=(
        "Record a new transaction (trade, deposit, or withdrawal). "
        "Creates an immutable audit trail with ACC_ID#REVERSE_TS row key pattern."
    ),
)
async def create_transaction(data: TransactionCreate) -> TransactionRead:
    """Record a new transaction."""
    timestamp = int(time.time() * 1000000)  # Microseconds
    rev_ts = reverse_timestamp(timestamp)

    # Create row key: ACC_ID#REVERSE_TS
    row_key = create_row_key(data.account_id, rev_ts)

    # Write to Bigtable
    write_row(
        TABLE_TRANSACTIONS,
        row_key,
        {
            "type": data.type,
            "amount": data.amount,
            "t_id": data.transaction_id,
        },
    )

    return TransactionRead(
        account_id=data.account_id,
        timestamp=timestamp,
        type=data.type,
        amount=data.amount,
        transaction_id=data.transaction_id,
    )


@router.get(
    "",
    response_model=TransactionList,
    summary="Get transaction history",
    description=(
        "Retrieve transaction history for an account. "
        "Returns transactions in reverse chronological order (newest first)."
    ),
)
async def get_transactions(
    account_id: str = Query(..., description="Account ID to query"),
    limit: int = Query(
        100, ge=1, le=1000, description="Maximum number of transactions"
    ),
) -> TransactionList:
    """Get transaction history for an account."""
    # Create prefix for the account
    prefix = f"{account_id}#".encode("utf-8")

    # Scan for transactions with this account prefix
    rows = prefix_scan(TABLE_TRANSACTIONS, prefix, limit=limit)

    transactions = []
    for row_key, data in rows:
        key_parts = parse_row_key(row_key)

        if len(key_parts) >= 2:
            # Convert reverse timestamp back to actual timestamp
            rev_ts = int(key_parts[1])
            timestamp = reverse_timestamp(rev_ts)

            transaction = TransactionRead(
                account_id=key_parts[0],
                timestamp=timestamp,
                type=decode_string(data.get("type", b"")),
                amount=decode_float(data.get("amount", b"\x00" * 8)),
                transaction_id=decode_string(data.get("t_id", b"")),
            )
            transactions.append(transaction)

    return TransactionList(
        account_id=account_id,
        transactions=transactions,
        total=len(transactions),
    )
