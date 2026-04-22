"""Unit tests for Bigtable-backed market data, orders, holdings, and transactions."""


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

    def test_create_order(self, authed_client, registered_user):
        uid, _ = registered_user
        response = authed_client.post(
            "/orders",
            json={
                "ticker": "AAPL",
                "user_id": uid,
                "account_id": "2000000000",
                "side": "BUY",
                "order_type": "LIMIT",
                "quantity": 10.0,
                "limit_price": 150.00,
            },
        )

        assert response.status_code == 201
        data = response.json()
        assert data["ticker"] == "AAPL"
        assert data["side"] == "BUY"
        assert data["status"] == "PENDING"
        assert data["account_id"] == "2000000000"
        assert data["order_type"] == "LIMIT"
        assert data["filled_qty"] == 0.0

    def test_create_order_invalid_side(self, authed_client, registered_user):
        uid, _ = registered_user
        response = authed_client.post(
            "/orders",
            json={
                "ticker": "AAPL",
                "user_id": uid,
                "account_id": "2000000000",
                "side": "INVALID",
                "order_type": "LIMIT",
                "quantity": 10.0,
                "limit_price": 150.00,
            },
        )

        assert response.status_code == 422

    def test_get_active_orders(self, authed_client, registered_user):
        uid, _ = registered_user
        for i in range(3):
            authed_client.post(
                "/orders",
                json={
                    "ticker": "AAPL",
                    "user_id": uid,
                    "account_id": str(2000000000 + i),
                    "side": "BUY",
                    "order_type": "LIMIT",
                    "quantity": 10.0,
                    "limit_price": 150.00 + i,
                },
            )

        response = authed_client.get("/orders/active?ticker=AAPL")

        assert response.status_code == 200
        data = response.json()
        assert len(data["orders"]) == 3

    def test_get_order_found(self, authed_client, registered_user):
        uid, _ = registered_user
        create_resp = authed_client.post(
            "/orders",
            json={
                "ticker": "AAPL",
                "user_id": uid,
                "account_id": "acc1",
                "side": "BUY",
                "order_type": "LIMIT",
                "quantity": 10.0,
                "limit_price": 150.0,
            },
        )
        assert create_resp.status_code == 201
        created = create_resp.json()

        resp = authed_client.get(f"/orders/AAPL/{created['timestamp']}")
        assert resp.status_code == 200

        data = resp.json()
        assert data["ticker"] == "AAPL"
        assert data["timestamp"] == created["timestamp"]
        assert data["status"] == "PENDING"

    def test_get_order_not_found(self, authed_client):
        resp = authed_client.get("/orders/ZZZ/1700000000000000")
        assert resp.status_code == 404
        assert resp.json()["detail"] == "Order not found"

    def test_get_order_bad_timestamp(self, authed_client):
        resp = authed_client.get("/orders/AAPL/notanumber")
        assert resp.status_code == 422

    def test_delete_order_found(self, authed_client, registered_user):
        uid, _ = registered_user
        create_resp = authed_client.post(
            "/orders",
            json={
                "ticker": "AAPL",
                "user_id": uid,
                "account_id": "acc1",
                "side": "BUY",
                "order_type": "LIMIT",
                "quantity": 10.0,
                "limit_price": 150.0,
            },
        )
        assert create_resp.status_code == 201
        created = create_resp.json()

        resp = authed_client.delete(f"/orders/AAPL/{created['timestamp']}")
        assert resp.status_code == 204

        get_resp = authed_client.get(f"/orders/AAPL/{created['timestamp']}")
        assert get_resp.status_code == 404

    def test_delete_order_not_found(self, authed_client):
        resp = authed_client.delete("/orders/ZZZ/1700000000000000")
        assert resp.status_code == 404
        assert resp.json()["detail"] == "Order not found"

    def test_delete_order_bad_timestamp(self, authed_client):
        resp = authed_client.delete("/orders/AAPL/notanumber")
        assert resp.status_code == 422

    def test_market_order_zero_limit(self, authed_client, registered_user):
        uid, _ = registered_user
        r = authed_client.post(
            "/orders",
            json={
                "ticker": "MSFT",
                "user_id": uid,
                "account_id": "a1",
                "side": "SELL",
                "order_type": "MARKET",
                "quantity": 2.0,
                "limit_price": 0.0,
            },
        )
        assert r.status_code == 201

    def test_patch_order_partial_and_full(self, authed_client, registered_user):
        uid, _ = registered_user
        create = authed_client.post(
            "/orders",
            json={
                "ticker": "NVDA",
                "user_id": uid,
                "account_id": "acc1",
                "side": "BUY",
                "order_type": "LIMIT",
                "quantity": 10.0,
                "limit_price": 100.0,
            },
        )
        assert create.status_code == 201
        ts = create.json()["timestamp"]
        p1 = authed_client.patch(
            f"/orders/NVDA/{ts}/status",
            json={"new_status": "PARTIALLY_FILLED", "filled_qty": 4.0},
        )
        assert p1.status_code == 200
        assert p1.json()["status"] == "PARTIALLY_FILLED"
        assert p1.json()["filled_qty"] == 4.0
        active = authed_client.get("/orders/active?ticker=NVDA")
        assert len(active.json()["orders"]) == 1
        p2 = authed_client.patch(
            f"/orders/NVDA/{ts}/status",
            json={"new_status": "FILLED", "filled_qty": 10.0},
        )
        assert p2.status_code == 200
        assert p2.json()["status"] == "FILLED"
        active2 = authed_client.get("/orders/active?ticker=NVDA")
        assert len(active2.json()["orders"]) == 0

    def test_patch_order_not_found(self, client):
        r = client.patch(
            "/orders/ZZZ/1700000000000000/status",
            json={"new_status": "FILLED", "filled_qty": 1.0},
        )
        assert r.status_code == 404

    def test_patch_order_filled_qty_regress(self, authed_client, registered_user):
        uid, _ = registered_user
        create = authed_client.post(
            "/orders",
            json={
                "ticker": "Y",
                "user_id": uid,
                "account_id": "a",
                "side": "BUY",
                "order_type": "LIMIT",
                "quantity": 10.0,
                "limit_price": 1.0,
            },
        )
        ts = create.json()["timestamp"]
        authed_client.patch(
            f"/orders/Y/{ts}/status",
            json={"new_status": "PARTIALLY_FILLED", "filled_qty": 6.0},
        )
        r = authed_client.patch(
            f"/orders/Y/{ts}/status",
            json={"new_status": "PARTIALLY_FILLED", "filled_qty": 3.0},
        )
        assert r.status_code == 400


