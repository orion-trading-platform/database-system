"""Accounts API endpoints (Bigtable)."""

import time
import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.security import OAuth2PasswordBearer

from database.bigtable import (
    TABLE_ACCOUNTS,
    create_row_key,
    decode_float,
    decode_int,
    decode_string,
    delete_row,
    read_row,
    write_row,
)
from dependencies import require_auth_or_service_key
from ledger_shared import write_transaction_ledger_row
from models.schemas import BalanceRead, BalanceUpdate, DepositRequest
from services.auth_factory import get_auth_service
from services.auth_service import AuthService

_oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/token")

_MAX_DEPOSIT_RETRIES = 3

router = APIRouter(prefix="/accounts", tags=["Accounts"])


def _data_to_balance(account_id: str, data: dict) -> BalanceRead:
    return BalanceRead(
        account_id=account_id,
        balance=Decimal(str(decode_float(data.get("balance", b"\x00" * 8)))),
        currency=decode_string(data.get("currency", b"USD")),
        version=decode_int(data.get("version", b"\x00" * 8)),
    )


@router.get(
    "/{account_id}/balance",
    response_model=BalanceRead,
    summary="Get account balance",
    description="Retrieve the current balance for a trading account.",
)
async def get_balance(
    account_id: str,
    caller_user_id: str | None = Depends(require_auth_or_service_key),
) -> BalanceRead:
    """Get account balance."""
    account_key = create_row_key("account", account_id)
    data = read_row(TABLE_ACCOUNTS, account_key)

    if not data:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Account not found",
        )

    if caller_user_id is not None:
        if decode_string(data.get("user_id", b"")) != caller_user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not your account",
            )

    return _data_to_balance(account_id, data)


@router.patch(
    "/{account_id}/balance",
    response_model=BalanceRead,
    summary="Update account balance",
    description=(
        "Update the account balance with optimistic locking. "
        "Provide the current version to prevent concurrent modification conflicts."
    ),
)
async def update_balance(account_id: str, update: BalanceUpdate) -> BalanceRead:
    """Update account balance with optimistic locking."""
    account_key = create_row_key("account", account_id)
    data = read_row(TABLE_ACCOUNTS, account_key)

    if not data:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Account not found",
        )

    current_version = decode_int(data.get("version", b"\x00" * 8))
    if current_version != update.version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Version conflict. The account has been modified by another transaction.",
        )

    current_balance = decode_float(data.get("balance", b"\x00" * 8))
    new_balance = current_balance + float(update.amount)

    if new_balance < 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Insufficient funds",
        )

    new_version = current_version + 1
    currency = decode_string(data.get("currency", b"USD"))

    write_row(
        TABLE_ACCOUNTS,
        account_key,
        {
            "balance": new_balance,
            "currency": currency,
            "version": new_version,
            "user_id": decode_string(data.get("user_id", b"")),
        },
    )

    return BalanceRead(
        account_id=account_id,
        balance=Decimal(str(new_balance)),
        currency=currency,
        version=new_version,
    )


@router.post(
    "/{account_id}/deposit",
    response_model=BalanceRead,
    summary="Deposit funds",
    description=(
        "Add funds to an account. Optimistic locking is handled internally with retries, "
        "so no version field is required. The deposit is recorded in the ledger."
    ),
)
async def deposit(account_id: str, req: DepositRequest) -> BalanceRead:
    account_key = create_row_key("account", account_id)

    for attempt in range(_MAX_DEPOSIT_RETRIES):
        data = read_row(TABLE_ACCOUNTS, account_key)
        if not data:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Account not found",
            )

        current_version = decode_int(data.get("version", b"\x00" * 8))
        current_balance = decode_float(data.get("balance", b"\x00" * 8))
        currency = decode_string(data.get("currency", b"USD"))
        new_balance = current_balance + float(req.amount)
        new_version = current_version + 1

        write_row(
            TABLE_ACCOUNTS,
            account_key,
            {
                "balance": new_balance,
                "currency": currency,
                "version": new_version,
                "user_id": decode_string(data.get("user_id", b"")),
            },
        )

        written = read_row(TABLE_ACCOUNTS, account_key)
        if written and decode_int(written.get("version", b"\x00" * 8)) == new_version:
            break

        if attempt == _MAX_DEPOSIT_RETRIES - 1:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Could not complete deposit due to concurrent modification",
            )

    write_transaction_ledger_row(
        account_id,
        int(time.time() * 1_000_000),
        "DEPOSIT",
        float(req.amount),
        str(uuid.uuid4()),
    )

    return BalanceRead(
        account_id=account_id,
        balance=Decimal(str(new_balance)),
        currency=currency,
        version=new_version,
    )


@router.delete(
    "/{account_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete account",
    description="Delete a trading account. Only the account owner may delete it.",
)
async def delete_account(
    account_id: str,
    token: str = Depends(_oauth2_scheme),
    svc: AuthService = Depends(get_auth_service),
) -> Response:
    user = svc.get_current_user(token)
    account_key = create_row_key("account", account_id)
    data = read_row(TABLE_ACCOUNTS, account_key)
    if not data:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Account not found"
        )
    if decode_string(data.get("user_id", b"")) != user.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Not your account"
        )
    delete_row(TABLE_ACCOUNTS, account_key)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
