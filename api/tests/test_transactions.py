"""Tests for /transactions HTTP endpoints."""

import uuid

import pytest


def _tx(account_id: str = "acc1", tx_type: str = "DEPOSIT", amount: float = 100.0, tx_id: str | None = None):
    return {
        "account_id": account_id,
        "type": tx_type,
        "amount": amount,
        "transaction_id": tx_id or str(uuid.uuid4()),
    }


class TestCreateTransaction:
    def test_create_deposit_returns_201(self, client):
        response = client.post("/transactions", json=_tx(tx_type="DEPOSIT"))
        assert response.status_code == 201

    def test_create_deposit_response_fields(self, client):
        tid = str(uuid.uuid4())
        response = client.post("/transactions", json=_tx(tx_type="DEPOSIT", amount=500.0, tx_id=tid))
        data = response.json()
        assert data["account_id"] == "acc1"
        assert data["type"] == "DEPOSIT"
        assert data["amount"] == 500.0
        assert data["transaction_id"] == tid
        assert "timestamp" in data
        assert data["timestamp"] > 0

    def test_create_withdrawal(self, client):
        response = client.post("/transactions", json=_tx(tx_type="WITHDRAWAL", amount=50.0))
        assert response.status_code == 201
        assert response.json()["type"] == "WITHDRAWAL"

    def test_create_trade(self, client):
        response = client.post("/transactions", json=_tx(tx_type="TRADE", amount=1000.0))
        assert response.status_code == 201
        assert response.json()["type"] == "TRADE"

    def test_invalid_type_rejected(self, client):
        response = client.post("/transactions", json=_tx(tx_type="REFUND"))
        assert response.status_code == 422

    def test_missing_account_id_rejected(self, client):
        response = client.post(
            "/transactions",
            json={"type": "DEPOSIT", "amount": 100.0, "transaction_id": "abc"},
        )
        assert response.status_code == 422

    def test_missing_transaction_id_rejected(self, client):
        response = client.post(
            "/transactions",
            json={"account_id": "acc1", "type": "DEPOSIT", "amount": 100.0},
        )
        assert response.status_code == 422


class TestGetTransactions:
    def test_empty_returns_empty_list(self, client):
        response = client.get("/transactions?account_id=acc1")
        assert response.status_code == 200
        data = response.json()
        assert data["account_id"] == "acc1"
        assert data["transactions"] == []
        assert data["total"] == 0

    def test_missing_account_id_rejected(self, client):
        response = client.get("/transactions")
        assert response.status_code == 422

    def test_returns_created_transaction(self, client):
        tid = str(uuid.uuid4())
        client.post("/transactions", json=_tx(account_id="acc1", tx_type="DEPOSIT", tx_id=tid))

        response = client.get("/transactions?account_id=acc1")
        data = response.json()
        assert data["total"] == 1
        assert data["transactions"][0]["transaction_id"] == tid

    def test_multiple_transactions(self, client):
        for _ in range(3):
            client.post("/transactions", json=_tx(account_id="acc1", tx_type="DEPOSIT"))

        response = client.get("/transactions?account_id=acc1")
        assert response.json()["total"] == 3

    def test_account_isolation(self, client):
        client.post("/transactions", json=_tx(account_id="acc_a"))
        client.post("/transactions", json=_tx(account_id="acc_b"))

        response = client.get("/transactions?account_id=acc_a")
        assert response.json()["total"] == 1
        assert response.json()["transactions"][0]["account_id"] == "acc_a"

    def test_deduplication_by_transaction_id(self, client):
        # Same transaction_id posted twice should appear only once
        tid = str(uuid.uuid4())
        client.post("/transactions", json=_tx(account_id="acc1", tx_id=tid))
        client.post("/transactions", json=_tx(account_id="acc1", tx_id=tid))

        response = client.get("/transactions?account_id=acc1")
        assert response.json()["total"] == 1

    def test_sorted_newest_first(self, client):
        for _ in range(3):
            client.post("/transactions", json=_tx(account_id="acc1"))

        response = client.get("/transactions?account_id=acc1")
        timestamps = [t["timestamp"] for t in response.json()["transactions"]]
        assert timestamps == sorted(timestamps, reverse=True)

    def test_limit_param(self, client):
        for _ in range(5):
            client.post("/transactions", json=_tx(account_id="acc1"))

        response = client.get("/transactions?account_id=acc1&limit=2")
        assert len(response.json()["transactions"]) == 2
