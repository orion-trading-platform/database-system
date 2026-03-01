"""Database seeding script using Faker for test data.

Run with: uv run python seed.py
Options:
    --users N      Number of users to create (default: 10)
    --tickers N    Number of tickers to create (default: 20)
    --clear        Clear existing data before seeding
"""

import argparse
import random
from datetime import UTC, datetime
from decimal import Decimal

from faker import Faker

from database import bigtable as bt
from database.cloudsql import get_session_local, init_db
from models.sql_models import Account, MarketSnapshot, Ticker, User, Watchlist

fake = Faker()
Faker.seed(42)  # Reproducible data
random.seed(42)

# Stock sectors for realistic tickers
SECTORS = ["Technology", "Financial", "Healthcare", "Consumer", "Energy", "Industrial"]


def generate_ticker_symbol() -> str:
    """Generate a random ticker symbol (3-4 uppercase letters)."""
    length = random.choice([3, 4])
    return "".join(random.choices("ABCDEFGHIJKLMNOPQRSTUVWXYZ", k=length))


def seed_cloud_sql(num_users: int = 10, num_tickers: int = 20, clear: bool = False):
    """Seed Cloud SQL tables with Faker-generated data."""
    init_db()
    SessionLocal = get_session_local()
    db = SessionLocal()

    try:
        if clear:
            print("Clearing existing Cloud SQL data...")
            db.query(MarketSnapshot).delete()
            db.query(Watchlist).delete()
            db.query(Account).delete()
            db.query(Ticker).delete()
            db.query(User).delete()
            db.commit()

        # Check if already seeded
        if db.query(User).first() and not clear:
            print("Database already seeded. Use --clear to reseed.")
            return

        print("Seeding Cloud SQL database...")

        # Create users
        users = []
        for _ in range(num_users):
            user = User(
                email=fake.unique.email(),
                password_hash=fake.sha256(),
            )
            users.append(user)
        db.add_all(users)
        db.commit()
        print(f"  Created {len(users)} users")

        # Create accounts for each user
        accounts = []
        for user in users:
            account = Account(
                user_id=user.user_id,
                balance=Decimal(str(random.randint(1000, 100000))),
                currency="USD",
            )
            accounts.append(account)
        db.add_all(accounts)
        db.commit()
        print(f"  Created {len(accounts)} accounts")

        # Create tickers
        tickers = []
        used_symbols = set()
        for _ in range(num_tickers):
            symbol = generate_ticker_symbol()
            while symbol in used_symbols:
                symbol = generate_ticker_symbol()
            used_symbols.add(symbol)

            ticker = Ticker(
                ticker_symbol=symbol,
                company_name=fake.company(),
                sector=random.choice(SECTORS),
                is_active=random.random() > 0.1,  # 90% active
            )
            tickers.append(ticker)
        db.add_all(tickers)
        db.commit()
        print(f"  Created {len(tickers)} tickers")

        # Create watchlists (random users watching random tickers)
        watchlists = []
        for user in users:
            num_watched = random.randint(1, min(5, len(tickers)))
            watched_tickers = random.sample(tickers, num_watched)
            for ticker in watched_tickers:
                watchlist = Watchlist(u_id=user.user_id, ticker=ticker.ticker_symbol)
                watchlists.append(watchlist)
        db.add_all(watchlists)
        db.commit()
        print(f"  Created {len(watchlists)} watchlist entries")

        # Create market snapshots for active tickers
        snapshots = []
        for ticker in tickers:
            if ticker.is_active:
                snapshot = MarketSnapshot(
                    ticker_symbol=ticker.ticker_symbol,
                    price=Decimal(str(round(random.uniform(10, 500), 2))),
                    daily_change_pct=Decimal(str(round(random.uniform(-10, 10), 2))),
                    last_updated=datetime.now(UTC),
                )
                snapshots.append(snapshot)
        db.add_all(snapshots)
        db.commit()
        print(f"  Created {len(snapshots)} market snapshots")

        print("Cloud SQL seeding complete!")

        # Print some sample data for reference
        print("\nSample users created:")
        for user in users[:3]:
            print(f"  - {user.email}")

        print("\nSample tickers created:")
        for ticker in tickers[:5]:
            print(
                f"  - {ticker.ticker_symbol}: {ticker.company_name} ({ticker.sector})"
            )

    finally:
        db.close()


