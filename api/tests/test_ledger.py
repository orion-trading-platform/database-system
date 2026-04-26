"""Tests for /api/ledger."""

from datetime import UTC, datetime

import pytest

from database import bigtable as bt
from database.bigtable import reverse_timestamp
from ledger_shared import (
    COL_FEE,
    COL_LEDGER_TYPE,
    COL_ORDER_TYPE,
    COL_PK,
    COL_PRICE,
    COL_QUANTITY,
    COL_STATUS,
    COL_SUBTYPE,
    COL_SYMBOL,
    COL_TS,
    activity_row_key,
    index_key,
    summary_key,
)


def _write_summary(account_id: str, start: str, end: str, **kwargs) -> None:
    defaults = {
        "net_pl": 0.0,
        "realized_pl": 0.0,
        "unrealized_pl": 0.0,
        "cash_balance": 0.0,
        "account_value": 0.0,
        "buying_power": 0.0,
    }
    defaults.update(kwargs)
    key = summary_key(account_id, start, end)
    bt.write_row(bt.TABLE_LEDGER, key, defaults)


def _write_activity(account_id: str, activity_id: str, ts_iso: str, **cols) -> None:
    t = datetime.fromisoformat(ts_iso.replace("Z", "+00:00"))
    if t.tzinfo is None:
        t = t.replace(tzinfo=UTC)
    ts_us = int(t.timestamp() * 1_000_000)
    rev = reverse_timestamp(ts_us)
    pk = activity_row_key(account_id, rev, activity_id)
    row = {
        COL_TS: ts_iso,
        COL_LEDGER_TYPE: cols.get("type", "TRADE"),
        COL_FEE: cols.get("fee", 0.0),
        COL_STATUS: cols.get("status", "FILLED"),
    }
    if "subtype" in cols:
        row[COL_SUBTYPE] = cols["subtype"]
    if "symbol" in cols:
        row[COL_SYMBOL] = cols["symbol"]
    if "quantity" in cols:
        row[COL_QUANTITY] = cols["quantity"]
    if "price" in cols:
        row[COL_PRICE] = cols["price"]
    if "order_type" in cols:
        row[COL_ORDER_TYPE] = cols["order_type"]
    bt.write_row(bt.TABLE_LEDGER, pk, row)
    bt.write_row(
        bt.TABLE_LEDGER,
        index_key(activity_id),
        {COL_PK: pk.decode("utf-8")},
    )


