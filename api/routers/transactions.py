"""POST/GET /transactions backed by TABLE_LEDGER (source=transactions_api)."""

import time

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.security import OAuth2PasswordBearer

from database.bigtable import (
    TABLE_ACCOUNTS,
    TABLE_LEDGER,
    create_row_key,
    decode_string,
    prefix_scan,
    read_row,
)
from ledger_shared import (
    MAX_ACTIVITY_SCAN_ROWS,
    activity_prefix,
    transaction_read_from_ledger_row,
    write_transaction_ledger_row,
)
from models.schemas import TransactionCreate, TransactionList, TransactionRead
from services.auth_factory import get_auth_service
from services.auth_service import AuthService

_oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/token")

router = APIRouter(prefix="/transactions", tags=["Transactions"])


@router.post(
    "",
    response_model=TransactionRead,
    response_model_exclude_none=True,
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
        status=data.status,
        symbol=data.symbol,
        quantity=data.quantity,
        price=data.price,
        order_id=data.order_id,
        transfer_id=data.transfer_id,
        order_type=data.order_type,
    )
    return TransactionRead(
        account_id=data.account_id,
        timestamp=timestamp,
        type=data.type,
        amount=data.amount,
        transaction_id=data.transaction_id,
        status=data.status,
        symbol=data.symbol,
        quantity=data.quantity,
        price=data.price,
        order_id=data.order_id,
        transfer_id=data.transfer_id,
        order_type=data.order_type,
    )


@router.get(
    "",
    response_model=TransactionList,
    response_model_exclude_none=True,
    summary="Get transaction history",
    description="Activity from POST /transactions for this account, newest first.",
)
async def get_transactions(
    account_id: str = Query(..., description="Account ID to query"),
    limit: int = Query(
        100, ge=1, le=1000, description="Maximum number of transactions"
    ),
    token: str = Depends(_oauth2_scheme),
    svc: AuthService = Depends(get_auth_service),
) -> TransactionList:
    user = svc.get_current_user(token)
    acc_data = read_row(TABLE_ACCOUNTS, create_row_key("account", account_id))
    if acc_data is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Account not found"
        )
    if decode_string(acc_data.get("user_id", b"")) != user.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Not your account"
        )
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
