"""Tests for /holdings HTTP endpoints."""


class TestGetHoldings:
    def test_empty_portfolio(self, authed_client, registered_user, seed_account):
        uid, _ = registered_user
        seed_account("acc_empty", uid)
        response = authed_client.get("/holdings/acc_empty")
        assert response.status_code == 200
        data = response.json()
        assert data["account_id"] == "acc_empty"
        assert data["holdings"] == []

    def test_portfolio_after_upsert(self, authed_client, registered_user, seed_account):
        uid, _ = registered_user
        seed_account("acc1", uid)
        authed_client.put(
            "/holdings/acc1",
            json={"ticker": "AAPL", "quantity": 10.0, "cost_basis": 150.0},
        )
        response = authed_client.get("/holdings/acc1")
        assert response.status_code == 200
        data = response.json()
        assert data["account_id"] == "acc1"
        assert len(data["holdings"]) == 1
        assert data["holdings"][0]["ticker"] == "AAPL"

    def test_portfolio_multiple_holdings(
        self, authed_client, registered_user, seed_account
    ):
        uid, _ = registered_user
        seed_account("acc2", uid)
        for ticker in ["AAPL", "TSLA", "GOOG"]:
            authed_client.put(
                "/holdings/acc2",
                json={"ticker": ticker, "quantity": 5.0, "cost_basis": 100.0},
            )
        response = authed_client.get("/holdings/acc2")
        assert response.status_code == 200
        assert len(response.json()["holdings"]) == 3

    def test_portfolio_isolation_between_accounts(
        self, authed_client, registered_user, seed_account
    ):
        uid, _ = registered_user
        seed_account("acc_a", uid)
        seed_account("acc_b", uid)
        authed_client.put(
            "/holdings/acc_a",
            json={"ticker": "AAPL", "quantity": 10.0, "cost_basis": 150.0},
        )
        response = authed_client.get("/holdings/acc_b")
        assert response.json()["holdings"] == []


class TestUpsertHolding:
    def test_upsert_creates_holding(self, client):
        response = client.put(
            "/holdings/acc1",
            json={"ticker": "AAPL", "quantity": 10.0, "cost_basis": 150.0},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["ticker"] == "AAPL"
        assert data["quantity"] == 10.0
        assert data["cost_basis"] == 150.0

    def test_upsert_updates_existing_holding(self, client):
        client.put(
            "/holdings/acc1",
            json={"ticker": "AAPL", "quantity": 10.0, "cost_basis": 150.0},
        )
        response = client.put(
            "/holdings/acc1",
            json={"ticker": "AAPL", "quantity": 20.0, "cost_basis": 160.0},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["quantity"] == 20.0
        assert data["cost_basis"] == 160.0

    def test_upsert_zero_quantity(self, client):
        response = client.put(
            "/holdings/acc1",
            json={"ticker": "AAPL", "quantity": 0.0, "cost_basis": 0.0},
        )
        assert response.status_code == 200
        assert response.json()["quantity"] == 0.0

    def test_upsert_missing_ticker_rejected(self, client):
        response = client.put(
            "/holdings/acc1",
            json={"quantity": 10.0, "cost_basis": 150.0},
        )
        assert response.status_code == 422

    def test_upsert_ticker_too_long_rejected(self, client):
        response = client.put(
            "/holdings/acc1",
            json={"ticker": "TOOLONGNAME", "quantity": 10.0, "cost_basis": 150.0},
        )
        assert response.status_code == 422


class TestGetSingleHolding:
    def test_get_holding_found(self, authed_client, registered_user, seed_account):
        uid, _ = registered_user
        seed_account("acc1", uid)
        authed_client.put(
            "/holdings/acc1",
            json={"ticker": "AAPL", "quantity": 7.5, "cost_basis": 200.0},
        )
        response = authed_client.get("/holdings/acc1/AAPL")
        assert response.status_code == 200
        data = response.json()
        assert data["ticker"] == "AAPL"
        assert data["quantity"] == 7.5
        assert data["cost_basis"] == 200.0

    def test_get_holding_not_found_returns_zero(
        self, authed_client, registered_user, seed_account
    ):
        uid, _ = registered_user
        seed_account("acc_x", uid)
        response = authed_client.get("/holdings/acc_x/MSFT")
        assert response.status_code == 200
        data = response.json()
        assert data["ticker"] == "MSFT"
        assert data["quantity"] == 0.0
        assert data["cost_basis"] == 0.0
