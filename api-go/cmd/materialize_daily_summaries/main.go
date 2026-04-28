package main

import (
	"context"
	"fmt"
	"log"
	"os"
	"strings"
	"time"

	"trading-platform-api-go/database"
	"trading-platform-api-go/ledger"
)

func main() {
	ctx := context.Background()

	projectID := getenv("BIGTABLE_PROJECT_ID", "orion-trading-dev")
	instanceID := getenv("BIGTABLE_INSTANCE_ID", "orion-bigtable")
	day := getenv("SUMMARY_DATE", time.Now().UTC().Format("2006-01-02"))

	db, err := database.New(ctx, projectID, instanceID, false)
	if err != nil {
		log.Fatalf("connect Bigtable: %v", err)
	}
	defer db.Close()

	rows, err := db.PrefixScan(ctx, database.TableAccounts, "account#", 10000)
	if err != nil {
		log.Fatalf("scan accounts: %v", err)
	}

	repo := &ledger.Repository{DB: db}
	svc := &ledger.Service{Store: repo}

	written := 0
	for _, row := range rows {
		accountID := strings.TrimPrefix(row.RowKey, "account#")
		if accountID == "" {
			continue
		}

		summary, err := svc.GetSummary(ctx, accountID, day, day)
		if err != nil {
			log.Printf("skip account %s: compute summary: %v", accountID, err)
			continue
		}

		if err := ledger.WriteMaterializedSummary(ctx, db, accountID, day, day, summary); err != nil {
			log.Printf("skip account %s: write summary: %v", accountID, err)
			continue
		}

		fmt.Printf("wrote %s account=%s accountValue=%.2f\n", day, accountID, summary.AccountValue)
		written++
	}

	fmt.Printf("materialized %d daily summaries for %s\n", written, day)
}

func getenv(key, fallback string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return fallback
}
