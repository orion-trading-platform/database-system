#!/bin/bash
# =============================================================================
# Trading Platform API - JMeter Benchmark Runner
# =============================================================================
#
# Usage:
#   ./run_benchmark.sh --url <host> --port <port> --label <python|go>
#
# Examples:
#   ./run_benchmark.sh --url my-python-api-xyz.run.app --port 443 --label python
#   ./run_benchmark.sh --url my-go-api-xyz.run.app --port 443 --label go
#   ./run_benchmark.sh --url localhost --port 8000 --protocol http --label python-local
# =============================================================================

set -euo pipefail

# Defaults
URL="localhost"
PORT="8080"
PROTOCOL="https"
LABEL="benchmark"
DURATION="60"
THREADS="50"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JMX_FILE="${SCRIPT_DIR}/trading_platform.jmx"

# Parse arguments
while [[ $# -gt 0 ]]; do
    case $1 in
        --url) URL="$2"; shift 2 ;;
        --port) PORT="$2"; shift 2 ;;
        --protocol) PROTOCOL="$2"; shift 2 ;;
        --label) LABEL="$2"; shift 2 ;;
        --duration) DURATION="$2"; shift 2 ;;
        --threads) THREADS="$2"; shift 2 ;;
        *) echo "Unknown option: $1"; exit 1 ;;
    esac
done

# Output files
TIMESTAMP=$(date +%Y%m%d_%H%M%S)
RESULTS_DIR="${SCRIPT_DIR}/results"
RESULTS_CSV="${RESULTS_DIR}/results_${LABEL}_${TIMESTAMP}.csv"
RESULTS_LOG="${RESULTS_DIR}/jmeter_${LABEL}_${TIMESTAMP}.log"
SUMMARY_FILE="${RESULTS_DIR}/summary_${LABEL}_${TIMESTAMP}.txt"

mkdir -p "${RESULTS_DIR}"

echo "============================================================"
echo "Trading Platform API Benchmark"
echo "============================================================"
echo "Target:     ${PROTOCOL}://${URL}:${PORT}"
echo "Label:      ${LABEL}"
echo "Threads:    ${THREADS}"
echo "Duration:   ${DURATION}s"
echo "Results:    ${RESULTS_CSV}"
echo "============================================================"
echo ""

# Check for JMeter
if ! command -v jmeter &> /dev/null; then
    echo "ERROR: JMeter not found in PATH."
    echo "Install with: brew install jmeter"
    exit 1
fi

# Quick connectivity check
echo "Checking connectivity..."
if curl -sf --max-time 5 "${PROTOCOL}://${URL}:${PORT}/health" > /dev/null 2>&1; then
    echo "✓ API is reachable"
else
    echo "⚠ WARNING: Could not reach ${PROTOCOL}://${URL}:${PORT}/health"
    echo "  Proceeding anyway..."
fi
echo ""

# Run JMeter
echo "Starting JMeter benchmark..."
jmeter -n \
    -t "${JMX_FILE}" \
    -Jbase_url="${URL}" \
    -Jport="${PORT}" \
    -Jprotocol="${PROTOCOL}" \
    -Jresults_file="${RESULTS_CSV}" \
    -j "${RESULTS_LOG}" \
    -e -o "${RESULTS_DIR}/report_${LABEL}_${TIMESTAMP}"

echo ""
echo "============================================================"
echo "Benchmark Complete!"
echo "============================================================"
echo "CSV Results:  ${RESULTS_CSV}"
echo "JMeter Log:   ${RESULTS_LOG}"
echo "HTML Report:  ${RESULTS_DIR}/report_${LABEL}_${TIMESTAMP}/index.html"
echo "============================================================"

# Generate quick summary
if [ -f "${RESULTS_CSV}" ]; then
    echo ""
    echo "Quick Summary (${LABEL}):" | tee "${SUMMARY_FILE}"
    echo "---" | tee -a "${SUMMARY_FILE}"
    
    # Count total requests
    TOTAL=$(tail -n +2 "${RESULTS_CSV}" | wc -l | tr -d ' ')
    echo "Total Requests: ${TOTAL}" | tee -a "${SUMMARY_FILE}"
    
    # Count successes and failures
    SUCCESS=$(tail -n +2 "${RESULTS_CSV}" | awk -F',' '{print $8}' | grep -c "true" || true)
    FAIL=$(tail -n +2 "${RESULTS_CSV}" | awk -F',' '{print $8}' | grep -c "false" || true)
    echo "Successes: ${SUCCESS}" | tee -a "${SUMMARY_FILE}"
    echo "Failures:  ${FAIL}" | tee -a "${SUMMARY_FILE}"
    
    # Average response time
    AVG=$(tail -n +2 "${RESULTS_CSV}" | awk -F',' '{sum+=$2; count++} END {if(count>0) printf "%.1f", sum/count; else print "N/A"}')
    echo "Avg Response Time: ${AVG}ms" | tee -a "${SUMMARY_FILE}"
    
    # Min and Max response time
    MIN=$(tail -n +2 "${RESULTS_CSV}" | awk -F',' 'NR==1{min=$2} $2<min{min=$2} END{print min}')
    MAX=$(tail -n +2 "${RESULTS_CSV}" | awk -F',' 'NR==1{max=$2} $2>max{max=$2} END{print max}')
    echo "Min Response Time: ${MIN}ms" | tee -a "${SUMMARY_FILE}"
    echo "Max Response Time: ${MAX}ms" | tee -a "${SUMMARY_FILE}"
    
    echo "---" | tee -a "${SUMMARY_FILE}"
fi
