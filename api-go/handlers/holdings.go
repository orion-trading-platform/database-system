package handlers

import (
	"encoding/json"
	"net/http"
	"sort"
	"strings"

	"trading-platform-api-go/database"
	"trading-platform-api-go/models"
)

// HoldingsHandler handles holdings endpoints.
type HoldingsHandler struct {
	Rows bigtableRows
}

// GetActiveTickers handles GET /holdings/_active_tickers — service-only.
// Returns the distinct ticker symbols held with qty != 0 across all accounts,
// used by the trading-engine market-data subscription.
func (h *HoldingsHandler) GetActiveTickers(w http.ResponseWriter, r *http.Request) {
	if !IsServiceAuth(r.Context()) {
		writeError(w, http.StatusForbidden, "Service-only endpoint")
		return
	}

	rows, err := h.Rows.PrefixScan(r.Context(), database.TableHoldings, "", 10000)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}

	seen := make(map[string]struct{})
	for _, row := range rows {
		parts := database.ParseRowKey(row.RowKey)
		if len(parts) < 2 {
			continue
		}
		if database.DecodeFloat(row.Data["qty"]) == 0 {
			continue
		}
		seen[strings.ToUpper(parts[len(parts)-1])] = struct{}{}
	}

	tickers := make([]string, 0, len(seen))
	for t := range seen {
		tickers = append(tickers, t)
	}
	sort.Strings(tickers)

	writeJSON(w, http.StatusOK, map[string]any{"tickers": tickers})
}

// GetHoldings handles GET /holdings/{acc_id}
func (h *HoldingsHandler) GetHoldings(w http.ResponseWriter, r *http.Request) {
	userID, ok := UserIDFromCtx(r.Context())
	if !ok {
		writeError(w, http.StatusUnauthorized, "Unauthorized")
		return
	}

	accID := r.PathValue("acc_id")

	accKey := database.CreateRowKey("account", accID)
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

	prefix := database.CreateRowKey(accID) + "#"
	rows, err := h.Rows.PrefixScan(r.Context(), database.TableHoldings, prefix, 1000)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}

	holdings := make([]models.HoldingRead, 0, len(rows))
	for _, row := range rows {
		parts := database.ParseRowKey(row.RowKey)
		if len(parts) >= 2 {
			holdings = append(holdings, models.HoldingRead{
				Ticker:    parts[1],
				Quantity:  database.DecodeFloat(row.Data["qty"]),
				CostBasis: database.DecodeFloat(row.Data["basis"]),
			})
		}
	}

	writeJSON(w, http.StatusOK, models.PortfolioRead{
		AccountID: accID,
		Holdings:  holdings,
	})
}

// UpdateHolding handles PUT /holdings/{acc_id}
func (h *HoldingsHandler) UpdateHolding(w http.ResponseWriter, r *http.Request) {
	accID := r.PathValue("acc_id")

	var req models.HoldingUpdate
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "Invalid request body")
		return
	}

	rowKey := database.CreateRowKey(accID, req.Ticker)
	err := h.Rows.WriteRow(r.Context(), database.TableHoldings, rowKey, map[string]interface{}{
		"qty":   req.Quantity,
		"basis": req.CostBasis,
	})
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}

	writeJSON(w, http.StatusOK, models.HoldingRead{
		Ticker:    req.Ticker,
		Quantity:  req.Quantity,
		CostBasis: req.CostBasis,
	})
}

// GetHolding handles GET /holdings/{acc_id}/{ticker}
func (h *HoldingsHandler) GetHolding(w http.ResponseWriter, r *http.Request) {
	accID := r.PathValue("acc_id")
	ticker := r.PathValue("ticker")

	if !IsServiceAuth(r.Context()) {
		userID, ok := UserIDFromCtx(r.Context())
		if !ok {
			writeError(w, http.StatusUnauthorized, "Unauthorized")
			return
		}
		accKey := database.CreateRowKey("account", accID)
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
	}

	rowKey := database.CreateRowKey(accID, ticker)
	data, err := h.Rows.ReadRow(r.Context(), database.TableHoldings, rowKey)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}

	if data == nil {
		writeJSON(w, http.StatusOK, models.HoldingRead{
			Ticker:    ticker,
			Quantity:  0.0,
			CostBasis: 0.0,
		})
		return
	}

	writeJSON(w, http.StatusOK, models.HoldingRead{
		Ticker:    ticker,
		Quantity:  database.DecodeFloat(data["qty"]),
		CostBasis: database.DecodeFloat(data["basis"]),
	})
}