def seed_bigtable(num_tickers: int = 20):
    """Seed Bigtable with Faker-generated data."""
    print("\nSeeding Bigtable data...")

    SessionLocal = get_session_local()
    db = SessionLocal()

    try:
        # Get tickers from Cloud SQL for consistency
        tickers = db.query(Ticker).filter(Ticker.is_active).limit(num_tickers).all()
        ticker_symbols = [t.ticker_symbol for t in tickers]

        if not ticker_symbols:
            ticker_symbols = [generate_ticker_symbol() for _ in range(10)]

        # Seed market data ticks
        tick_count = 0
        for ticker in ticker_symbols:
            base_price = random.uniform(50, 400)
            for i in range(random.randint(5, 15)):
                price = base_price + random.uniform(-5, 5)
                row_key = bt.create_row_key(ticker, bt.reverse_timestamp())
                bt.write_row(
                    bt.TABLE_MARKET_DATA,
                    row_key,
                    {
                        "price": price,
                        "volume": random.randint(100, 10000),
                        "source": random.choice(["NYSE", "NASDAQ", "SEED"]),
                    },
                )
                tick_count += 1
        print(f"  Created {tick_count} market data ticks")

        # Get accounts for orders/holdings
        accounts = db.query(Account).all()
        account_ids = [f"ACC{a.account_id:03d}" for a in accounts] or [
            "ACC001",
            "ACC002",
            "ACC003",
        ]

        # Seed orders
        order_count = 0
        for _ in range(random.randint(10, 30)):
            ticker = random.choice(ticker_symbols)
            row_key = bt.create_row_key(ticker, bt.reverse_timestamp())
            bt.write_row(
                bt.TABLE_ORDERS,
                row_key,
                {
                    "user_id": fake.uuid4()[:8],
                    "side": random.choice(["BUY", "SELL"]),
                    "quantity": float(random.randint(1, 100)),
                    "limit_price": round(random.uniform(50, 400), 2),
                    "status": random.choice(
                        ["PENDING", "PENDING", "FILLED", "CANCELLED"]
                    ),
                },
            )
            order_count += 1
        print(f"  Created {order_count} orders")

        # Seed holdings
        holding_count = 0
        for account_id in account_ids:
            num_holdings = random.randint(2, 6)
            held_tickers = random.sample(
                ticker_symbols, min(num_holdings, len(ticker_symbols))
            )
            for ticker in held_tickers:
                row_key = bt.create_row_key(account_id, ticker)
                bt.write_row(
                    bt.TABLE_HOLDINGS,
                    row_key,
                    {
                        "quantity": float(random.randint(10, 500)),
                        "cost_basis": round(random.uniform(50, 300), 2),
                    },
                )
                holding_count += 1
        print(f"  Created {holding_count} holdings")

        # Seed transactions
        tx_count = 0
        for account_id in account_ids:
            for _ in range(random.randint(3, 10)):
                row_key = bt.create_row_key(account_id, bt.reverse_timestamp())
                tx_type = random.choice(
                    ["DEPOSIT", "WITHDRAWAL", "TRADE", "TRADE", "TRADE"]
                )
                amount = round(random.uniform(-5000, 10000), 2)
                if tx_type == "DEPOSIT":
                    amount = abs(amount)
                elif tx_type == "WITHDRAWAL":
                    amount = -abs(amount)

                bt.write_row(
                    bt.TABLE_TRANSACTIONS,
                    row_key,
                    {
                        "type": tx_type,
                        "amount": amount,
                    },
                )
                tx_count += 1
        print(f"  Created {tx_count} transactions")

        print("Bigtable seeding complete!")

    finally:
        db.close()


def main():
    """Run seed with CLI arguments."""
    parser = argparse.ArgumentParser(description="Seed database with test data")
    parser.add_argument("--users", type=int, default=10, help="Number of users")
    parser.add_argument("--tickers", type=int, default=20, help="Number of tickers")
    parser.add_argument("--clear", action="store_true", help="Clear existing data")
    args = parser.parse_args()

    print("=" * 50)
    print("Seeding database with Faker test data...")
    print(f"  Users: {args.users}, Tickers: {args.tickers}")
    print("=" * 50)

    seed_cloud_sql(num_users=args.users, num_tickers=args.tickers, clear=args.clear)
    seed_bigtable(num_tickers=args.tickers)

    print("=" * 50)
    print("Database seeding complete!")
    print("=" * 50)


if __name__ == "__main__":
    main()
