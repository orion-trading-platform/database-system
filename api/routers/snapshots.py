"""Market Snapshots API endpoints."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from api.database.cloudsql import get_db
from api.models.schemas import (
    MarketSnapshotList,
    MarketSnapshotRead,
    MarketSnapshotUpdate,
)
from api.models.sql_models import MarketSnapshot, Ticker

router = APIRouter(prefix="/snapshots", tags=["Market Snapshots"])


@router.get(
    "",
    response_model=MarketSnapshotList,
    summary="Get market snapshots",
    description=(
        "Retrieve cached market snapshots. Can be sorted by daily change percentage "
        "for 'Top Movers' leaderboards."
    ),
)
async def get_snapshots(
    sort_by_change: bool = Query(
        True, description="Sort by daily_change_pct descending"
    ),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> MarketSnapshotList:
    """Get market snapshots with optional sorting by daily change."""
    query = db.query(MarketSnapshot)

    # Get total count
    total = query.count()

    # Apply sorting
    if sort_by_change:
        query = query.order_by(MarketSnapshot.daily_change_pct.desc())
    else:
        query = query.order_by(MarketSnapshot.ticker_symbol)

    # Apply pagination
    snapshots = query.offset(offset).limit(limit).all()

    return MarketSnapshotList(
        snapshots=[MarketSnapshotRead.model_validate(s) for s in snapshots],
        total=total,
    )


@router.put(
    "",
    response_model=MarketSnapshotRead,
    summary="Update market snapshot",
    description="Update or create a cached market snapshot for a ticker.",
)
async def update_snapshot(
    data: MarketSnapshotUpdate,
    db: Session = Depends(get_db),
) -> MarketSnapshot:
    """Update or create a market snapshot."""
    # Verify ticker exists
    ticker = db.query(Ticker).filter(Ticker.ticker_symbol == data.ticker_symbol).first()
    if not ticker:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ticker not found",
        )

    # Get existing snapshot or create new
    snapshot = (
        db.query(MarketSnapshot)
        .filter(MarketSnapshot.ticker_symbol == data.ticker_symbol)
        .first()
    )

    if snapshot:
        # Update existing
        snapshot.price = data.price
        snapshot.daily_change_pct = data.daily_change_pct
        snapshot.last_updated = datetime.utcnow()
    else:
        # Create new
        snapshot = MarketSnapshot(
            ticker_symbol=data.ticker_symbol,
            price=data.price,
            daily_change_pct=data.daily_change_pct,
            last_updated=datetime.utcnow(),
        )
        db.add(snapshot)

    db.commit()
    db.refresh(snapshot)

    return snapshot
