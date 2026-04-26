#!/usr/bin/env python3
"""Compare two LedgerSummary-shaped JSON objects with float tolerance."""
from __future__ import annotations

import json
import sys

TOL = 1e-3


def close(a: object, b: object) -> bool:
    if isinstance(a, dict) and isinstance(b, dict):
        if set(a.keys()) != set(b.keys()):
            return False
        return all(close(a[k], b[k]) for k in sorted(a.keys()))
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return False
        return all(close(x, y) for x, y in zip(a, b))
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) <= TOL
    return a == b


def main() -> None:
    if len(sys.argv) != 3:
        print("usage: ledger_json_equal.py a.json b.json", file=sys.stderr)
        sys.exit(2)
    with open(sys.argv[1], encoding="utf-8") as f:
        a = json.load(f)
    with open(sys.argv[2], encoding="utf-8") as f:
        b = json.load(f)
    if not close(a, b):
        print("JSON differs beyond tolerance:", file=sys.stderr)
        print(json.dumps(a, indent=2), file=sys.stderr)
        print("--- vs ---", file=sys.stderr)
        print(json.dumps(b, indent=2), file=sys.stderr)
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
