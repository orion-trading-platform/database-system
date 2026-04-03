"""Pydantic schemas for API request/response validation."""

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


# =============================================================================
# User Schemas
# =============================================================================


class UserCreate(BaseModel):
    """Schema for creating a new user."""

    email: EmailStr
    password: str = Field(..., min_length=8)


class UserRead(BaseModel):
    """Schema for reading user data."""

    user_id: int
    email: str
    created_at: datetime

    model_config = {"from_attributes": True}


# =============================================================================
# Account Schemas
# =============================================================================


class AccountRead(BaseModel):
    """Schema for reading account data."""

    account_id: int
    user_id: int
    balance: Decimal
    currency: str
    version: int

    model_config = {"from_attributes": True}


class BalanceUpdate(BaseModel):
    """Schema for updating account balance."""

    amount: Decimal = Field(
        ..., description="Amount to add as positive or subtract as negative"
    )
    version: int = Field(..., description="Current version for optimistic locking")


class BalanceRead(BaseModel):
    """Schema for reading account balance."""

    account_id: int
    balance: Decimal
    currency: str
    version: int

    model_config = {"from_attributes": True}


# =============================================================================
# Ticker Schemas
# =============================================================================


class TickerRead(BaseModel):
    """Schema for reading ticker data."""

    ticker_symbol: str
    company_name: str
    sector: str | None
    is_active: bool

    model_config = {"from_attributes": True}


class TickerList(BaseModel):
    """Schema for list of tickers."""

    tickers: list[TickerRead]
    total: int


# =============================================================================
# Watchlist Schemas
# =============================================================================


class WatchlistAdd(BaseModel):
    """Schema for adding a ticker to watchlist."""

    ticker: str = Field(..., max_length=10)


class WatchlistItem(BaseModel):
    """Schema for a watchlist item."""

    id: int
    ticker: str

    model_config = {"from_attributes": True}


class WatchlistRead(BaseModel):
    """Schema for reading a user's watchlist."""

    u_id: int
    items: list[WatchlistItem]


# =============================================================================
# MarketSnapshot Schemas
# =============================================================================


class MarketSnapshotRead(BaseModel):
    """Schema for reading market snapshot."""

    ticker_symbol: str
    price: Decimal
    daily_change_pct: Decimal | None
    last_updated: datetime | None

    model_config = {"from_attributes": True}


class MarketSnapshotUpdate(BaseModel):
    """Schema for updating market snapshot."""

    ticker_symbol: str = Field(..., max_length=10)
    price: Decimal
    daily_change_pct: Decimal | None = None


class MarketSnapshotList(BaseModel):
    """Schema for list of market snapshots."""

    snapshots: list[MarketSnapshotRead]
    total: int


# =============================================================================
# MarketData schemas; Bigtable.
# =============================================================================


class MarketTickCreate(BaseModel):
    """Schema for ingesting a market data tick."""

    ticker: str = Field(..., max_length=10)
    price: float
    volume: int
    source: str = Field(..., description="Exchange source, e.g., NASDAQ")


class MarketTickRead(BaseModel):
    """Schema for reading a market data tick."""

    ticker: str
    timestamp: int
    price: float
    volume: int
    source: str


class MarketHistoryQuery(BaseModel):
    """Schema for querying market history."""

    ticker: str = Field(..., max_length=10)
    start_ts: int | None = Field(None, description="Start timestamp in microseconds")
    end_ts: int | None = Field(None, description="End timestamp in microseconds")
    limit: int = Field(100, ge=1, le=1000)


class MarketHistoryRead(BaseModel):
    """Schema for market history response."""

    ticker: str
    ticks: list[MarketTickRead]


# =============================================================================
# Order schemas; Bigtable.
# =============================================================================


class OrderCreate(BaseModel):
    """Schema for creating a new order."""

    ticker: str = Field(..., max_length=10)
    user_id: str
    account_id: str = Field(..., min_length=1)
    side: str = Field(..., pattern="^(BUY|SELL)$")
    order_type: str = Field(..., pattern="^(MARKET|LIMIT)$")
    quantity: float = Field(..., gt=0)
    limit_price: float = Field(..., ge=0)


