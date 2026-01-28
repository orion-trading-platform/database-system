"""Unit tests for account endpoints."""

import pytest
from models.sql_models import Account, User


class TestAccountEndpoints:
    """Test cases for /accounts endpoints."""

    @pytest.fixture
    def user_with_account(self, test_db):
        """Create a user with an account."""
        user = User(
            email="trader@example.com",
            password_hash="hashed_password",
        )
        test_db.add(user)
        test_db.commit()

        account = Account(
            user_id=user.user_id,
            balance=1000.00,
            currency="USD",
            version=1,
        )
        test_db.add(account)
        test_db.commit()
        test_db.refresh(account)

        return {"user": user, "account": account}

    def test_get_balance(self, client, user_with_account):
        """Test getting account balance."""
        account_id = user_with_account["account"].account_id

        response = client.get(f"/accounts/{account_id}/balance")

        assert response.status_code == 200
        data = response.json()
        assert float(data["balance"]) == 1000.00
        assert data["currency"] == "USD"
        assert data["version"] == 1

    def test_get_balance_not_found(self, client):
        """Test getting balance for non-existent account."""
        response = client.get("/accounts/99999/balance")

        assert response.status_code == 404

    def test_update_balance_add_funds(self, client, user_with_account):
        """Test adding funds to account."""
        account_id = user_with_account["account"].account_id

        response = client.patch(
            f"/accounts/{account_id}/balance",
            json={"amount": 500.00, "version": 1},
        )

        assert response.status_code == 200
        data = response.json()
        assert float(data["balance"]) == 1500.00
        assert data["version"] == 2  # Version incremented

    def test_update_balance_withdraw_funds(self, client, user_with_account):
        """Test withdrawing funds from account."""
        account_id = user_with_account["account"].account_id

        response = client.patch(
            f"/accounts/{account_id}/balance",
            json={"amount": -200.00, "version": 1},
        )

        assert response.status_code == 200
        data = response.json()
        assert float(data["balance"]) == 800.00

    def test_update_balance_version_conflict(self, client, user_with_account):
        """Test version conflict returns 409."""
        account_id = user_with_account["account"].account_id

        response = client.patch(
            f"/accounts/{account_id}/balance",
            json={"amount": 100.00, "version": 99},  # Wrong version
        )

        assert response.status_code == 409
        assert "conflict" in response.json()["detail"].lower()

    def test_update_balance_insufficient_funds(self, client, user_with_account):
        """Test withdrawal exceeding balance returns 400."""
        account_id = user_with_account["account"].account_id

        response = client.patch(
            f"/accounts/{account_id}/balance",
            json={"amount": -5000.00, "version": 1},  # More than balance
        )

        assert response.status_code == 400
        assert "insufficient" in response.json()["detail"].lower()
