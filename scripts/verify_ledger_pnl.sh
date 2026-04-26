#!/usr/bin/env bash
# End-to-end check that live /api/ledger/summary computes realized and net (not zero placeholders):
#  - post TRADE buy + sell to /transactions
#  - set holding + snapshot
#  - expect realized > 0, netPL ≈ realizedPL + unrealizedPL
#
# Usage (after scripts/dev_servers.sh or manual starts):
#   ./scripts/verify_ledger_pnl.sh
#   GO_BASE=http://127.0.0.1:18080 PY_BASE=http://127.0.0.1:18081 ./scripts/verify_ledger_pnl.sh
#
# Requires: curl, jq; at least one API healthy.
#   SKIP_PY=1 — only test GO_BASE (e.g. when Python deps are not installed).
#
# Requires: curl, jq; Python optional when SKIP_PY=1.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
GO_BASE="${GO_BASE:-http://127.0.0.1:18080}"
PY_BASE="${PY_BASE:-http://127.0.0.1:18081}"
PASS='VerifyLedgerPnl!1'

# Last 7 days in UTC (string match for summary query)
if date -u -v-7d +%Y-%m-%d >/dev/null 2>&1; then
  END="$(date -u +%Y-%m-%d)"
  START="$(date -u -v-7d +%Y-%m-%d)"
else
  END="$(date -u +%Y-%m-%d)"
  START="$(date -u -d '7 days ago' +%Y-%m-%d)"
fi

die() { echo "error: $*" >&2; exit 1; }

require_health() {
  local base="$1" name="$2" code
  code="$(curl -sS -o /dev/null -w '%{http_code}' "${base}/health")" || die "${name}: curl failed for ${base}/health"
  [[ "$code" == "200" ]] || die "${name}: ${base}/health returned HTTP ${code} (start the API, e.g. ./scripts/dev_servers.sh)"
}

