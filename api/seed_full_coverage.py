"""Seed diverse ledger activity for full frontend coverage testing.

Covers all types (TRADE, TRANSFER, DIVIDEND, FEE, INTEREST),
subtypes (BUY, SELL, DEPOSIT, WITHDRAWAL), and statuses
(FILLED, COMPLETED, PENDING, CANCELLED, FAILED, POSTED).

Run with: uv run python seed_full_coverage.py
"""

import random
from datetime import UTC, datetime, timedelta

from database import bigtable as bt
from ledger_shared import (
    COL_AMOUNT,
    COL_AVG_FILL,
    COL_FAILURE,
    COL_FEE,
    COL_FILLED_QTY,
    COL_LEDGER_TYPE,
    COL_NOTES,
    COL_ORDER_ID,
    COL_ORDER_TYPE,
    COL_PRICE,
    COL_QUANTITY,
    COL_STATUS,
    COL_SUBTYPE,
    COL_SYMBOL,
    COL_TRANSFER_ID,
    COL_TS,
    activity_row_key,
    index_key,
    salt_prefix,
)

ACCOUNT_ID = "2000000000"

now = datetime.now(UTC)

# (id_suffix, hours_ago, type, subtype, symbol, qty, price, amount, fee, status, notes, order_id, transfer_id, order_type, filled_qty, avg_fill, failure_reason)
ACTIVITIES = [
    # --- TRADES: BUY ---
    ("buy_aapl_filled", 1, "TRADE", "BUY", "AAPL", 10, 191.20, -1912.00, 0.50, "FILLED", "Market order for AAPL", "ord_101", None, "MARKET", 10, 191.20, None),
    ("buy_tsla_filled", 3, "TRADE", "BUY", "TSLA", 5, 245.80, -1229.00, 0.35, "FILLED", "Limit order for TSLA", "ord_102", None, "LIMIT", 5, 245.80, None),
    ("buy_msft_pending", 5, "TRADE", "BUY", "MSFT", 8, 420.00, -3360.00, 0.00, "PENDING", "Limit order awaiting fill", "ord_103", None, "LIMIT", 0, None, None),
    ("buy_nvda_cancelled", 8, "TRADE", "BUY", "NVDA", 3, 800.00, -2400.00, 0.00, "CANCELLED", "Order cancelled by user", "ord_104", None, "LIMIT", 0, None, None),
    ("buy_amzn_failed", 12, "TRADE", "BUY", "AMZN", 15, 185.50, -2782.50, 0.00, "FAILED", "Insufficient buying power", "ord_105", None, "MARKET", 0, None, "Insufficient funds"),
    ("buy_googl_filled", 20, "TRADE", "BUY", "GOOGL", 6, 176.30, -1057.80, 0.30, "FILLED", "Market order for GOOGL", "ord_106", None, "MARKET", 6, 176.30, None),
    ("buy_meta_filled", 26, "TRADE", "BUY", "META", 2, 510.00, -1020.00, 0.25, "FILLED", "Limit order for META", "ord_107", None, "LIMIT", 2, 510.00, None),

    # --- TRADES: SELL ---
    ("sell_aapl_filled", 2, "TRADE", "SELL", "AAPL", 5, 195.40, 977.00, 0.50, "FILLED", "Limit sell AAPL", "ord_201", None, "LIMIT", 5, 195.40, None),
    ("sell_tsla_filled", 6, "TRADE", "SELL", "TSLA", 3, 250.10, 750.30, 0.35, "FILLED", "Market sell TSLA", "ord_202", None, "MARKET", 3, 250.10, None),
    ("sell_nvda_pending", 10, "TRADE", "SELL", "NVDA", 10, 850.00, 8500.00, 0.00, "PENDING", "Limit sell awaiting fill", "ord_203", None, "LIMIT", 0, None, None),
    ("sell_amzn_filled", 18, "TRADE", "SELL", "AMZN", 4, 190.20, 760.80, 0.20, "FILLED", "Market sell AMZN", "ord_204", None, "MARKET", 4, 190.20, None),
    ("sell_googl_cancelled", 24, "TRADE", "SELL", "GOOGL", 2, 180.00, 360.00, 0.00, "CANCELLED", "Cancelled — price moved", "ord_205", None, "LIMIT", 0, None, None),

    # --- TRANSFERS: DEPOSIT ---
    ("deposit_ach", 4, "TRANSFER", "DEPOSIT", None, None, None, 5000.00, 0.00, "COMPLETED", "ACH deposit", None, "tr_301", None, None, None, None),
    ("deposit_wire", 30, "TRANSFER", "DEPOSIT", None, None, None, 10000.00, 0.00, "COMPLETED", "Wire transfer from bank", None, "tr_302", None, None, None, None),
    ("deposit_pending", 7, "TRANSFER", "DEPOSIT", None, None, None, 2500.00, 0.00, "PENDING", "ACH deposit processing", None, "tr_303", None, None, None, None),
    ("deposit_failed", 48, "TRANSFER", "DEPOSIT", None, None, None, 1000.00, 0.00, "FAILED", "ACH deposit returned", None, "tr_304", None, None, None, None, ),

    # --- TRANSFERS: WITHDRAWAL ---
    ("withdraw_ach", 14, "TRANSFER", "WITHDRAWAL", None, None, None, -2000.00, 0.00, "COMPLETED", "ACH withdrawal", None, "tr_401", None, None, None, None),
    ("withdraw_wire", 36, "TRANSFER", "WITHDRAWAL", None, None, None, -5000.00, 25.00, "COMPLETED", "Wire withdrawal (fee applied)", None, "tr_402", None, None, None, None),
    ("withdraw_pending", 9, "TRANSFER", "WITHDRAWAL", None, None, None, -1500.00, 0.00, "PENDING", "Withdrawal processing", None, "tr_403", None, None, None, None),
    ("withdraw_cancelled", 50, "TRANSFER", "WITHDRAWAL", None, None, None, -3000.00, 0.00, "CANCELLED", "Withdrawal cancelled by user", None, "tr_404", None, None, None, None),

    # --- DIVIDENDS ---
    ("div_aapl", 16, "DIVIDEND", None, "AAPL", None, None, 4.80, 0.00, "POSTED", "Quarterly dividend — AAPL", None, None, None, None, None, None),
    ("div_msft", 40, "DIVIDEND", None, "MSFT", None, None, 6.30, 0.00, "POSTED", "Quarterly dividend — MSFT", None, None, None, None, None, None),
    ("div_googl", 72, "DIVIDEND", None, "GOOGL", None, None, 3.20, 0.00, "POSTED", "Quarterly dividend — GOOGL", None, None, None, None, None, None),

    # --- FEES ---
    ("fee_sec", 11, "FEE", None, None, None, None, -0.25, 0.00, "POSTED", "SEC fee", None, None, None, None, None, None),
    ("fee_taf", 22, "FEE", None, None, None, None, -0.15, 0.00, "POSTED", "TAF fee", None, None, None, None, None, None),
    ("fee_platform", 44, "FEE", None, None, None, None, -9.99, 0.00, "POSTED", "Monthly platform fee", None, None, None, None, None, None),
    ("fee_margin", 60, "FEE", None, None, None, None, -12.50, 0.00, "POSTED", "Margin interest charge", None, None, None, None, None, None),

    # --- INTEREST ---
    ("interest_cash", 28, "INTEREST", None, None, None, None, 2.15, 0.00, "POSTED", "Cash sweep interest", None, None, None, None, None, None),
    ("interest_margin", 56, "INTEREST", None, None, None, None, -8.40, 0.00, "POSTED", "Margin interest accrued", None, None, None, None, None, None),
]


