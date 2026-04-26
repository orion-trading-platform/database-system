package handlers

import (
	"encoding/json"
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
	if req.Status != nil {
		if s := strings.TrimSpace(*req.Status); s != "" {
			statusValue = s
		}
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
	if req.Symbol != nil {
		rowData[ledger.ColSymbol] = *req.Symbol
	}
	if req.Quantity != nil {
		rowData[ledger.ColQuantity] = *req.Quantity
	}
	if req.Price != nil {
		rowData[ledger.ColPrice] = *req.Price
	}
	if req.OrderID != nil {
		rowData[ledger.ColOrderID] = *req.OrderID
	}
	if req.TransferID != nil {
		rowData[ledger.ColTransferID] = *req.TransferID
	}
	if req.OrderType != nil {
		rowData[ledger.ColOrderType] = *req.OrderType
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
		Status:        req.Status,
		Symbol:        req.Symbol,
		Quantity:      req.Quantity,
		Price:         req.Price,
		OrderID:       req.OrderID,
		TransferID:    req.TransferID,
		OrderType:     req.OrderType,
	})
}

// SettleTransaction updates PENDING TRADE rows for a given (account_id, order_id)
// to COMPLETED or REJECTED. Optionally overrides the trade price. Internal: trading engine.
func (h *TransactionsHandler) SettleTransaction(w http.ResponseWriter, r *http.Request) {
	var req models.TransactionSettle
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "Invalid request body")
		return
	}
	accountID := strings.TrimSpace(req.AccountID)
	orderID := strings.TrimSpace(req.OrderID)
	status := strings.TrimSpace(req.Status)
	if accountID == "" || orderID == "" || status == "" {
		writeError(w, http.StatusUnprocessableEntity, "account_id, order_id, and status are required")
		return
	}
	if status != "COMPLETED" && status != "REJECTED" {
		writeError(w, http.StatusUnprocessableEntity, "status must be COMPLETED or REJECTED")
		return
	}
	failureReason := ""
	if req.FailureReason != nil {
		failureReason = strings.TrimSpace(*req.FailureReason)
	}
	if status == "REJECTED" && failureReason == "" {
		writeError(w, http.StatusUnprocessableEntity, "failure_reason is required when status=REJECTED")
		return
	}

	prefix := database.CreateRowKey("L", ledger.SaltPrefix(accountID), accountID) + "#"
	rows, err := h.Rows.PrefixScan(r.Context(), database.TableLedger, prefix, ledger.MaxActivityScanRows)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}

	updated := make([]models.TransactionRead, 0)
	for _, row := range rows {
		if database.DecodeString(row.Data[ledger.ColType]) != "TRADE" {
			continue
		}
		if database.DecodeString(row.Data[ledger.ColStatus]) != "PENDING" {
			continue
		}
		if database.DecodeString(row.Data[ledger.ColOrderID]) != orderID {
			continue
		}
		_, revTS, actID, ok := ledger.ParseActivityRowKey(row.RowKey)
		if !ok {
			continue
		}

		merged := make(map[string][]byte, len(row.Data)+2)
		for k, v := range row.Data {
			merged[k] = v
		}
		merged[ledger.ColStatus] = database.EncodeString(status)
		if req.Price != nil {
			merged[ledger.ColPrice] = database.EncodeFloat(*req.Price)
		}
		if req.Amount != nil {
			merged[ledger.ColAmount] = database.EncodeFloat(*req.Amount)
		}
		if failureReason != "" {
			merged[ledger.ColFailureReason] = database.EncodeString(failureReason)
		}
		if err := h.Rows.WriteRowRaw(r.Context(), database.TableLedger, row.RowKey, merged); err != nil {
			writeError(w, http.StatusInternalServerError, err.Error())
			return
		}

		tx := models.TransactionRead{
			AccountID:     accountID,
			Timestamp:     database.ReverseTimestamp(revTS),
			Type:          "TRADE",
			Amount:        database.DecodeFloat(merged[ledger.ColAmount]),
			TransactionID: actID,
			Status:        &status,
			OrderID:       &orderID,
		}
		if s := database.DecodeString(row.Data[ledger.ColSymbol]); s != "" {
			tx.Symbol = &s
		}
		if raw, ok := row.Data[ledger.ColQuantity]; ok && len(raw) > 0 {
			q := database.DecodeFloat(raw)
			tx.Quantity = &q
		}
		if raw, ok := merged[ledger.ColPrice]; ok && len(raw) > 0 {
			p := database.DecodeFloat(raw)
			tx.Price = &p
		}
		if s := database.DecodeString(row.Data[ledger.ColTransferID]); s != "" {
			tx.TransferID = &s
		}
		if s := database.DecodeString(row.Data[ledger.ColOrderType]); s != "" {
			tx.OrderType = &s
		}
		updated = append(updated, tx)
	}

	if len(updated) == 0 {
		writeError(w, http.StatusNotFound, "no PENDING TRADE found for given account_id and order_id")
		return
	}

	writeJSON(w, http.StatusOK, models.TransactionList{
		AccountID:    accountID,
		Transactions: updated,
		Total:        len(updated),
	})
}

func (h *TransactionsHandler) GetTransactions(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	accountID := q.Get("account_id")
	if accountID == "" {
		writeError(w, http.StatusUnprocessableEntity, "account_id query parameter is required")
		return
	}

	userID, ok := UserIDFromCtx(r.Context())
	if !ok {
		writeError(w, http.StatusUnauthorized, "Unauthorized")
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

	lp := database.CreateRowKey("L", ledger.SaltPrefix(accountID), accountID) + "#"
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
		if !ok || !database.EquivalentAccountIDs(acc, accountID) {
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
