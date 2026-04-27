"""Market Snapshots API endpoints (Bigtable)."""

import time
from datetime import UTC, datetime
from decimal import Decimal

from fastapi import APIRouter, HTTPException, Query, status

from database.bigtable import (
    TABLE_SNAPSHOTS,
    TABLE_TICKERS,
    decode_float,
    prefix_scan,
    read_row,
    write_row,
)
from models.schemas import (
    MarketSnapshotBulkResponse,
    MarketSnapshotBulkUpdate,
    MarketSnapshotList,
    MarketSnapshotRead,
    MarketSnapshotUpdate,
)

router = APIRouter(prefix="/snapshots", tags=["Market Snapshots"])


def _data_to_snapshot(row_key: bytes, data: dict) -> MarketSnapshotRead:
    # row key format: snapshot#{ticker_symbol}
    parts = row_key.decode().split("#", 1)
    ticker_symbol = parts[1] if len(parts) > 1 else ""

    last_updated_us = decode_float(data.get("last_updated", b"\x00" * 8))
    last_updated = (
        datetime.fromtimestamp(last_updated_us / 1_000_000, tz=UTC)
        if last_updated_us
        else None
    )

    daily_change_raw = decode_float(data.get("daily_change_pct", b"\x00" * 8))
    daily_change_pct = (
        Decimal(str(daily_change_raw)) if data.get("daily_change_pct") else None
    )

    return MarketSnapshotRead(
        ticker_symbol=ticker_symbol,
        price=Decimal(str(decode_float(data.get("price", b"\x00" * 8)))),
        daily_change_pct=daily_change_pct,
        last_updated=last_updated,
    )

def _normalize_symbol(symbol: str) -> str:
    return symbol.strip().upper()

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
) -> MarketSnapshotList:
    """Get market snapshots with optional sorting by daily change."""
    rows = prefix_scan(TABLE_SNAPSHOTS, b"snapshot#", limit=10000)
    snapshots = [_data_to_snapshot(rk, d) for rk, d in rows]

    if sort_by_change:
        snapshots.sort(
            key=lambda s: (
                float(s.daily_change_pct) if s.daily_change_pct is not None else 0.0
            ),
            reverse=True,
        )
    else:
        snapshots.sort(key=lambda s: s.ticker_symbol)

    total = len(snapshots)
    snapshots = snapshots[offset : offset + limit]

    return MarketSnapshotList(snapshots=snapshots, total=total)


@router.put(
    "",
    response_model=MarketSnapshotRead,
    summary="Update market snapshot",
    description="Update or create a cached market snapshot for a ticker.",
)
async def update_snapshot(data: MarketSnapshotUpdate) -> MarketSnapshotRead:
    """Update or create a market snapshot."""
    # Verify ticker exists
    ticker_key = f"ticker#{data.ticker_symbol}".encode()
    if not read_row(TABLE_TICKERS, ticker_key):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ticker not found",
        )

    now_us = time.time() * 1_000_000
    snapshot_key = f"snapshot#{data.ticker_symbol}".encode()
    write_row(
        TABLE_SNAPSHOTS,
        snapshot_key,
        {
            "price": float(data.price),
            "daily_change_pct": float(data.daily_change_pct)
            if data.daily_change_pct is not None
            else 0.0,
            "last_updated": now_us,
        },
    )

    return MarketSnapshotRead(
        ticker_symbol=data.ticker_symbol,
        price=data.price,
        daily_change_pct=data.daily_change_pct,
        last_updated=datetime.fromtimestamp(now_us / 1_000_000, tz=UTC),
    )

@router.put(
    "/bulk",
    response_model=MarketSnapshotBulkResponse,
    summary="Bulk update market snapshots",
    description=(
        "Bulk update cached market snapshots. This is equivalent to multiple "
        "PUT /snapshots calls and requires tickers to already exist."
    ),
)
async def update_snapshots_bulk(
    data: MarketSnapshotBulkUpdate,
) -> MarketSnapshotBulkResponse:
    """Bulk update market snapshots for existing tickers only."""
    if not data.snapshots:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No snapshots provided",
        )

    # Last write wins for duplicate symbols in the same request.
    snapshots_by_symbol: dict[str, MarketSnapshotUpdate] = {}
    for snapshot in data.snapshots:
        symbol = _normalize_symbol(snapshot.ticker_symbol)
        if not symbol:
            continue

        snapshot.ticker_symbol = symbol
        snapshots_by_symbol[symbol] = snapshot

    if not snapshots_by_symbol:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No valid snapshots provided",
        )

    # Match single PUT /snapshots semantics: ticker must already exist.
    missing_symbols: list[str] = []
    for symbol in snapshots_by_symbol:
        ticker_key = f"ticker#{symbol}".encode()
        if not read_row(TABLE_TICKERS, ticker_key):
            missing_symbols.append(symbol)

    if missing_symbols:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Ticker not found: {', '.join(missing_symbols)}",
        )

    now_us = time.time() * 1_000_000

    for symbol, snapshot in snapshots_by_symbol.items():
        snapshot_key = f"snapshot#{symbol}".encode()
        write_row(
            TABLE_SNAPSHOTS,
            snapshot_key,
            {
                "price": float(snapshot.price),
                "daily_change_pct": float(snapshot.daily_change_pct)
                if snapshot.daily_change_pct is not None
                else 0.0,
                "last_updated": now_us,
            },
        )

    return MarketSnapshotBulkResponse(
        upserted=len(snapshots_by_symbol),
        total_received=len(data.snapshots),
    )
