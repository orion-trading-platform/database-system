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

// MarketDataHandler handles market data endpoints.
type MarketDataHandler struct {
	Rows bigtableRows
}

// CreateTick handles POST /market-data/ticks
func (h *MarketDataHandler) CreateTick(w http.ResponseWriter, r *http.Request) {
	var req models.MarketTickCreate
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "Invalid request body")
		return
	}

	timestamp := time.Now().UnixMicro()
	revTS := database.ReverseTimestamp(timestamp)

	rowKey := database.CreateRowKey(req.Ticker, revTS)

	err := h.Rows.WriteRow(r.Context(), database.TableMarketData, rowKey, map[string]interface{}{
		"p": req.Price,
		"v": req.Volume,
		"s": req.Source,
	})
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}

	writeJSON(w, http.StatusCreated, models.MarketTickRead{
		Ticker:    req.Ticker,
		Timestamp: timestamp,
		Price:     req.Price,
		Volume:    req.Volume,
		Source:    req.Source,
	})
}

// GetHistory handles GET /market-data/history
func (h *MarketDataHandler) GetHistory(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	ticker := q.Get("ticker")
	if ticker == "" {
		writeError(w, http.StatusBadRequest, "ticker query parameter is required")
		return
	}

	limit := 100
	if v, err := strconv.Atoi(q.Get("limit")); err == nil && v > 0 {
		limit = v
	}

	prefix := fmt.Sprintf("%s#", ticker)
	rows, err := h.Rows.PrefixScan(r.Context(), database.TableMarketData, prefix, limit)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}

	ticks := make([]models.MarketTickRead, 0, len(rows))
	for _, row := range rows {
		parts := database.ParseRowKey(row.RowKey)
		if len(parts) < 2 {
			continue
		}
		revTS, _ := strconv.ParseInt(parts[1], 10, 64)
		timestamp := database.ReverseTimestamp(revTS)

		ticks = append(ticks, models.MarketTickRead{
			Ticker:    parts[0],
			Timestamp: timestamp,
			Price:     database.DecodeFloat(row.Data["p"]),
			Volume:    database.DecodeInt(row.Data["v"]),
			Source:    database.DecodeString(row.Data["s"]),
		})
	}

	writeJSON(w, http.StatusOK, models.MarketHistoryRead{
		Ticker: ticker,
		Ticks:  ticks,
	})
}
