#!/usr/bin/env bash
# Verify ledger summary behavior against local Go and Python APIs.
#
# Usage:
#   ./scripts/verify_ledger_summary.sh
#   GO_BASE=http://127.0.0.1:18080 PY_BASE=http://127.0.0.1:18081 ./scripts/verify_ledger_summary.sh
#
# Requires: curl, jq, python3
# Prerequisite: both servers running (defaults: Go 18080, Python 18081).

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
GO_BASE="${GO_BASE:-http://127.0.0.1:18080}"
PY_BASE="${PY_BASE:-http://127.0.0.1:18081}"
PASS='VerifyLedgerSummary!1'

# Portable UTC date N days ago (START) and today (END)
if date -u -v-7d +%Y-%m-%d >/dev/null 2>&1; then
  END="$(date -u +%Y-%m-%d)"
  START="$(date -u -v-7d +%Y-%m-%d)"
else
  END="$(date -u +%Y-%m-%d)"
  START="$(date -u -d '7 days ago' +%Y-%m-%d)"
fi

die() {
  echo "error: $*" >&2
  exit 1
}

require_health() {
  local base="$1"
  local name="$2"
  local code
  code="$(curl -sS -o /dev/null -w '%{http_code}' "${base}/health")" || die "${name}: curl failed for ${base}/health"
  [[ "$code" == "200" ]] || die "${name}: ${base}/health returned HTTP ${code} (start the ${name} API?)"
}

