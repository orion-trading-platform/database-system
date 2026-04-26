"""Account ledger: summary, activity list, and activity detail endpoints."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.security import OAuth2PasswordBearer

from database.bigtable import (
    TABLE_ACCOUNTS,
    TABLE_HOLDINGS,
    TABLE_LEDGER,
    TABLE_SNAPSHOTS,
    create_row_key,
    decode_float,
    decode_string,
    parse_row_key,
    prefix_scan,
    read_row,
)
from services.auth_factory import get_auth_service
from services.auth_service import AuthService
from ledger_shared import (
    COL_ACCT_VAL,
    COL_AMOUNT,
    COL_AVG_FILL,
    COL_BUYING,
    COL_CASH,
    COL_FAILURE,
    COL_FEE,
    COL_FILLED_QTY,
    COL_LEDGER_TYPE,
    COL_NET_PL,
    COL_NOTES,
    COL_ORDER_ID,
    COL_ORDER_TYPE,
    COL_PK,
    COL_PRICE,
    COL_QUANTITY,
    COL_REALIZED,
    COL_STATUS,
    COL_SUBTYPE,
    COL_SYMBOL,
    COL_TRANSFER_ID,
    COL_TS,
    COL_UNREALIZED,
    MAX_ACTIVITY_SCAN_ROWS,
    activity_prefix as _activity_prefix,
    index_key as _index_key,
    summary_key as _summary_key,
    salt_prefix,
)
from models.schemas import (
    ActivityDetail,
    ActivityItem,
    ActivityPage,
    LedgerHistory,
    LedgerHistoryEntry,
    LedgerSummary,
)

_oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/token")

router = APIRouter(prefix="/api/ledger", tags=["Ledger"])


def _parse_date_range(
    start_date: str, end_date: str
) -> tuple[datetime, datetime, str, str]:
    # Accept either YYYY-MM-DD (treated as UTC day boundary — original behavior)
    # or a full ISO-8601 datetime with timezone. The frontend sends ISO-8601 so
    # the filter window matches the user's local day, avoiding the case where
    # e.g. 2026-04-06T02:00Z (which renders as April 5 in UTC-5) leaks into a
    # "April 6–8" filter.
    def _parse_bound(val: str, is_end: bool) -> tuple[datetime, str]:
        try:
            d = datetime.strptime(val, "%Y-%m-%d").date()
        except ValueError:
            pass
        else:
            if is_end:
                dt = datetime(d.year, d.month, d.day, 23, 59, 59, 999999, tzinfo=UTC)
            else:
                dt = datetime(d.year, d.month, d.day, 0, 0, 0, tzinfo=UTC)
            return dt, d.isoformat()
        try:
            t = datetime.fromisoformat(val.replace("Z", "+00:00"))
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="startDate and endDate must be YYYY-MM-DD or ISO-8601",
            ) from exc
        if t.tzinfo is None:
            t = t.replace(tzinfo=UTC)
        t = t.astimezone(UTC)
        return t, t.date().isoformat()

    start_utc, ns = _parse_bound(start_date, is_end=False)
    end_utc, ne = _parse_bound(end_date, is_end=True)
    if end_utc < start_utc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="endDate must be on or after startDate",
        )
    return start_utc, end_utc, ns, ne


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


def _summary_has_materialized_metrics(data: dict[str, bytes]) -> bool:
    """True if the row contains at least one encoded float metric (matches api-go ledger)."""
    if not data:
        return False
    for col in (
        COL_NET_PL,
        COL_REALIZED,
        COL_UNREALIZED,
        COL_CASH,
        COL_ACCT_VAL,
        COL_BUYING,
    ):
        b = data.get(col)
        if b and len(b) >= 8:
            return True
    return False


def _terminal_trade_status_for_pl(status: str) -> bool:
    s = (status or "").strip().upper()
    return s in ("COMPLETED", "FILLED")


def _realized_pl_fifo_from_ledger_rows(
    ledger_rows: list[tuple[bytes, dict[str, bytes]]],
) -> float:
    """Cumulative realized P&L (FIFO) from TRADE lines — api-go RealizedPlFromActivityRows parity."""
    events: list[tuple[datetime, bytes, dict[str, bytes], str]] = []
    for row_key, data in ledger_rows:
        parts = parse_row_key(row_key)
        # Row keys under activity_prefix are for this account; do not require parts[2]
        # to match a short vs padded id (same as api-go scan).
        if len(parts) != 5 or parts[0] != "L":
            continue
        if decode_string(data.get(COL_LEDGER_TYPE, b"")) != "TRADE":
            continue
        st = decode_string(data.get(COL_STATUS, b""))
        if not _terminal_trade_status_for_pl(st):
            continue
        sym = _opt_str(data, COL_SYMBOL)
        if not sym:
            continue
        ts_raw = decode_string(data.get(COL_TS, b""))
        try:
            t = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
        except ValueError:
            continue
        if t.tzinfo is None:
            t = t.replace(tzinfo=UTC)
        t = t.astimezone(UTC)
        act_id = parts[4]
        events.append((t, row_key, data, act_id))
    events.sort(key=lambda e: (e[0], e[1].decode("utf-8", errors="replace")))

    def fill_qty(d: dict[str, bytes]) -> float:
        fq = _opt_float(d, COL_FILLED_QTY)
        if fq is not None and fq > 0:
            return fq
        q = _opt_float(d, COL_QUANTITY)
        return q if q is not None and q > 0 else 0.0

    def sell_price(d: dict[str, bytes], amount: float, qty: float) -> float:
        ap = _opt_float(d, COL_AVG_FILL)
        if ap is not None and ap > 0:
            return ap
        p = _opt_float(d, COL_PRICE)
        if p is not None and p > 0:
            return p
        return (amount / qty) if qty > 0 else 0.0

    def take_fifo(
        lot_queue: list[tuple[float, float]], need: float, sell_px: float
    ) -> float:
        r = 0.0
        rem = need
        while rem > 1e-9 and lot_queue:
            lq, uc = lot_queue[0]
            m = lq if lq < rem else rem
            r += m * (sell_px - uc)
            nl = lq - m
            rem -= m
            if nl < 1e-9:
                lot_queue.pop(0)
            else:
                lot_queue[0] = (nl, uc)
        return r

    lots: dict[str, list[tuple[float, float]]] = {}
    realized = 0.0
    for _t, _rk, data, _aid in events:
        sym_u = str(sym).upper() if (sym := _opt_str(data, COL_SYMBOL)) else ""
        if not sym_u:
            continue
        amt = _opt_float(data, COL_AMOUNT)
        if amt is None:
            continue
        d = data
        if amt < 0:
            cost = -amt
            q = fill_qty(d)
            if q <= 0:
                continue
            uc = cost / q
            lots.setdefault(sym_u, []).append((q, uc))
        elif amt > 0:
            q = fill_qty(d)
            if q <= 0:
                continue
            spx = sell_price(d, amt, q)
            if spx <= 0:
                continue
            qlist = lots.setdefault(sym_u, [])
            realized += take_fifo(qlist, q, spx)
    return realized


def _compute_live_ledger_summary(
    account_id: str, acc_data: dict[str, bytes]
) -> LedgerSummary:
    """Point-in-time cash, positions, and unrealized P&L (api-go computeLiveSummary parity)."""
    cash = decode_float(acc_data.get("balance", b"\x00" * 8))
    l_prefix = _activity_prefix(account_id)
    l_rows = prefix_scan(TABLE_LEDGER, l_prefix, limit=MAX_ACTIVITY_SCAN_ROWS)
    realized = _realized_pl_fifo_from_ledger_rows(l_rows)
    market_value = 0.0
    unrealized = 0.0
    prefix = create_row_key(account_id) + b"#"
    rows = prefix_scan(TABLE_HOLDINGS, prefix, limit=1000)
    for row_key, data in rows:
        parts = parse_row_key(row_key)
        if len(parts) < 2:
            continue
        symbol = parts[-1]
        qty = decode_float(data.get("qty", b"\x00" * 8))
        if qty == 0:
            continue
        basis = decode_float(data.get("basis", b"\x00" * 8))
        snap = read_row(TABLE_SNAPSHOTS, f"snapshot#{symbol}".encode())
        if snap is None:
            continue
        price = decode_float(snap.get("price", b"\x00" * 8))
        market_value += qty * price
        unrealized += (price - basis) * qty
    net = realized + unrealized
    return LedgerSummary(
        net_pl=net,
        realized_pl=realized,
        unrealized_pl=unrealized,
        cash_balance=cash,
        account_value=cash + market_value,
        buying_power=cash,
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
    description=(
        "P&L and balances for the date range: uses a materialized ledger row when present, "
        "otherwise a live snapshot from account balance, holdings, and market prices; "
        "realized P&L is derived from TRADE lines (FIFO, COMPLETED/FILLED), and netPL is "
        "realized + unrealized (api-go parity)."
    ),
)
async def get_ledger_summary(
    account_id: str = Query(..., description="Account identifier."),
    start_date: str = Query(..., alias="startDate"),
    end_date: str = Query(..., alias="endDate"),
    token: str = Depends(_oauth2_scheme),
    svc: AuthService = Depends(get_auth_service),
) -> LedgerSummary:
    user = svc.get_current_user(token)
    acc_data = read_row(TABLE_ACCOUNTS, create_row_key("account", account_id))
    if acc_data is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Account not found"
        )
    if decode_string(acc_data.get("user_id", b"")) != user.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Not your account"
        )
    _, _, ns, ne = _parse_date_range(start_date, end_date)
    row = read_row(TABLE_LEDGER, _summary_key(account_id, ns, ne))
    if row is not None and _summary_has_materialized_metrics(row):
        return _decode_summary(row)
    return _compute_live_ledger_summary(account_id, acc_data)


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
    sort: str | None = Query(
        None, description="timestamp_desc (default) or timestamp_asc."
    ),
    token: str = Depends(_oauth2_scheme),
    svc: AuthService = Depends(get_auth_service),
) -> ActivityPage:
    user = svc.get_current_user(token)
    acc_data = read_row(TABLE_ACCOUNTS, create_row_key("account", account_id))
    if acc_data is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Account not found"
        )
    if decode_string(acc_data.get("user_id", b"")) != user.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Not your account"
        )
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
async def get_ledger_activity_by_id(
    id: str,  # noqa: A002
    token: str = Depends(_oauth2_scheme),
    svc: AuthService = Depends(get_auth_service),
) -> ActivityDetail:
    user = svc.get_current_user(token)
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
    if len(parts) == 5 and parts[0] == "L":
        acc_data = read_row(TABLE_ACCOUNTS, create_row_key("account", parts[2]))
        if (
            acc_data is None
            or decode_string(acc_data.get("user_id", b"")) != user.user_id
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Not your account"
            )
    aid = parts[4] if len(parts) == 5 and parts[0] == "L" else id
    return _decode_activity_detail(aid, data)


@router.get(
    "/history",
    response_model=LedgerHistory,
    response_model_by_alias=True,
    summary="Ledger history",
    description="Chronological daily account value snapshots (startDate == endDate rows). Defaults to last 30 days.",
)
async def get_ledger_history(
    account_id: str = Query(..., description="Account identifier."),
    start_date: str | None = Query(None, alias="startDate"),
    end_date: str | None = Query(None, alias="endDate"),
    token: str = Depends(_oauth2_scheme),
    svc: AuthService = Depends(get_auth_service),
) -> LedgerHistory:
    user = svc.get_current_user(token)
    acc_data = read_row(TABLE_ACCOUNTS, create_row_key("account", account_id))
    if acc_data is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Account not found"
        )
    if decode_string(acc_data.get("user_id", b"")) != user.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Not your account"
        )
    # Default range is last 30 days
    if not end_date:
        now = datetime.now(UTC)
        end_date = now.strftime("%Y-%m-%d")
    if not start_date:
        end_dt, _, _, _ = _parse_date_range(end_date, end_date)
        start_dt = end_dt - timedelta(days=29)  # 30 days inclusive
        start_date = start_dt.strftime("%Y-%m-%d")

    start_utc, end_utc, ns, ne = _parse_date_range(start_date, end_date)

    # Prefix scan for all summaries of this account
    # S#<salt>#<accountID>#
    prefix = create_row_key("S", salt_prefix(account_id), account_id) + b"#"
    rows = prefix_scan(TABLE_LEDGER, prefix)

    history: list[LedgerHistoryEntry] = []
    for row_key, data in rows:
        parts = parse_row_key(row_key)
        # S#<salt>#<accountID>#<start>#<end>
        if len(parts) != 5 or parts[0] != "S":
            continue

        s_date = parts[3]
        e_date = parts[4]

        # Only daily summaries
        if s_date != e_date:
            continue

        row_dt, _, _, _ = _parse_date_range(s_date, e_date)
        if start_utc <= row_dt <= end_utc:
            summary = _decode_summary(data)
            history.append(
                LedgerHistoryEntry(
                    date=s_date,
                    **summary.model_dump(),
                )
            )

    # Chronological sort
    history.sort(key=lambda x: x.date)

    return LedgerHistory(account_id=account_id, history=history)
