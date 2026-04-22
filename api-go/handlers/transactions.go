package handlers

import (
	"encoding/json"
	"fmt"
	"net/http"
	"sort"
	"strconv"
	"strings"
	"time"

	"trading-platform-api-go/database"
	"trading-platform-api-go/ledger"
	"trading-platform-api-go/models"
)

// TransactionsHandler implements POST/GET /transactions backed by TABLE_LEDGER.
type TransactionsHandler struct {
	Rows bigtableRows
}

func validTransactionAPITypes(typ string) bool {
	switch typ {
	case "TRADE", "DEPOSIT", "WITHDRAWAL", "REJECTED":
		return true
	default:
		return false
	}
}

func (h *TransactionsHandler) CreateTransaction(w http.ResponseWriter, r *http.Request) {
	var req models.TransactionCreate
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "Invalid request body")
		return
	}
	if !validTransactionAPITypes(req.Type) {
		writeError(w, http.StatusUnprocessableEntity, "type must be TRADE, DEPOSIT, WITHDRAWAL, or REJECTED")
		return
	}

	failureReason := ""
	if req.FailureReason != nil {
		failureReason = strings.TrimSpace(*req.FailureReason)
	}
	if req.Type == "REJECTED" && failureReason == "" {
		writeError(w, http.StatusUnprocessableEntity, "failure_reason is required when type=REJECTED")
		return
	}

	timestamp := time.Now().UnixMicro()
	revTS := database.ReverseTimestamp(timestamp)

	pk := ledger.ActivityRowKey(req.AccountID, revTS, req.TransactionID)
	tsISO := time.UnixMicro(timestamp).UTC().Format(time.RFC3339Nano)
	statusValue := "COMPLETED"
	if req.Type == "REJECTED" {
		statusValue = "REJECTED"
	}
	rowData := map[string]interface{}{
		ledger.ColTimestamp: tsISO,
		ledger.ColType:      req.Type,
		ledger.ColAmount:    req.Amount,
		ledger.ColFee:       0.0,
		ledger.ColStatus:    statusValue,
		ledger.ColSource:    ledger.TransactionsAPISource,
	}
	if failureReason != "" {
		rowData[ledger.ColFailureReason] = failureReason
	}
	err := h.Rows.WriteRow(r.Context(), database.TableLedger, pk, rowData)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	idx := ledger.ActivityIndexRowKey(req.TransactionID)
	err = h.Rows.WriteRow(r.Context(), database.TableLedger, idx, map[string]interface{}{
		ledger.ColPK: pk,
	})
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}

	writeJSON(w, http.StatusCreated, models.TransactionRead{
		AccountID:     req.AccountID,
		Timestamp:     timestamp,
		Type:          req.Type,
		Amount:        req.Amount,
		TransactionID: req.TransactionID,
	})
}

func (h *TransactionsHandler) GetTransactions(w http.ResponseWriter, r *http.Request) {
	userID, ok := UserIDFromCtx(r.Context())
	if !ok {
		writeError(w, http.StatusUnauthorized, "Unauthorized")
		return
	}

	q := r.URL.Query()
	accountID := q.Get("account_id")
	if accountID == "" {
		writeError(w, http.StatusUnprocessableEntity, "account_id query parameter is required")
		return
	}

	accKey := database.CreateRowKey("account", accountID)
	accData, err := h.Rows.ReadRow(r.Context(), database.TableAccounts, accKey)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	if accData == nil {
		writeError(w, http.StatusNotFound, "Account not found")
		return
	}
	if database.DecodeString(accData["user_id"]) != userID {
		writeError(w, http.StatusForbidden, "Not your account")
		return
	}

	limit := 100
	if ls := q.Get("limit"); ls != "" {
		v, err := strconv.Atoi(ls)
		if err != nil || v < 1 || v > 1000 {
			writeError(w, http.StatusUnprocessableEntity, "limit must be an integer between 1 and 1000")
			return
		}
		limit = v
	}

	type item struct {
		tx models.TransactionRead
		id string
		ts int64
	}
	var bucket []item

	lp := fmt.Sprintf("L#%s#%s#", ledger.SaltPrefix(accountID), accountID)
	lrows, err := h.Rows.PrefixScan(r.Context(), database.TableLedger, lp, ledger.MaxActivityScanRows)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	for _, row := range lrows {
		src := database.DecodeString(row.Data[ledger.ColSource])
		if src != ledger.TransactionsAPISource {
			continue
		}
		acc, revTS, actID, ok := ledger.ParseActivityRowKey(row.RowKey)
		if !ok || acc != accountID {
			continue
		}
		timestamp := database.ReverseTimestamp(revTS)
		bucket = append(bucket, item{
			tx: models.TransactionRead{
				AccountID:     accountID,
				Timestamp:     timestamp,
				Type:          database.DecodeString(row.Data[ledger.ColType]),
				Amount:        database.DecodeFloat(row.Data[ledger.ColAmount]),
				TransactionID: actID,
			},
			id: actID,
			ts: timestamp,
		})
	}

	sort.Slice(bucket, func(i, j int) bool { return bucket[i].ts > bucket[j].ts })
	seen := make(map[string]struct{})
	transactions := make([]models.TransactionRead, 0, limit)
	for _, m := range bucket {
		if m.id == "" {
			continue
		}
		if _, dup := seen[m.id]; dup {
			continue
		}
		seen[m.id] = struct{}{}
		transactions = append(transactions, m.tx)
		if len(transactions) >= limit {
			break
		}
	}

	writeJSON(w, http.StatusOK, models.TransactionList{
		AccountID:    accountID,
		Transactions: transactions,
		Total:        len(transactions),
	})
}