run_fifo_checks() {
  local BASE="$1" LABEL="$2"
  local STAMP EMAIL reg ACC PAD TOK http TICKER
  local EXP_REAL EXP_UNREAL EXP_NET

  # Expected: buy 10@100, sell 5@120 => realized 100; 5 sh @ 100, mark 150 => unreal 250; net 350
  EXP_REAL=100.0
  EXP_UNREAL=250.0
  EXP_NET=350.0

  STAMP="$(date +%s)-$$"
  EMAIL="pnl_fifo_${STAMP}@example.com"
  echo "== ${LABEL} FIFO P&L (${BASE}) =="

  reg="$(curl -sS -X POST "${BASE}/auth/register" -H 'Content-Type: application/json' \
    -d "{\"email\":\"${EMAIL}\",\"password\":\"${PASS}\"}")"
  echo "$reg" | jq -e '.user_id' >/dev/null || die "${LABEL}: register failed: $reg"
  ACC="$(echo "$reg" | jq -r '.user_id')"

  TOK="$(curl -sS -X POST "${BASE}/auth/login" -H 'Content-Type: application/json' \
    -d "{\"email\":\"${EMAIL}\",\"password\":\"${PASS}\"}" | jq -r '.access_token')"
  [[ -n "$TOK" && "$TOK" != "null" ]] || die "${LABEL}: login failed"

  http="$(curl -sS -o /tmp/pnl_deposit.json -w '%{http_code}' -X POST "${BASE}/accounts/${ACC}/deposit" \
    -H 'Content-Type: application/json' -H "Authorization: Bearer ${TOK}" \
    -d '{"amount":10000}')"
  [[ "$http" == "200" ]] || die "${LABEL}: deposit HTTP ${http} $(cat /tmp/pnl_deposit.json)"

  TICKER="$(curl -sS "${BASE}/tickers" | jq -r '.tickers[0].ticker_symbol? // empty')"
  [[ -n "$TICKER" ]] || die "${LABEL}: need at least one row from GET /tickers (seed tickers in local DB)"

  # TRADE lines (unauthenticated / internal-style POST) — no auth in api-go
  http="$(curl -sS -o /tmp/tx1.json -w '%{http_code}' -X POST "${BASE}/transactions" -H 'Content-Type: application/json' \
    -d "$(jq -n \
      --arg aid "$ACC" \
      --arg sym "$TICKER" \
      --arg tid "e2e-buy-${STAMP}" \
      '{
        account_id: $aid, type: "TRADE", amount: -1000, transaction_id: $tid, status: "COMPLETED",
        symbol: $sym, quantity: 10, price: 100
      }')")"
  [[ "$http" == "201" ]] || die "${LABEL}: POST buy TRADE HTTP ${http} $(cat /tmp/tx1.json)"
  http="$(curl -sS -o /tmp/tx2.json -w '%{http_code}' -X POST "${BASE}/transactions" -H 'Content-Type: application/json' \
    -d "$(jq -n \
      --arg aid "$ACC" \
      --arg sym "$TICKER" \
      --arg tid "e2e-sell-${STAMP}" \
      '{
        account_id: $aid, type: "TRADE", amount: 600, transaction_id: $tid, status: "COMPLETED",
        symbol: $sym, quantity: 5, price: 120
      }')")"
  [[ "$http" == "201" ]] || die "${LABEL}: POST sell TRADE HTTP ${http} $(cat /tmp/tx2.json)"

  http="$(curl -sS -o /tmp/snap2.json -w '%{http_code}' -X PUT "${BASE}/snapshots" -H 'Content-Type: application/json' \
    -d "{\"ticker_symbol\":\"${TICKER}\",\"price\":150,\"daily_change_pct\":0.0}")"
  [[ "$http" == "200" ]] || die "${LABEL}: PUT /snapshots failed HTTP ${http} $(cat /tmp/snap2.json)"

  http="$(curl -sS -o /tmp/hold2.json -w '%{http_code}' -X PUT "${BASE}/holdings/${ACC}" -H 'Content-Type: application/json' \
    -d "{\"ticker\":\"${TICKER}\",\"quantity\":5,\"cost_basis\":100}")"
  [[ "$http" == "200" ]] || die "${LABEL}: PUT /holdings failed HTTP ${http} $(cat /tmp/hold2.json)"

  local S
  S="$(curl -sS "${BASE}/api/ledger/summary?account_id=${ACC}&startDate=${START}&endDate=${END}" -H "Authorization: Bearer ${TOK}")"
  echo "$S" | jq -e 'has("realizedPL")' >/dev/null || die "${LABEL}: summary: $S"

  echo "$S" | jq -e "((.realizedPL - ${EXP_REAL}) | abs) < 0.1" >/dev/null \
    || die "${LABEL}: expected realizedPL ~ ${EXP_REAL}, got $(echo "$S" | jq -c .)"
  echo "$S" | jq -e "((.unrealizedPL - ${EXP_UNREAL}) | abs) < 0.1" >/dev/null \
    || die "${LABEL}: expected unrealizedPL ~ ${EXP_UNREAL}, got $(echo "$S" | jq -c .)"
  echo "$S" | jq -e "((.netPL - ${EXP_NET}) | abs) < 0.1" >/dev/null \
    || die "${LABEL}: expected netPL ~ ${EXP_NET}, got $(echo "$S" | jq -c .)"
  echo "$S" | jq -e "((.netPL - .realizedPL - .unrealizedPL) | abs) < 0.05" >/dev/null \
    || die "${LABEL}: netPL should be realized+unreal: $(echo "$S" | jq -c .)"

  echo "${LABEL}: FIFO realized / net P&L checks OK"
  echo
}

require_health "$GO_BASE" "Go API"

if [[ "${SKIP_PY:-0}" == "1" ]]; then
  run_fifo_checks "$GO_BASE" "go"
  echo "P&L verification passed (Go only, SKIP_PY=1)."
  exit 0
fi

require_health "$PY_BASE" "Python API"
run_fifo_checks "$GO_BASE" "go"
run_fifo_checks "$PY_BASE" "python"

echo "All P&L verification passed."
