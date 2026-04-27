"""Pydantic schemas for API request/response validation."""

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator


class UserCreate(BaseModel):
    """Schema for creating a new user."""

    email: EmailStr
    password: str = Field(..., min_length=8)


class UserRead(BaseModel):
    """Schema for reading user data."""

    user_id: str
    email: str
    created_at: datetime
    has_password: bool = True
    profile_picture_url: str | None = None

    model_config = {"from_attributes": True}


class SetPasswordRequest(BaseModel):
    new_password: str = Field(min_length=8)


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class AccessToken(BaseModel):
    access_token: str
    token_type: str = "bearer"


class LoginRequest(BaseModel):
    email: EmailStr
    password: str
    recaptcha_token: str | None = None


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8)
    recaptcha_token: str | None = None


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8)


class RefreshRequest(BaseModel):
    refresh_token: str


class ForgotPasswordRequest(BaseModel):
    email: EmailStr
    recaptcha_token: str | None = None


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str = Field(min_length=8)


class DepositRequest(BaseModel):
    """Schema for depositing funds into an account."""

    amount: Decimal = Field(
        ..., gt=0, description="Amount to deposit (must be positive)"
    )


class BalanceUpdate(BaseModel):
    """Schema for updating account balance."""

    amount: Decimal = Field(
        ..., description="Amount to add as positive or subtract as negative"
    )
    version: int = Field(..., description="Current version for optimistic locking")


class BalanceRead(BaseModel):
    """Schema for reading account balance."""

    account_id: str
    balance: Decimal
    currency: str
    version: int

    model_config = {"from_attributes": True}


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


class TickerBulkRequest(BaseModel):
    """Request body for POST /tickers/bulk (internal; service key)."""

    symbols: list[str]


class TickerBulkResponse(BaseModel):
    """Response for POST /tickers/bulk."""

    upserted: int


class WatchlistAdd(BaseModel):
    """Schema for adding a ticker to watchlist."""

    ticker: str = Field(..., max_length=10)


class WatchlistItem(BaseModel):
    """Schema for a watchlist item."""

    id: str
    ticker: str

    model_config = {"from_attributes": True}


class WatchlistRead(BaseModel):
    """Schema for reading a user's watchlist."""

    u_id: str
    items: list[WatchlistItem]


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

class MarketSnapshotBulkUpdate(BaseModel):
    """Schema for bulk updating market snapshots."""

    snapshots: list[MarketSnapshotUpdate]


class MarketSnapshotBulkResponse(BaseModel):
    """Schema for bulk market snapshot update response."""

    upserted: int
    total_received: int


class MarketSnapshotList(BaseModel):
    """Schema for list of market snapshots."""

    snapshots: list[MarketSnapshotRead]
    total: int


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


class MarketHistoryRead(BaseModel):
    """Schema for market history response."""

    ticker: str
    ticks: list[MarketTickRead]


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
    avg_fill_price: float | None = None


class OrderStatusPatch(BaseModel):
    """Body for PATCH order status."""

    new_status: str = Field(..., pattern="^(PARTIALLY_FILLED|FILLED)$")
    filled_qty: float = Field(..., gt=0)
    avg_fill_price: float | None = None


class ActiveOrdersList(BaseModel):
    """Schema for list of active orders."""

    orders: list[OrderRead]
    total: int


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


class TransactionCreate(BaseModel):
    """Schema for creating a transaction."""

    account_id: str
    type: str = Field(..., pattern="^(TRADE|DEPOSIT|WITHDRAWAL|REJECTED)$")
    amount: float
    transaction_id: str = Field(..., description="Unique transaction ID for auditing")
    failure_reason: str | None = Field(
        None,
        description=(
            'Reason for a rejected order, e.g. "Insufficient funds". '
            "Required when type=REJECTED; ignored otherwise."
        ),
    )
    status: str | None = None
    symbol: str | None = None
    quantity: float | None = None
    price: float | None = None
    order_id: str | None = None
    transfer_id: str | None = None
    order_type: str | None = None

    @model_validator(mode="after")
    def _require_failure_reason_when_rejected(self) -> "TransactionCreate":
        if self.type == "REJECTED" and not (self.failure_reason or "").strip():
            raise ValueError("failure_reason is required when type=REJECTED")
        return self


class TransactionRead(BaseModel):
    """Schema for reading a transaction."""

    account_id: str
    timestamp: int
    type: str
    amount: float
    transaction_id: str
    status: str | None = None
    symbol: str | None = None
    quantity: float | None = None
    price: float | None = None
    order_id: str | None = None
    transfer_id: str | None = None
    order_type: str | None = None


class TransactionList(BaseModel):
    """Schema for list of transactions."""

    account_id: str
    transactions: list[TransactionRead]
    total: int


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


class LedgerHistoryEntry(LedgerSummary):
    """Ledger summary for a specific date (startDate == endDate)."""

    date: str


class LedgerHistory(BaseModel):
    """Chronological list of daily ledger summaries."""

    model_config = ConfigDict(populate_by_name=True)

    account_id: str = Field(alias="accountId")
    history: list[LedgerHistoryEntry]
