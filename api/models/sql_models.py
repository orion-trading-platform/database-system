"""SQLAlchemy ORM models for Cloud SQL tables."""

from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.cloudsql import Base


class User(Base):
    """User account for authentication."""

    __tablename__ = "users"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(
        String(255), unique=True, nullable=False, index=True
    )
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(UTC)
    )

    # Relationships
    accounts: Mapped[list["Account"]] = relationship("Account", back_populates="user")
    watchlists: Mapped[list["Watchlist"]] = relationship(
        "Watchlist", back_populates="user"
    )

    def __repr__(self) -> str:
        return f"<User(user_id={self.user_id}, email={self.email})>"


class Account(Base):
    """Trading account with balance for a user."""

    __tablename__ = "accounts"

    account_id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.user_id"), index=True
    )
    balance: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=0.0
    )
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    version: Mapped[int] = mapped_column(Integer, default=1)

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="accounts")

    def __repr__(self) -> str:
        return f"<Account(account_id={self.account_id}, balance={self.balance})>"


class Ticker(Base):
    """Stock ticker information."""

    __tablename__ = "tickers"

    ticker_symbol: Mapped[str] = mapped_column(String(10), primary_key=True)
    company_name: Mapped[str] = mapped_column(String(255), nullable=False)
    sector: Mapped[str | None] = mapped_column(String(50), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    # Relationships
    watchlists: Mapped[list["Watchlist"]] = relationship(
        "Watchlist", back_populates="ticker_ref"
    )
    snapshots: Mapped[list["MarketSnapshot"]] = relationship(
        "MarketSnapshot", back_populates="ticker_ref"
    )

    def __repr__(self) -> str:
        return f"<Ticker(symbol={self.ticker_symbol}, name={self.company_name})>"


class Watchlist(Base):
    """User's watchlist of tickers."""

    __tablename__ = "watchlists"
    __table_args__ = (UniqueConstraint("u_id", "ticker", name="uq_user_ticker"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    u_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.user_id"), index=True)
    ticker: Mapped[str] = mapped_column(String(10), ForeignKey("tickers.ticker_symbol"))

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="watchlists")
    ticker_ref: Mapped["Ticker"] = relationship("Ticker", back_populates="watchlists")

    def __repr__(self) -> str:
        return f"<Watchlist(user={self.u_id}, ticker={self.ticker})>"


class MarketSnapshot(Base):
    """Cached market snapshot for a ticker."""

    __tablename__ = "market_snapshots"

    ticker_symbol: Mapped[str] = mapped_column(
        String(10), ForeignKey("tickers.ticker_symbol"), primary_key=True
    )
    price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    daily_change_pct: Mapped[Decimal | None] = mapped_column(
        Numeric(5, 2), nullable=True
    )
    last_updated: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # Relationships
    ticker_ref: Mapped["Ticker"] = relationship("Ticker", back_populates="snapshots")

    def __repr__(self) -> str:
        return f"<MarketSnapshot(ticker={self.ticker_symbol}, price={self.price})>"
