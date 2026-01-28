"""Tickers API endpoints."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from api.database.cloudsql import get_db
from api.models.schemas import TickerList, TickerRead
from api.models.sql_models import Ticker

router = APIRouter(prefix="/tickers", tags=["Tickers"])


@router.get(
    "",
    response_model=TickerList,
    summary="List tickers",
    description=(
        "List all available stock tickers. Supports filtering by sector, "
        "active status, and search by symbol or company name."
    ),
)
async def list_tickers(
    search: str | None = Query(None, description="Search by symbol or company name"),
    sector: str | None = Query(None, description="Filter by sector"),
    active_only: bool = Query(True, description="Only return active tickers"),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> TickerList:
    """List available tickers with optional filtering."""
    query = db.query(Ticker)

    # Apply filters
    if active_only:
        query = query.filter(Ticker.is_active == True)

    if sector:
        query = query.filter(Ticker.sector == sector)

    if search:
        search_pattern = f"%{search}%"
        query = query.filter(
            (Ticker.ticker_symbol.ilike(search_pattern))
            | (Ticker.company_name.ilike(search_pattern))
        )

    # Get total count
    total = query.count()

    # Apply pagination
    tickers = query.order_by(Ticker.ticker_symbol).offset(offset).limit(limit).all()

    return TickerList(
        tickers=[TickerRead.model_validate(t) for t in tickers],
        total=total,
    )
