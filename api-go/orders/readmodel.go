package orders

import (
	"strconv"

	"trading-platform-api-go/database"
	"trading-platform-api-go/models"
	"trading-platform-api-go/orderdomain"
)

// ReadModel decodes rowKey and cells into models.OrderRead.
func ReadModel(rowKey string, data map[string][]byte) models.OrderRead {
	parts := database.ParseRowKey(rowKey)
	var ts int64
	if len(parts) >= 3 {
		ts, _ = strconv.ParseInt(parts[2], 10, 64)
	}
	status := ""
	ticker := ""
	if len(parts) >= 1 {
		ticker = parts[0]
	}
	if len(parts) >= 2 {
		status = parts[1]
	}
	var avgFillPrice *float64
	if raw, ok := data[orderdomain.ColAvgFillPrice]; ok && len(raw) > 0 {
		v := database.DecodeFloat(raw)
		avgFillPrice = &v
	}
	return models.OrderRead{
		Ticker:       ticker,
		Status:       status,
		Timestamp:    ts,
		UserID:       database.DecodeString(data[orderdomain.ColUserID]),
		AccountID:    database.DecodeString(data[orderdomain.ColAccountID]),
		Side:         database.DecodeString(data[orderdomain.ColSide]),
		OrderType:    database.DecodeString(data[orderdomain.ColOrderType]),
		Quantity:     database.DecodeFloat(data[orderdomain.ColQty]),
		LimitPrice:   database.DecodeFloat(data[orderdomain.ColLimitPrice]),
		FilledQty:    database.DecodeFloat(data[orderdomain.ColFilledQty]),
		AvgFillPrice: avgFillPrice,
	}
}
