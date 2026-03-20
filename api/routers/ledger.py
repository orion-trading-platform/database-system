"""Account ledger: summary, activity list, and activity detail endpoints."""

from __future__ import annotations

import hashlib
import math
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Query, status

from database.bigtable import (
    TABLE_LEDGER,
    decode_float,
    decode_string,
    parse_row_key,
    prefix_scan,
    read_row,
)
from models.schemas import ActivityDetail, ActivityItem, ActivityPage, LedgerSummary

router = APIRouter(prefix="/api/ledger", tags=["Ledger"])

# Bigtable column qualifiers (cf_data); same names as the Go ledger package.
COL_PK = "pk"
COL_TS = "ts_iso"
COL_LEDGER_TYPE = "ledger_type"
COL_SUBTYPE = "subtype"
COL_SYMBOL = "symbol"
COL_QUANTITY = "quantity"
COL_PRICE = "price"
COL_AMOUNT = "amount"
COL_FEE = "fee"
COL_STATUS = "status"
COL_NOTES = "notes"
COL_ORDER_ID = "order_id"
COL_TRANSFER_ID = "transfer_id"
COL_FILLED_QTY = "filled_qty"
COL_AVG_FILL = "avg_fill_price"
COL_ORDER_TYPE = "order_type"
COL_FAILURE = "failure_reason"
COL_NET_PL = "net_pl"
COL_REALIZED = "realized_pl"
COL_UNREALIZED = "unrealized_pl"
COL_CASH = "cash_balance"
COL_ACCT_VAL = "account_value"
COL_BUYING = "buying_power"

MAX_ACTIVITY_SCAN_ROWS = 50_000


def _salt_prefix(account_id: str) -> str:
    return hashlib.sha256(account_id.encode("utf-8")).hexdigest()[:4]


def _summary_key(account_id: str, start_date: str, end_date: str) -> bytes:
    return f"S#{_salt_prefix(account_id)}#{account_id}#{start_date}#{end_date}".encode(
        "utf-8"
    )


def _activity_prefix(account_id: str) -> bytes:
    return f"L#{_salt_prefix(account_id)}#{account_id}#".encode("utf-8")


def _activity_row_key(account_id: str, rev_ts: int, activity_id: str) -> bytes:
    return (
        f"L#{_salt_prefix(account_id)}#{account_id}#{rev_ts:020d}#{activity_id}".encode(
            "utf-8"
        )
    )


def _index_key(activity_id: str) -> bytes:
    return f"I#{activity_id}".encode("utf-8")


def _parse_date_range(
    start_date: str, end_date: str
) -> tuple[datetime, datetime, str, str]:
    try:
        s = datetime.strptime(start_date, "%Y-%m-%d").date()
        e = datetime.strptime(end_date, "%Y-%m-%d").date()
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="startDate and endDate must be YYYY-MM-DD",
        ) from exc
    if e < s:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="endDate must be on or after startDate",
        )
    start_utc = datetime(s.year, s.month, s.day, 0, 0, 0, tzinfo=UTC)
    end_utc = datetime(e.year, e.month, e.day, 23, 59, 59, 999999, tzinfo=UTC)
    return start_utc, end_utc, s.isoformat(), e.isoformat()


def _opt_str(data: dict[str, bytes], key: str) -> str | None:
    b = data.get(key)
    if not b:
        return None
    s = decode_string(b)
    return s or None


def _opt_float(data: dict[str, bytes], key: str) -> float | None:
    b = data.get(key)
    if not b or len(b) < 8:
        return None
    return decode_float(b)


def _decode_summary(data: dict[str, bytes]) -> LedgerSummary:
    return LedgerSummary(
        net_pl=decode_float(data.get(COL_NET_PL, b"\x00" * 8)),
        realized_pl=decode_float(data.get(COL_REALIZED, b"\x00" * 8)),
        unrealized_pl=decode_float(data.get(COL_UNREALIZED, b"\x00" * 8)),
        cash_balance=decode_float(data.get(COL_CASH, b"\x00" * 8)),
        account_value=decode_float(data.get(COL_ACCT_VAL, b"\x00" * 8)),
        buying_power=decode_float(data.get(COL_BUYING, b"\x00" * 8)),
    )


def _decode_activity_detail(activity_id: str, data: dict[str, bytes]) -> ActivityDetail:
    ts = decode_string(data.get(COL_TS, b""))
    return ActivityDetail(
        id=activity_id,
        timestamp=ts,
        type=decode_string(data.get(COL_LEDGER_TYPE, b"")),
        subtype=_opt_str(data, COL_SUBTYPE),
        symbol=_opt_str(data, COL_SYMBOL),
        quantity=_opt_float(data, COL_QUANTITY),
        price=_opt_float(data, COL_PRICE),
        amount=_opt_float(data, COL_AMOUNT),
        fee=decode_float(data.get(COL_FEE, b"\x00" * 8)),
        status=decode_string(data.get(COL_STATUS, b"")),
        notes=_opt_str(data, COL_NOTES),
        order_id=_opt_str(data, COL_ORDER_ID),
        transfer_id=_opt_str(data, COL_TRANSFER_ID),
        filled_quantity=_opt_float(data, COL_FILLED_QTY),
        avg_fill_price=_opt_float(data, COL_AVG_FILL),
        order_type=_opt_str(data, COL_ORDER_TYPE),
        failure_reason=_opt_str(data, COL_FAILURE),
    )


