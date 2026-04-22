"""Tests for /transactions HTTP endpoints."""

import uuid


def _tx(
    account_id: str = "acc1",
    tx_type: str = "DEPOSIT",
    amount: float = 100.0,
    tx_id: str | None = None,
    failure_reason: str | None = None,
):
    body = {
        "account_id": account_id,
        "type": tx_type,
        "amount": amount,
        "transaction_id": tx_id or str(uuid.uuid4()),
    }
    if failure_reason is not None:
        body["failure_reason"] = failure_reason
    return body


class TestCreateTransaction:
    def test_create_deposit_returns_201(self, client):
        response = client.post("/transactions", json=_tx(tx_type="DEPOSIT"))
        assert response.status_code == 201

    def test_create_deposit_response_fields(self, client):
        tid = str(uuid.uuid4())
        response = client.post(
            "/transactions", json=_tx(tx_type="DEPOSIT", amount=500.0, tx_id=tid)
        )
        data = response.json()
        assert data["account_id"] == "acc1"
        assert data["type"] == "DEPOSIT"
        assert data["amount"] == 500.0
        assert data["transaction_id"] == tid
        assert "timestamp" in data
        assert data["timestamp"] > 0

    def test_create_withdrawal(self, client):
        response = client.post(
            "/transactions", json=_tx(tx_type="WITHDRAWAL", amount=50.0)
        )
        assert response.status_code == 201
        assert response.json()["type"] == "WITHDRAWAL"

    def test_create_trade(self, client):
        response = client.post(
            "/transactions", json=_tx(tx_type="TRADE", amount=1000.0)
        )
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
    def test_empty_returns_empty_list(
        self, authed_client, registered_user, seed_account
    ):
        uid, _ = registered_user
        seed_account("acc1", uid)
        response = authed_client.get("/transactions?account_id=acc1")
        assert response.status_code == 200
        data = response.json()
        assert data["account_id"] == "acc1"
        assert data["transactions"] == []
        assert data["total"] == 0

    def test_missing_account_id_rejected(self, authed_client):
        response = authed_client.get("/transactions")
        assert response.status_code == 422

    def test_returns_created_transaction(
        self, authed_client, registered_user, seed_account
    ):
        uid, _ = registered_user
        seed_account("acc1", uid)
        tid = str(uuid.uuid4())
        authed_client.post(
            "/transactions", json=_tx(account_id="acc1", tx_type="DEPOSIT", tx_id=tid)
        )
        response = authed_client.get("/transactions?account_id=acc1")
        data = response.json()
        assert data["total"] == 1
        assert data["transactions"][0]["transaction_id"] == tid

    def test_multiple_transactions(self, authed_client, registered_user, seed_account):
        uid, _ = registered_user
        seed_account("acc1", uid)
        for _ in range(3):
            authed_client.post(
                "/transactions", json=_tx(account_id="acc1", tx_type="DEPOSIT")
            )
        response = authed_client.get("/transactions?account_id=acc1")
        assert response.json()["total"] == 3

    def test_account_isolation(self, authed_client, registered_user, seed_account):
        uid, _ = registered_user
        seed_account("acc_a", uid)
        authed_client.post("/transactions", json=_tx(account_id="acc_a"))
        authed_client.post("/transactions", json=_tx(account_id="acc_b"))
        response = authed_client.get("/transactions?account_id=acc_a")
        assert response.json()["total"] == 1
        assert response.json()["transactions"][0]["account_id"] == "acc_a"

    def test_deduplication_by_transaction_id(
        self, authed_client, registered_user, seed_account
    ):
        uid, _ = registered_user
        seed_account("acc1", uid)
        tid = str(uuid.uuid4())
        authed_client.post("/transactions", json=_tx(account_id="acc1", tx_id=tid))
        authed_client.post("/transactions", json=_tx(account_id="acc1", tx_id=tid))
        response = authed_client.get("/transactions?account_id=acc1")
        assert response.json()["total"] == 1

    def test_sorted_newest_first(self, authed_client, registered_user, seed_account):
        uid, _ = registered_user
        seed_account("acc1", uid)
        for _ in range(3):
            authed_client.post("/transactions", json=_tx(account_id="acc1"))
        response = authed_client.get("/transactions?account_id=acc1")
        timestamps = [t["timestamp"] for t in response.json()["transactions"]]
        assert timestamps == sorted(timestamps, reverse=True)

    def test_limit_param(self, authed_client, registered_user, seed_account):
        uid, _ = registered_user
        seed_account("acc1", uid)
        for _ in range(5):
            authed_client.post("/transactions", json=_tx(account_id="acc1"))
        response = authed_client.get("/transactions?account_id=acc1&limit=2")
        assert len(response.json()["transactions"]) == 2


