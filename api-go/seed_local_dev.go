package main

import (
	"context"
	"log"

	"trading-platform-api-go/database"
)

// seedLocalDevTickerIfEmpty writes one tradable row when the in-memory DB is empty,
// so e2e scripts (e.g. scripts/verify_ledger_pnl.sh) can PUT /snapshots without manual seeding.
// Python's FastAPI app auto-seeds via seed.py; this keeps the Go process consistent for local use.
func seedLocalDevTickerIfEmpty(ctx context.Context, db *database.DB) {
	rows, err := db.PrefixScan(ctx, database.TableTickers, "ticker#", 1)
	if err != nil {
		log.Printf("local dev: ticker scan: %v", err)
		return
	}
	if len(rows) > 0 {
		return
	}
	key := "ticker#AAPL"
	if err := db.WriteRow(ctx, database.TableTickers, key, map[string]interface{}{
		"company_name": "AAPL (local dev seed)",
		"sector":       "Technology",
		"is_active":    "True",
	}); err != nil {
		log.Printf("local dev: seed ticker: %v", err)
		return
	}
	log.Println("local dev: seeded ticker#AAPL (empty in-memory table)")
}
