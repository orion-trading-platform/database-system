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
	"trading-platform-api-go/models"
)

// SnapshotsHandler handles market snapshot endpoints.
type SnapshotsHandler struct {
	Rows bigtableRows
}

// GetSnapshots handles GET /snapshots
func (h *SnapshotsHandler) GetSnapshots(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	sortByChangeStr := q.Get("sort_by_change")
	limitStr := q.Get("limit")
	offsetStr := q.Get("offset")

	sortByChange := true
	if sortByChangeStr == "false" {
		sortByChange = false
	}
	limit := 50
	if v, err := strconv.Atoi(limitStr); err == nil && v > 0 {
		limit = v
	}
	offset := 0
	if v, err := strconv.Atoi(offsetStr); err == nil && v >= 0 {
		offset = v
	}

	rows, err := h.Rows.PrefixScan(r.Context(), database.TableSnapshots, "snapshot#", 10000)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}

	snapshots := make([]models.MarketSnapshotRead, 0, len(rows))
	for _, row := range rows {
		parts := strings.SplitN(row.RowKey, "#", 2)
		symbol := ""
		if len(parts) > 1 {
			symbol = parts[1]
		}

		price := database.DecodeFloat(row.Data["price"])
		var dailyChange *float64
		if _, ok := row.Data["daily_change_pct"]; ok {
			v := database.DecodeFloat(row.Data["daily_change_pct"])
			dailyChange = &v
		}

		var lastUpdated *string
		if luData, ok := row.Data["last_updated"]; ok {
			luUs := database.DecodeFloat(luData)
			if luUs > 0 {
				ts := time.UnixMicro(int64(luUs)).UTC().Format(time.RFC3339)
				lastUpdated = &ts
			}
		}

		snapshots = append(snapshots, models.MarketSnapshotRead{
			TickerSymbol:   symbol,
			Price:          price,
			DailyChangePct: dailyChange,
			LastUpdated:    lastUpdated,
		})
	}

	if sortByChange {
		sort.Slice(snapshots, func(i, j int) bool {
			vi := 0.0
			vj := 0.0
			if snapshots[i].DailyChangePct != nil {
				vi = *snapshots[i].DailyChangePct
			}
			if snapshots[j].DailyChangePct != nil {
				vj = *snapshots[j].DailyChangePct
			}
			return vi > vj
		})
	} else {
		sort.Slice(snapshots, func(i, j int) bool {
			return snapshots[i].TickerSymbol < snapshots[j].TickerSymbol
		})
	}

	total := len(snapshots)
	if offset < len(snapshots) {
		end := offset + limit
		if end > len(snapshots) {
			end = len(snapshots)
		}
		snapshots = snapshots[offset:end]
	} else {
		snapshots = nil
	}

	if snapshots == nil {
		snapshots = []models.MarketSnapshotRead{}
	}

	writeJSON(w, http.StatusOK, models.MarketSnapshotList{
		Snapshots: snapshots,
		Total:     total,
	})
}

// UpdateSnapshot handles PUT /snapshots
func (h *SnapshotsHandler) UpdateSnapshot(w http.ResponseWriter, r *http.Request) {
	var req models.MarketSnapshotUpdate
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "Invalid request body")
		return
	}

	// Verify ticker exists
	tickerKey := fmt.Sprintf("ticker#%s", req.TickerSymbol)
	tickerData, err := h.Rows.ReadRow(r.Context(), database.TableTickers, tickerKey)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	if tickerData == nil {
		writeError(w, http.StatusNotFound, "Ticker not found")
		return
	}

	if req.Price == nil {
		writeError(w, http.StatusUnprocessableEntity, "price is required")
		return
	}
	price := *req.Price

	nowUs := float64(time.Now().UnixMicro())
	dailyChange := 0.0
	if req.DailyChangePct != nil {
		dailyChange = *req.DailyChangePct
	}

	snapshotKey := fmt.Sprintf("snapshot#%s", req.TickerSymbol)
	err = h.Rows.WriteRow(r.Context(), database.TableSnapshots, snapshotKey, map[string]interface{}{
		"price":            price,
		"daily_change_pct": dailyChange,
		"last_updated":     nowUs,
	})
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}

	ts := time.UnixMicro(int64(nowUs)).UTC().Format(time.RFC3339)
	writeJSON(w, http.StatusOK, models.MarketSnapshotRead{
		TickerSymbol:   req.TickerSymbol,
		Price:          price,
		DailyChangePct: req.DailyChangePct,
		LastUpdated:    &ts,
	})
}
