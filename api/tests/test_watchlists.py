"""Tests for /watchlists HTTP endpoints."""

import time

from database import bigtable as bt


def _register_user(auth_service) -> tuple[str, str]:
    """Register a fresh user via auth service. Returns (user_id, token)."""
    email = f"wltest_{int(time.time() * 1_000_000)}@example.com"
    user = auth_service.register(email, "testpass123")
    token = auth_service.login(email, "testpass123").access_token
    return user.user_id, token


def _seed_ticker(symbol: str):
    bt.write_row(
        bt.TABLE_TICKERS,
        f"ticker#{symbol}".encode(),
        {
            "company_name": f"{symbol} Corp.",
            "sector": "Technology",
            "is_active": "True",
        },
    )


class TestGetWatchlist:
    def test_empty_watchlist(self, client, auth_service):
        uid, token = _register_user(auth_service)
        headers = {"Authorization": f"Bearer {token}"}
        response = client.get(f"/watchlists/{uid}", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["u_id"] == uid
        assert data["items"] == []

    def test_accessing_other_users_watchlist_returns_403(self, client, auth_service):
        _, token = _register_user(auth_service)
        headers = {"Authorization": f"Bearer {token}"}
        # Accessing a different user's watchlist returns 403 (IDOR)
        response = client.get("/watchlists/99999999999999999999", headers=headers)
        assert response.status_code == 403

    def test_watchlist_with_items(self, client, auth_service):
        uid, token = _register_user(auth_service)
        headers = {"Authorization": f"Bearer {token}"}
        _seed_ticker("AAPL")
        client.post(f"/watchlists/{uid}", json={"ticker": "AAPL"}, headers=headers)

        response = client.get(f"/watchlists/{uid}", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert len(data["items"]) == 1
        assert data["items"][0]["ticker"] == "AAPL"


class TestAddToWatchlist:
    def test_add_ticker_returns_201(self, client, auth_service):
        uid, token = _register_user(auth_service)
        headers = {"Authorization": f"Bearer {token}"}
        _seed_ticker("AAPL")

        response = client.post(
            f"/watchlists/{uid}", json={"ticker": "AAPL"}, headers=headers
        )
        assert response.status_code == 201

    def test_add_ticker_response_fields(self, client, auth_service):
        uid, token = _register_user(auth_service)
        headers = {"Authorization": f"Bearer {token}"}
        _seed_ticker("AAPL")

        response = client.post(
            f"/watchlists/{uid}", json={"ticker": "AAPL"}, headers=headers
        )
        data = response.json()
        assert data["ticker"] == "AAPL"
        assert "id" in data
        assert data["id"] != ""

    def test_add_to_other_users_watchlist_returns_403(self, client, auth_service):
        _, token = _register_user(auth_service)
        headers = {"Authorization": f"Bearer {token}"}
        _seed_ticker("AAPL")
        # Adding to a different user's watchlist returns 403 (IDOR)
        response = client.post(
            "/watchlists/99999999999999999999", json={"ticker": "AAPL"}, headers=headers
        )
        assert response.status_code == 403

    def test_add_ticker_not_found(self, client, auth_service):
        uid, token = _register_user(auth_service)
        headers = {"Authorization": f"Bearer {token}"}
        response = client.post(
            f"/watchlists/{uid}", json={"ticker": "NOTREAL"}, headers=headers
        )
        assert response.status_code == 404

    def test_add_duplicate_ticker_returns_409(self, client, auth_service):
        uid, token = _register_user(auth_service)
        headers = {"Authorization": f"Bearer {token}"}
        _seed_ticker("AAPL")

        client.post(f"/watchlists/{uid}", json={"ticker": "AAPL"}, headers=headers)
        response = client.post(
            f"/watchlists/{uid}", json={"ticker": "AAPL"}, headers=headers
        )
        assert response.status_code == 409

    def test_add_multiple_tickers(self, client, auth_service):
        uid, token = _register_user(auth_service)
        headers = {"Authorization": f"Bearer {token}"}
        for sym in ["AAPL", "TSLA"]:
            _seed_ticker(sym)
            client.post(f"/watchlists/{uid}", json={"ticker": sym}, headers=headers)

        response = client.get(f"/watchlists/{uid}", headers=headers)
        assert len(response.json()["items"]) == 2

    def test_watchlists_are_user_isolated(self, client, auth_service):
        uid_a, token_a = _register_user(auth_service)
        uid_b, token_b = _register_user(auth_service)
        _seed_ticker("AAPL")

        client.post(
            f"/watchlists/{uid_a}",
            json={"ticker": "AAPL"},
            headers={"Authorization": f"Bearer {token_a}"},
        )

        response = client.get(
            f"/watchlists/{uid_b}",
            headers={"Authorization": f"Bearer {token_b}"},
        )
        assert response.json()["items"] == []


class TestRemoveFromWatchlist:
    def test_remove_ticker_returns_204(self, client, auth_service):
        uid, token = _register_user(auth_service)
        headers = {"Authorization": f"Bearer {token}"}
        _seed_ticker("AAPL")
        client.post(f"/watchlists/{uid}", json={"ticker": "AAPL"}, headers=headers)

        response = client.delete(f"/watchlists/{uid}/AAPL", headers=headers)
        assert response.status_code == 204

    def test_remove_ticker_no_longer_in_watchlist(self, client, auth_service):
        uid, token = _register_user(auth_service)
        headers = {"Authorization": f"Bearer {token}"}
        _seed_ticker("AAPL")
        client.post(f"/watchlists/{uid}", json={"ticker": "AAPL"}, headers=headers)
        client.delete(f"/watchlists/{uid}/AAPL", headers=headers)

        response = client.get(f"/watchlists/{uid}", headers=headers)
        assert response.json()["items"] == []

    def test_remove_ticker_not_found_returns_404(self, client, auth_service):
        uid, token = _register_user(auth_service)
        headers = {"Authorization": f"Bearer {token}"}
        response = client.delete(f"/watchlists/{uid}/AAPL", headers=headers)
        assert response.status_code == 404

    def test_remove_one_ticker_leaves_others(self, client, auth_service):
        uid, token = _register_user(auth_service)
        headers = {"Authorization": f"Bearer {token}"}
        for sym in ["AAPL", "TSLA"]:
            _seed_ticker(sym)
            client.post(f"/watchlists/{uid}", json={"ticker": sym}, headers=headers)

        client.delete(f"/watchlists/{uid}/AAPL", headers=headers)
        items = client.get(f"/watchlists/{uid}", headers=headers).json()["items"]
        tickers = [i["ticker"] for i in items]
        assert tickers == ["TSLA"]
