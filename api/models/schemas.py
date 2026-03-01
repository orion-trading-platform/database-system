"""Pydantic schemas for API request/response validation."""

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, EmailStr, Field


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


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8)


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8)


class RefreshRequest(BaseModel):
    refresh_token: str


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str = Field(min_length=8)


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
        ..., description="Amount to add (positive) or subtract (negative)"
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
# MarketData Schemas (Bigtable)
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
    start_ts: int | None = Field(None, description="Start timestamp (microseconds)")
    end_ts: int | None = Field(None, description="End timestamp (microseconds)")
    limit: int = Field(100, ge=1, le=1000)


class MarketHistoryRead(BaseModel):
    """Schema for market history response."""

    ticker: str
    ticks: list[MarketTickRead]


# =============================================================================
# Order Schemas (Bigtable)
# =============================================================================


class OrderCreate(BaseModel):
    """Schema for creating a new order."""

    ticker: str = Field(..., max_length=10)
    user_id: str
    side: str = Field(..., pattern="^(BUY|SELL)$")
    quantity: float = Field(..., gt=0)
    limit_price: float = Field(..., gt=0)


class OrderRead(BaseModel):
    """Schema for reading an order."""

    ticker: str
    status: str
    timestamp: int
    user_id: str
    side: str
    quantity: float
    limit_price: float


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
# Transaction Schemas (Bigtable)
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
    start_ts: int | None = Field(None, description="Start timestamp (microseconds)")
    end_ts: int | None = Field(None, description="End timestamp (microseconds)")
    limit: int = Field(100, ge=1, le=1000)


class TransactionList(BaseModel):
    """Schema for list of transactions."""

    account_id: str
    transactions: list[TransactionRead]
    total: int
