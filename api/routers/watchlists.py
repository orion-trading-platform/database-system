"""Watchlists API endpoints."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from api.database.cloudsql import get_db
from api.models.schemas import WatchlistAdd, WatchlistItem, WatchlistRead
from api.models.sql_models import Ticker, User, Watchlist

router = APIRouter(prefix="/watchlists", tags=["Watchlists"])


@router.get(
    "/{u_id}",
    response_model=WatchlistRead,
    summary="Get user's watchlist",
    description="Retrieve all tickers in a user's watchlist.",
)
async def get_watchlist(u_id: int, db: Session = Depends(get_db)) -> WatchlistRead:
    """Get a user's watchlist."""
    # Verify user exists
    user = db.query(User).filter(User.user_id == u_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    # Get watchlist items
    items = db.query(Watchlist).filter(Watchlist.u_id == u_id).all()

    return WatchlistRead(
        u_id=u_id,
        items=[WatchlistItem(id=item.id, ticker=item.ticker) for item in items],
    )


@router.post(
    "/{u_id}",
    response_model=WatchlistItem,
    status_code=status.HTTP_201_CREATED,
    summary="Add ticker to watchlist",
    description="Add a stock ticker to a user's watchlist.",
)
async def add_to_watchlist(
    u_id: int,
    data: WatchlistAdd,
    db: Session = Depends(get_db),
) -> WatchlistItem:
    """Add a ticker to user's watchlist."""
    # Verify user exists
    user = db.query(User).filter(User.user_id == u_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    # Verify ticker exists
    ticker = db.query(Ticker).filter(Ticker.ticker_symbol == data.ticker).first()
    if not ticker:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ticker not found",
        )

    # Check if already in watchlist
    existing = (
        db.query(Watchlist)
        .filter(Watchlist.u_id == u_id, Watchlist.ticker == data.ticker)
        .first()
    )
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ticker already in watchlist",
        )

    # Add to watchlist
    watchlist_item = Watchlist(u_id=u_id, ticker=data.ticker)
    db.add(watchlist_item)
    db.commit()
    db.refresh(watchlist_item)

    return WatchlistItem(id=watchlist_item.id, ticker=watchlist_item.ticker)


@router.delete(
    "/{u_id}/{ticker}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove ticker from watchlist",
    description="Remove a stock ticker from a user's watchlist.",
)
async def remove_from_watchlist(
    u_id: int,
    ticker: str,
    db: Session = Depends(get_db),
) -> None:
    """Remove a ticker from user's watchlist."""
    item = (
        db.query(Watchlist)
        .filter(Watchlist.u_id == u_id, Watchlist.ticker == ticker)
        .first()
    )

    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Watchlist item not found",
        )

    db.delete(item)
    db.commit()
