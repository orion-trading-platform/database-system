"""Bigtable database connection with in-memory fallback for local development."""

import struct
import time
from typing import Any

from config import settings

# Table names
TABLE_MARKET_DATA = "MarketData"
TABLE_ORDERS = "Orders"
TABLE_HOLDINGS = "Holdings"
TABLE_TRANSACTIONS = "Transactions"

# Column family
COLUMN_FAMILY = "cf_data"

# Max timestamp for reverse timestamp calculation
MAX_TIMESTAMP = 9223372036854775807

# In-memory storage for local development
_local_storage: dict[str, dict[bytes, dict[str, bytes]]] = {}

# Real Bigtable instances (only used in production)
_client: Any = None
_instance: Any = None


def _is_local_mode() -> bool:
    """Check if we're in local development mode."""
    return settings.use_local_db


def _get_local_table(table_name: str) -> dict[bytes, dict[str, bytes]]:
    """Get or create a local in-memory table."""
    if table_name not in _local_storage:
        _local_storage[table_name] = {}
    return _local_storage[table_name]


def get_client():
    """Get or create the Bigtable client."""
    global _client
    if _client is None and not _is_local_mode():
        from google.cloud import bigtable

        _client = bigtable.Client(project=settings.bigtable_project_id, admin=True)
    return _client


def get_instance():
    """Get or create the Bigtable instance."""
    global _instance
    if _instance is None and not _is_local_mode():
        client = get_client()
        _instance = client.instance(settings.bigtable_instance_id)
    return _instance


def get_table(table_name: str):
    """Get a Bigtable table."""
    if _is_local_mode():
        return None  # Local mode uses dict storage
    instance = get_instance()
    return instance.table(table_name)


def reverse_timestamp(ts: int | None = None) -> int:
    """
    Generate a reverse timestamp for row key ordering.
    Bigtable sorts lexicographically, so reverse timestamps ensure
    newest entries come first in prefix scans.
    """
    if ts is None:
        ts = int(time.time() * 1000000)  # Microseconds
    return MAX_TIMESTAMP - ts


def create_row_key(*parts: str | int) -> bytes:
    """
    Create a row key from parts separated by #.
    Integers are padded for proper lexicographic ordering.
    """
    key_parts = []
    for part in parts:
        if isinstance(part, int):
            # Pad integers to 20 digits for proper ordering
            key_parts.append(f"{part:020d}")
        else:
            key_parts.append(str(part))
    return "#".join(key_parts).encode("utf-8")


def parse_row_key(row_key: bytes) -> list[str]:
    """Parse a row key back into its component parts."""
    return row_key.decode("utf-8").split("#")


def encode_float(value: float) -> bytes:
    """Encode a float value for Bigtable storage."""
    return struct.pack(">d", value)


def decode_float(data: bytes) -> float:
    """Decode a float value from Bigtable storage."""
    if len(data) < 8:
        return 0.0
    return struct.unpack(">d", data)[0]


def encode_int(value: int) -> bytes:
    """Encode an integer value for Bigtable storage."""
    return struct.pack(">q", value)


def decode_int(data: bytes) -> int:
    """Decode an integer value from Bigtable storage."""
    if len(data) < 8:
        return 0
    return struct.unpack(">q", data)[0]


def encode_string(value: str) -> bytes:
    """Encode a string value for Bigtable storage."""
    return value.encode("utf-8")


def decode_string(data: bytes) -> str:
    """Decode a string value from Bigtable storage."""
    return data.decode("utf-8")


