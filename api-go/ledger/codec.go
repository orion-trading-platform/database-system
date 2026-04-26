package ledger

import (
	"trading-platform-api-go/database"
	"trading-platform-api-go/models"
)

func decodeOptionalString(data map[string][]byte, key string) *string {
	b, ok := data[key]
	if !ok || len(b) == 0 {
		return nil
	}
	s := database.DecodeString(b)
	if s == "" {
		return nil
	}
	return &s
}

func decodeOptionalFloat(data map[string][]byte, key string) *float64 {
	b, ok := data[key]
	if !ok || len(b) == 0 {
		return nil
	}
	v := database.DecodeFloat(b)
	return &v
}

func decodeRequiredFloat(data map[string][]byte, key string) float64 {
	b, ok := data[key]
	if !ok || len(b) == 0 {
		return 0
	}
	return database.DecodeFloat(b)
}

// SummaryHasMaterializedMetrics reports whether the row contains at least one
// encoded float metric. Rows that exist in Bigtable but carry no summary cells
// (or stale layouts) should not be treated as a hit so we can fall back to a
// live-computed summary.
func SummaryHasMaterializedMetrics(data map[string][]byte) bool {
	if len(data) == 0 {
		return false
	}
	for _, col := range []string{ColNetPL, ColRealizedPL, ColUnrealizedPL, ColCashBalance, ColAccountValue, ColBuyingPower} {
		if b, ok := data[col]; ok && len(b) >= 8 {
			return true
		}
	}
	return false
}

// DecodeSummary converts stored summary cells to a LedgerSummary.
func DecodeSummary(data map[string][]byte) models.LedgerSummary {
	return models.LedgerSummary{
		NetPL:        decodeRequiredFloat(data, ColNetPL),
		RealizedPL:   decodeRequiredFloat(data, ColRealizedPL),
		UnrealizedPL: decodeRequiredFloat(data, ColUnrealizedPL),
		CashBalance:  decodeRequiredFloat(data, ColCashBalance),
		AccountValue: decodeRequiredFloat(data, ColAccountValue),
		BuyingPower:  decodeRequiredFloat(data, ColBuyingPower),
	}
}

// EncodedSummaryCells encodes a summary for persistence.
func EncodedSummaryCells(s models.LedgerSummary) map[string][]byte {
	return map[string][]byte{
		ColNetPL:        database.EncodeFloat(s.NetPL),
		ColRealizedPL:   database.EncodeFloat(s.RealizedPL),
		ColUnrealizedPL: database.EncodeFloat(s.UnrealizedPL),
		ColCashBalance:  database.EncodeFloat(s.CashBalance),
		ColAccountValue: database.EncodeFloat(s.AccountValue),
		ColBuyingPower:  database.EncodeFloat(s.BuyingPower),
	}
}

// DecodeActivityDetail converts stored activity cells to an ActivityDetail.
func DecodeActivityDetail(activityID string, data map[string][]byte) models.ActivityDetail {
	ts := ""
	if b, ok := data[ColTimestamp]; ok {
		ts = database.DecodeString(b)
	}
	item := models.ActivityItem{
		ID:         activityID,
		Timestamp:  ts,
		Type:       database.DecodeString(data[ColType]),
		Subtype:    decodeOptionalString(data, ColSubtype),
		Symbol:     decodeOptionalString(data, ColSymbol),
		Quantity:   decodeOptionalFloat(data, ColQuantity),
		Price:      decodeOptionalFloat(data, ColPrice),
		Amount:     decodeOptionalFloat(data, ColAmount),
		Fee:        decodeRequiredFloat(data, ColFee),
		Status:     database.DecodeString(data[ColStatus]),
		Notes:      decodeOptionalString(data, ColNotes),
		OrderID:    decodeOptionalString(data, ColOrderID),
		TransferID: decodeOptionalString(data, ColTransferID),
	}
	return models.ActivityDetail{
		ActivityItem:   item,
		FilledQuantity: decodeOptionalFloat(data, ColFilledQty),
		AvgFillPrice:   decodeOptionalFloat(data, ColAvgFillPrice),
		OrderType:      decodeOptionalString(data, ColOrderType),
		FailureReason:  decodeOptionalString(data, ColFailureReason),
	}
}

// EncodedActivityCells encodes an activity row for persistence.
func EncodedActivityCells(d models.ActivityDetail) map[string][]byte {
	m := map[string][]byte{
		ColTimestamp: database.EncodeString(d.Timestamp),
		ColType:      database.EncodeString(d.Type),
		ColFee:       database.EncodeFloat(d.Fee),
		ColStatus:    database.EncodeString(d.Status),
	}
	if d.Subtype != nil {
		m[ColSubtype] = database.EncodeString(*d.Subtype)
	}
	if d.Symbol != nil {
		m[ColSymbol] = database.EncodeString(*d.Symbol)
	}
	if d.Quantity != nil {
		m[ColQuantity] = database.EncodeFloat(*d.Quantity)
	}
	if d.Price != nil {
		m[ColPrice] = database.EncodeFloat(*d.Price)
	}
	if d.Amount != nil {
		m[ColAmount] = database.EncodeFloat(*d.Amount)
	}
	if d.Notes != nil {
		m[ColNotes] = database.EncodeString(*d.Notes)
	}
	if d.OrderID != nil {
		m[ColOrderID] = database.EncodeString(*d.OrderID)
	}
	if d.TransferID != nil {
		m[ColTransferID] = database.EncodeString(*d.TransferID)
	}
	if d.FilledQuantity != nil {
		m[ColFilledQty] = database.EncodeFloat(*d.FilledQuantity)
	}
	if d.AvgFillPrice != nil {
		m[ColAvgFillPrice] = database.EncodeFloat(*d.AvgFillPrice)
	}
	if d.OrderType != nil {
		m[ColOrderType] = database.EncodeString(*d.OrderType)
	}
	if d.FailureReason != nil {
		m[ColFailureReason] = database.EncodeString(*d.FailureReason)
	}
	return m
}
