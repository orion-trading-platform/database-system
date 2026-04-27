"""Tests for /tickers HTTP endpoints."""

from config import settings
from database import bigtable as bt


def _seed_ticker(symbol: str, company: str, sector: str, is_active: bool = True):
    bt.write_row(
        bt.TABLE_TICKERS,
        f"ticker#{symbol}".encode(),
        {
            "company_name": company,
            "sector": sector,
            "is_active": str(is_active),
        },
    )


# Unique sector used across tests to isolate results from seeded data
_TEST_SECTOR = "ZZZTestSector"


class TestListTickers:
    def test_list_tickers_returns_200(self, client):
        response = client.get("/tickers")
        assert response.status_code == 200
        assert "tickers" in response.json()
        assert "total" in response.json()

    def test_returns_seeded_ticker(self, client, sample_ticker_data):
        response = client.get("/tickers?search=AAPL")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] >= 1
        symbols = [t["ticker_symbol"] for t in data["tickers"]]
        assert "AAPL" in symbols

    def test_multiple_tickers_sorted_alphabetically(self, client):
        for sym, name in [
            ("ZZB", "ZZB Corp."),
            ("ZZA", "ZZA Corp."),
            ("ZZC", "ZZC Corp."),
        ]:
            _seed_ticker(sym, name, _TEST_SECTOR)

        response = client.get(f"/tickers?sector={_TEST_SECTOR}")
        symbols = [t["ticker_symbol"] for t in response.json()["tickers"]]
        assert symbols == sorted(symbols)

    def test_search_by_symbol(self, client):
        _seed_ticker("ZQAPL", "ZQ Apple Inc.", _TEST_SECTOR)
        _seed_ticker("ZQSLA", "ZQ Tesla Inc.", _TEST_SECTOR)

        response = client.get("/tickers?search=ZQAPL")
        data = response.json()
        symbols = [t["ticker_symbol"] for t in data["tickers"]]
        assert "ZQAPL" in symbols
        assert "ZQSLA" not in symbols

    def test_search_by_company_name(self, client):
        _seed_ticker("ZQXYZ", "Zephyr Quantum Corp.", _TEST_SECTOR)

        response = client.get("/tickers?search=zephyr quantum")
        data = response.json()
        symbols = [t["ticker_symbol"] for t in data["tickers"]]
        assert "ZQXYZ" in symbols

    def test_filter_by_sector(self, client):
        _seed_ticker("ZFA", "ZFA Inc.", _TEST_SECTOR)
        _seed_ticker("ZFB", "ZFB Corp.", _TEST_SECTOR)

        response = client.get(f"/tickers?sector={_TEST_SECTOR}")
        data = response.json()
        symbols = {t["ticker_symbol"] for t in data["tickers"]}
        assert {"ZFA", "ZFB"} <= symbols
        for t in data["tickers"]:
            assert t["sector"] == _TEST_SECTOR

    def test_inactive_tickers_excluded_by_default(self, client):
        _seed_ticker("ZDEAD", "Dead Corp.", _TEST_SECTOR, is_active=False)

        response = client.get("/tickers")
        symbols = [t["ticker_symbol"] for t in response.json()["tickers"]]
        assert "ZDEAD" not in symbols

    def test_inactive_tickers_included_when_flag_false(self, client):
        _seed_ticker("ZDEAD", "Dead Corp.", _TEST_SECTOR, is_active=False)

        response = client.get("/tickers?active_only=false")
        symbols = {t["ticker_symbol"] for t in response.json()["tickers"]}
        assert "ZDEAD" in symbols

    def test_pagination_limit(self, client):
        response = client.get("/tickers?limit=3")
        assert len(response.json()["tickers"]) <= 3

    def test_pagination_offset_returns_different_pages(self, client):
        for sym in ["ZPA", "ZPB", "ZPC", "ZPD"]:
            _seed_ticker(sym, f"{sym} Corp.", _TEST_SECTOR)

        r1 = client.get(f"/tickers?sector={_TEST_SECTOR}&limit=2&offset=0")
        r2 = client.get(f"/tickers?sector={_TEST_SECTOR}&limit=2&offset=2")
        syms1 = {t["ticker_symbol"] for t in r1.json()["tickers"]}
        syms2 = {t["ticker_symbol"] for t in r2.json()["tickers"]}
        assert syms1 & syms2 == set()

    def test_total_reflects_unfiltered_count(self, client):
        for sym in ["ZTA", "ZTB", "ZTC"]:
            _seed_ticker(sym, f"{sym} Inc.", _TEST_SECTOR)

        response = client.get(f"/tickers?sector={_TEST_SECTOR}&limit=1")
        data = response.json()
        assert data["total"] >= 3
        assert len(data["tickers"]) == 1


class TestBulkUpsertTickers:
    BULK_SVC = "pytest-bulk-service-key"

    def test_requires_service_key(self, client, monkeypatch):
        # If no key is configured, endpoint returns 503; set a key so missing header → 401.
        monkeypatch.setattr(
            settings, "service_auth_key", "configured-for-auth-test", raising=False
        )
        r = client.post("/tickers/bulk", json={"symbols": ["AB"]})
        assert r.status_code == 401

    def test_wrong_service_key(self, client, monkeypatch):
        monkeypatch.setattr(settings, "service_auth_key", self.BULK_SVC, raising=False)
        r = client.post(
            "/tickers/bulk",
            json={"symbols": ["AB"]},
            headers={"X-Service-Key": "not-the-key"},
        )
        assert r.status_code == 401

    def test_service_key_not_configured(self, client, monkeypatch):
        monkeypatch.setattr(settings, "service_auth_key", "", raising=False)
        r = client.post(
            "/tickers/bulk",
            json={"symbols": ["AB"]},
            headers={"X-Service-Key": "anything"},
        )
        assert r.status_code == 503

    def test_bulk_upsert_dedupes_and_counts(self, client, monkeypatch):
        monkeypatch.setattr(settings, "service_auth_key", self.BULK_SVC, raising=False)
        r = client.post(
            "/tickers/bulk",
            json={"symbols": ["qqaa1", "QQAA1", "  ZZ99  "]},
            headers={"X-Service-Key": self.BULK_SVC},
        )
        assert r.status_code == 200
        assert r.json() == {"upserted": 2}
        found = client.get("/tickers?search=ZZ99").json()["tickers"]
        assert any(t["ticker_symbol"] == "ZZ99" for t in found)

    def test_empty_after_normalize_400(self, client, monkeypatch):
        monkeypatch.setattr(settings, "service_auth_key", self.BULK_SVC, raising=False)
        r = client.post(
            "/tickers/bulk",
            json={"symbols": ["  ", ""]},
            headers={"X-Service-Key": self.BULK_SVC},
        )
        assert r.status_code == 400
