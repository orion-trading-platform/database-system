"""Tests for /orders HTTP endpoints."""

import pytest

from database import bigtable as bt
from orderdomain import OrderStatus


def _make_order_payload(**overrides):
    base = {
        "ticker": "AAPL",
        "user_id": "user1",
        "account_id": "acc1",
        "side": "BUY",
        "order_type": "LIMIT",
        "quantity": 10.0,
        "limit_price": 150.0,
    }
    base.update(overrides)
    return base


class TestCreateOrder:
    def test_create_order_returns_201(self, client):
        response = client.post("/orders", json=_make_order_payload())
        assert response.status_code == 201

    def test_create_order_response_fields(self, client):
        response = client.post("/orders", json=_make_order_payload())
        data = response.json()
        assert data["ticker"] == "AAPL"
        assert data["status"] == "PENDING"
        assert data["side"] == "BUY"
        assert data["order_type"] == "LIMIT"
        assert data["quantity"] == 10.0
        assert data["limit_price"] == 150.0
        assert data["filled_qty"] == 0.0
        assert data["user_id"] == "user1"
        assert data["account_id"] == "acc1"
        assert "timestamp" in data

    def test_create_sell_order(self, client):
        response = client.post("/orders", json=_make_order_payload(side="SELL"))
        assert response.status_code == 201
        assert response.json()["side"] == "SELL"

    def test_create_market_order(self, client):
        response = client.post(
            "/orders", json=_make_order_payload(order_type="MARKET", limit_price=0.0)
        )
        assert response.status_code == 201
        assert response.json()["order_type"] == "MARKET"

    def test_create_order_invalid_side(self, client):
        response = client.post("/orders", json=_make_order_payload(side="HOLD"))
        assert response.status_code == 422

    def test_create_order_invalid_order_type(self, client):
        response = client.post("/orders", json=_make_order_payload(order_type="STOP"))
        assert response.status_code == 422

    def test_create_order_zero_quantity_rejected(self, client):
        response = client.post("/orders", json=_make_order_payload(quantity=0.0))
        assert response.status_code == 422

    def test_create_order_negative_quantity_rejected(self, client):
        response = client.post("/orders", json=_make_order_payload(quantity=-5.0))
        assert response.status_code == 422

    def test_create_order_negative_limit_price_rejected(self, client):
        response = client.post("/orders", json=_make_order_payload(limit_price=-1.0))
        assert response.status_code == 422


class TestGetActiveOrders:
    # Uses a unique ticker unlikely to appear in seed data
    _TICKER = "ZXTST"

    def test_active_orders_after_create(self, client):
        client.post("/orders", json=_make_order_payload(ticker=self._TICKER))
        response = client.get(f"/orders/active?ticker={self._TICKER}")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert data["orders"][0]["ticker"] == self._TICKER

    def test_active_orders_filter_by_ticker(self, client):
        client.post("/orders", json=_make_order_payload(ticker=self._TICKER))
        client.post("/orders", json=_make_order_payload(ticker="ZXTST2"))

        response = client.get(f"/orders/active?ticker={self._TICKER}")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert data["orders"][0]["ticker"] == self._TICKER

    def test_filled_orders_not_in_active(self, client):
        create_resp = client.post("/orders", json=_make_order_payload(ticker=self._TICKER))
        ts = create_resp.json()["timestamp"]

        client.patch(
            f"/orders/{self._TICKER}/{ts}/status",
            json={"new_status": "FILLED", "filled_qty": 10.0},
        )

        response = client.get(f"/orders/active?ticker={self._TICKER}")
        assert response.json()["total"] == 0


class TestGetOrder:
    def test_get_order_by_ticker_and_timestamp(self, client):
        create_resp = client.post("/orders", json=_make_order_payload())
        ts = create_resp.json()["timestamp"]

        response = client.get(f"/orders/AAPL/{ts}")
        assert response.status_code == 200
        data = response.json()
        assert data["ticker"] == "AAPL"
        assert data["timestamp"] == ts

    def test_get_order_not_found(self, client):
        response = client.get("/orders/AAPL/999999999999")
        assert response.status_code == 404


class TestPatchOrderStatus:
    def test_pending_to_partially_filled(self, client):
        create_resp = client.post("/orders", json=_make_order_payload())
        ts = create_resp.json()["timestamp"]

        response = client.patch(
            f"/orders/AAPL/{ts}/status",
            json={"new_status": "PARTIALLY_FILLED", "filled_qty": 5.0},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "PARTIALLY_FILLED"
        assert data["filled_qty"] == 5.0

    def test_pending_to_filled(self, client):
        create_resp = client.post("/orders", json=_make_order_payload())
        ts = create_resp.json()["timestamp"]

        response = client.patch(
            f"/orders/AAPL/{ts}/status",
            json={"new_status": "FILLED", "filled_qty": 10.0},
        )
        assert response.status_code == 200
        assert response.json()["status"] == "FILLED"

    def test_partial_to_filled(self, client):
        create_resp = client.post("/orders", json=_make_order_payload())
        ts = create_resp.json()["timestamp"]

        client.patch(
            f"/orders/AAPL/{ts}/status",
            json={"new_status": "PARTIALLY_FILLED", "filled_qty": 5.0},
        )
        response = client.patch(
            f"/orders/AAPL/{ts}/status",
            json={"new_status": "FILLED", "filled_qty": 10.0},
        )
        assert response.status_code == 200
        assert response.json()["status"] == "FILLED"

    def test_patch_order_not_found(self, client):
        response = client.patch(
            "/orders/AAPL/999999999999/status",
            json={"new_status": "FILLED", "filled_qty": 10.0},
        )
        assert response.status_code == 404

    def test_invalid_transition_filled_qty_exceeds_quantity(self, client):
        create_resp = client.post("/orders", json=_make_order_payload())
        ts = create_resp.json()["timestamp"]

        response = client.patch(
            f"/orders/AAPL/{ts}/status",
            json={"new_status": "PARTIALLY_FILLED", "filled_qty": 15.0},
        )
        assert response.status_code == 400

    def test_invalid_transition_wrong_filled_qty_for_filled(self, client):
        create_resp = client.post("/orders", json=_make_order_payload())
        ts = create_resp.json()["timestamp"]

        response = client.patch(
            f"/orders/AAPL/{ts}/status",
            json={"new_status": "FILLED", "filled_qty": 5.0},
        )
        assert response.status_code == 400


class TestDeleteOrder:
    _TICKER = "ZDELT"

    def test_delete_active_order(self, client):
        create_resp = client.post("/orders", json=_make_order_payload(ticker=self._TICKER))
        ts = create_resp.json()["timestamp"]

        response = client.delete(f"/orders/{self._TICKER}/{ts}")
        assert response.status_code == 204

    def test_deleted_order_not_in_active(self, client):
        create_resp = client.post("/orders", json=_make_order_payload(ticker=self._TICKER))
        ts = create_resp.json()["timestamp"]

        client.delete(f"/orders/{self._TICKER}/{ts}")
        assert client.get(f"/orders/active?ticker={self._TICKER}").json()["total"] == 0

    def test_delete_order_not_found(self, client):
        response = client.delete("/orders/AAPL/999999999999")
        assert response.status_code == 404
