package handlers

import (
	"encoding/json"
	"net/http"
	"strconv"

	"trading-platform-api-go/database"
	"trading-platform-api-go/models"
)

// AccountsHandler handles account endpoints.
type AccountsHandler struct {
	Rows bigtableRows
}

// GetBalance handles GET /accounts/{account_id}/balance
func (h *AccountsHandler) GetBalance(w http.ResponseWriter, r *http.Request) {
	accIDStr := r.PathValue("account_id")
	accID, err := strconv.ParseInt(accIDStr, 10, 64)
	if err != nil {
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

	writeJSON(w, http.StatusOK, models.BalanceRead{
		AccountID: accID,
		Balance:   database.DecodeFloat(data["balance"]),
		Currency:  database.DecodeString(data["currency"]),
		Version:   database.DecodeInt(data["version"]),
	})
}

// UpdateBalance handles PATCH /accounts/{account_id}/balance
func (h *AccountsHandler) UpdateBalance(w http.ResponseWriter, r *http.Request) {
	accIDStr := r.PathValue("account_id")
	accID, err := strconv.ParseInt(accIDStr, 10, 64)
	if err != nil {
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
	userID := database.DecodeInt(data["user_id"])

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
