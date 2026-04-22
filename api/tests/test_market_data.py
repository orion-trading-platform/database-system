"""Tests for /market-data HTTP endpoints."""



class TestCreateTick:
    def test_create_tick_returns_201(self, client):
        response = client.post(
            "/market-data/ticks",
            json={
                "ticker": "AAPL",
                "price": 175.50,
                "volume": 1000,
                "source": "NASDAQ",
            },
        )
        assert response.status_code == 201

    def test_create_tick_response_fields(self, client):
        response = client.post(
            "/market-data/ticks",
            json={
                "ticker": "AAPL",
                "price": 175.50,
                "volume": 1000,
                "source": "NASDAQ",
            },
        )
        data = response.json()
        assert data["ticker"] == "AAPL"
        assert data["price"] == 175.50
        assert data["volume"] == 1000
        assert data["source"] == "NASDAQ"
        assert "timestamp" in data
        assert data["timestamp"] > 0

    def test_create_tick_missing_fields_rejected(self, client):
        response = client.post(
            "/market-data/ticks",
            json={"ticker": "AAPL"},
        )
        assert response.status_code == 422

    def test_create_tick_ticker_too_long_rejected(self, client):
        response = client.post(
            "/market-data/ticks",
            json={
                "ticker": "TOOLONGNAME",
                "price": 100.0,
                "volume": 100,
                "source": "NYSE",
            },
        )
        assert response.status_code == 422

    def test_create_tick_multiple_tickers(self, client):
        for ticker in ["AAPL", "TSLA"]:
            resp = client.post(
                "/market-data/ticks",
                json={
                    "ticker": ticker,
                    "price": 100.0,
                    "volume": 500,
                    "source": "NYSE",
                },
            )
            assert resp.status_code == 201


class TestGetHistory:
    def test_history_empty(self, client):
        response = client.get("/market-data/history?ticker=AAPL")
        assert response.status_code == 200
        data = response.json()
        assert data["ticker"] == "AAPL"
        assert data["ticks"] == []

    def test_history_after_create(self, client):
        client.post(
            "/market-data/ticks",
            json={"ticker": "AAPL", "price": 175.0, "volume": 1000, "source": "NASDAQ"},
        )
        response = client.get("/market-data/history?ticker=AAPL")
        assert response.status_code == 200
        data = response.json()
        assert len(data["ticks"]) == 1
        assert data["ticks"][0]["ticker"] == "AAPL"
        assert data["ticks"][0]["price"] == 175.0

    def test_history_isolation_by_ticker(self, client):
        client.post(
            "/market-data/ticks",
            json={"ticker": "AAPL", "price": 175.0, "volume": 1000, "source": "NASDAQ"},
        )
        response = client.get("/market-data/history?ticker=TSLA")
        assert response.json()["ticks"] == []

    def test_history_multiple_ticks(self, client):
        for price in [100.0, 101.0, 102.0]:
            client.post(
                "/market-data/ticks",
                json={
                    "ticker": "AAPL",
                    "price": price,
                    "volume": 500,
                    "source": "NYSE",
                },
            )
        response = client.get("/market-data/history?ticker=AAPL")
        assert len(response.json()["ticks"]) == 3

    def test_history_limit_param(self, client):
        for i in range(5):
            client.post(
                "/market-data/ticks",
                json={
                    "ticker": "AAPL",
                    "price": float(100 + i),
                    "volume": 100,
                    "source": "NYSE",
                },
            )
        response = client.get("/market-data/history?ticker=AAPL&limit=3")
        assert len(response.json()["ticks"]) == 3

    def test_history_missing_ticker_rejected(self, client):
        response = client.get("/market-data/history")
        assert response.status_code == 422
