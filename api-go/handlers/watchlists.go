package handlers

import (
	"encoding/json"
	"fmt"
	"net/http"
	"strconv"
	"strings"
	"time"

	"trading-platform-api-go/database"
	"trading-platform-api-go/models"
)

// WatchlistsHandler handles watchlist endpoints.
type WatchlistsHandler struct {
	Rows bigtableRows
}

// GetWatchlist handles GET /watchlists/{u_id}
func (h *WatchlistsHandler) GetWatchlist(w http.ResponseWriter, r *http.Request) {
	uidStr := r.PathValue("u_id")
	uid, err := strconv.ParseInt(uidStr, 10, 64)
	if err != nil {
		writeError(w, http.StatusBadRequest, "Invalid user ID")
		return
	}

	// Verify user exists
	userKey := database.CreateRowKey("user", uid)
	userData, err := h.Rows.ReadRow(r.Context(), database.TableUsers, userKey)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	if userData == nil {
		writeError(w, http.StatusNotFound, "User not found")
		return
	}

	prefix := fmt.Sprintf("watchlist#%020d#", uid)
	rows, err := h.Rows.PrefixScan(r.Context(), database.TableWatchlists, prefix, 1000)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}

	items := make([]models.WatchlistItem, 0, len(rows))
	for _, row := range rows {
		parts := strings.Split(row.RowKey, "#")
		ticker := ""
		if len(parts) > 2 {
			ticker = parts[2]
		}
		itemID := database.DecodeInt(row.Data["id"])
		items = append(items, models.WatchlistItem{
			ID:     itemID,
			Ticker: ticker,
		})
	}

	writeJSON(w, http.StatusOK, models.WatchlistRead{
		UID:   uid,
		Items: items,
	})
}

// AddToWatchlist handles POST /watchlists/{u_id}
func (h *WatchlistsHandler) AddToWatchlist(w http.ResponseWriter, r *http.Request) {
	uidStr := r.PathValue("u_id")
	uid, err := strconv.ParseInt(uidStr, 10, 64)
	if err != nil {
		writeError(w, http.StatusBadRequest, "Invalid user ID")
		return
	}

	var req models.WatchlistAdd
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "Invalid request body")
		return
	}

	// Verify user exists
	userKey := database.CreateRowKey("user", uid)
	userData, err := h.Rows.ReadRow(r.Context(), database.TableUsers, userKey)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	if userData == nil {
		writeError(w, http.StatusNotFound, "User not found")
		return
	}

	// Verify ticker exists
	tickerKey := fmt.Sprintf("ticker#%s", req.Ticker)
	tickerData, err := h.Rows.ReadRow(r.Context(), database.TableTickers, tickerKey)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	if tickerData == nil {
		writeError(w, http.StatusNotFound, "Ticker not found")
		return
	}

	// Check if already in watchlist
	wlKey := fmt.Sprintf("watchlist#%020d#%s", uid, req.Ticker)
	existing, err := h.Rows.ReadRow(r.Context(), database.TableWatchlists, wlKey)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	if existing != nil {
		writeError(w, http.StatusConflict, "Ticker already in watchlist")
		return
	}

	itemID := time.Now().UnixMicro()
	err = h.Rows.WriteRow(r.Context(), database.TableWatchlists, wlKey, map[string]interface{}{
		"id": itemID,
	})
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}

	writeJSON(w, http.StatusCreated, models.WatchlistItem{
		ID:     itemID,
		Ticker: req.Ticker,
	})
}

// RemoveFromWatchlist handles DELETE /watchlists/{u_id}/{ticker}
func (h *WatchlistsHandler) RemoveFromWatchlist(w http.ResponseWriter, r *http.Request) {
	uidStr := r.PathValue("u_id")
	uid, err := strconv.ParseInt(uidStr, 10, 64)
	if err != nil {
		writeError(w, http.StatusBadRequest, "Invalid user ID")
		return
	}
	ticker := r.PathValue("ticker")

	wlKey := fmt.Sprintf("watchlist#%020d#%s", uid, ticker)
	existing, err := h.Rows.ReadRow(r.Context(), database.TableWatchlists, wlKey)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	if existing == nil {
		writeError(w, http.StatusNotFound, "Watchlist item not found")
		return
	}

	if err := h.Rows.DeleteRow(r.Context(), database.TableWatchlists, wlKey); err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}

	w.WriteHeader(http.StatusNoContent)
}
