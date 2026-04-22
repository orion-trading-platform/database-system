"""Database seeding script using Faker for test data.

Run with: uv run python seed.py
Options:
    --users N       Number of users to create (default: 10)
    --tickers N     Number of tickers to create (default: 20)
    --clear         Clear existing data before seeding
    --as-of DATE    Anchor day YYYY-MM-DD in UTC for timestamps and ledger summary
                    ranges (default: today UTC). Printed after seed for /api/ledger calls.

Ledger summaries are written for (1) the anchor month's calendar bounds and (2) the
seven UTC days ending on the anchor day, so GET /api/ledger/summary matches obvious
frontend date pickers without hardcoded months.
"""

import argparse
import calendar
import hashlib
import random
from datetime import UTC, datetime, timedelta

from faker import Faker

from database import bigtable as bt
from ledger_shared import (
    activity_row_key,
    salt_prefix,
    summary_key,
    write_transaction_ledger_row,
)
from orderdomain import OrderSide, OrderStatus, OrderType, order_row_payload

fake = Faker()
Faker.seed(42)  # Reproducible data
random.seed(42)

# Stock sectors for realistic tickers
SECTORS = ["Technology", "Financial", "Healthcare", "Consumer", "Energy", "Industrial"]


def _month_bounds_utc(d: datetime) -> tuple[str, str]:
    """First and last calendar day (YYYY-MM-DD) for d's month in UTC."""
    day = d.date()
    first = day.replace(day=1)
    _, last_n = calendar.monthrange(day.year, day.month)
    last = day.replace(day=last_n)
    return first.isoformat(), last.isoformat()


def _rolling_week_bounds_utc(d: datetime) -> tuple[str, str]:
    """Seven-day window ending on d's calendar date (UTC), inclusive."""
    end = d.date()
    start = end - timedelta(days=6)
    return start.isoformat(), end.isoformat()


def _parse_anchor_date(date_str: str) -> datetime:
    d = datetime.strptime(date_str, "%Y-%m-%d").date()
    return datetime(d.year, d.month, d.day, 12, 0, 0, tzinfo=UTC)


def generate_ticker_symbol() -> str:
    """Generate a random ticker symbol with 3 to 4 uppercase letters."""
    length = random.choice([3, 4])
    return "".join(random.choices("ABCDEFGHIJKLMNOPQRSTUVWXYZ", k=length))


def hash_password(password: str) -> str:
    """Hash a password using SHA-256."""
    return hashlib.sha256(password.encode()).hexdigest()


def seed_ledger(
    account_ids: list[str],
    active_symbols: list[str],
    ref_time: datetime,
):
    """Seed Ledger activity and summary rows aligned to ref_time (UTC)."""
    print("Seeding Ledger database...")

    # Column names aligned with routers/ledger.py.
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
    COL_NET_PL = "net_pl"
    COL_REALIZED = "realized_pl"
    COL_UNREALIZED = "unrealized_pl"
    COL_CASH = "cash_balance"
    COL_ACCT_VAL = "account_value"
    COL_BUYING = "buying_power"

    activity_count = 0
    summary_count = 0

    for account_id in account_ids:
        salt = salt_prefix(account_id)

        # One activity per day for the last 7 days (matches rolling week summary)
        for i in range(7):
            ts = ref_time - timedelta(days=i, hours=random.randint(0, 23))
            ts_us = int(ts.timestamp() * 1_000_000)
            rev_ts = bt.MAX_TIMESTAMP - ts_us
            activity_id = f"act_{account_id}_{i}"

            row_key = activity_row_key(account_id, rev_ts, activity_id)
            symbol = random.choice(active_symbols)
            qty = float(random.randint(1, 50))
            price = round(random.uniform(50, 500), 2)
            amount = round(qty * price, 2)

            bt.write_row(
                bt.TABLE_LEDGER,
                row_key,
                {
                    COL_TS: ts.isoformat(),
                    COL_LEDGER_TYPE: "TRADE",
                    COL_SUBTYPE: "BUY",
                    COL_SYMBOL: symbol,
                    COL_QUANTITY: qty,
                    COL_PRICE: price,
                    COL_AMOUNT: amount,
                    COL_FEE: 1.0,
                    COL_STATUS: "COMPLETED",
                    COL_NOTES: f"Seeded trade for {symbol}",
                },
            )

            index_key = f"I#{activity_id}".encode("utf-8")
            bt.write_row(bt.TABLE_LEDGER, index_key, {"pk": row_key.decode("utf-8")})
            activity_count += 1

        metrics = {
            COL_NET_PL: round(random.uniform(-1000, 5000), 2),
            COL_REALIZED: round(random.uniform(0, 3000), 2),
            COL_UNREALIZED: round(random.uniform(-500, 2000), 2),
            COL_CASH: round(random.uniform(1000, 100000), 2),
            COL_ACCT_VAL: round(random.uniform(10000, 200000), 2),
            COL_BUYING: round(random.uniform(5000, 50000), 2),
        }
        # Daily summaries for the last 30 days
        for i in range(30):
            day = (ref_time - timedelta(days=i)).strftime("%Y-%m-%d")
            # Vary metrics slightly for a more realistic chart
            day_metrics = {
                COL_NET_PL: round(metrics[COL_NET_PL] + random.uniform(-100, 100), 2),
                COL_REALIZED: metrics[COL_REALIZED],
                COL_UNREALIZED: round(
                    metrics[COL_UNREALIZED] + random.uniform(-50, 50), 2
                ),
                COL_CASH: metrics[COL_CASH],
                COL_ACCT_VAL: round(
                    metrics[COL_ACCT_VAL] + random.uniform(-500, 500), 2
                ),
                COL_BUYING: metrics[COL_BUYING],
            }
            s_key = summary_key(account_id, day, day)
            bt.write_row(bt.TABLE_LEDGER, s_key, day_metrics)
            summary_count += 1

        month_start, month_end = _month_bounds_utc(ref_time)
        week_start, week_end = _rolling_week_bounds_utc(ref_time)
        for start_date, end_date in (
            (month_start, month_end),
            (week_start, week_end),
        ):
            summary_key_val = summary_key(account_id, start_date, end_date)
            bt.write_row(bt.TABLE_LEDGER, summary_key_val, dict(metrics))
            summary_count += 1

    print(f"  Created {activity_count} ledger activities and index entries")
    print(f"  Created {summary_count} ledger summary entries")