def write_row(table_name: str, row_key: bytes, data: dict[str, Any]) -> None:
    """
    Write a row to a Bigtable table (or local storage in dev mode).

    Args:
        table_name: Name of the table
        row_key: Row key as bytes
        data: Dictionary of column qualifier to value
    """
    if _is_local_mode():
        # Local in-memory storage
        table = _get_local_table(table_name)
        encoded_data = {}
        for qualifier, value in data.items():
            if isinstance(value, float):
                encoded_data[qualifier] = encode_float(value)
            elif isinstance(value, int):
                encoded_data[qualifier] = encode_int(value)
            else:
                encoded_data[qualifier] = encode_string(str(value))
        table[row_key] = encoded_data
        return

    # Production Bigtable
    from google.cloud import bigtable

    table = get_table(table_name)
    row = table.direct_row(row_key)

    for qualifier, value in data.items():
        if isinstance(value, float):
            cell_value = encode_float(value)
        elif isinstance(value, int):
            cell_value = encode_int(value)
        else:
            cell_value = encode_string(str(value))

        row.set_cell(COLUMN_FAMILY, qualifier.encode("utf-8"), cell_value)

    row.commit()


def read_row(table_name: str, row_key: bytes) -> dict[str, bytes] | None:
    """
    Read a single row from a Bigtable table (or local storage in dev mode).

    Returns:
        Dictionary of column qualifier to raw bytes, or None if not found
    """
    if _is_local_mode():
        table = _get_local_table(table_name)
        return table.get(row_key)

    # Production Bigtable
    table = get_table(table_name)
    row = table.read_row(row_key)

    if row is None:
        return None

    result = {}
    for cf, columns in row.cells.items():
        for col, cells in columns.items():
            if cells:
                qualifier = col.decode("utf-8") if isinstance(col, bytes) else col
                result[qualifier] = cells[0].value

    return result


def prefix_scan(
    table_name: str,
    prefix: bytes,
    limit: int = 100,
) -> list[tuple[bytes, dict[str, bytes]]]:
    """
    Scan rows with a given prefix.

    Returns:
        List of (row_key, data) tuples
    """
    if _is_local_mode():
        table = _get_local_table(table_name)
        results = []
        for row_key, data in sorted(table.items()):
            if row_key.startswith(prefix):
                results.append((row_key, data))
                if len(results) >= limit:
                    break
        return results

    # Production Bigtable
    from google.cloud.bigtable import row_filters

    table = get_table(table_name)

    # Create end key for prefix scan
    end_key = prefix[:-1] + bytes([prefix[-1] + 1]) if prefix else b"\xff"

    rows = table.read_rows(
        start_key=prefix,
        end_key=end_key,
        limit=limit,
        filter_=row_filters.CellsColumnLimitFilter(1),
    )

    results = []
    for row in rows:
        data = {}
        for cf, columns in row.cells.items():
            for col, cells in columns.items():
                if cells:
                    qualifier = col.decode("utf-8") if isinstance(col, bytes) else col
                    data[qualifier] = cells[0].value
        results.append((row.row_key, data))

    return results


def range_scan(
    table_name: str,
    start_key: bytes,
    end_key: bytes,
    limit: int = 100,
) -> list[tuple[bytes, dict[str, bytes]]]:
    """
    Scan rows within a key range.

    Returns:
        List of (row_key, data) tuples
    """
    if _is_local_mode():
        table = _get_local_table(table_name)
        results = []
        for row_key, data in sorted(table.items()):
            if start_key <= row_key < end_key:
                results.append((row_key, data))
                if len(results) >= limit:
                    break
        return results

    # Production Bigtable
    from google.cloud.bigtable import row_filters

    table = get_table(table_name)

    rows = table.read_rows(
        start_key=start_key,
        end_key=end_key,
        limit=limit,
        filter_=row_filters.CellsColumnLimitFilter(1),
    )

    results = []
    for row in rows:
        data = {}
        for cf, columns in row.cells.items():
            for col, cells in columns.items():
                if cells:
                    qualifier = col.decode("utf-8") if isinstance(col, bytes) else col
                    data[qualifier] = cells[0].value
        results.append((row.row_key, data))

    return results


def cleanup():
    """Cleanup Bigtable connections."""
    global _client, _instance, _local_storage
    if _client is not None:
        _client.close()
        _client = None
        _instance = None
    _local_storage.clear()
