package handlers

import (
	"encoding/json"
	"net/http"
	"time"

	"github.com/google/uuid"

	"trading-platform-api-go/database"
	"trading-platform-api-go/ledger"
	"trading-platform-api-go/models"
)

const maxDepositRetries = 3

// AccountsHandler handles account endpoints.
type AccountsHandler struct {
	Rows bigtableRows
}

// GetBalance handles GET /accounts/{account_id}/balance
func (h *AccountsHandler) GetBalance(w http.ResponseWriter, r *http.Request) {
	accID := r.PathValue("account_id")
	if accID == "" {
		writeError(w, http.StatusBadRequest, "Invalid account ID")
		return
	}

	accountKey := database.CreateRowKey("account", accID)
	data, err := h.Rows.ReadRow(r.Context(), database.TableAccounts, accountKey)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	if data == nil {
		writeError(w, http.StatusNotFound, "Account not found")
		return
	}

	if !IsServiceAuth(r.Context()) {
		userID, ok := UserIDFromCtx(r.Context())
		if !ok {
			writeError(w, http.StatusUnauthorized, "Unauthorized")
			return
		}
		if database.DecodeString(data["user_id"]) != userID {
			writeError(w, http.StatusForbidden, "Not your account")
			return
		}
	}

	writeJSON(w, http.StatusOK, models.BalanceRead{
		AccountID: accID,
		Balance:   database.DecodeFloat(data["balance"]),
		Currency:  database.DecodeString(data["currency"]),
		Version:   database.DecodeInt(data["version"]),
	})
}


// UpdateBalance handles PATCH /accounts/{account_id}/balance
func (h *AccountsHandler) UpdateBalance(w http.ResponseWriter, r *http.Request) {
	accID := r.PathValue("account_id")
	if accID == "" {
		writeError(w, http.StatusBadRequest, "Invalid account ID")
		return
	}

	var req models.BalanceUpdate
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "Invalid request body")
		return
	}

	accountKey := database.CreateRowKey("account", accID)
	data, err := h.Rows.ReadRow(r.Context(), database.TableAccounts, accountKey)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	if data == nil {
		writeError(w, http.StatusNotFound, "Account not found")
		return
	}

	currentVersion := database.DecodeInt(data["version"])
	if currentVersion != req.Version {
		writeError(w, http.StatusConflict, "Version conflict. The account has been modified by another transaction.")
		return
	}

	currentBalance := database.DecodeFloat(data["balance"])
	newBalance := currentBalance + req.Amount
	if newBalance < 0 {
		writeError(w, http.StatusBadRequest, "Insufficient funds")
		return
	}

	newVersion := currentVersion + 1
	currency := database.DecodeString(data["currency"])
	userID := database.DecodeString(data["user_id"])

	err = h.Rows.WriteRow(r.Context(), database.TableAccounts, accountKey, map[string]interface{}{
		"balance":  newBalance,
		"currency": currency,
		"version":  newVersion,
		"user_id":  userID,
	})
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}

	writeJSON(w, http.StatusOK, models.BalanceRead{
		AccountID: accID,
		Balance:   newBalance,
		Currency:  currency,
		Version:   newVersion,
	})
}

// Deposit handles POST /accounts/{account_id}/deposit
func (h *AccountsHandler) Deposit(w http.ResponseWriter, r *http.Request) {
	accID := r.PathValue("account_id")
	if accID == "" {
		writeError(w, http.StatusBadRequest, "Invalid account ID")
		return
	}

	var req models.DepositRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "Invalid request body")
		return
	}
	if req.Amount <= 0 {
		writeError(w, http.StatusUnprocessableEntity, "amount must be greater than 0")
		return
	}

	accountKey := database.CreateRowKey("account", accID)
	var newBalance float64
	var currency string
	var newVersion int64

	for attempt := range maxDepositRetries {
		data, err := h.Rows.ReadRow(r.Context(), database.TableAccounts, accountKey)
		if err != nil {
			writeError(w, http.StatusInternalServerError, err.Error())
			return
		}
		if data == nil {
			writeError(w, http.StatusNotFound, "Account not found")
			return
		}

		currentVersion := database.DecodeInt(data["version"])
		newBalance = database.DecodeFloat(data["balance"]) + req.Amount
		newVersion = currentVersion + 1
		currency = database.DecodeString(data["currency"])
		userID := database.DecodeString(data["user_id"])

		if err := h.Rows.WriteRow(r.Context(), database.TableAccounts, accountKey, map[string]interface{}{
			"balance":  newBalance,
			"currency": currency,
			"version":  newVersion,
			"user_id":  userID,
		}); err != nil {
			writeError(w, http.StatusInternalServerError, err.Error())
			return
		}

		written, err := h.Rows.ReadRow(r.Context(), database.TableAccounts, accountKey)
		if err != nil {
			writeError(w, http.StatusInternalServerError, err.Error())
			return
		}
		if written != nil && database.DecodeInt(written["version"]) == newVersion {
			break
		}
		if attempt == maxDepositRetries-1 {
			writeError(w, http.StatusConflict, "Could not complete deposit due to concurrent modification")
			return
		}
	}

	timestamp := time.Now().UnixMicro()
	revTS := database.ReverseTimestamp(timestamp)
	txID := uuid.New().String()
	pk := ledger.ActivityRowKey(accID, revTS, txID)
	tsISO := time.UnixMicro(timestamp).UTC().Format(time.RFC3339Nano)
	if err := h.Rows.WriteRow(r.Context(), database.TableLedger, pk, map[string]interface{}{
		ledger.ColTimestamp: tsISO,
		ledger.ColType:      "DEPOSIT",
		ledger.ColAmount:    req.Amount,
		ledger.ColFee:       0.0,
		ledger.ColStatus:    "COMPLETED",
		ledger.ColSource:    ledger.TransactionsAPISource,
	}); err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	idx := ledger.ActivityIndexRowKey(txID)
	if err := h.Rows.WriteRow(r.Context(), database.TableLedger, idx, map[string]interface{}{
		ledger.ColPK: pk,
	}); err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}

	writeJSON(w, http.StatusOK, models.BalanceRead{
		AccountID: accID,
		Balance:   newBalance,
		Currency:  currency,
		Version:   newVersion,
	})
}

// DeleteAccount handles DELETE /accounts/{account_id} (requires auth via RequireAuth middleware).
func (h *AccountsHandler) DeleteAccount(w http.ResponseWriter, r *http.Request) {
	userID, ok := UserIDFromCtx(r.Context())
	if !ok {
		writeError(w, http.StatusUnauthorized, "Unauthorized")
		return
	}
	accountID := r.PathValue("account_id")
	ctx := r.Context()
	key := database.CreateRowKey("account", accountID)
	data, err := h.Rows.ReadRow(ctx, database.TableAccounts, key)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	if data == nil {
		writeError(w, http.StatusNotFound, "Account not found")
		return
	}
	if database.DecodeString(data["user_id"]) != userID {
		writeError(w, http.StatusForbidden, "Not your account")
		return
	}
	if err := h.Rows.DeleteRow(ctx, database.TableAccounts, key); err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	w.WriteHeader(http.StatusNoContent)
}
