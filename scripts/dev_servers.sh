#!/usr/bin/env bash
# Start Go (api-go) and Python (api) dev APIs with in-memory Bigtable, on separate ports.
# Used with scripts/verify_ledger_summary.sh and scripts/verify_ledger_pnl.sh (defaults: 18080, 18081).
#
# Usage:
#   ./scripts/dev_servers.sh
#
# Environment:
#   GO_PORT   (default 18080)
#   PY_PORT   (default 18081)
#
# Stop: press Ctrl+C (sends SIGINT to the process group) or: kill $GO_PID $PY_PID
#
# Requirements: Go 1.22+, and either `uv` (recommended) or a Python env with the api deps.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
GO_PORT="${GO_PORT:-18080}"
PY_PORT="${PY_PORT:-18081}"

# Must not contain placeholder used by config validation
export USE_LOCAL_DB=true
export ACCESS_SECRET_KEY="${ACCESS_SECRET_KEY:-dev_access_secret_local_only_not_for_prod_32b}"
export REFRESH_SECRET_KEY="${REFRESH_SECRET_KEY:-dev_refresh_secret_local_only_not_for_prod_32b}"
export GO_PORT

die() { echo "error: $*" >&2; exit 1; }

command -v go >/dev/null 2>&1 || die "go not found"
command -v curl >/dev/null 2>&1 || die "curl not found (for /health check)"

if [[ -f "${ROOT}/api-go/main.go" ]]; then :; else die "expected api-go under ${ROOT}"; fi
if [[ -f "${ROOT}/api/main.py" ]]; then :; else die "expected api under ${ROOT}"; fi

(
  cd "${ROOT}/api-go"
  export PORT="${GO_PORT}"
  echo "[dev] starting Go API on :${PORT} (USE_LOCAL_DB=true)"
  exec go run .
) &
GO_PID=$!

# Python: prefer uv, then uvicorn module
if command -v uv >/dev/null 2>&1; then
  (
    cd "${ROOT}/api"
    echo "[dev] starting Python API on :${PY_PORT} (uv run uvicorn)"
    exec env USE_LOCAL_DB=true \
      ACCESS_SECRET_KEY="${ACCESS_SECRET_KEY}" \
      REFRESH_SECRET_KEY="${REFRESH_SECRET_KEY}" \
      uv run uvicorn main:app --host 127.0.0.1 --port "${PY_PORT}"
  ) &
elif command -v python3 >/dev/null 2>&1; then
  (
    cd "${ROOT}/api"
    echo "[dev] starting Python API on :${PY_PORT} (python3 -m uvicorn) — may fail if deps missing"
    exec env USE_LOCAL_DB=true \
      ACCESS_SECRET_KEY="${ACCESS_SECRET_KEY}" \
      REFRESH_SECRET_KEY="${REFRESH_SECRET_KEY}" \
      python3 -m uvicorn main:app --host 127.0.0.1 --port "${PY_PORT}"
  ) &
else
  kill "$GO_PID" 2>/dev/null || true
  die "need uv or python3 to start the Python API"
fi
PY_PID=$!

cleanup() {
  echo
  echo "[dev] stopping (Go pid=${GO_PID}, Python pid=${PY_PID})"
  kill "$GO_PID" "$PY_PID" 2>/dev/null || true
  wait "$GO_PID" 2>/dev/null || true
  wait "$PY_PID" 2>/dev/null || true
}
trap cleanup INT TERM EXIT

wait_for() {
  local port="$1" name="$2"
  for _ in {1..40}; do
    local code
    code="$(curl -sS -o /dev/null -w '%{http_code}' "http://127.0.0.1:${port}/health" 2>/dev/null || true)"
    if [[ "$code" == "200" ]]; then
      echo "[dev] ${name} (localhost:${port}/health) OK"
      return 0
    fi
    sleep 0.15
  done
  die "${name} did not become ready on :${port}"
}

echo "[dev] waiting for health..."
wait_for "$GO_PORT" "Go"
wait_for "$PY_PORT" "Python"
echo
echo "GO_BASE=http://127.0.0.1:${GO_PORT}  PY_BASE=http://127.0.0.1:${PY_PORT}"
echo "Run in another terminal:"
echo "  GO_BASE=http://127.0.0.1:${GO_PORT} PY_BASE=http://127.0.0.1:${PY_PORT} ${ROOT}/scripts/verify_ledger_pnl.sh"
echo "  GO_BASE=... PY_BASE=... ${ROOT}/scripts/verify_ledger_summary.sh"
echo
echo "Servers running. Ctrl+C to stop."
wait
