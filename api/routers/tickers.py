"""Tickers API endpoints (Bigtable)."""

from fastapi import APIRouter, HTTPException, Query, status

from database.bigtable import (
    TABLE_TICKERS,
    decode_string,
    prefix_scan,
    write_row,
)
from dependencies import ServiceKeyDep
from models.schemas import TickerBulkRequest, TickerBulkResponse, TickerList, TickerRead

router = APIRouter(prefix="/tickers", tags=["Tickers"])


def _normalize_bulk_symbols(raw: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for s in raw:
        t = s.strip().upper()
        if not t or t in seen:
            continue
        seen.add(t)
        out.append(t)
    return out


def _data_to_ticker(row_key: bytes, data: dict) -> TickerRead:
    # row key format: ticker#{ticker_symbol}
    parts = row_key.decode().split("#", 1)
    ticker_symbol = parts[1] if len(parts) > 1 else ""
    sector = decode_string(data.get("sector", b"")) or None
    is_active = decode_string(data.get("is_active", b"True")) == "True"
    return TickerRead(
        ticker_symbol=ticker_symbol,
        company_name=decode_string(data.get("company_name", b"")),
        sector=sector,
        is_active=is_active,
    )


@router.post(
    "/bulk",
    response_model=TickerBulkResponse,
    summary="Bulk upsert tickers (internal)",
    description="Upsert ticker# rows for the given symbol list. Requires X-Service-Key.",
)
async def bulk_upsert_tickers(
    data: TickerBulkRequest, _: ServiceKeyDep
) -> TickerBulkResponse:
    """Create or update ticker directory rows; idempotent for the same symbol."""
    symbols = _normalize_bulk_symbols(data.symbols)
    if not symbols:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No valid symbols after normalization",
        )
    for sym in symbols:
        key = f"ticker#{sym}".encode()
        write_row(
            TABLE_TICKERS,
            key,
            {
                "company_name": sym,
                "sector": "",
                "is_active": "True",
            },
        )
    return TickerBulkResponse(upserted=len(symbols))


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
) -> TickerList:
    """List available tickers with optional filtering."""
    # Fetch all ticker rows; filtering and pagination done in memory
    rows = prefix_scan(TABLE_TICKERS, b"ticker#", limit=10000)

    tickers = []
    for row_key, data in rows:
        ticker = _data_to_ticker(row_key, data)

        if active_only and not ticker.is_active:
            continue
        if sector and ticker.sector != sector:
            continue
        if search:
            s = search.lower()
            if (
                s not in ticker.ticker_symbol.lower()
                and s not in ticker.company_name.lower()
            ):
                continue

        tickers.append(ticker)

    tickers.sort(key=lambda t: t.ticker_symbol)
    total = len(tickers)
    tickers = tickers[offset : offset + limit]

    return TickerList(tickers=tickers, total=total)
