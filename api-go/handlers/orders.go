package handlers

import (
	"context"
	"encoding/json"
	"net/http"
	"strconv"
	"time"

	"trading-platform-api-go/database"
	"trading-platform-api-go/models"
	"trading-platform-api-go/orderdomain"
	"trading-platform-api-go/orders"
)

// orderRepository is orders.BigtableRepository behind OrdersHandler.
type orderRepository interface {
	InsertPending(ctx context.Context, req models.OrderCreate, tsMicros int64) error
	ListActive(ctx context.Context, ticker string, limit int) ([]orders.Row, error)
	ResolvePendingOrPartial(ctx context.Context, ticker string, tsMicros int64) (rowKey string, data map[string][]byte, err error)
	ReplaceRow(ctx context.Context, oldKey, newKey string, payload map[string]interface{}) error
	Read(ctx context.Context, rowKey string) (map[string][]byte, error)
	Delete(ctx context.Context, rowKey string) error
}

// OrdersHandler handles order endpoints.
type OrdersHandler struct {
	Repo orderRepository
}

func clampOrderLimit(limit int) int {
	if limit < 1 {
		return 1
	}
	if limit > 1000 {
		return 1000
	}
	return limit
}

// CreateOrder handles POST /orders
func (h *OrdersHandler) CreateOrder(w http.ResponseWriter, r *http.Request) {
	var req models.OrderCreate
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "Invalid request body")
		return
	}
	if err := orderdomain.ValidateOrderCreate(req); err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	if !IsServiceAuth(r.Context()) {
		userID, ok := UserIDFromCtx(r.Context())
		if !ok {
			writeError(w, http.StatusUnauthorized, "Unauthorized")
			return
		}
		if req.UserID != userID {
			writeError(w, http.StatusForbidden, "Forbidden")
			return
		}
	}

	timestamp := time.Now().UnixMicro()
	if err := h.Repo.InsertPending(r.Context(), req, timestamp); err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}

	writeJSON(w, http.StatusCreated, models.OrderRead{
		Ticker:     req.Ticker,
		Status:     orderdomain.StatusPending,
		Timestamp:  timestamp,
		UserID:     req.UserID,
		AccountID:  req.AccountID,
		Side:       req.Side,
		OrderType:  req.OrderType,
		Quantity:   req.Quantity,
		LimitPrice: req.LimitPrice,
		FilledQty:  0,
	})
}

// GetActiveOrders handles GET /orders/active
func (h *OrdersHandler) GetActiveOrders(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	ticker := q.Get("ticker")
	limit := 100
	if v, err := strconv.Atoi(q.Get("limit")); err == nil {
		limit = v
	}
	limit = clampOrderLimit(limit)

	rows, err := h.Repo.ListActive(r.Context(), ticker, limit)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}

	out := make([]models.OrderRead, 0, len(rows))
	for _, row := range rows {
		out = append(out, orders.ReadModel(row.RowKey, row.Data))
	}

	writeJSON(w, http.StatusOK, models.ActiveOrdersList{
		Orders: out,
		Total:  len(out),
	})
}