def seed_bigtable(
    num_users: int = 10,
    num_tickers: int = 20,
    clear: bool = False,
    ref_time: datetime | None = None,
):
    """Seed all Bigtable tables. Timestamps and ledger summary ranges use ref_time (default: now UTC)."""
    if clear:
        print("Clearing existing Bigtable data...")
        bt.cleanup()

    anchor = ref_time if ref_time is not None else datetime.now(UTC)
    print("Seeding Bigtable database...")
    print(f"  Anchor time (UTC): {anchor.isoformat()}")

    # --- Users ---
    user_ids = []
    for i in range(num_users):
        email = fake.unique.email()
        # Deterministic user_id based on fixed reference and index
        user_id = str(1000000000 + i)

        user_key = bt.create_row_key("user", user_id)
        bt.write_row(
            bt.TABLE_USERS,
            user_key,
            {
                "email": email,
                "password_hash": hash_password("password123"),
                "created_at": int(anchor.timestamp() * 1_000_000),
            },
        )
        email_key = f"user_email#{email}".encode()
        bt.write_row(bt.TABLE_USERS, email_key, {"user_id": user_id})
        user_ids.append(user_id)
    print(f"  Created {len(user_ids)} users")

    # --- Accounts ---
    account_ids = []
    for i, user_id in enumerate(user_ids):
        # Deterministic account_id
        account_id = str(2000000000 + i)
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
            wl_key = bt.create_row_key("watchlist", user_id, symbol)
            # Deterministic item_id
            item_id = str(3000000000 + watchlist_count)
            bt.write_row(bt.TABLE_WATCHLISTS, wl_key, {"id": item_id})
            watchlist_count += 1
    print(f"  Created {watchlist_count} watchlist entries")

    # --- Market Snapshots ---
    active_symbols = [s for s, a in ticker_symbols if a]
    snapshot_count = 0
    ref_ts_us = int(anchor.timestamp() * 1_000_000)
    for symbol in active_symbols:
        snapshot_key = f"snapshot#{symbol}".encode()
        bt.write_row(
            bt.TABLE_SNAPSHOTS,
            snapshot_key,
            {
                "price": round(random.uniform(10, 500), 2),
                "daily_change_pct": round(random.uniform(-10, 10), 2),
                "last_updated": ref_ts_us,
            },
        )
        snapshot_count += 1
    print(f"  Created {snapshot_count} market snapshots")

    # --- Market Data Ticks ---
    tick_count = 0
    for symbol in active_symbols:
        base_price = random.uniform(50, 400)
        for i in range(10):
            price = base_price + random.uniform(-5, 5)
            # Use fixed intervals for deterministic row keys
            tick_ts = ref_ts_us - (i * 60 * 1_000_000)
            row_key = bt.create_row_key(symbol, bt.MAX_TIMESTAMP - tick_ts)
            bt.write_row(
                bt.TABLE_MARKET_DATA,
                row_key,
                {
                    "price": price,
                    "volume": random.randint(100, 10000),
                    "source": "SEED",
                },
            )
            tick_count += 1
    print(f"  Created {tick_count} market data ticks")

    # --- Orders ---
    order_count = 0
    partial_count = 0
    filled_count = 0
    for i in range(20):
        ui = i % len(user_ids) if user_ids else 0
        uid = user_ids[ui]
        accid = account_ids[ui]
        symbol = random.choice(active_symbols) if active_symbols else "AAPL"
        order_ts = ref_ts_us - (i * 1000 * 1000)
        ot = OrderType.LIMIT if i % 2 == 0 else OrderType.MARKET
        limit_px = round(random.uniform(50, 400), 2) if ot == OrderType.LIMIT else 0.0
        row_key = bt.create_row_key(symbol, OrderStatus.PENDING, order_ts)
        bt.write_row(
            bt.TABLE_ORDERS,
            row_key,
            order_row_payload(
                user_id=str(uid),
                account_id=accid,
                side=random.choice([OrderSide.BUY, OrderSide.SELL]),
                order_type=ot,
                quantity=float(random.randint(1, 100)),
                limit_price=limit_px,
                filled_qty=0.0,
            ),
        )
        order_count += 1

    sym_pf = active_symbols[0] if active_symbols else "AAPL"
    ts_pf = ref_ts_us - (25 * 1000 * 1000)
    acc0 = account_ids[0]
    uid0 = user_ids[0]
    qty_pf = 50.0
    row_pf = bt.create_row_key(sym_pf, OrderStatus.PARTIALLY_FILLED, ts_pf)
    bt.write_row(
        bt.TABLE_ORDERS,
        row_pf,
        order_row_payload(
            user_id=str(uid0),
            account_id=acc0,
            side=OrderSide.BUY,
            order_type=OrderType.LIMIT,
            quantity=qty_pf,
            limit_price=round(random.uniform(50, 400), 2),
            filled_qty=20.0,
        ),
    )
    partial_count += 1

    ts_fd = ref_ts_us - (26 * 1000 * 1000)
    qty_fd = 10.0
    row_fd = bt.create_row_key(sym_pf, OrderStatus.FILLED, ts_fd)
    bt.write_row(
        bt.TABLE_ORDERS,
        row_fd,
        order_row_payload(
            user_id=str(uid0),
            account_id=acc0,
            side=OrderSide.SELL,
            order_type=OrderType.LIMIT,
            quantity=qty_fd,
            limit_price=round(random.uniform(50, 400), 2),
            filled_qty=qty_fd,
        ),
    )
    filled_count += 1
    print(
        f"  Created {order_count} pending/market orders, "
        f"{partial_count} partially filled, {filled_count} filled"
    )

    # --- Holdings ---
    holding_count = 0
    for account_id in account_ids:
        num_holdings = random.randint(2, 6)
        held = random.sample(active_symbols, min(num_holdings, len(active_symbols)))
        for symbol in held:
            row_key = bt.create_row_key(account_id, symbol)
            bt.write_row(
                bt.TABLE_HOLDINGS,
                row_key,
                {
                    "qty": float(random.randint(10, 500)),
                    "basis": round(random.uniform(50, 300), 2),
                },
            )
            holding_count += 1
    print(f"  Created {holding_count} holdings")

    seed_ledger(account_ids, [s for s, _ in ticker_symbols], anchor)

    tx_count = 0
    for account_id in account_ids:
        for i in range(3):
            tx_ts = ref_ts_us - (i * 3600 * 1_000_000)
            tx_type = random.choice(["DEPOSIT", "WITHDRAWAL", "TRADE"])
            amount = round(random.uniform(-5000, 10000), 2)
            if tx_type == "DEPOSIT":
                amount = abs(amount)
            elif tx_type == "WITHDRAWAL":
                amount = -abs(amount)
            write_transaction_ledger_row(
                account_id,
                tx_ts,
                tx_type,
                amount,
                f"seed_tx_{account_id}_{i}",
            )
            tx_count += 1
    print(f"  Created {tx_count} sample transactions in Ledger")

    month_s, month_e = _month_bounds_utc(anchor)
    week_s, week_e = _rolling_week_bounds_utc(anchor)
    sample_acc = str(account_ids[0]) if account_ids else "(none)"

    print("\nBigtable seeding complete!")
    print(f"\nSample user IDs: {user_ids[:3]}")
    print(f"Sample account IDs: {account_ids[:3]}")
    print("\nLedger summary (GET /api/ledger/summary)")
    print(f"  account_id={sample_acc}")
    print(f"  This month:  startDate={month_s}  endDate={month_e}")
    print(f"  Last 7 days: startDate={week_s}  endDate={week_e}")
    print(
        "  Activity (GET /api/ledger/activity) uses the same startDate/endDate range."
    )


def main():
    """Run seed with CLI arguments."""
    parser = argparse.ArgumentParser(description="Seed Bigtable with test data")
    parser.add_argument("--users", type=int, default=10, help="Number of users")
    parser.add_argument("--tickers", type=int, default=20, help="Number of tickers")
    parser.add_argument("--clear", action="store_true", help="Clear existing data")
    parser.add_argument(
        "--as-of",
        type=str,
        default=None,
        metavar="YYYY-MM-DD",
        help="Anchor calendar day in UTC for timestamps and ledger ranges (default: today UTC)",
    )
    args = parser.parse_args()

    ref = _parse_anchor_date(args.as_of) if args.as_of else None

    print("=" * 50)
    print("Seeding Bigtable with Faker test data...")
    print(f"  Users: {args.users}, Tickers: {args.tickers}")
    print("=" * 50)

    seed_bigtable(
        num_users=args.users,
        num_tickers=args.tickers,
        clear=args.clear,
        ref_time=ref,
    )

    print("=" * 50)
    print("Database seeding complete!")
    print("=" * 50)


if __name__ == "__main__":
    main()
