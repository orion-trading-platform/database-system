"""Tests for /watchlists HTTP endpoints."""

import time

import pytest

from database import bigtable as bt


def _seed_user(user_id: str | None = None) -> str:
    uid = user_id or str(int(time.time() * 1_000_000))
    user_key = bt.create_row_key("user", uid)
    bt.write_row(
        bt.TABLE_USERS,
        user_key,
        {
            "email": f"user_{uid}@example.com",
            "password_hash": "hashed",
            "created_at": int(uid),
        },
    )
    return uid


def _seed_ticker(symbol: str):
    bt.write_row(
        bt.TABLE_TICKERS,
        f"ticker#{symbol}".encode(),
        {"company_name": f"{symbol} Corp.", "sector": "Technology", "is_active": "True"},
    )


class TestGetWatchlist:
    def test_empty_watchlist(self, client):
        uid = _seed_user()
        response = client.get(f"/watchlists/{uid}")
        assert response.status_code == 200
        data = response.json()
        assert data["u_id"] == uid
        assert data["items"] == []

    def test_user_not_found_returns_404(self, client):
        response = client.get("/watchlists/99999999999999999999")
        assert response.status_code == 404

    def test_watchlist_with_items(self, client):
        uid = _seed_user()
        _seed_ticker("AAPL")
        client.post(f"/watchlists/{uid}", json={"ticker": "AAPL"})

        response = client.get(f"/watchlists/{uid}")
        assert response.status_code == 200
        data = response.json()
        assert len(data["items"]) == 1
        assert data["items"][0]["ticker"] == "AAPL"


class TestAddToWatchlist:
    def test_add_ticker_returns_201(self, client):
        uid = _seed_user()
        _seed_ticker("AAPL")

        response = client.post(f"/watchlists/{uid}", json={"ticker": "AAPL"})
        assert response.status_code == 201

    def test_add_ticker_response_fields(self, client):
        uid = _seed_user()
        _seed_ticker("AAPL")

        response = client.post(f"/watchlists/{uid}", json={"ticker": "AAPL"})
        data = response.json()
        assert data["ticker"] == "AAPL"
        assert "id" in data
        assert data["id"] != ""

    def test_add_ticker_user_not_found(self, client):
        _seed_ticker("AAPL")
        response = client.post("/watchlists/99999999999999999999", json={"ticker": "AAPL"})
        assert response.status_code == 404

    def test_add_ticker_not_found(self, client):
        uid = _seed_user()
        response = client.post(f"/watchlists/{uid}", json={"ticker": "NOTREAL"})
        assert response.status_code == 404

    def test_add_duplicate_ticker_returns_409(self, client):
        uid = _seed_user()
        _seed_ticker("AAPL")

        client.post(f"/watchlists/{uid}", json={"ticker": "AAPL"})
        response = client.post(f"/watchlists/{uid}", json={"ticker": "AAPL"})
        assert response.status_code == 409

    def test_add_multiple_tickers(self, client):
        uid = _seed_user()
        for sym in ["AAPL", "TSLA"]:
            _seed_ticker(sym)
            client.post(f"/watchlists/{uid}", json={"ticker": sym})

        response = client.get(f"/watchlists/{uid}")
        assert len(response.json()["items"]) == 2

    def test_watchlists_are_user_isolated(self, client):
        uid_a = _seed_user()
        uid_b = _seed_user()
        _seed_ticker("AAPL")

        client.post(f"/watchlists/{uid_a}", json={"ticker": "AAPL"})

        response = client.get(f"/watchlists/{uid_b}")
        assert response.json()["items"] == []


class TestRemoveFromWatchlist:
    def test_remove_ticker_returns_204(self, client):
        uid = _seed_user()
        _seed_ticker("AAPL")
        client.post(f"/watchlists/{uid}", json={"ticker": "AAPL"})

        response = client.delete(f"/watchlists/{uid}/AAPL")
        assert response.status_code == 204

    def test_remove_ticker_no_longer_in_watchlist(self, client):
        uid = _seed_user()
        _seed_ticker("AAPL")
        client.post(f"/watchlists/{uid}", json={"ticker": "AAPL"})
        client.delete(f"/watchlists/{uid}/AAPL")

        response = client.get(f"/watchlists/{uid}")
        assert response.json()["items"] == []

    def test_remove_ticker_not_found_returns_404(self, client):
        uid = _seed_user()
        response = client.delete(f"/watchlists/{uid}/AAPL")
        assert response.status_code == 404

    def test_remove_one_ticker_leaves_others(self, client):
        uid = _seed_user()
        for sym in ["AAPL", "TSLA"]:
            _seed_ticker(sym)
            client.post(f"/watchlists/{uid}", json={"ticker": sym})

        client.delete(f"/watchlists/{uid}/AAPL")
        items = client.get(f"/watchlists/{uid}").json()["items"]
        tickers = [i["ticker"] for i in items]
        assert tickers == ["TSLA"]
