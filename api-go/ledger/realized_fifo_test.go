package ledger

import (
	"testing"
	"time"

	"trading-platform-api-go/database"
	"trading-platform-api-go/models"
)

func f64(v float64) *float64 { return &v }

func TestRealizedPlFromActivityRows_BuyThenSell(t *testing.T) {
	acc := "a1"
	sym := "AAPL"
	tBuy := time.Date(2025, 1, 1, 10, 0, 0, 0, time.UTC)
	tSell := time.Date(2025, 1, 2, 10, 0, 0, 0, time.UTC)
	rows := []Row{
		{
			Key: ActivityRowKey(acc, database.ReverseTimestamp(tBuy.UnixMicro()), "b1"),
			Data: EncodedActivityCells(models.ActivityDetail{
				ActivityItem: models.ActivityItem{
					ID:        "b1",
					Timestamp: tBuy.UTC().Format(time.RFC3339),
					Type:      "TRADE",
					Status:    "COMPLETED",
					Symbol:    &sym,
					Amount:    f64(-1000),
					Fee:       0,
				},
				FilledQuantity: f64(10),
				AvgFillPrice:   f64(100),
			}),
		},
		{
			Key: ActivityRowKey(acc, database.ReverseTimestamp(tSell.UnixMicro()), "s1"),
			Data: EncodedActivityCells(models.ActivityDetail{
				ActivityItem: models.ActivityItem{
					ID:        "s1",
					Timestamp: tSell.UTC().Format(time.RFC3339),
					Type:      "TRADE",
					Status:    "COMPLETED",
					Symbol:    &sym,
					Amount:    f64(600),
					Fee:       0,
				},
				FilledQuantity: f64(5),
				AvgFillPrice:   f64(120),
			}),
		},
	}
	r := RealizedPlFromActivityRows(rows)
	// 5 * (120 - 100) = 100
	if r < 99.9 || r > 100.1 {
		t.Fatalf("realized want ~100, got %v", r)
	}
}

func TestRealizedPlFromActivityRows_IgnoresNonTrade(t *testing.T) {
	acc := "a1"
	t1 := time.Date(2025, 1, 1, 10, 0, 0, 0, time.UTC)
	rows := []Row{{
		Key: ActivityRowKey(acc, database.ReverseTimestamp(t1.UnixMicro()), "d1"),
		Data: EncodedActivityCells(models.ActivityDetail{
			ActivityItem: models.ActivityItem{
				ID:        "d1",
				Timestamp: t1.UTC().Format(time.RFC3339),
				Type:      "DEPOSIT",
				Status:    "COMPLETED",
				Amount:    f64(5000),
				Fee:       0,
			},
		}),
	}}
	if RealizedPlFromActivityRows(rows) != 0 {
		t.Fatalf("expected 0 for deposit-only")
	}
}

