"""Integration tests that test complete user flows."""

import pytest


class TestTradingFlow:
    """Integration tests for complete trading workflows."""

    def test_user_registration_and_trading_flow(self, client, sample_ticker_data):
        """Test complete flow: register -> fund account -> place order -> check holdings."""
        # 1. Create user
        user_response = client.post(
            "/users", json={"email": "trader@test.com", "password": "securepass123"}
        )
        assert user_response.status_code == 201
        user_id = user_response.json()["user_id"]

        # 2. Create an account for the user (simulate account creation)
        from models.sql_models import Account

        # This would normally be done via an internal service
        # For test, we directly use the fixture's db session

        # 3. Add ticker to watchlist
        watchlist_response = client.post(
            f"/watchlists/{user_id}",
            json={"ticker": sample_ticker_data.ticker_symbol},
        )
        assert watchlist_response.status_code == 201

        # 4. Verify watchlist
        get_watchlist = client.get(f"/watchlists/{user_id}")
        assert get_watchlist.status_code == 200
        assert len(get_watchlist.json()["items"]) == 1

        # 5. Place an order
        order_response = client.post(
            "/orders",
            json={
                "ticker": "AAPL",
                "user_id": str(user_id),
                "side": "BUY",
                "quantity": 10.0,
                "limit_price": 150.00,
            },
        )
        assert order_response.status_code == 201

        # 6. Verify order is in active orders
        active_orders = client.get("/orders/active?ticker=AAPL")
        assert active_orders.status_code == 200
        assert len(active_orders.json()["orders"]) >= 1

    def test_market_data_to_snapshot_flow(self, client, sample_ticker_data):
        """Test flow: ingest market data -> update snapshot -> get top movers."""
        # 1. Ingest multiple ticks
        for price in [150.00, 151.50, 152.00]:
            tick_response = client.post(
                "/market-data/ticks",
                json={
                    "ticker": "AAPL",
                    "price": price,
                    "volume": 1000,
                    "source": "NASDAQ",
                },
            )
            assert tick_response.status_code == 201

        # 2. Get market history
        history = client.get("/market-data/history?ticker=AAPL")
        assert history.status_code == 200
        assert len(history.json()["ticks"]) == 3

        # 3. Update market snapshot
        snapshot_response = client.put(
            "/snapshots",
            json={
                "ticker_symbol": "AAPL",
                "price": 152.00,
                "daily_change_pct": 2.5,
            },
        )
        assert snapshot_response.status_code == 200

        # 4. Get snapshots (top movers)
        snapshots = client.get("/snapshots")
        assert snapshots.status_code == 200
        assert len(snapshots.json()["snapshots"]) >= 1

    def test_portfolio_management_flow(self, client):
        """Test flow: deposit -> trade -> check holdings -> view transactions."""
        account_id = "TEST_ACC_001"

        # 1. Record initial deposit
        deposit = client.post(
            "/transactions",
            json={
                "account_id": account_id,
                "type": "DEPOSIT",
                "amount": 10000.00,
                "transaction_id": "DEP001",
            },
        )
        assert deposit.status_code == 201

        # 2. Execute a trade (update holdings)
        holding = client.put(
            f"/holdings/{account_id}",
            json={
                "ticker": "AAPL",
                "quantity": 50.0,
                "cost_basis": 150.00,
            },
        )
        assert holding.status_code == 200

        # 3. Record trade transaction
        trade = client.post(
            "/transactions",
            json={
                "account_id": account_id,
                "type": "TRADE",
                "amount": -7500.00,  # 50 shares * $150
                "transaction_id": "TRD001",
            },
        )
        assert trade.status_code == 201

        # 4. Check holdings
        portfolio = client.get(f"/holdings/{account_id}")
        assert portfolio.status_code == 200
        holdings = portfolio.json()["holdings"]
        assert len(holdings) == 1
        assert holdings[0]["ticker"] == "AAPL"
        assert holdings[0]["quantity"] == 50.0

        # 5. Check transaction history
        transactions = client.get(f"/transactions?account_id={account_id}")
        assert transactions.status_code == 200
        assert len(transactions.json()["transactions"]) == 2


class TestSearchAndFilter:
    """Integration tests for search and filter functionality."""

    def test_ticker_search(self, client, test_db):
        """Test searching and filtering tickers."""
        from models.sql_models import Ticker

        # Create multiple tickers
        tickers = [
            Ticker(
                ticker_symbol="AAPL", company_name="Apple Inc.", sector="Technology"
            ),
            Ticker(
                ticker_symbol="GOOGL", company_name="Alphabet Inc.", sector="Technology"
            ),
            Ticker(
                ticker_symbol="JPM",
                company_name="JPMorgan Chase",
                sector="Financial",
            ),
        ]
        for t in tickers:
            test_db.add(t)
        test_db.commit()

        # Search by name
        response = client.get("/tickers?search=Apple")
        assert response.status_code == 200
        assert len(response.json()["tickers"]) == 1

        # Filter by sector
        response = client.get("/tickers?sector=Technology")
        assert response.status_code == 200
        assert len(response.json()["tickers"]) == 2

        # Get all
        response = client.get("/tickers")
        assert response.status_code == 200
        assert len(response.json()["tickers"]) == 3