def _in_window(ts_str: str, start: datetime, end: datetime) -> bool:
    try:
        t = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=UTC)
        t = t.astimezone(UTC)
    except ValueError:
        return False
    return start <= t <= end


@router.get(
    "/summary",
    response_model=LedgerSummary,
    response_model_by_alias=True,
    summary="Ledger summary",
    description="Precomputed P&L and balances for the account and date range; zeros if no data.",
)
async def get_ledger_summary(
    account_id: str = Query(..., description="Account identifier."),
    start_date: str = Query(..., alias="startDate"),
    end_date: str = Query(..., alias="endDate"),
) -> LedgerSummary:
    _, _, ns, ne = _parse_date_range(start_date, end_date)
    row = read_row(TABLE_LEDGER, _summary_key(account_id, ns, ne))
    if row is None:
        return LedgerSummary(
            net_pl=0.0,
            realized_pl=0.0,
            unrealized_pl=0.0,
            cash_balance=0.0,
            account_value=0.0,
            buying_power=0.0,
        )
    return _decode_summary(row)


@router.get(
    "/activity",
    response_model=ActivityPage,
    response_model_by_alias=True,
    summary="List ledger activity",
    description="Activity for the account, filtered by date range and optional facets, then sorted and paged.",
)
async def list_ledger_activity(
    account_id: str = Query(..., description="Account identifier."),
    start_date: str = Query(..., alias="startDate"),
    end_date: str = Query(..., alias="endDate"),
    activity_type: str | None = Query(None, alias="type"),
    activity_status: str | None = Query(None, alias="status"),
    symbol: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100, alias="pageSize"),
    sort: str | None = Query(None, description="timestamp_desc (default) or timestamp_asc."),
) -> ActivityPage:
    start_utc, end_utc, _, _ = _parse_date_range(start_date, end_date)
    if sort is not None and sort not in ("timestamp_asc", "timestamp_desc"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="sort must be timestamp_asc or timestamp_desc",
        )
    effective_sort = sort or "timestamp_desc"

    rows = prefix_scan(
        TABLE_LEDGER,
        _activity_prefix(account_id),
        limit=MAX_ACTIVITY_SCAN_ROWS,
    )
    details: list[ActivityDetail] = []
    for row_key, data in rows:
        parts = parse_row_key(row_key)
        if len(parts) != 5 or parts[0] != "L":
            continue
        aid = parts[4]
        d = _decode_activity_detail(aid, data)
        if not _in_window(d.timestamp, start_utc, end_utc):
            continue
        if activity_type and d.type.casefold() != activity_type.casefold():
            continue
        if activity_status and d.status.casefold() != activity_status.casefold():
            continue
        if symbol:
            if d.symbol is None or d.symbol.casefold() != symbol.casefold():
                continue
        details.append(d)

    def _sort_ts(s: str) -> datetime:
        try:
            t = datetime.fromisoformat(s.replace("Z", "+00:00"))
            if t.tzinfo is None:
                t = t.replace(tzinfo=UTC)
            return t.astimezone(UTC)
        except ValueError:
            return datetime.min.replace(tzinfo=UTC)

    reverse = effective_sort == "timestamp_desc"
    details.sort(key=lambda x: _sort_ts(x.timestamp), reverse=reverse)

    total = len(details)
    total_pages = math.ceil(total / page_size) if page_size > 0 else 0
    start_idx = (page - 1) * page_size
    end_idx = start_idx + page_size
    slice_ = details[start_idx:end_idx]
    items = [
        ActivityItem.model_validate(
            d.model_dump(
                exclude={
                    "filled_quantity",
                    "avg_fill_price",
                    "order_type",
                    "failure_reason",
                }
            )
        )
        for d in slice_
    ]

    return ActivityPage(
        items=items,
        page=page,
        page_size=page_size,
        total_items=total,
        total_pages=total_pages,
    )


@router.get(
    "/activity/{id}",
    response_model=ActivityDetail,
    response_model_by_alias=True,
    summary="Get ledger activity by id",
    description="Full activity record including execution details.",
)
async def get_ledger_activity_by_id(id: str) -> ActivityDetail:  # noqa: A002
    idx = read_row(TABLE_LEDGER, _index_key(id))
    if idx is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="activity not found"
        )
    pk = decode_string(idx.get(COL_PK, b""))
    if not pk:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="activity not found"
        )
    pk_bytes = pk.encode("utf-8")
    data = read_row(TABLE_LEDGER, pk_bytes)
    if data is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="activity not found"
        )
    parts = parse_row_key(pk_bytes)
    aid = parts[4] if len(parts) == 5 and parts[0] == "L" else id
    return _decode_activity_detail(aid, data)
