"""Database seeding script using Faker for test data.

Run with: uv run python seed.py
Options:
    --users N      Number of users to create (default: 10)
    --tickers N    Number of tickers to create (default: 20)
    --clear        Clear existing data before seeding
"""

import argparse
import hashlib
import random
import time

from faker import Faker

from database import bigtable as bt

fake = Faker()
Faker.seed(42)  # Reproducible data
random.seed(42)

# Stock sectors for realistic tickers
SECTORS = ["Technology", "Financial", "Healthcare", "Consumer", "Energy", "Industrial"]


def generate_ticker_symbol() -> str:
    """Generate a random ticker symbol (3-4 uppercase letters)."""
    length = random.choice([3, 4])
    return "".join(random.choices("ABCDEFGHIJKLMNOPQRSTUVWXYZ", k=length))


def hash_password(password: str) -> str:
    """Hash a password using SHA-256."""
    return hashlib.sha256(password.encode()).hexdigest()


def seed_bigtable(num_users: int = 10, num_tickers: int = 20, clear: bool = False):
    """Seed all Bigtable tables with Faker-generated data."""
    if clear:
        print("Clearing existing Bigtable data...")
        bt.cleanup()

    print("Seeding Bigtable database...")

    # --- Users ---
    user_ids = []
    for _ in range(num_users):
        email = fake.unique.email()
        user_id = int(time.time() * 1_000_000)
        time.sleep(0.001)  # ensure unique microsecond timestamps

        user_key = bt.create_row_key("user", user_id)
        bt.write_row(
            bt.TABLE_USERS,
            user_key,
            {
                "email": email,
                "password_hash": hash_password(fake.password()),
                "created_at": user_id,
            },
        )
        email_key = f"user_email#{email}".encode()
        bt.write_row(bt.TABLE_USERS, email_key, {"user_id": user_id})
        user_ids.append(user_id)
    print(f"  Created {len(user_ids)} users")

    # --- Accounts ---
    account_ids = []
    for user_id in user_ids:
        account_id = int(time.time() * 1_000_000)
        time.sleep(0.001)
        account_key = bt.create_row_key("account", account_id)
        bt.write_row(
            bt.TABLE_ACCOUNTS,
            account_key,
            {
                "user_id": user_id,
                "balance": float(random.randint(1000, 100000)),
                "currency": "USD",
                "version": 1,
            },
        )
        account_ids.append(account_id)
    print(f"  Created {len(account_ids)} accounts")

    # --- Tickers ---
    ticker_symbols: list[tuple[str, bool]] = []
    used_symbols: set[str] = set()
    for _ in range(num_tickers):
        symbol = generate_ticker_symbol()
        while symbol in used_symbols:
            symbol = generate_ticker_symbol()
        used_symbols.add(symbol)

        is_active = random.random() > 0.1
        ticker_key = f"ticker#{symbol}".encode()
        bt.write_row(
            bt.TABLE_TICKERS,
            ticker_key,
            {
                "company_name": fake.company(),
                "sector": random.choice(SECTORS),
                "is_active": str(is_active),
            },
        )
        ticker_symbols.append((symbol, is_active))
    print(f"  Created {len(ticker_symbols)} tickers")

    # --- Watchlists ---
    watchlist_count = 0
    for user_id in user_ids:
        num_watched = random.randint(1, min(5, len(ticker_symbols)))
        watched = random.sample(ticker_symbols, num_watched)
        for symbol, _ in watched:
            wl_key = f"watchlist#{user_id:020d}#{symbol}".encode()
            item_id = int(time.time() * 1_000_000)
            time.sleep(0.0001)
            bt.write_row(bt.TABLE_WATCHLISTS, wl_key, {"id": item_id})
            watchlist_count += 1
    print(f"  Created {watchlist_count} watchlist entries")

    # --- Market Snapshots ---
    active_symbols = [s for s, a in ticker_symbols if a]
    snapshot_count = 0
    for symbol in active_symbols:
        now_us = time.time() * 1_000_000
        snapshot_key = f"snapshot#{symbol}".encode()
        bt.write_row(
            bt.TABLE_SNAPSHOTS,
            snapshot_key,
            {
                "price": round(random.uniform(10, 500), 2),
                "daily_change_pct": round(random.uniform(-10, 10), 2),
                "last_updated": now_us,
            },
        )
        snapshot_count += 1
    print(f"  Created {snapshot_count} market snapshots")

    # --- Market Data Ticks ---
    tick_count = 0
    for symbol in active_symbols:
        base_price = random.uniform(50, 400)
        for _ in range(random.randint(5, 15)):
            price = base_price + random.uniform(-5, 5)
            row_key = bt.create_row_key(symbol, bt.reverse_timestamp())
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

    # --- Orders ---
    order_count = 0
    for _ in range(random.randint(10, 30)):
        symbol = random.choice(active_symbols) if active_symbols else "AAPL"
        timestamp = int(time.time() * 1_000_000)
        time.sleep(0.001)
        row_key = bt.create_row_key(symbol, "PENDING", timestamp)
        bt.write_row(
            bt.TABLE_ORDERS,
            row_key,
            {
                "u_id": str(random.choice(user_ids)) if user_ids else "unknown",
                "side": random.choice(["BUY", "SELL"]),
                "qty": float(random.randint(1, 100)),
                "limit_price": round(random.uniform(50, 400), 2),
            },
        )
        order_count += 1
    print(f"  Created {order_count} orders")

    # --- Holdings ---
    holding_count = 0
    for account_id in account_ids:
        num_holdings = random.randint(2, 6)
        held = random.sample(active_symbols, min(num_holdings, len(active_symbols)))
        for symbol in held:
            row_key = bt.create_row_key(str(account_id), symbol)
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

    # --- Transactions ---
    tx_count = 0
    for account_id in account_ids:
        for _ in range(random.randint(3, 10)):
            row_key = bt.create_row_key(str(account_id), bt.reverse_timestamp())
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
                    "transaction_id": fake.uuid4(),
                },
            )
            tx_count += 1
    print(f"  Created {tx_count} transactions")

    print("\nBigtable seeding complete!")
    print(f"\nSample user IDs: {user_ids[:3]}")
    print(f"Sample tickers: {[s for s, _ in ticker_symbols[:5]]}")


def main():
    """Run seed with CLI arguments."""
    parser = argparse.ArgumentParser(description="Seed Bigtable with test data")
    parser.add_argument("--users", type=int, default=10, help="Number of users")
    parser.add_argument("--tickers", type=int, default=20, help="Number of tickers")
    parser.add_argument("--clear", action="store_true", help="Clear existing data")
    args = parser.parse_args()

    print("=" * 50)
    print("Seeding Bigtable with Faker test data...")
    print(f"  Users: {args.users}, Tickers: {args.tickers}")
    print("=" * 50)

    seed_bigtable(num_users=args.users, num_tickers=args.tickers, clear=args.clear)

    print("=" * 50)
    print("Database seeding complete!")
    print("=" * 50)


if __name__ == "__main__":
    main()
