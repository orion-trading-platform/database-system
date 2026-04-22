"""Integration tests that test complete user flows."""


class TestTradingFlow:
    """Integration tests for complete trading workflows."""

    def test_user_registration_and_trading_flow(self, client, sample_ticker_data):
        """Test complete flow: register -> login -> add to watchlist -> place order -> check active orders."""
        creds = {"email": "trader@test.com", "password": "securepass123"}

        # 1. Register user (replaces POST /users)
        user_response = client.post("/auth/register", json=creds)
        assert user_response.status_code == 201
        user_id = user_response.json()["user_id"]

        # 2. Login to obtain token pair
        login_response = client.post("/auth/login", json=creds)
        assert login_response.status_code == 200
        tokens = login_response.json()
        access_token = tokens["access_token"]
        assert access_token

        auth_headers = {"Authorization": f"Bearer {access_token}"}

        # 3. Add ticker to watchlist (optionally protected)
        watchlist_response = client.post(
            f"/watchlists/{user_id}",
            json={"ticker": sample_ticker_data["ticker_symbol"]},
            headers=auth_headers,
        )
        assert watchlist_response.status_code == 201

        # 4. Verify watchlist
        get_watchlist = client.get(f"/watchlists/{user_id}", headers=auth_headers)
        assert get_watchlist.status_code == 200
        assert len(get_watchlist.json()["items"]) == 1

        # 5. Place an order; TSTX avoids collision with seeded AAPL orders.
        order_response = client.post(
            "/orders",
            json={
                "ticker": "TSTX",
                "user_id": str(user_id),
                "account_id": "integration-acc-1",
                "side": "BUY",
                "order_type": "LIMIT",
                "quantity": 10.0,
                "limit_price": 150.00,
            },
            headers=auth_headers,
        )
        assert order_response.status_code == 201
        order_ts = order_response.json()["timestamp"]

        # 6. Verify order is in active orders
        active_orders = client.get("/orders/active?ticker=TSTX", headers=auth_headers)
        assert active_orders.status_code == 200
        assert len(active_orders.json()["orders"]) >= 1

        patch_pf = client.patch(
            f"/orders/TSTX/{order_ts}/status",
            json={"new_status": "PARTIALLY_FILLED", "filled_qty": 3.0},
        )
        assert patch_pf.status_code == 200
        active2 = client.get("/orders/active?ticker=TSTX")
        assert active2.status_code == 200
        assert len(active2.json()["orders"]) >= 1

        patch_f = client.patch(
            f"/orders/TSTX/{order_ts}/status",
            json={"new_status": "FILLED", "filled_qty": 10.0},
        )
        assert patch_f.status_code == 200
        active3 = client.get("/orders/active?ticker=TSTX")
        assert active3.status_code == 200
        assert len(active3.json()["orders"]) == 0

    def test_market_data_to_snapshot_flow(self, client, sample_ticker_data):
        """Test flow: ingest market data -> update snapshot -> get top movers."""
        # NOTE: no auth (are market data endpoints protected?)

        # 1. Ingest multiple ticks
        for price in [150.00, 151.50, 152.00]:
            tick_response = client.post(
                "/market-data/ticks",
                json={
                    "ticker": "AAPL",
                    "price": price,
                    "volume": 1000,
                    "source": "NASDAQ",
                },
            )
            assert tick_response.status_code == 201

        # 2. Get market history
        history = client.get("/market-data/history?ticker=AAPL")
        assert history.status_code == 200
        assert len(history.json()["ticks"]) == 3

        # 3. Update market snapshot
        snapshot_response = client.put(
            "/snapshots",
            json={
                "ticker_symbol": "AAPL",
                "price": 152.00,
                "daily_change_pct": 2.5,
            },
        )
        assert snapshot_response.status_code == 200

        # 4. Get snapshots, top movers.
        snapshots = client.get("/snapshots")
        assert snapshots.status_code == 200
        assert len(snapshots.json()["snapshots"]) >= 1

    def test_portfolio_management_flow(
        self, authed_client, registered_user, seed_account
    ):
        """Test flow: deposit -> trade -> check holdings -> view transactions."""
        uid, _ = registered_user
        account_id = "TEST_ACC_001"
        seed_account(account_id, uid)

        # 1. Record initial deposit (internal endpoint, no auth needed)
        deposit = authed_client.post(
            "/transactions",
            json={
                "account_id": account_id,
                "type": "DEPOSIT",
                "amount": 10000.00,
                "transaction_id": "DEP001",
            },
        )
        assert deposit.status_code == 201

        # 2. Execute a trade and update holdings (internal endpoint)
        holding = authed_client.put(
            f"/holdings/{account_id}",
            json={
                "ticker": "AAPL",
                "quantity": 50.0,
                "cost_basis": 150.00,
            },
        )
        assert holding.status_code == 200

        # 3. Record trade transaction (internal endpoint)
        trade = authed_client.post(
            "/transactions",
            json={
                "account_id": account_id,
                "type": "TRADE",
                "amount": -7500.00,  # 50 shares * $150
                "transaction_id": "TRD001",
            },
        )
        assert trade.status_code == 201

        # 4. Check holdings (user-facing, auth required)
        portfolio = authed_client.get(f"/holdings/{account_id}")
        assert portfolio.status_code == 200
        holdings = portfolio.json()["holdings"]
        assert len(holdings) == 1
        assert holdings[0]["ticker"] == "AAPL"
        assert holdings[0]["quantity"] == 50.0

        # 5. Check transaction history (user-facing, auth required)
        transactions = authed_client.get(f"/transactions?account_id={account_id}")
        assert transactions.status_code == 200
        assert len(transactions.json()["transactions"]) == 2


class TestSearchAndFilter:
    """Integration tests for search and filter functionality."""

    def test_ticker_search(self, client):
        """Test searching and filtering tickers backed by Bigtable."""
        from database import bigtable as bt

        def seed(sym: str, company: str, sector: str) -> None:
            bt.write_row(
                bt.TABLE_TICKERS,
                f"ticker#{sym}".encode(),
                {
                    "company_name": company,
                    "sector": sector,
                    "is_active": "True",
                },
            )

        seed("AX1", "UniqueAppleMarker Inc", "TestSectorZ")
        seed("AX2", "Other Corp", "TestSectorZ")
        seed("AX3", "Bank Corp", "FinanceZ")

        response = client.get("/tickers?search=UniqueAppleMarker")
        assert response.status_code == 200
        assert len(response.json()["tickers"]) == 1

        response = client.get("/tickers?sector=TestSectorZ")
        assert response.status_code == 200
        assert len(response.json()["tickers"]) == 2

        for sym in ("AX1", "AX2", "AX3"):
            r = client.get(f"/tickers?search={sym}")
            assert r.status_code == 200
            syms = {t["ticker_symbol"] for t in r.json()["tickers"]}
            assert sym in syms
