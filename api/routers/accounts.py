"""Accounts API endpoints."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from api.database.cloudsql import get_db
from api.models.schemas import BalanceRead, BalanceUpdate
from api.models.sql_models import Account

router = APIRouter(prefix="/accounts", tags=["Accounts"])


@router.get(
    "/{account_id}/balance",
    response_model=BalanceRead,
    summary="Get account balance",
    description="Retrieve the current balance for a trading account.",
)
async def get_balance(account_id: int, db: Session = Depends(get_db)) -> Account:
    """Get account balance."""
    account = db.query(Account).filter(Account.account_id == account_id).first()

    if not account:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Account not found",
        )

    return account


@router.patch(
    "/{account_id}/balance",
    response_model=BalanceRead,
    summary="Update account balance",
    description=(
        "Update the account balance with optimistic locking. "
        "Provide the current version to prevent concurrent modification conflicts."
    ),
)
async def update_balance(
    account_id: int,
    update: BalanceUpdate,
    db: Session = Depends(get_db),
) -> Account:
    """Update account balance with optimistic locking."""
    account = db.query(Account).filter(Account.account_id == account_id).first()

    if not account:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Account not found",
        )

    # Check version for optimistic locking
    if account.version != update.version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Version conflict. The account has been modified by another transaction.",
        )

    # Update balance and increment version
    account.balance += update.amount
    account.version += 1

    # Check for negative balance
    if account.balance < 0:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Insufficient funds",
        )

    db.commit()
    db.refresh(account)

    return account