class OrderRead(BaseModel):
    """Schema for reading an order."""

    ticker: str
    status: str
    timestamp: int
    user_id: str
    account_id: str
    side: str
    order_type: str
    quantity: float
    limit_price: float
    filled_qty: float


class OrderStatusPatch(BaseModel):
    """Body for PATCH order status."""

    new_status: str = Field(..., pattern="^(PARTIALLY_FILLED|FILLED)$")
    filled_qty: float = Field(..., gt=0)


class ActiveOrdersQuery(BaseModel):
    """Schema for querying active orders."""

    ticker: str | None = Field(None, max_length=10)
    limit: int = Field(100, ge=1, le=1000)


class ActiveOrdersList(BaseModel):
    """Schema for list of active orders."""

    orders: list[OrderRead]
    total: int


# =============================================================================
# Holdings Schemas (Bigtable)
# =============================================================================


class HoldingRead(BaseModel):
    """Schema for reading a holding."""

    ticker: str
    quantity: float
    cost_basis: float


class HoldingUpdate(BaseModel):
    """Schema for updating a holding."""

    ticker: str = Field(..., max_length=10)
    quantity: float
    cost_basis: float


class PortfolioRead(BaseModel):
    """Schema for reading a user's portfolio."""

    account_id: str
    holdings: list[HoldingRead]


# =============================================================================
# Transaction schemas; Bigtable.
# =============================================================================


class TransactionCreate(BaseModel):
    """Schema for creating a transaction."""

    account_id: str
    type: str = Field(..., pattern="^(TRADE|DEPOSIT|WITHDRAWAL)$")
    amount: float
    transaction_id: str = Field(..., description="Unique transaction ID for auditing")


class TransactionRead(BaseModel):
    """Schema for reading a transaction."""

    account_id: str
    timestamp: int
    type: str
    amount: float
    transaction_id: str


class TransactionQuery(BaseModel):
    """Schema for querying transactions."""

    account_id: str
    start_ts: int | None = Field(None, description="Start timestamp in microseconds")
    end_ts: int | None = Field(None, description="End timestamp in microseconds")
    limit: int = Field(100, ge=1, le=1000)


class TransactionList(BaseModel):
    """Schema for list of transactions."""

    account_id: str
    transactions: list[TransactionRead]
    total: int


# =============================================================================
# Ledger API
# =============================================================================


class LedgerSummary(BaseModel):
    """P&amp;L and balances for a date range."""

    model_config = ConfigDict(populate_by_name=True)

    net_pl: float = Field(alias="netPL")
    realized_pl: float = Field(alias="realizedPL")
    unrealized_pl: float = Field(alias="unrealizedPL")
    cash_balance: float = Field(alias="cashBalance")
    account_value: float = Field(alias="accountValue")
    buying_power: float = Field(alias="buyingPower")


class ActivityItem(BaseModel):
    """One line on the activity feed."""

    model_config = ConfigDict(populate_by_name=True)

    id: str
    timestamp: str = Field(..., description="Event time as RFC3339.")
    type: str
    subtype: str | None = None
    symbol: str | None = None
    quantity: float | None = None
    price: float | None = None
    amount: float | None = None
    fee: float
    status: str
    notes: str | None = None
    order_id: str | None = Field(None, alias="orderId")
    transfer_id: str | None = Field(None, alias="transferId")


class ActivityDetail(ActivityItem):
    """Activity including order execution fields."""

    filled_quantity: float | None = Field(None, alias="filledQuantity")
    avg_fill_price: float | None = Field(None, alias="avgFillPrice")
    order_type: str | None = Field(None, alias="orderType")
    failure_reason: str | None = Field(None, alias="failureReason")


class ActivityPage(BaseModel):
    """Paginated activity list."""

    model_config = ConfigDict(populate_by_name=True)

    items: list[ActivityItem]
    page: int
    page_size: int = Field(alias="pageSize")
    total_items: int = Field(alias="totalItems")
    total_pages: int = Field(alias="totalPages")
