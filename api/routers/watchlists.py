"""Watchlists API endpoints (Bigtable)."""

import time

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer

from database.bigtable import (
    TABLE_TICKERS,
    TABLE_USERS,
    TABLE_WATCHLISTS,
    create_row_key,
    decode_string,
    delete_row,
    prefix_scan,
    read_row,
    write_row,
)
from models.schemas import WatchlistAdd, WatchlistItem, WatchlistRead
from services.auth_factory import get_auth_service
from services.auth_service import AuthService

_oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/token")

router = APIRouter(prefix="/watchlists", tags=["Watchlists"])


@router.get(
    "/{u_id}",
    response_model=WatchlistRead,
    summary="Get user's watchlist",
    description="Retrieve all tickers in a user's watchlist.",
)
async def get_watchlist(
    u_id: str,
    token: str = Depends(_oauth2_scheme),
    svc: AuthService = Depends(get_auth_service),
) -> WatchlistRead:
    """Get a user's watchlist."""
    user = svc.get_current_user(token)
    if u_id != user.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Not your watchlist"
        )
    # Verify user exists
    if not read_row(TABLE_USERS, create_row_key("user", u_id)):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    prefix = create_row_key("watchlist", u_id) + b"#"
    rows = prefix_scan(TABLE_WATCHLISTS, prefix, limit=1000)

    items = []
    for row_key, data in rows:
        # row key: watchlist#{u_id:020d}#{ticker}
        parts = row_key.decode().split("#")
        ticker_symbol = parts[2] if len(parts) > 2 else ""
        item_id = decode_string(data.get("id", b""))
        items.append(WatchlistItem(id=item_id, ticker=ticker_symbol))

    return WatchlistRead(u_id=u_id, items=items)


@router.post(
    "/{u_id}",
    response_model=WatchlistItem,
    status_code=status.HTTP_201_CREATED,
    summary="Add ticker to watchlist",
    description="Add a stock ticker to a user's watchlist.",
)
async def add_to_watchlist(
    u_id: str,
    data: WatchlistAdd,
    token: str = Depends(_oauth2_scheme),
    svc: AuthService = Depends(get_auth_service),
) -> WatchlistItem:
    """Add a ticker to user's watchlist."""
    user = svc.get_current_user(token)
    if u_id != user.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Not your watchlist"
        )
    # Verify user exists
    if not read_row(TABLE_USERS, create_row_key("user", u_id)):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    # Verify ticker exists
    ticker_key = f"ticker#{data.ticker}".encode()
    if not read_row(TABLE_TICKERS, ticker_key):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ticker not found",
        )

    # Check if already in watchlist
    watchlist_key = create_row_key("watchlist", u_id, data.ticker)
    if read_row(TABLE_WATCHLISTS, watchlist_key):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ticker already in watchlist",
        )

    item_id = str(int(time.time() * 1_000_000))
    write_row(TABLE_WATCHLISTS, watchlist_key, {"id": item_id})

    return WatchlistItem(id=item_id, ticker=data.ticker)


@router.delete(
    "/{u_id}/{ticker}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove ticker from watchlist",
    description="Remove a stock ticker from a user's watchlist.",
)
async def remove_from_watchlist(
    u_id: str,
    ticker: str,
    token: str = Depends(_oauth2_scheme),
    svc: AuthService = Depends(get_auth_service),
) -> None:
    """Remove a ticker from user's watchlist."""
    user = svc.get_current_user(token)
    if u_id != user.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Not your watchlist"
        )
    watchlist_key = create_row_key("watchlist", u_id, ticker)
    if not read_row(TABLE_WATCHLISTS, watchlist_key):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Watchlist item not found",
        )

    delete_row(TABLE_WATCHLISTS, watchlist_key)