def seed():
    salt = salt_prefix(ACCOUNT_ID)
    count = 0

    for row in ACTIVITIES:
        (aid, hours_ago, ltype, subtype, symbol, qty, price, amount,
         fee, status, notes, order_id, transfer_id, order_type,
         filled_qty, avg_fill, failure) = row

        ts = now - timedelta(hours=hours_ago)
        ts_us = int(ts.timestamp() * 1_000_000)
        rev_ts = bt.MAX_TIMESTAMP - ts_us
        activity_id = f"cov_{aid}"

        row_key = activity_row_key(ACCOUNT_ID, rev_ts, activity_id)

        cols: dict[str, str | float] = {
            COL_TS: ts.isoformat(),
            COL_LEDGER_TYPE: ltype,
            COL_STATUS: status,
            COL_FEE: fee,
        }
        if amount is not None:
            cols[COL_AMOUNT] = amount
        if subtype:
            cols[COL_SUBTYPE] = subtype
        if symbol:
            cols[COL_SYMBOL] = symbol
        if qty is not None:
            cols[COL_QUANTITY] = float(qty)
        if price is not None:
            cols[COL_PRICE] = float(price)
        if notes:
            cols[COL_NOTES] = notes
        if order_id:
            cols[COL_ORDER_ID] = order_id
        if transfer_id:
            cols[COL_TRANSFER_ID] = transfer_id
        if order_type:
            cols[COL_ORDER_TYPE] = order_type
        if filled_qty is not None:
            cols[COL_FILLED_QTY] = float(filled_qty)
        if avg_fill is not None:
            cols[COL_AVG_FILL] = float(avg_fill)
        if failure:
            cols[COL_FAILURE] = failure

        bt.write_row(bt.TABLE_LEDGER, row_key, cols)
        bt.write_row(bt.TABLE_LEDGER, index_key(activity_id), {"pk": row_key.decode("utf-8")})
        count += 1

    print(f"Seeded {count} diverse ledger activities for account {ACCOUNT_ID}")
    print(f"  Types:    TRADE (BUY/SELL), TRANSFER (DEPOSIT/WITHDRAWAL), DIVIDEND, FEE, INTEREST")
    print(f"  Statuses: FILLED, COMPLETED, PENDING, CANCELLED, FAILED, POSTED")
    print(f"  Symbols:  AAPL, TSLA, MSFT, NVDA, AMZN, GOOGL, META")
    print(f"  Time range: last {max(r[1] for r in ACTIVITIES)} hours from now")


if __name__ == "__main__":
    seed()