class TestLedgerSummary:
    def test_summary_zeros_when_missing(
        self, authed_client, registered_user, seed_account
    ):
        uid, _ = registered_user
        seed_account("nope", uid)
        r = authed_client.get(
            "/api/ledger/summary",
            params={
                "account_id": "nope",
                "startDate": "2025-01-01",
                "endDate": "2025-01-02",
            },
        )
        assert r.status_code == 200
        d = r.json()
        assert d["netPL"] == 0.0
        assert d["buyingPower"] == 0.0

    def test_summary_materialized_row(
        self, authed_client, registered_user, seed_account
    ):
        uid, _ = registered_user
        seed_account("acc1", uid)
        _write_summary(
            "acc1",
            "2025-01-01",
            "2025-01-07",
            net_pl=42.5,
            cash_balance=100.0,
        )
        r = authed_client.get(
            "/api/ledger/summary",
            params={
                "account_id": "acc1",
                "startDate": "2025-01-01",
                "endDate": "2025-01-07",
            },
        )
        assert r.status_code == 200
        d = r.json()
        assert d["netPL"] == 42.5
        assert d["cashBalance"] == 100.0

    def test_summary_live_fallback_matches_go_when_no_materialized_row(
        self, authed_client, registered_user, seed_account
    ):
        """No S# summary row: derive cash/holdings/snapshots like api-go computeLiveSummary."""
        uid, _ = registered_user
        aid = "livefb1"
        seed_account(aid, uid)
        bt.write_row(
            bt.TABLE_ACCOUNTS,
            bt.create_row_key("account", aid),
            {"user_id": uid, "balance": 2000.0, "currency": "USD", "version": 0},
        )
        bt.write_row(
            bt.TABLE_HOLDINGS,
            bt.create_row_key(aid, "XLRB"),
            {"qty": 10.0, "basis": 40.0},
        )
        bt.write_row(
            bt.TABLE_SNAPSHOTS,
            b"snapshot#XLRB",
            {"price": 50.0, "daily_change_pct": 0.0, "last_updated": 0.0},
        )
        r = authed_client.get(
            "/api/ledger/summary",
            params={
                "account_id": aid,
                "startDate": "2025-01-01",
                "endDate": "2025-01-07",
            },
        )
        assert r.status_code == 200
        d = r.json()
        assert d["cashBalance"] == pytest.approx(2000.0)
        assert d["unrealizedPL"] == pytest.approx(100.0)
        assert d["accountValue"] == pytest.approx(2500.0)
        assert d["realizedPL"] == pytest.approx(0.0)

    def test_summary_short_account_id_reads_padded_materialized_row(
        self, authed_client, registered_user, seed_account
    ):
        """Numeric account_id forms share one row key; materialized summary written for padded id is visible via short id."""
        uid, _ = registered_user
        padded = "00001776792641062842"
        short = "1776792641062842"
        seed_account(padded, uid)
        _write_summary(
            padded,
            "2026-04-17",
            "2026-04-24",
            net_pl=99.0,
            cash_balance=1000.0,
        )
        r = authed_client.get(
            "/api/ledger/summary",
            params={
                "account_id": short,
                "startDate": "2026-04-17T05:00:00.000Z",
                "endDate": "2026-04-24T04:59:59.999Z",
            },
        )
        assert r.status_code == 200
        d = r.json()
        assert d["netPL"] == pytest.approx(99.0)
        assert d["cashBalance"] == pytest.approx(1000.0)

    def test_summary_phantom_row_without_metrics_falls_back_live(
        self, authed_client, registered_user, seed_account
    ):
        """Row key exists in Ledger but no metric cells — must not return zeros; use live account balance."""
        uid, _ = registered_user
        aid = "phantomsum"
        seed_account(aid, uid)
        bt.write_row(
            bt.TABLE_ACCOUNTS,
            bt.create_row_key("account", aid),
            {
                "user_id": uid,
                "balance": 1500.0,
                "currency": "USD",
                "version": 0,
            },
        )
        bt.write_row(bt.TABLE_LEDGER, summary_key(aid, "2025-01-01", "2025-01-07"), {})
        r = authed_client.get(
            "/api/ledger/summary",
            params={
                "account_id": aid,
                "startDate": "2025-01-01",
                "endDate": "2025-01-07",
            },
        )
        assert r.status_code == 200
        d = r.json()
        assert d["cashBalance"] == pytest.approx(1500.0)
        assert d["accountValue"] == pytest.approx(1500.0)

    def test_summary_iso_midday_bounds_match_calendar(
        self, authed_client, registered_user, seed_account
    ):
        uid, _ = registered_user
        aid = "isocal"
        seed_account(aid, uid)
        _write_summary(
            aid,
            "2025-03-10",
            "2025-03-15",
            net_pl=12.5,
            cash_balance=555.0,
        )
        r1 = authed_client.get(
            "/api/ledger/summary",
            params={
                "account_id": aid,
                "startDate": "2025-03-10",
                "endDate": "2025-03-15",
            },
        )
        r2 = authed_client.get(
            "/api/ledger/summary",
            params={
                "account_id": aid,
                "startDate": "2025-03-10T12:00:00.000Z",
                "endDate": "2025-03-15T12:00:00.000Z",
            },
        )
        assert r1.status_code == 200 and r2.status_code == 200
        d1, d2 = r1.json(), r2.json()
        for k in d1:
            assert d1[k] == pytest.approx(d2[k]), f"field {k}: {d1[k]} vs {d2[k]}"


