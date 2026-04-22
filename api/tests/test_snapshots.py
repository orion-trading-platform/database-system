"""Tests for /snapshots HTTP endpoints."""

import pytest

from database import bigtable as bt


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


class TestGetSnapshots:
    def test_get_snapshots_returns_200(self, client):
        response = client.get("/snapshots")
        assert response.status_code == 200
        assert "snapshots" in response.json()
        assert "total" in response.json()

    def test_returns_snapshot_after_update(self, client):
        _seed_ticker("ZSNAP")
        client.put("/snapshots", json={"ticker_symbol": "ZSNAP", "price": "175.50"})

        response = client.get("/snapshots")
        data = response.json()
        symbols = {s["ticker_symbol"] for s in data["snapshots"]}
        assert "ZSNAP" in symbols
        snap = next(s for s in data["snapshots"] if s["ticker_symbol"] == "ZSNAP")
        assert float(snap["price"]) == pytest.approx(175.50)

    def test_multiple_snapshots_present(self, client):
        for sym, price in [("ZSN1", "175.0"), ("ZSN2", "250.0"), ("ZSN3", "140.0")]:
            _seed_ticker(sym)
            client.put("/snapshots", json={"ticker_symbol": sym, "price": price})

        response = client.get("/snapshots")
        symbols = {s["ticker_symbol"] for s in response.json()["snapshots"]}
        assert {"ZSN1", "ZSN2", "ZSN3"} <= symbols

    def test_sorted_by_daily_change_descending_by_default(self, client):
        response = client.get("/snapshots?sort_by_change=true")
        snapshots = response.json()["snapshots"]
        changes = [
            float(s["daily_change_pct"])
            for s in snapshots
            if s["daily_change_pct"] is not None
        ]
        assert changes == sorted(changes, reverse=True)

    def test_sorted_alphabetically_when_sort_by_change_false(self, client):
        response = client.get("/snapshots?sort_by_change=false")
        symbols = [s["ticker_symbol"] for s in response.json()["snapshots"]]
        assert symbols == sorted(symbols)

    def test_pagination_limit(self, client):
        response = client.get("/snapshots?limit=3")
        assert len(response.json()["snapshots"]) <= 3

    def test_pagination_offset_returns_different_pages(self, client):
        r1 = client.get("/snapshots?sort_by_change=false&limit=2&offset=0")
        r2 = client.get("/snapshots?sort_by_change=false&limit=2&offset=2")
        syms1 = {s["ticker_symbol"] for s in r1.json()["snapshots"]}
        syms2 = {s["ticker_symbol"] for s in r2.json()["snapshots"]}
        assert syms1 & syms2 == set()

    def test_last_updated_is_set(self, client):
        _seed_ticker("ZLUPD")
        client.put("/snapshots", json={"ticker_symbol": "ZLUPD", "price": "175.0"})

        response = client.get("/snapshots")
        snap = next(
            (s for s in response.json()["snapshots"] if s["ticker_symbol"] == "ZLUPD"),
            None,
        )
        assert snap is not None
        assert snap["last_updated"] is not None


class TestUpdateSnapshot:
    def test_update_creates_snapshot(self, client):
        _seed_ticker("AAPL")
        response = client.put(
            "/snapshots",
            json={
                "ticker_symbol": "AAPL",
                "price": "175.50",
                "daily_change_pct": "1.25",
            },
        )
        assert response.status_code == 200
        data = response.json()
        assert data["ticker_symbol"] == "AAPL"
        assert float(data["price"]) == pytest.approx(175.50)
        assert float(data["daily_change_pct"]) == pytest.approx(1.25)

    def test_update_without_change_pct(self, client):
        _seed_ticker("AAPL")
        response = client.put(
            "/snapshots",
            json={"ticker_symbol": "AAPL", "price": "100.0"},
        )
        assert response.status_code == 200

    def test_update_ticker_not_found_returns_404(self, client):
        response = client.put(
            "/snapshots",
            json={"ticker_symbol": "FAKE", "price": "100.0"},
        )
        assert response.status_code == 404

    def test_update_overwrites_previous_snapshot(self, client):
        _seed_ticker("ZOVWR")
        client.put("/snapshots", json={"ticker_symbol": "ZOVWR", "price": "100.0"})
        client.put("/snapshots", json={"ticker_symbol": "ZOVWR", "price": "200.0"})

        snapshots = client.get("/snapshots").json()["snapshots"]
        zovwr = [s for s in snapshots if s["ticker_symbol"] == "ZOVWR"]
        assert len(zovwr) == 1
        assert float(zovwr[0]["price"]) == pytest.approx(200.0)

    def test_update_negative_daily_change(self, client):
        _seed_ticker("AAPL")
        response = client.put(
            "/snapshots",
            json={
                "ticker_symbol": "AAPL",
                "price": "150.0",
                "daily_change_pct": "-2.5",
            },
        )
        assert response.status_code == 200
        assert float(response.json()["daily_change_pct"]) == pytest.approx(-2.5)

    def test_update_missing_price_rejected(self, client):
        _seed_ticker("AAPL")
        response = client.put("/snapshots", json={"ticker_symbol": "AAPL"})
        assert response.status_code == 422