class TestHoldingsEndpoints:
    """Test cases for /holdings endpoints."""

    def test_update_holding(self, client):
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

    def test_get_holdings(self, authed_client, registered_user, seed_account):
        uid, _ = registered_user
        seed_account("ACC123", uid)
        for ticker in ["AAPL", "GOOGL", "MSFT"]:
            authed_client.put(
                "/holdings/ACC123",
                json={
                    "ticker": ticker,
                    "quantity": 100.0,
                    "cost_basis": 100.0,
                },
            )

        response = authed_client.get("/holdings/ACC123")

        assert response.status_code == 200
        data = response.json()
        assert data["account_id"] == "ACC123"
        assert len(data["holdings"]) == 3

    def test_get_specific_holding(self, authed_client, registered_user, seed_account):
        uid, _ = registered_user
        seed_account("ACC123", uid)
        authed_client.put(
            "/holdings/ACC123",
            json={
                "ticker": "AAPL",
                "quantity": 50.0,
                "cost_basis": 140.00,
            },
        )

        response = authed_client.get("/holdings/ACC123/AAPL")

        assert response.status_code == 200
        data = response.json()
        assert data["ticker"] == "AAPL"
        assert data["quantity"] == 50.0

    def test_get_nonexistent_holding(
        self, authed_client, registered_user, seed_account
    ):
        uid, _ = registered_user
        seed_account("ACC999", uid)
        response = authed_client.get("/holdings/ACC999/UNKNOWN")

        assert response.status_code == 200
        data = response.json()
        assert data["quantity"] == 0.0


