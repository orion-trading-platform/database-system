"""Unit tests for account endpoints (Bigtable)."""

import time

import pytest

from database import bigtable as bt


@pytest.fixture
def user_with_account(auth_service):
    """Register a user via auth service and create an account. Returns user_id, account_id, token."""
    email = f"trader_{int(time.time() * 1_000_000)}@example.com"
    password = "testpass123"
    user = auth_service.register(email, password)
    user_id = user.user_id
    token = auth_service.login(email, password).access_token

    account_id = str(int(time.time() * 1_000_000) + 1)
    account_key = bt.create_row_key("account", account_id)
    bt.write_row(
        bt.TABLE_ACCOUNTS,
        account_key,
        {
            "user_id": user_id,
            "balance": 1000.0,
            "currency": "USD",
            "version": 1,
        },
    )

    return {"user_id": user_id, "account_id": account_id, "token": token}


class TestAccountEndpoints:
    """Test cases for /accounts endpoints."""

    def test_get_balance(self, client, user_with_account):
        account_id = user_with_account["account_id"]
        token = user_with_account["token"]

        response = client.get(
            f"/accounts/{account_id}/balance",
            headers={"Authorization": f"Bearer {token}"},
        )

        assert response.status_code == 200
        data = response.json()
        assert float(data["balance"]) == 1000.00
        assert data["currency"] == "USD"
        assert data["version"] == 1

    def test_get_balance_not_found(self, client, user_with_account):
        token = user_with_account["token"]
        response = client.get(
            "/accounts/99999/balance",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 404

    def test_update_balance_add_funds(self, client, user_with_account):
        account_id = user_with_account["account_id"]

        response = client.patch(
            f"/accounts/{account_id}/balance",
            json={"amount": 500.00, "version": 1},
        )

        assert response.status_code == 200
        data = response.json()
        assert float(data["balance"]) == 1500.00
        assert data["version"] == 2

    def test_update_balance_withdraw_funds(self, client, user_with_account):
        account_id = user_with_account["account_id"]

        response = client.patch(
            f"/accounts/{account_id}/balance",
            json={"amount": -200.00, "version": 1},
        )

        assert response.status_code == 200
        data = response.json()
        assert float(data["balance"]) == 800.00

    def test_update_balance_version_conflict(self, client, user_with_account):
        account_id = user_with_account["account_id"]

        response = client.patch(
            f"/accounts/{account_id}/balance",
            json={"amount": 100.00, "version": 99},
        )

        assert response.status_code == 409
        assert "conflict" in response.json()["detail"].lower()

    def test_update_balance_insufficient_funds(self, client, user_with_account):
        account_id = user_with_account["account_id"]

        response = client.patch(
            f"/accounts/{account_id}/balance",
            json={"amount": -5000.00, "version": 1},
        )

        assert response.status_code == 400
        assert "insufficient" in response.json()["detail"].lower()


class TestDepositEndpoint:
    """Test cases for POST /accounts/{account_id}/deposit."""

    def test_deposit_returns_200(self, client, user_with_account):
        account_id = user_with_account["account_id"]
        response = client.post(
            f"/accounts/{account_id}/deposit", json={"amount": "200.00"}
        )
        assert response.status_code == 200

    def test_deposit_increases_balance(self, client, user_with_account):
        account_id = user_with_account["account_id"]
        response = client.post(
            f"/accounts/{account_id}/deposit", json={"amount": "250.00"}
        )
        data = response.json()
        assert float(data["balance"]) == 1250.00

    def test_deposit_increments_version(self, client, user_with_account):
        account_id = user_with_account["account_id"]
        response = client.post(
            f"/accounts/{account_id}/deposit", json={"amount": "100.00"}
        )
        assert response.json()["version"] == 2

    def test_deposit_multiple_times(self, client, user_with_account):
        account_id = user_with_account["account_id"]
        client.post(f"/accounts/{account_id}/deposit", json={"amount": "100.00"})
        client.post(f"/accounts/{account_id}/deposit", json={"amount": "100.00"})
        response = client.post(
            f"/accounts/{account_id}/deposit", json={"amount": "100.00"}
        )
        assert float(response.json()["balance"]) == 1300.00
        assert response.json()["version"] == 4

    def test_deposit_account_not_found(self, client):
        response = client.post("/accounts/99999/deposit", json={"amount": "100.00"})
        assert response.status_code == 404

    def test_deposit_zero_rejected(self, client, user_with_account):
        account_id = user_with_account["account_id"]
        response = client.post(f"/accounts/{account_id}/deposit", json={"amount": "0"})
        assert response.status_code == 422

    def test_deposit_negative_rejected(self, client, user_with_account):
        account_id = user_with_account["account_id"]
        response = client.post(
            f"/accounts/{account_id}/deposit", json={"amount": "-50.00"}
        )
        assert response.status_code == 422

    def test_deposit_records_in_ledger(self, client, user_with_account):
        account_id = user_with_account["account_id"]
        token = user_with_account["token"]
        client.post(f"/accounts/{account_id}/deposit", json={"amount": "500.00"})
        txns = client.get(
            f"/transactions?account_id={account_id}",
            headers={"Authorization": f"Bearer {token}"},
        ).json()
        assert txns["total"] >= 1
        assert any(
            t["type"] == "DEPOSIT" and t["amount"] == 500.0
            for t in txns["transactions"]
        )

    def test_deposit_returns_correct_currency(self, client, user_with_account):
        account_id = user_with_account["account_id"]
        response = client.post(
            f"/accounts/{account_id}/deposit", json={"amount": "100.00"}
        )
        assert response.json()["currency"] == "USD"
