"""Market Data API endpoints (Bigtable)."""

import time

from fastapi import APIRouter, Query, status

from api.database.bigtable import (
    COLUMN_FAMILY,
    TABLE_MARKET_DATA,
    create_row_key,
    decode_float,
    decode_int,
    decode_string,
    parse_row_key,
    prefix_scan,
    reverse_timestamp,
    write_row,
)
from api.models.schemas import MarketHistoryRead, MarketTickCreate, MarketTickRead

router = APIRouter(prefix="/market-data", tags=["Market Data"])


@router.post(
    "/ticks",
    response_model=MarketTickRead,
    status_code=status.HTTP_201_CREATED,
    summary="Ingest market tick",
    description=(
        "Ingest a real-time market data tick. "
        "Data is stored with TICKER#REVERSE_TS row key pattern for efficient time-series queries."
    ),
)
async def create_tick(data: MarketTickCreate) -> MarketTickRead:
    """Ingest a market data tick."""
    timestamp = int(time.time() * 1000000)  # Microseconds
    rev_ts = reverse_timestamp(timestamp)

    # Create row key: TICKER#REVERSE_TS
    row_key = create_row_key(data.ticker, rev_ts)

    # Write to Bigtable
    write_row(
        TABLE_MARKET_DATA,
        row_key,
        {
            "p": data.price,
            "v": data.volume,
            "s": data.source,
        },
    )

    return MarketTickRead(
        ticker=data.ticker,
        timestamp=timestamp,
        price=data.price,
        volume=data.volume,
        source=data.source,
    )


@router.get(
    "/history",
    response_model=MarketHistoryRead,
    summary="Get market history",
    description=(
        "Retrieve historical market data for a ticker. "
        "Data is returned in reverse chronological order (newest first)."
    ),
)
async def get_history(
    ticker: str = Query(..., max_length=10, description="Stock ticker symbol"),
    limit: int = Query(
        100, ge=1, le=1000, description="Maximum number of ticks to return"
    ),
) -> MarketHistoryRead:
    """Get historical market data for a ticker."""
    # Create prefix for the ticker
    prefix = f"{ticker}#".encode("utf-8")

    # Scan for rows with this prefix
    rows = prefix_scan(TABLE_MARKET_DATA, prefix, limit=limit)

    ticks = []
    for row_key, data in rows:
        key_parts = parse_row_key(row_key)
        rev_ts = int(key_parts[1])
        timestamp = reverse_timestamp(rev_ts)

        tick = MarketTickRead(
            ticker=key_parts[0],
            timestamp=timestamp,
            price=decode_float(data.get("p", b"\x00" * 8)),
            volume=decode_int(data.get("v", b"\x00" * 8)),
            source=decode_string(data.get("s", b"")),
        )
        ticks.append(tick)

    return MarketHistoryRead(ticker=ticker, ticks=ticks)
