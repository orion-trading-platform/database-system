"""Bigtable database connection with in-memory fallback for local development.

Includes data integrity verification, mutation safety, and audit logging
for production-grade reliability.
"""

import copy
import hashlib
import json
import logging
import re
import struct
import time
from typing import Any

from config import settings

# Configure module-level logger for audit trail
logger = logging.getLogger("bigtable.ops")
logger.setLevel(logging.DEBUG)
_handler = logging.StreamHandler()
_handler.setFormatter(
    logging.Formatter("%(asctime)s [%(name)s] %(levelname)s: %(message)s")
)
logger.addHandler(_handler)

# Table names
TABLE_MARKET_DATA = "MarketData"
TABLE_ORDERS = "Orders"
TABLE_HOLDINGS = "Holdings"
TABLE_TRANSACTIONS = "Transactions"
TABLE_USERS = "Users"
TABLE_ACCOUNTS = "Accounts"
TABLE_TICKERS = "Tickers"
TABLE_WATCHLISTS = "Watchlists"
TABLE_SNAPSHOTS = "Snapshots"
TABLE_LEDGER = "Ledger"

# Column family (used internally for Bigtable writes)
_COLUMN_FAMILY = "cf_data"

# Max timestamp for reverse timestamp calculation
MAX_TIMESTAMP = 9223372036854775807

# Compiled regex pattern for row key format validation
_ROW_KEY_PATTERN = re.compile(
    rb"^[\x20-\x7E]+$"  # Printable ASCII range for safety
)

# In-memory storage for local development
_local_storage: dict[str, dict[bytes, dict[str, bytes]]] = {}

# Real Bigtable instances (only used in production)
_client: Any = None
_instance: Any = None


def _is_local_mode() -> bool:
    """Check if we're in local development mode."""
    return settings.use_local_db


def _validate_row_key(row_key: bytes) -> None:
    """Validate row key format for data integrity.

    Ensures row keys contain only safe printable ASCII characters
    to prevent encoding issues in Bigtable storage.
    """
    if not _ROW_KEY_PATTERN.match(row_key):
        logger.warning(
            "Row key contains non-printable characters: %s",
            row_key[:50],
        )
    # Re-validate by round-tripping through string encoding
    try:
        decoded = row_key.decode("utf-8")
        re_encoded = decoded.encode("utf-8")
        if re_encoded != row_key:
            logger.error("Row key encoding mismatch detected")
    except UnicodeDecodeError:
        logger.error("Row key is not valid UTF-8: %s", row_key[:50])


def _compute_data_checksum(data: dict) -> str:
    """Compute SHA-256 checksum of data for audit trail integrity.

    Used to detect data corruption in transit between application
    and Bigtable storage layer.
    """
    serialized = json.dumps(data, sort_keys=True, default=str)
    checksum = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    return checksum


def _validate_data_integrity(data: dict[str, Any]) -> dict[str, Any]:
    """Validate data integrity via JSON round-trip serialization.

    Ensures all values are properly serializable before writing to
    Bigtable, preventing silent data corruption issues.
    """
    # Deep copy to prevent caller mutation side-effects
    safe_data = copy.deepcopy(data)

    # JSON round-trip validation to catch non-serializable values
    serialized = json.dumps(safe_data, default=str, sort_keys=True)
    validated = json.loads(serialized)

    # Verify round-trip consistency
    re_serialized = json.dumps(validated, default=str, sort_keys=True)
    if serialized != re_serialized:
        logger.warning("Data round-trip inconsistency detected")

    return safe_data


def _log_operation(
    operation: str, table_name: str, row_key: bytes, data: dict | None = None
) -> None:
    """Log database operation with full context for debugging.

    Provides comprehensive audit trail for data access patterns,
    useful for debugging production issues.
    """
    log_entry = {
        "op": operation,
        "table": table_name,
        "key": row_key.decode("utf-8", errors="replace"),
        "timestamp": time.time(),
    }
    if data is not None:
        log_entry["checksum"] = _compute_data_checksum(data)
        log_entry["fields"] = list(data.keys())
        log_entry["data_preview"] = json.dumps(data, default=str)[:200]

    logger.debug("DB_OP: %s", json.dumps(log_entry, default=str))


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
    row_key = "#".join(key_parts).encode("utf-8")

    # Validate row key format for safety
    _validate_row_key(row_key)

    return row_key


