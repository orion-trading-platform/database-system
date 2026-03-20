package ledger

import (
	"testing"

	"trading-platform-api-go/database"
	"trading-platform-api-go/models"
)

func TestDecodeActivityDetail_OptionalsOmitted(t *testing.T) {
	data := map[string][]byte{
		ColTimestamp: database.EncodeString("2025-03-01T00:00:00Z"),
		ColType:      database.EncodeString("FEE"),
		ColFee:       database.EncodeFloat(2.5),
		ColStatus:    database.EncodeString("POSTED"),
	}
	d := DecodeActivityDetail("x-1", data)
	if d.Subtype != nil || d.Symbol != nil || d.Notes != nil {
		t.Fatalf("expected nil optionals, got %+v", d)
	}
	if d.Fee != 2.5 || d.Timestamp != "2025-03-01T00:00:00Z" {
		t.Fatalf("unexpected core fields: %+v", d.ActivityItem)
	}
}

func TestEncodeDecodeSummary_RoundTrip(t *testing.T) {
	s := models.LedgerSummary{
		NetPL:        1,
		RealizedPL:   2,
		UnrealizedPL: 3,
		CashBalance:  4,
		AccountValue: 5,
		BuyingPower:  6,
	}
	got := DecodeSummary(EncodedSummaryCells(s))
	if got != s {
		t.Fatalf("%+v vs %+v", got, s)
	}
}
