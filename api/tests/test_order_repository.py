"""Tests for Bigtable orders repository."""

from database import bigtable as bt
from models.schemas import OrderCreate
from orderdomain import OrderStatus
from repositories.order_repository import BigtableOrdersRepository, read_order_model


def test_repository_list_active_merges_prefixes():
    repo = BigtableOrdersRepository()
    ts1, ts2, ts3 = 1_700_000_000_000_001, 1_700_000_000_000_002, 1_700_000_000_000_003
    oc = OrderCreate(
        ticker="AB",
        user_id="1",
        account_id="a",
        side="BUY",
        order_type="LIMIT",
        quantity=10.0,
        limit_price=1.0,
    )
    for ts, st in [
        (ts1, OrderStatus.PENDING),
        (ts2, OrderStatus.PARTIALLY_FILLED),
        (ts3, OrderStatus.PENDING),
    ]:
        row_key = bt.create_row_key("AB", st, ts)
        bt.write_row(
            bt.TABLE_ORDERS,
            row_key,
            {
                "u_id": oc.user_id,
                "acc_id": oc.account_id,
                "side": oc.side,
                "order_type": oc.order_type,
                "qty": oc.quantity,
                "limit_price": oc.limit_price,
                "filled_qty": 0.0,
            },
        )
    rows = repo.list_active("AB", 10)
    assert len(rows) == 3
    want_keys = [
        bt.create_row_key("AB", OrderStatus.PARTIALLY_FILLED, ts2),
        bt.create_row_key("AB", OrderStatus.PENDING, ts1),
        bt.create_row_key("AB", OrderStatus.PENDING, ts3),
    ]
    assert [rk for rk, _ in rows] == want_keys


def test_read_order_model_roundtrip():
    ts = 1_900_000_000_000_007
    key = bt.create_row_key("QQ", OrderStatus.PENDING, ts)
    bt.write_row(
        bt.TABLE_ORDERS,
        key,
        {
            "u_id": "10",
            "acc_id": "acc",
            "side": "BUY",
            "order_type": "LIMIT",
            "qty": 100.0,
            "limit_price": 42.5,
            "filled_qty": 0.0,
        },
    )
    data = bt.read_row(bt.TABLE_ORDERS, key)
    assert data is not None
    m = read_order_model(key, data)
    assert m.ticker == "QQ" and m.status == OrderStatus.PENDING
    assert m.timestamp == ts and m.account_id == "acc"
    assert m.quantity == 100.0 and m.limit_price == 42.5


def test_resolve_pending_or_partial():
    repo = BigtableOrdersRepository()
    ts = 1_800_000_000_000_001
    key = bt.create_row_key("Z", OrderStatus.PARTIALLY_FILLED, ts)
    bt.write_row(
        bt.TABLE_ORDERS,
        key,
        {
            "u_id": "u",
            "acc_id": "a",
            "side": "SELL",
            "order_type": "MARKET",
            "qty": 5.0,
            "limit_price": 0.0,
            "filled_qty": 2.0,
        },
    )
    got_key, data = repo.resolve_pending_or_partial("Z", ts)
    assert got_key == key and data is not None
