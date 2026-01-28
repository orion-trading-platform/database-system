"""Unit tests for Bigtable-backed endpoints (market data, orders, holdings, transactions)."""

import pytest


class TestMarketDataEndpoints:
    """Test cases for /market-data endpoints."""

    def test_create_tick(self, client):
        """Test ingesting a market data tick."""
        response = client.post(
            "/market-data/ticks",
            json={
                "ticker": "AAPL",
                "price": 150.25,
                "volume": 1000,
                "source": "NASDAQ",
            },
        )

        assert response.status_code == 201
        data = response.json()
        assert data["ticker"] == "AAPL"
        assert data["price"] == 150.25
        assert data["volume"] == 1000
        assert "timestamp" in data

    def test_get_market_history(self, client):
        """Test getting market history."""
        # Create some ticks first
        for i in range(3):
            client.post(
                "/market-data/ticks",
                json={
                    "ticker": "AAPL",
                    "price": 150.0 + i,
                    "volume": 1000 + i * 100,
                    "source": "NASDAQ",
                },
            )

        response = client.get("/market-data/history?ticker=AAPL&limit=10")

        assert response.status_code == 200
        data = response.json()
        assert data["ticker"] == "AAPL"
        assert len(data["ticks"]) == 3


class TestOrderEndpoints:
    """Test cases for /orders endpoints."""

    def test_create_order(self, client):
        """Test placing a new order."""
        response = client.post(
            "/orders",
            json={
                "ticker": "AAPL",
                "user_id": "user123",
                "side": "BUY",
                "quantity": 10.0,
                "limit_price": 150.00,
            },
        )

        assert response.status_code == 201
        data = response.json()
        assert data["ticker"] == "AAPL"
        assert data["side"] == "BUY"
        assert data["status"] == "PENDING"

    def test_create_order_invalid_side(self, client):
        """Test order with invalid side returns 422."""
        response = client.post(
            "/orders",
            json={
                "ticker": "AAPL",
                "user_id": "user123",
                "side": "INVALID",
                "quantity": 10.0,
                "limit_price": 150.00,
            },
        )

        assert response.status_code == 422

    def test_get_active_orders(self, client):
        """Test getting active orders."""
        # Create some orders
        for i in range(3):
            client.post(
                "/orders",
                json={
                    "ticker": "AAPL",
                    "user_id": f"user{i}",
                    "side": "BUY",
                    "quantity": 10.0,
                    "limit_price": 150.00 + i,
                },
            )

        response = client.get("/orders/active?ticker=AAPL")

        assert response.status_code == 200
        data = response.json()
        assert len(data["orders"]) == 3


class TestHoldingsEndpoints:
    """Test cases for /holdings endpoints."""

    def test_update_holding(self, client):
        """Test updating a holding."""
        response = client.put(
            "/holdings/ACC123",
            json={
                "ticker": "AAPL",
                "quantity": 100.0,
                "cost_basis": 145.50,
            },
        )

        assert response.status_code == 200
        data = response.json()
        assert data["ticker"] == "AAPL"
        assert data["quantity"] == 100.0
        assert data["cost_basis"] == 145.50

    def test_get_holdings(self, client):
        """Test getting portfolio holdings."""
        # Create some holdings
        for ticker in ["AAPL", "GOOGL", "MSFT"]:
            client.put(
                "/holdings/ACC123",
                json={
                    "ticker": ticker,
                    "quantity": 100.0,
                    "cost_basis": 100.0,
                },
            )

        response = client.get("/holdings/ACC123")

        assert response.status_code == 200
        data = response.json()
        assert data["account_id"] == "ACC123"
        assert len(data["holdings"]) == 3

    def test_get_specific_holding(self, client):
        """Test getting a specific holding."""
        # Create holding
        client.put(
            "/holdings/ACC123",
            json={
                "ticker": "AAPL",
                "quantity": 50.0,
                "cost_basis": 140.00,
            },
        )

        response = client.get("/holdings/ACC123/AAPL")

        assert response.status_code == 200
        data = response.json()
        assert data["ticker"] == "AAPL"
        assert data["quantity"] == 50.0

    def test_get_nonexistent_holding(self, client):
        """Test getting non-existent holding returns zero."""
        response = client.get("/holdings/ACC999/UNKNOWN")

        assert response.status_code == 200
        data = response.json()
        assert data["quantity"] == 0.0


class TestTransactionEndpoints:
    """Test cases for /transactions endpoints."""

    def test_create_transaction(self, client):
        """Test recording a transaction."""
        response = client.post(
            "/transactions",
            json={
                "account_id": "ACC123",
                "type": "DEPOSIT",
                "amount": 1000.00,
                "transaction_id": "TXN001",
            },
        )

        assert response.status_code == 201
        data = response.json()
        assert data["account_id"] == "ACC123"
        assert data["type"] == "DEPOSIT"
        assert data["amount"] == 1000.00

    def test_create_transaction_invalid_type(self, client):
        """Test transaction with invalid type returns 422."""
        response = client.post(
            "/transactions",
            json={
                "account_id": "ACC123",
                "type": "INVALID",
                "amount": 100.00,
                "transaction_id": "TXN001",
            },
        )

        assert response.status_code == 422

    def test_get_transactions(self, client):
        """Test getting transaction history."""
        # Create some transactions
        for i in range(3):
            client.post(
                "/transactions",
                json={
                    "account_id": "ACC123",
                    "type": "TRADE",
                    "amount": 100.00 * (i + 1),
                    "transaction_id": f"TXN{i}",
                },
            )

        response = client.get("/transactions?account_id=ACC123")

        assert response.status_code == 200
        data = response.json()
        assert data["account_id"] == "ACC123"
        assert len(data["transactions"]) == 3
