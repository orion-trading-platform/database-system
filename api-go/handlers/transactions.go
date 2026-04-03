package handlers

import (
	"encoding/json"
	"fmt"
	"net/http"
	"strconv"
	"time"

	"trading-platform-api-go/database"
	"trading-platform-api-go/models"
)

// TransactionsHandler handles transaction endpoints.
type TransactionsHandler struct {
	Rows bigtableRows
}

// CreateTransaction handles POST /transactions
func (h *TransactionsHandler) CreateTransaction(w http.ResponseWriter, r *http.Request) {
	var req models.TransactionCreate
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "Invalid request body")
		return
	}

	timestamp := time.Now().UnixMicro()
	revTS := database.ReverseTimestamp(timestamp)

	rowKey := database.CreateRowKey(req.AccountID, revTS)

	err := h.Rows.WriteRow(r.Context(), database.TableTransactions, rowKey, map[string]interface{}{
		"type":   req.Type,
		"amount": req.Amount,
		"t_id":   req.TransactionID,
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

// GetTransactions handles GET /transactions
func (h *TransactionsHandler) GetTransactions(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	accountID := q.Get("account_id")
	if accountID == "" {
		writeError(w, http.StatusBadRequest, "account_id query parameter is required")
		return
	}

	limit := 100
	if v, err := strconv.Atoi(q.Get("limit")); err == nil && v > 0 {
		limit = v
	}

	prefix := fmt.Sprintf("%s#", accountID)
	rows, err := h.Rows.PrefixScan(r.Context(), database.TableTransactions, prefix, limit)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}

	transactions := make([]models.TransactionRead, 0, len(rows))
	for _, row := range rows {
		parts := database.ParseRowKey(row.RowKey)
		if len(parts) >= 2 {
			revTS, _ := strconv.ParseInt(parts[1], 10, 64)
			timestamp := database.ReverseTimestamp(revTS)

			transactions = append(transactions, models.TransactionRead{
				AccountID:     parts[0],
				Timestamp:     timestamp,
				Type:          database.DecodeString(row.Data["type"]),
				Amount:        database.DecodeFloat(row.Data["amount"]),
				TransactionID: database.DecodeString(row.Data["t_id"]),
			})
		}
	}

	writeJSON(w, http.StatusOK, models.TransactionList{
		AccountID:    accountID,
		Transactions: transactions,
		Total:        len(transactions),
	})
}