class TestLedgerActivity:
    def test_list_filter_sort_page(self, authed_client, registered_user, seed_account):
        uid, _ = registered_user
        seed_account("a1", uid)
        _write_activity(
            "a1",
            "x1",
            "2025-01-10T12:00:00Z",
            type="TRADE",
            status="FILLED",
            symbol="AAPL",
            fee=1.0,
        )
        _write_activity(
            "a1",
            "x2",
            "2025-01-11T12:00:00Z",
            type="DEPOSIT",
            status="COMPLETED",
            fee=0.0,
        )
        r = authed_client.get(
            "/api/ledger/activity",
            params={
                "account_id": "a1",
                "startDate": "2025-01-01",
                "endDate": "2025-01-31",
                "type": "TRADE",
                "symbol": "aapl",
                "sort": "timestamp_asc",
                "page": 1,
                "pageSize": 10,
            },
        )
        assert r.status_code == 200
        d = r.json()
        assert d["totalItems"] == 1
        assert len(d["items"]) == 1
        assert d["items"][0]["id"] == "x1"

    def test_invalid_sort(self, authed_client, registered_user, seed_account):
        uid, _ = registered_user
        seed_account("a1", uid)
        r = authed_client.get(
            "/api/ledger/activity",
            params={
                "account_id": "a1",
                "startDate": "2025-01-01",
                "endDate": "2025-01-31",
                "sort": "nope",
            },
        )
        assert r.status_code == 400

    def test_detail_by_id(self, authed_client, registered_user, seed_account):
        uid, _ = registered_user
        seed_account("a2", uid)
        _write_activity(
            "a2",
            "act-9",
            "2025-02-01T15:00:00Z",
            type="TRADE",
            status="FILLED",
            fee=0.5,
            order_type="LIMIT",
        )
        r = authed_client.get("/api/ledger/activity/act-9")
        assert r.status_code == 200
        d = r.json()
        assert d["id"] == "act-9"
        assert d["orderType"] == "LIMIT"
        assert d["fee"] == 0.5

    def test_detail_not_found(self, authed_client):
        r = authed_client.get("/api/ledger/activity/missing-id")
        assert r.status_code == 404

    def test_summary_invalid_date(self, authed_client, registered_user, seed_account):
        uid, _ = registered_user
        seed_account("a", uid)
        r = authed_client.get(
            "/api/ledger/summary",
            params={
                "account_id": "a",
                "startDate": "not-a-date",
                "endDate": "2025-01-02",
            },
        )
        assert r.status_code == 400

    def test_activity_invalid_end_date(
        self, authed_client, registered_user, seed_account
    ):
        uid, _ = registered_user
        seed_account("a", uid)
        r = authed_client.get(
            "/api/ledger/activity",
            params={
                "account_id": "a",
                "startDate": "2025-01-01",
                "endDate": "invalid",
            },
        )
        assert r.status_code == 400

    def test_detail_orphan_index_returns_404(self, authed_client):
        fake_pk = "L#0000#acc#00000000000000009999#ghost"
        bt.write_row(
            bt.TABLE_LEDGER,
            index_key("orphan"),
            {COL_PK: fake_pk},
        )
        r = authed_client.get("/api/ledger/activity/orphan")
        assert r.status_code == 404

    def test_activity_default_sort_newest_first(
        self, authed_client, registered_user, seed_account
    ):
        uid, _ = registered_user
        seed_account("srt", uid)
        _write_activity(
            "srt", "older", "2025-01-01T12:00:00Z", type="X", status="S", fee=0.0
        )
        _write_activity(
            "srt", "newer", "2025-01-10T12:00:00Z", type="X", status="S", fee=0.0
        )
        r = authed_client.get(
            "/api/ledger/activity",
            params={
                "account_id": "srt",
                "startDate": "2025-01-01",
                "endDate": "2025-01-31",
            },
        )
        assert r.status_code == 200
        items = r.json()["items"]
        assert len(items) == 2
        assert items[0]["id"] == "newer"
        assert items[1]["id"] == "older"

    def test_activity_page_beyond_last(
        self, authed_client, registered_user, seed_account
    ):
        uid, _ = registered_user
        seed_account("pg", uid)
        _write_activity(
            "pg", "only", "2025-01-05T12:00:00Z", type="T", status="S", fee=0.0
        )
        r = authed_client.get(
            "/api/ledger/activity",
            params={
                "account_id": "pg",
                "startDate": "2025-01-01",
                "endDate": "2025-01-31",
                "page": 99,
                "pageSize": 10,
            },
        )
        assert r.status_code == 200
        d = r.json()
        assert d["totalItems"] == 1
        assert d["items"] == []


class TestLedgerHistory:
    def test_history_empty(self, authed_client, registered_user, seed_account):
        uid, _ = registered_user
        seed_account("empty_acc", uid)
        r = authed_client.get(
            "/api/ledger/history",
            params={
                "account_id": "empty_acc",
                "startDate": "2025-01-01",
                "endDate": "2025-01-31",
            },
        )
        assert r.status_code == 200
        d = r.json()
        assert d["accountId"] == "empty_acc"
        assert d["history"] == []

    def test_history_chronological_sorting(
        self, authed_client, registered_user, seed_account
    ):
        uid, _ = registered_user
        acc = "sort_acc"
        seed_account(acc, uid)
        _write_summary(acc, "2025-01-05", "2025-01-05", account_value=500.0)
        _write_summary(acc, "2025-01-01", "2025-01-01", account_value=100.0)
        _write_summary(acc, "2025-01-10", "2025-01-10", account_value=1000.0)
        _write_summary(acc, "2025-01-01", "2025-01-10", account_value=9999.0)

        r = authed_client.get(
            "/api/ledger/history",
            params={
                "account_id": acc,
                "startDate": "2025-01-01",
                "endDate": "2025-01-15",
            },
        )
        assert r.status_code == 200
        history = r.json()["history"]
        assert len(history) == 3
        assert history[0]["date"] == "2025-01-01"
        assert history[0]["accountValue"] == 100.0
        assert history[1]["date"] == "2025-01-05"
        assert history[1]["accountValue"] == 500.0
        assert history[2]["date"] == "2025-01-10"
        assert history[2]["accountValue"] == 1000.0

    def test_history_empty_when_only_range_summary_row(
        self, authed_client, registered_user, seed_account
    ):
        """Daily history excludes range materialized rows (start != end); summary still reads the range row."""
        uid, _ = registered_user
        acc = "range_hist"
        seed_account(acc, uid)
        _write_summary(
            acc,
            "2025-06-01",
            "2025-06-30",
            cash_balance=888.0,
            net_pl=3.0,
        )
        rh = authed_client.get(
            "/api/ledger/history",
            params={
                "account_id": acc,
                "startDate": "2025-06-01",
                "endDate": "2025-06-30",
            },
        )
        assert rh.status_code == 200
        assert rh.json()["history"] == []

        rs = authed_client.get(
            "/api/ledger/summary",
            params={
                "account_id": acc,
                "startDate": "2025-06-01",
                "endDate": "2025-06-30",
            },
        )
        assert rs.status_code == 200
        d = rs.json()
        assert d["cashBalance"] == pytest.approx(888.0)
        assert d["netPL"] == pytest.approx(3.0)
