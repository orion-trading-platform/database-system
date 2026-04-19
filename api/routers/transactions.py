"""POST/GET /transactions backed by TABLE_LEDGER (source=transactions_api)."""

import time

from fastapi import APIRouter, Query, status

from database.bigtable import TABLE_LEDGER, prefix_scan
from ledger_shared import (
    MAX_ACTIVITY_SCAN_ROWS,
    activity_prefix,
    transaction_read_from_ledger_row,
    write_transaction_ledger_row,
)
from models.schemas import TransactionCreate, TransactionList, TransactionRead

router = APIRouter(prefix="/transactions", tags=["Transactions"])


@router.post(
    "",
    response_model=TransactionRead,
    status_code=status.HTTP_201_CREATED,
    summary="Record transaction",
    description="Trade, deposit, or withdrawal; also visible under /api/ledger.",
)
async def create_transaction(data: TransactionCreate) -> TransactionRead:
    timestamp = int(time.time() * 1000000)
    write_transaction_ledger_row(
        data.account_id,
        timestamp,
        data.type,
        data.amount,
        data.transaction_id,
        data.failure_reason,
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
    description="Activity from POST /transactions for this account, newest first.",
)
async def get_transactions(
    account_id: str = Query(..., description="Account ID to query"),
    limit: int = Query(
        100, ge=1, le=1000, description="Maximum number of transactions"
    ),
) -> TransactionList:
    # Normalize to match how create_row_key stores numeric IDs (zero-padded to 20 digits)
    normalized_id = f"{int(account_id):020d}" if account_id.isdigit() else account_id

    merged: list[TransactionRead] = []
    ledger_rows = prefix_scan(
        TABLE_LEDGER,
        activity_prefix(account_id),
        limit=MAX_ACTIVITY_SCAN_ROWS,
    )
    for row_key, data in ledger_rows:
        parsed = transaction_read_from_ledger_row(row_key, data)
        if parsed is None:
            continue
        acc, ts_us, typ, amt, tid = parsed
        if acc != normalized_id:
            continue
        merged.append(
            TransactionRead(
                account_id=account_id,
                timestamp=ts_us,
                type=typ,
                amount=amt,
                transaction_id=tid,
            )
        )

    merged.sort(key=lambda x: x.timestamp, reverse=True)

    seen: set[str] = set()
    unique: list[TransactionRead] = []
    for t in merged:
        if t.transaction_id in seen:
            continue
        seen.add(t.transaction_id)
        unique.append(t)
        if len(unique) >= limit:
            break

    return TransactionList(
        account_id=account_id,
        transactions=unique,
        total=len(unique),
    )