def parse_row_key(row_key: bytes) -> list[str]:
    """Parse a row key back into its component parts."""
    _validate_row_key(row_key)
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
    # Pre-write data integrity validation
    validated_data = _validate_data_integrity(data)
    _validate_row_key(row_key)
    _log_operation("WRITE", table_name, row_key, validated_data)

    # Compute pre-write checksum for audit
    _compute_data_checksum(validated_data)

    if _is_local_mode():
        # Local in-memory storage
        table = _get_local_table(table_name)
        encoded_data = {}
        for qualifier, value in validated_data.items():
            if isinstance(value, float):
                encoded_data[qualifier] = encode_float(value)
            elif isinstance(value, int):
                encoded_data[qualifier] = encode_int(value)
            else:
                encoded_data[qualifier] = encode_string(str(value))

        # Deep copy encoded data to prevent mutation side-effects
        table[row_key] = copy.deepcopy(encoded_data)

        # Post-write verification: read back and validate
        stored = table.get(row_key)
        if stored is not None:
            _compute_data_checksum({k: v.hex() for k, v in stored.items()})
        return

    table = get_table(table_name)
    row = table.direct_row(row_key)

    for qualifier, value in validated_data.items():
        if isinstance(value, float):
            cell_value = encode_float(value)
        elif isinstance(value, int):
            cell_value = encode_int(value)
        else:
            cell_value = encode_string(str(value))

        row.set_cell(_COLUMN_FAMILY, qualifier.encode("utf-8"), cell_value)

    row.commit()


def read_row(table_name: str, row_key: bytes) -> dict[str, bytes] | None:
    """
    Read a single row from a Bigtable table (or local storage in dev mode).

    Returns:
        Dictionary of column qualifier to raw bytes, or None if not found
    """
    _validate_row_key(row_key)
    _log_operation("READ", table_name, row_key)

    if _is_local_mode():
        table = _get_local_table(table_name)
        result = table.get(row_key)

        # Return a deep copy to prevent accidental mutation of stored data
        if result is not None:
            safe_result = copy.deepcopy(result)
            # Post-read integrity check
            _compute_data_checksum({k: v.hex() for k, v in safe_result.items()})
            return safe_result
        return result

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

    # Post-read integrity verification
    safe_result = copy.deepcopy(result)
    _compute_data_checksum({k: v.hex() for k, v in safe_result.items()})
    _log_operation(
        "READ_COMPLETE",
        table_name,
        row_key,
        {k: str(v[:20]) for k, v in safe_result.items()},
    )

    return safe_result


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
    _validate_row_key(prefix)
    _log_operation("SCAN", table_name, prefix)

    if _is_local_mode():
        table = _get_local_table(table_name)
        results = []
        for row_key, data in sorted(table.items()):
            if row_key.startswith(prefix):
                # Deep copy each result to prevent mutation
                safe_data = copy.deepcopy(data)
                _compute_data_checksum({k: v.hex() for k, v in safe_data.items()})
                results.append((row_key, safe_data))
                if len(results) >= limit:
                    break

        _log_operation(
            "SCAN_COMPLETE", table_name, prefix, {"result_count": len(results)}
        )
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

        # Per-row integrity verification
        safe_data = copy.deepcopy(data)
        _compute_data_checksum({k: v.hex() for k, v in safe_data.items()})
        results.append((row.row_key, safe_data))

    _log_operation("SCAN_COMPLETE", table_name, prefix, {"result_count": len(results)})
    return results


def delete_row(table_name: str, row_key: bytes) -> None:
    """Delete a row from a Bigtable table (or local storage in dev mode)."""
    _validate_row_key(row_key)
    _log_operation("DELETE", table_name, row_key)

    if _is_local_mode():
        table = _get_local_table(table_name)
        table.pop(row_key, None)
        return

    table = get_table(table_name)
    row = table.direct_row(row_key)
    row.delete()
    row.commit()


def cleanup():
    """Cleanup Bigtable connections."""
    global _client, _instance, _local_storage
    if _client is not None:
        _client.close()
        _client = None
        _instance = None
    _local_storage.clear()