// PatchOrderStatus handles PATCH /orders/{ticker}/{timestamp}/status
func (h *OrdersHandler) PatchOrderStatus(w http.ResponseWriter, r *http.Request) {
	ticker := r.PathValue("ticker")
	tsStr := r.PathValue("timestamp")
	if ticker == "" || tsStr == "" {
		writeError(w, http.StatusBadRequest, "ticker and timestamp are required")
		return
	}
	ts, err := strconv.ParseInt(tsStr, 10, 64)
	if err != nil || ts <= 0 {
		writeError(w, http.StatusBadRequest, "timestamp must be a positive integer")
		return
	}

	var req models.OrderStatusPatch
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "Invalid request body")
		return
	}

	ctx := r.Context()
	oldKey, data, err := h.Repo.ResolvePendingOrPartial(ctx, ticker, ts)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	if data == nil {
		writeError(w, http.StatusNotFound, "Order not found")
		return
	}

	parts := database.ParseRowKey(oldKey)
	if len(parts) < 3 {
		writeError(w, http.StatusInternalServerError, "Invalid order row key")
		return
	}
	currentStatus := parts[1]
	qty := database.DecodeFloat(data[orderdomain.ColQty])
	storedFilled := database.DecodeFloat(data[orderdomain.ColFilledQty])

	if msg := orderdomain.PatchTransitionMessage(currentStatus, req.NewStatus, qty, storedFilled, req.FilledQty); msg != "" {
		writeError(w, http.StatusBadRequest, msg)
		return
	}

	newKey := database.CreateRowKey(ticker, req.NewStatus, ts)
	var avgFillPrice *float64
	if req.AvgFillPrice != nil {
		avgFillPrice = req.AvgFillPrice
	} else if raw, ok := data[orderdomain.ColAvgFillPrice]; ok && len(raw) > 0 {
		v := database.DecodeFloat(raw)
		avgFillPrice = &v
	}
	writeData := orderdomain.RowWritePayload(orderdomain.OrderCells{
		UserID:       database.DecodeString(data[orderdomain.ColUserID]),
		AccountID:    database.DecodeString(data[orderdomain.ColAccountID]),
		Side:         database.DecodeString(data[orderdomain.ColSide]),
		OrderType:    database.DecodeString(data[orderdomain.ColOrderType]),
		Qty:          qty,
		LimitPrice:   database.DecodeFloat(data[orderdomain.ColLimitPrice]),
		FilledQty:    req.FilledQty,
		AvgFillPrice: avgFillPrice,
	})

	if err := h.Repo.ReplaceRow(ctx, oldKey, newKey, writeData); err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}

	readBack, err := h.Repo.Read(ctx, newKey)
	if err != nil || readBack == nil {
		writeError(w, http.StatusInternalServerError, "failed to read updated order")
		return
	}
	writeJSON(w, http.StatusOK, orders.ReadModel(newKey, readBack))
}

// GetOrder handles GET /orders/{ticker}/{timestamp}
func (h *OrdersHandler) GetOrder(w http.ResponseWriter, r *http.Request) {
	ticker := r.PathValue("ticker")
	tsStr := r.PathValue("timestamp")
	if ticker == "" || tsStr == "" {
		writeError(w, http.StatusBadRequest, "ticker and timestamp are required")
		return
	}

	ts, err := strconv.ParseInt(tsStr, 10, 64)
	if err != nil || ts <= 0 {
		writeError(w, http.StatusBadRequest, "timestamp must be a positive integer")
		return
	}

	rowKey, data, err := h.Repo.ResolvePendingOrPartial(r.Context(), ticker, ts)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	if data == nil {
		writeError(w, http.StatusNotFound, "Order not found")
		return
	}
	if !IsServiceAuth(r.Context()) {
		userID, ok := UserIDFromCtx(r.Context())
		if !ok {
			writeError(w, http.StatusUnauthorized, "Unauthorized")
			return
		}
		if database.DecodeString(data[orderdomain.ColUserID]) != userID {
			writeError(w, http.StatusForbidden, "Not your order")
			return
		}
	}

	writeJSON(w, http.StatusOK, orders.ReadModel(rowKey, data))
}

// DeleteOrder handles DELETE /orders/{ticker}/{timestamp}
func (h *OrdersHandler) DeleteOrder(w http.ResponseWriter, r *http.Request) {
	ticker := r.PathValue("ticker")
	tsStr := r.PathValue("timestamp")
	if ticker == "" || tsStr == "" {
		writeError(w, http.StatusBadRequest, "ticker and timestamp are required")
		return
	}

	ts, err := strconv.ParseInt(tsStr, 10, 64)
	if err != nil || ts <= 0 {
		writeError(w, http.StatusBadRequest, "timestamp must be a positive integer")
		return
	}

	rowKey, data, err := h.Repo.ResolvePendingOrPartial(r.Context(), ticker, ts)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	if data == nil {
		writeError(w, http.StatusNotFound, "Order not found")
		return
	}
	if !IsServiceAuth(r.Context()) {
		userID, ok := UserIDFromCtx(r.Context())
		if !ok {
			writeError(w, http.StatusUnauthorized, "Unauthorized")
			return
		}
		if database.DecodeString(data[orderdomain.ColUserID]) != userID {
			writeError(w, http.StatusForbidden, "Not your order")
			return
		}
	}

	if err := h.Repo.Delete(r.Context(), rowKey); err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}

	w.WriteHeader(http.StatusNoContent)
}
