"""Holdings API endpoints (Bigtable)."""

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer

from database.bigtable import (
    TABLE_ACCOUNTS,
    TABLE_HOLDINGS,
    create_row_key,
    decode_float,
    decode_string,
    parse_row_key,
    prefix_scan,
    read_row,
    write_row,
)
from dependencies import require_auth_or_service_key
from models.schemas import HoldingRead, HoldingUpdate, PortfolioRead
from services.auth_factory import get_auth_service
from services.auth_service import AuthService

_oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/token")

router = APIRouter(prefix="/holdings", tags=["Holdings"])


@router.get(
    "/_active_tickers",
    summary="Distinct held tickers (service)",
    description=(
        "Returns the set of ticker symbols currently held with qty != 0 across "
        "all accounts. Used by the trading-engine market-data subscription."
    ),
)
async def list_active_tickers(
    caller_user_id: str | None = Depends(require_auth_or_service_key),
) -> dict:
    if caller_user_id is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Service-only endpoint",
        )
    # Account ids are zero-padded to 20 digits in create_row_key, so every
    # holdings row key starts with "0". A wider scan would need an empty-prefix
    # variant of prefix_scan, which _validate_row_key currently rejects.
    rows = prefix_scan(TABLE_HOLDINGS, b"0", limit=10000)
    tickers: set[str] = set()
    for row_key, data in rows:
        parts = parse_row_key(row_key)
        if len(parts) < 2:
            continue
        if decode_float(data.get("qty", b"\x00" * 8)) == 0:
            continue
        tickers.add(parts[-1].upper())
    return {"tickers": sorted(tickers)}


@router.get(
    "/{acc_id}",
    response_model=PortfolioRead,
    summary="Get portfolio holdings",
    description=(
        "Retrieve all holdings for an account using a prefix scan. "
        "Returns all stocks owned with quantities and cost basis."
    ),
)
async def get_holdings(
    acc_id: str,
    token: str = Depends(_oauth2_scheme),
    svc: AuthService = Depends(get_auth_service),
) -> PortfolioRead:
    """Get all holdings for an account."""
    user = svc.get_current_user(token)
    acc_data = read_row(TABLE_ACCOUNTS, create_row_key("account", acc_id))
    if acc_data is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Account not found"
        )
    if decode_string(acc_data.get("user_id", b"")) != user.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Not your account"
        )
    # Prefix must match create_row_key used when writing holdings (numeric IDs padded).
    prefix = create_row_key(acc_id) + b"#"

    # Scan for all holdings with this account prefix
    rows = prefix_scan(TABLE_HOLDINGS, prefix, limit=1000)

    holdings = []
    for row_key, data in rows:
        key_parts = parse_row_key(row_key)

        if len(key_parts) >= 2:
            holding = HoldingRead(
                ticker=key_parts[1],
                quantity=decode_float(data.get("qty", b"\x00" * 8)),
                cost_basis=decode_float(data.get("basis", b"\x00" * 8)),
            )
            holdings.append(holding)

    return PortfolioRead(account_id=acc_id, holdings=holdings)


@router.put(
    "/{acc_id}",
    response_model=HoldingRead,
    status_code=status.HTTP_200_OK,
    summary="Update holding",
    description=(
        "Update the quantity and cost basis for a specific holding. "
        "Used by the trading engine after order execution."
    ),
)
async def update_holding(acc_id: str, data: HoldingUpdate) -> HoldingRead:
    """Update a holding for an account."""
    # Create row key: ACC_ID#TICKER
    row_key = create_row_key(acc_id, data.ticker)

    # Write to Bigtable (upsert behavior)
    write_row(
        TABLE_HOLDINGS,
        row_key,
        {
            "qty": data.quantity,
            "basis": data.cost_basis,
        },
    )

    return HoldingRead(
        ticker=data.ticker,
        quantity=data.quantity,
        cost_basis=data.cost_basis,
    )


@router.get(
    "/{acc_id}/{ticker}",
    response_model=HoldingRead,
    summary="Get specific holding",
    description="Retrieve a specific holding by account and ticker.",
)
async def get_holding(
    acc_id: str,
    ticker: str,
    caller_user_id: str | None = Depends(require_auth_or_service_key),
) -> HoldingRead:
    """Get a specific holding."""
    if caller_user_id is not None:
        acc_data = read_row(TABLE_ACCOUNTS, create_row_key("account", acc_id))
        if acc_data is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Account not found",
            )
        if decode_string(acc_data.get("user_id", b"")) != caller_user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not your account",
            )

    row_key = create_row_key(acc_id, ticker)
    data = read_row(TABLE_HOLDINGS, row_key)

    if data is None:
        return HoldingRead(ticker=ticker, quantity=0.0, cost_basis=0.0)

    return HoldingRead(
        ticker=ticker,
        quantity=decode_float(data.get("qty", b"\x00" * 8)),
        cost_basis=decode_float(data.get("basis", b"\x00" * 8)),
    )