class TestTransactionEndpoints:
    def test_transactions_http_contract_post_and_get_shapes(
        self, authed_client, registered_user, seed_account
    ):
        uid, _ = registered_user
        seed_account("COMPAT", uid)
        post = authed_client.post(
            "/transactions",
            json={
                "account_id": "COMPAT",
                "type": "WITHDRAWAL",
                "amount": -50.0,
                "transaction_id": "compat-tx-1",
            },
        )
        assert post.status_code == 201
        body = post.json()
        assert set(body.keys()) == {
            "account_id",
            "timestamp",
            "type",
            "amount",
            "transaction_id",
        }
        assert isinstance(body["timestamp"], int)
        assert body["account_id"] == "COMPAT"
        assert body["type"] == "WITHDRAWAL"
        assert body["amount"] == -50.0
        assert body["transaction_id"] == "compat-tx-1"

        lst = authed_client.get("/transactions?account_id=COMPAT")
        assert lst.status_code == 200
        out = lst.json()
        assert set(out.keys()) == {"account_id", "transactions", "total"}
        assert out["account_id"] == "COMPAT"
        assert isinstance(out["total"], int)
        assert len(out["transactions"]) == out["total"] == 1
        item = out["transactions"][0]
        assert set(item.keys()) == {
            "account_id",
            "timestamp",
            "type",
            "amount",
            "transaction_id",
        }
        assert item["transaction_id"] == "compat-tx-1"

    def test_transactions_get_limit_query_backward_compatible(
        self, authed_client, registered_user, seed_account
    ):
        uid, _ = registered_user
        seed_account("LIMACC", uid)
        for i in range(5):
            r = authed_client.post(
                "/transactions",
                json={
                    "account_id": "LIMACC",
                    "type": "DEPOSIT",
                    "amount": float(i + 1),
                    "transaction_id": f"lim-{i}",
                },
            )
            assert r.status_code == 201
        r = authed_client.get("/transactions?account_id=LIMACC&limit=2")
        assert r.status_code == 200
        d = r.json()
        assert d["total"] == 2
        assert len(d["transactions"]) == 2

    def test_create_transaction(self, client):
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

    def test_get_transactions_missing_account_id_422(self, authed_client):
        r = authed_client.get("/transactions")
        assert r.status_code == 422

    def test_get_transactions_invalid_limit_422(self, authed_client):
        r = authed_client.get("/transactions?account_id=x&limit=not-a-number")
        assert r.status_code == 422
        r2 = authed_client.get("/transactions?account_id=x&limit=0")
        assert r2.status_code == 422
        r3 = authed_client.get("/transactions?account_id=x&limit=5000")
        assert r3.status_code == 422

    def test_get_transactions(self, authed_client, registered_user, seed_account):
        uid, _ = registered_user
        seed_account("ACC123", uid)
        for i in range(3):
            authed_client.post(
                "/transactions",
                json={
                    "account_id": "ACC123",
                    "type": "TRADE",
                    "amount": 100.00 * (i + 1),
                    "transaction_id": f"TXN{i}",
                },
            )

        response = authed_client.get("/transactions?account_id=ACC123")

        assert response.status_code == 200
        data = response.json()
        assert data["account_id"] == "ACC123"
        assert len(data["transactions"]) == 3

    def test_post_transactions_unified_with_ledger(
        self, authed_client, registered_user, seed_account
    ):
        from datetime import datetime, timezone

        uid, _ = registered_user
        seed_account("UNIFY1", uid)
        today = datetime.now(timezone.utc).date().isoformat()
        tx_id = "unified-tx-001"
        c = authed_client.post(
            "/transactions",
            json={
                "account_id": "UNIFY1",
                "type": "DEPOSIT",
                "amount": 25.0,
                "transaction_id": tx_id,
            },
        )
        assert c.status_code == 201

        act = authed_client.get(
            "/api/ledger/activity",
            params={
                "account_id": "UNIFY1",
                "startDate": today,
                "endDate": today,
            },
        )
        assert act.status_code == 200
        ids = [x["id"] for x in act.json()["items"]]
        assert tx_id in ids

        detail = authed_client.get(f"/api/ledger/activity/{tx_id}")
        assert detail.status_code == 200
        assert detail.json()["id"] == tx_id
        assert detail.json()["type"] == "DEPOSIT"
