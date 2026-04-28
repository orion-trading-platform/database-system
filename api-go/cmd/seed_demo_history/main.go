package main

import (
	"context"
	"fmt"
	"log"
	"math"
	"os"
	"time"

	"trading-platform-api-go/database"
	"trading-platform-api-go/ledger"
	"trading-platform-api-go/models"
)

func main() {
	ctx := context.Background()

	projectID := getenv("BIGTABLE_PROJECT_ID", "orion-trading-dev")
	instanceID := getenv("BIGTABLE_INSTANCE_ID", "orion-bigtable")
	accountID := getenv("DEMO_ACCOUNT_ID", "")
	if accountID == "" {
		log.Fatal("DEMO_ACCOUNT_ID is required")
	}

	db, err := database.New(ctx, projectID, instanceID, false)
	if err != nil {
		log.Fatalf("connect Bigtable: %v", err)
	}
	defer db.Close()

	today := time.Now().UTC()
	startValue := 9600.0
	targetValue := 10802.65

	for i := 29; i >= 0; i-- {
		day := today.AddDate(0, 0, -i).Format("2006-01-02")
		t := float64(29 - i)

		progress := t / 29.0
		accountValue := startValue + (targetValue-startValue)*progress + 120*math.Sin(t/3.0)*progress*(1-progress)
		netPL := accountValue - startValue
		realizedPL := netPL * 0.45
		unrealizedPL := netPL - realizedPL
		cash := 10000.0

		summary := models.LedgerSummary{
			NetPL:        round2(netPL),
			RealizedPL:   round2(realizedPL),
			UnrealizedPL: round2(unrealizedPL),
			CashBalance:  round2(cash),
			AccountValue: round2(accountValue),
			BuyingPower:  round2(cash),
		}

		if err := ledger.WriteMaterializedSummary(ctx, db, accountID, day, day, summary); err != nil {
			log.Fatalf("write daily summary %s: %v", day, err)
		}
		fmt.Printf("wrote %s accountValue=%.2f\n", day, summary.AccountValue)
	}

	fmt.Printf("seeded demo history for account_id=%s\n", accountID)
}

func getenv(key, fallback string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return fallback
}

func round2(x float64) float64 {
	return math.Round(x*100) / 100
}