# $1 base $2 label
run_suite() {
  local BASE="$1"
  local LABEL="$2"
  local STAMP ACC PAD TOK DEPOSIT reg http code

  STAMP="$(date +%s)-$$"
  # example.com is accepted by Python email validation; e2e.local is not.
  local EMAIL="ledger_${STAMP}@example.com"

  echo "== ${LABEL} (${BASE}) =="

  reg="$(curl -sS -X POST "${BASE}/auth/register" -H 'Content-Type: application/json' \
    -d "{\"email\":\"${EMAIL}\",\"password\":\"${PASS}\"}")"
  echo "$reg" | jq -e '.user_id' >/dev/null || die "${LABEL}: register failed: $reg"
  ACC="$(echo "$reg" | jq -r '.user_id')"
  PAD="$(printf '%020d' "$ACC")"

  TOK="$(curl -sS -X POST "${BASE}/auth/login" -H 'Content-Type: application/json' \
    -d "{\"email\":\"${EMAIL}\",\"password\":\"${PASS}\"}" | jq -r '.access_token')"
  [[ -n "$TOK" && "$TOK" != "null" ]] || die "${LABEL}: login failed"

  DEPOSIT=5123.45
  http="$(curl -sS -o /tmp/deposit_resp.json -w '%{http_code}' -X POST "${BASE}/accounts/${ACC}/deposit" \
    -H 'Content-Type: application/json' -H "Authorization: Bearer ${TOK}" \
    -d "{\"amount\":${DEPOSIT}}")"
  [[ "$http" == "200" ]] || die "${LABEL}: deposit HTTP ${http} $(cat /tmp/deposit_resp.json)"

  fetch_summary() {
    local aid="$1"
    local sd="$2"
    local ed="$3"
    curl -sS "${BASE}/api/ledger/summary?account_id=${aid}&startDate=${sd}&endDate=${ed}" \
      -H "Authorization: Bearer ${TOK}"
  }

  # short vs padded account_id (calendar range)
  local S_SHORT S_PAD
  S_SHORT="$(fetch_summary "$ACC" "$START" "$END")"
  S_PAD="$(fetch_summary "$PAD" "$START" "$END")"
  echo "$S_SHORT" | jq -e 'has("cashBalance")' >/dev/null || die "${LABEL}: summary missing cashBalance: $S_SHORT"
  echo "$S_SHORT" | jq . > /tmp/s_short.json
  echo "$S_PAD" | jq . > /tmp/s_pad.json
  python3 "${ROOT}/scripts/ledger_json_equal.py" /tmp/s_short.json /tmp/s_pad.json \
    || die "${LABEL}: short vs padded account_id summaries differ"

  # YYYY-MM-DD vs ISO-8601 bounds (same UTC calendar days → same normalized key)
  local S_ISO
  S_ISO="$(fetch_summary "$ACC" "${START}T12:00:00.000Z" "${END}T12:00:00.000Z")"
  echo "$S_ISO" | jq . > /tmp/s_iso.json
  python3 "${ROOT}/scripts/ledger_json_equal.py" /tmp/s_short.json /tmp/s_iso.json \
    || die "${LABEL}: calendar vs ISO mid-day summaries differ"

  # Slack-style range (fixed pattern; only checks HTTP 200 + numeric consistency)
  local S_SLACK
  S_SLACK="$(fetch_summary "$ACC" "2026-04-17T05:00:00.000Z" "2026-04-24T04:59:59.999Z")"
  echo "$S_SLACK" | jq -e 'has("cashBalance")' >/dev/null || die "${LABEL}: slack-style summary failed: $S_SLACK"

  # Balances should match deposit when no positions (live summary)
  echo "$S_SHORT" | jq -e "(.cashBalance - ${DEPOSIT} | abs) < 0.01" >/dev/null \
    || die "${LABEL}: expected cashBalance ~ ${DEPOSIT}, got $(echo "$S_SHORT" | jq -c .)"
  echo "$S_SHORT" | jq -e "(.accountValue - .cashBalance | abs) < 0.01" >/dev/null \
    || die "${LABEL}: expected accountValue ~= cash (no holdings), got $(echo "$S_SHORT" | jq -c .)"
  echo "$S_SHORT" | jq -e "(.buyingPower - .cashBalance | abs) < 0.01" >/dev/null \
    || die "${LABEL}: expected buyingPower ~= cash, got $(echo "$S_SHORT" | jq -c .)"

  # optional: unrealized P/L when a ticker exists (PUT /snapshots requires a seeded ticker row)
  local TICKER
  TICKER="$(curl -sS "${BASE}/tickers" | jq -r '.tickers[0].ticker_symbol? // empty')"
  if [[ -n "$TICKER" ]]; then
    local QTY BASIS PRICE MV EXP_UNREAL
    QTY=2
    BASIS=150
    PRICE=200
    MV="$(python3 -c "print(${QTY} * ${PRICE})")"
    EXP_UNREAL="$(python3 -c "print((${PRICE} - ${BASIS}) * ${QTY})")"

    http="$(curl -sS -o /tmp/snap_put.json -w '%{http_code}' -X PUT "${BASE}/snapshots" \
      -H 'Content-Type: application/json' \
      -d "{\"ticker_symbol\":\"${TICKER}\",\"price\":${PRICE},\"daily_change_pct\":1.0}")"
    [[ "$http" == "200" ]] || die "${LABEL}: PUT /snapshots failed HTTP ${http} $(cat /tmp/snap_put.json)"

    http="$(curl -sS -o /tmp/hold_put.json -w '%{http_code}' -X PUT "${BASE}/holdings/${ACC}" \
      -H 'Content-Type: application/json' \
      -d "{\"ticker\":\"${TICKER}\",\"quantity\":${QTY},\"cost_basis\":${BASIS}}")"
    [[ "$http" == "200" ]] || die "${LABEL}: PUT /holdings failed HTTP ${http} $(cat /tmp/hold_put.json)"

    local S_POS
    S_POS="$(fetch_summary "$ACC" "$START" "$END")"
    echo "$S_POS" | jq -e "((.unrealizedPL - ${EXP_UNREAL}) | abs) < 0.05" >/dev/null \
      || die "${LABEL}: expected unrealizedPL ~ ${EXP_UNREAL}, got $(echo "$S_POS" | jq -c .)"
    echo "$S_POS" | jq -e "((.netPL - ${EXP_UNREAL}) | abs) < 0.05" >/dev/null \
      || die "${LABEL}: expected netPL ~ ${EXP_UNREAL} (unreal+realized, no open trades in ledger), got $(echo "$S_POS" | jq -c .)"
    echo "$S_POS" | jq -e "((.netPL - .unrealizedPL - .realizedPL) | abs) < 0.05" >/dev/null \
      || die "${LABEL}: netPL should be unrealizedPL + realizedPL, got $(echo "$S_POS" | jq -c .)"
    echo "$S_POS" | jq -e "((.accountValue - .cashBalance - ${MV}) | abs) < 0.05" >/dev/null \
      || die "${LABEL}: expected accountValue ~= cash + market value (${MV}), got $(echo "$S_POS" | jq -c .)"
    echo "$S_POS" | jq -e '(.realizedPL | abs) < 0.01' >/dev/null \
      || die "${LABEL}: expected realizedPL ~ 0 (no TRADE lines yet), got $(echo "$S_POS" | jq -c .)"

    local S_POS_PAD
    S_POS_PAD="$(fetch_summary "$PAD" "$START" "$END")"
    echo "$S_POS" | jq . > /tmp/s_pos.json
    echo "$S_POS_PAD" | jq . > /tmp/s_pos_pad.json
    python3 "${ROOT}/scripts/ledger_json_equal.py" /tmp/s_pos.json /tmp/s_pos_pad.json \
      || die "${LABEL}: with open position, short vs padded summaries differ"
    echo "${LABEL}: open-position (unrealized) summary checks OK"
  else
    echo "${LABEL}: skip open-position checks (no tickers — seed the API for full coverage)"
  fi

  # error: missing account_id (Go: 400 body message; FastAPI: 422 validation)
  code="$(curl -sS -o /tmp/bad.json -w '%{http_code}' "${BASE}/api/ledger/summary?startDate=${START}&endDate=${END}" \
    -H "Authorization: Bearer ${TOK}")"
  [[ "$code" == "400" || "$code" == "422" ]] \
    || die "${LABEL}: expected 400/422 without account_id, got ${code} $(cat /tmp/bad.json)"

  # error: missing token
  code="$(curl -sS -o /tmp/bad2.json -w '%{http_code}' \
    "${BASE}/api/ledger/summary?account_id=${ACC}&startDate=${START}&endDate=${END}")"
  [[ "$code" == "401" ]] || die "${LABEL}: expected 401 without Authorization, got ${code}"

  echo "${LABEL}: all ledger summary checks OK"
  echo
}

require_health "$GO_BASE" "Go API"
require_health "$PY_BASE" "Python API"

run_suite "$GO_BASE" "go"
run_suite "$PY_BASE" "python"

echo "All APIs passed."
