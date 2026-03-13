"""Accounts API endpoints (Bigtable)."""

from decimal import Decimal

from fastapi import APIRouter, HTTPException, status

from database.bigtable import (
    TABLE_ACCOUNTS,
    create_row_key,
    decode_float,
    decode_int,
    decode_string,
    read_row,
    write_row,
)
from models.schemas import BalanceRead, BalanceUpdate

router = APIRouter(prefix="/accounts", tags=["Accounts"])


def _data_to_balance(account_id: int, data: dict) -> BalanceRead:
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
async def get_balance(account_id: int) -> BalanceRead:
    """Get account balance."""
    account_key = create_row_key("account", account_id)
    data = read_row(TABLE_ACCOUNTS, account_key)

    if not data:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Account not found",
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
async def update_balance(account_id: int, update: BalanceUpdate) -> BalanceRead:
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
            "user_id": decode_int(data.get("user_id", b"\x00" * 8)),
        },
    )

    return BalanceRead(
        account_id=account_id,
        balance=Decimal(str(new_balance)),
        currency=currency,
        version=new_version,
    )