class TestRejectedTransaction:
    def test_create_rejected_returns_201(self, client):
        response = client.post(
            "/transactions",
            json=_tx(
                tx_type="REJECTED",
                amount=1000.0,
                failure_reason="Insufficient funds",
            ),
        )
        assert response.status_code == 201

    def test_rejected_response_echoes_type(self, client):
        tid = str(uuid.uuid4())
        response = client.post(
            "/transactions",
            json=_tx(
                tx_type="REJECTED",
                amount=500.0,
                tx_id=tid,
                failure_reason="Insufficient shares",
            ),
        )
        data = response.json()
        assert data["type"] == "REJECTED"
        assert data["transaction_id"] == tid

    def test_rejected_without_failure_reason_is_422(self, client):
        response = client.post("/transactions", json=_tx(tx_type="REJECTED"))
        assert response.status_code == 422

    def test_rejected_with_blank_failure_reason_is_422(self, client):
        response = client.post(
            "/transactions",
            json=_tx(tx_type="REJECTED", failure_reason="   "),
        )
        assert response.status_code == 422

    def test_rejected_appears_in_get_transactions(
        self, authed_client, registered_user, seed_account
    ):
        uid, _ = registered_user
        seed_account("rej_acc", uid)
        tid = str(uuid.uuid4())
        authed_client.post(
            "/transactions",
            json=_tx(
                account_id="rej_acc",
                tx_type="REJECTED",
                amount=250.0,
                tx_id=tid,
                failure_reason="Insufficient funds",
            ),
        )
        response = authed_client.get("/transactions?account_id=rej_acc")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert data["transactions"][0]["type"] == "REJECTED"
        assert data["transactions"][0]["transaction_id"] == tid

    def test_rejected_activity_detail_exposes_failure_reason(
        self, authed_client, registered_user, seed_account
    ):
        uid, _ = registered_user
        seed_account("rej_acc2", uid)
        tid = str(uuid.uuid4())
        resp = authed_client.post(
            "/transactions",
            json=_tx(
                account_id="rej_acc2",
                tx_type="REJECTED",
                amount=1234.5,
                tx_id=tid,
                failure_reason="Insufficient funds",
            ),
        )
        assert resp.status_code == 201

        detail = authed_client.get(f"/api/ledger/activity/{tid}")
        assert detail.status_code == 200
        d = detail.json()
        assert d["id"] == tid
        assert d["type"] == "REJECTED"
        assert d["status"] == "REJECTED"
        assert d["failureReason"] == "Insufficient funds"

    def test_non_rejected_does_not_set_failure_reason(
        self, authed_client, registered_user, seed_account
    ):
        uid, _ = registered_user
        seed_account("ok_acc", uid)
        tid = str(uuid.uuid4())
        resp = authed_client.post(
            "/transactions",
            json=_tx(
                account_id="ok_acc",
                tx_type="DEPOSIT",
                amount=200.0,
                tx_id=tid,
            ),
        )
        assert resp.status_code == 201

        detail = authed_client.get(f"/api/ledger/activity/{tid}")
        assert detail.status_code == 200
        d = detail.json()
        assert d["status"] == "COMPLETED"
        assert d["failureReason"] is None

    def test_failure_reason_stored_for_non_rejected_if_provided(
        self, authed_client, registered_user, seed_account
    ):
        uid, _ = registered_user
        seed_account("edge_acc", uid)
        tid = str(uuid.uuid4())
        resp = authed_client.post(
            "/transactions",
            json=_tx(
                account_id="edge_acc",
                tx_type="TRADE",
                amount=10.0,
                tx_id=tid,
                failure_reason="partial fill note",
            ),
        )
        assert resp.status_code == 201

        detail = authed_client.get(f"/api/ledger/activity/{tid}")
        assert detail.status_code == 200
        assert detail.json()["failureReason"] == "partial fill note"

    def test_invalid_type_still_rejected(self, client):
        response = client.post("/transactions", json=_tx(tx_type="REFUND"))
        assert response.status_code == 422
