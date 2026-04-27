package handlers

import (
	"encoding/json"
	"net/http"
	"sort"
	"strconv"
	"strings"

	"trading-platform-api-go/database"
	"trading-platform-api-go/models"
)

// TickersHandler handles ticker endpoints.
type TickersHandler struct {
	Rows bigtableRows
}

// ListTickers handles GET /tickers
func (h *TickersHandler) ListTickers(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	search := q.Get("search")
	sector := q.Get("sector")
	activeOnlyStr := q.Get("active_only")
	limitStr := q.Get("limit")
	offsetStr := q.Get("offset")

	activeOnly := true
	if activeOnlyStr == "false" {
		activeOnly = false
	}
	limit := 50
	if v, err := strconv.Atoi(limitStr); err == nil && v > 0 {
		limit = v
	}
	offset := 0
	if v, err := strconv.Atoi(offsetStr); err == nil && v >= 0 {
		offset = v
	}

	rows, err := h.Rows.PrefixScan(r.Context(), database.TableTickers, "ticker#", 10000)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}

	var tickers []models.TickerRead
	for _, row := range rows {
		parts := strings.SplitN(row.RowKey, "#", 2)
		symbol := ""
		if len(parts) > 1 {
			symbol = parts[1]
		}

		sectorVal := database.DecodeString(row.Data["sector"])
		isActive := database.DecodeString(row.Data["is_active"]) == "True"

		ticker := models.TickerRead{
			TickerSymbol: symbol,
			CompanyName:  database.DecodeString(row.Data["company_name"]),
			Sector:       sectorVal,
			IsActive:     isActive,
		}

		if activeOnly && !ticker.IsActive {
			continue
		}
		if sector != "" && ticker.Sector != sector {
			continue
		}
		if search != "" {
			s := strings.ToLower(search)
			if !strings.Contains(strings.ToLower(ticker.TickerSymbol), s) &&
				!strings.Contains(strings.ToLower(ticker.CompanyName), s) {
				continue
			}
		}

		tickers = append(tickers, ticker)
	}

	sort.Slice(tickers, func(i, j int) bool {
		return tickers[i].TickerSymbol < tickers[j].TickerSymbol
	})

	total := len(tickers)
	if offset < len(tickers) {
		end := offset + limit
		if end > len(tickers) {
			end = len(tickers)
		}
		tickers = tickers[offset:end]
	} else {
		tickers = nil
	}

	if tickers == nil {
		tickers = []models.TickerRead{}
	}

	writeJSON(w, http.StatusOK, models.TickerList{
		Tickers: tickers,
		Total:   total,
	})
}

// normalizeBulkSymbols trims, uppercases, drops empty, dedupes (first-wins order).
func normalizeBulkSymbols(raw []string) []string {
	seen := make(map[string]struct{})
	var out []string
	for _, s := range raw {
		s = strings.TrimSpace(s)
		if s == "" {
			continue
		}
		s = strings.ToUpper(s)
		if _, ok := seen[s]; ok {
			continue
		}
		seen[s] = struct{}{}
		out = append(out, s)
	}
	return out
}

// BulkUpsertTickers handles POST /tickers/bulk (protected by RequireServiceKey in main).
func (h *TickersHandler) BulkUpsertTickers(w http.ResponseWriter, r *http.Request) {
	var req models.TickerBulkRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "Invalid request body")
		return
	}
	symbols := normalizeBulkSymbols(req.Symbols)
	if len(symbols) == 0 {
		writeError(w, http.StatusBadRequest, "No valid symbols after normalization")
		return
	}

	for _, sym := range symbols {
		key := "ticker#" + sym
		err := h.Rows.WriteRow(r.Context(), database.TableTickers, key, map[string]interface{}{
			"company_name": sym,
			"sector":       "",
			"is_active":    "True",
		})
		if err != nil {
			writeError(w, http.StatusInternalServerError, err.Error())
			return
		}
	}

	writeJSON(w, http.StatusOK, models.TickerBulkResponse{Upserted: len(symbols)})
}
