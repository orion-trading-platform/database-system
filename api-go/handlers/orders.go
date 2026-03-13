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

// OrdersHandler handles order endpoints.
type OrdersHandler struct {
	DB *database.DB
}

// CreateOrder handles POST /orders
func (h *OrdersHandler) CreateOrder(w http.ResponseWriter, r *http.Request) {
	var req models.OrderCreate
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "Invalid request body")
		return
	}

	timestamp := time.Now().UnixMicro()
	rowKey := database.CreateRowKey(req.Ticker, "PENDING", timestamp)

	err := h.DB.WriteRow(r.Context(), database.TableOrders, rowKey, map[string]interface{}{
		"u_id":        req.UserID,
		"side":        req.Side,
		"qty":         req.Quantity,
		"limit_price": req.LimitPrice,
	})
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}

	writeJSON(w, http.StatusCreated, models.OrderRead{
		Ticker:     req.Ticker,
		Status:     "PENDING",
		Timestamp:  timestamp,
		UserID:     req.UserID,
		Side:       req.Side,
		Quantity:    req.Quantity,
		LimitPrice: req.LimitPrice,
	})
}

// GetActiveOrders handles GET /orders/active
func (h *OrdersHandler) GetActiveOrders(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	ticker := q.Get("ticker")
	limit := 100
	if v, err := strconv.Atoi(q.Get("limit")); err == nil && v > 0 {
		limit = v
	}

	var prefix string
	if ticker != "" {
		prefix = fmt.Sprintf("%s#PENDING#", ticker)
	} else {
		prefix = ""
	}

	rows, err := h.DB.PrefixScan(r.Context(), database.TableOrders, prefix, limit)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}

	orders := make([]models.OrderRead, 0, len(rows))
	for _, row := range rows {
		parts := database.ParseRowKey(row.RowKey)
		if len(parts) >= 3 && parts[1] == "PENDING" {
			ts, _ := strconv.ParseInt(parts[2], 10, 64)
			orders = append(orders, models.OrderRead{
				Ticker:     parts[0],
				Status:     parts[1],
				Timestamp:  ts,
				UserID:     database.DecodeString(row.Data["u_id"]),
				Side:       database.DecodeString(row.Data["side"]),
				Quantity:   database.DecodeFloat(row.Data["qty"]),
				LimitPrice: database.DecodeFloat(row.Data["limit_price"]),
			})
		}
	}

	writeJSON(w, http.StatusOK, models.ActiveOrdersList{
		Orders: orders,
		Total:  len(orders),
	})
}
