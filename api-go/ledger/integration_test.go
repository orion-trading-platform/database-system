package ledger

import (
	"context"
	"fmt"
	"testing"
	"time"

	"trading-platform-api-go/database"
	"trading-platform-api-go/models"
)

// testDB is a shared in-memory Bigtable used for ledger.Repository integration tests
func testDB(t *testing.T) *database.DB {
	t.Helper()
	db, err := database.New(context.Background(), "", "", true)
	if err != nil {
		t.Fatalf("database.New: %v", err)
	}
	t.Cleanup(func() { _ = db.Close() })
	return db
}

// writeAccount mirrors handlers.AccountsHandler / seed helpers: Accounts table row shape.
func writeAccount(t *testing.T, db *database.DB, accountID, userID string, balance float64) {
	t.Helper()
	key := database.CreateRowKey("account", accountID)
	err := db.WriteRow(context.Background(), database.TableAccounts, key, map[string]interface{}{
		"user_id":  userID,
		"balance":  balance,
		"currency": "USD",
		"version":  int64(0),
	})
	if err != nil {
		t.Fatalf("WriteRow account: %v", err)
	}
}

// writeHolding mirrors handlers.HoldingsHandler.UpdateHolding.
func writeHolding(t *testing.T, db *database.DB, accountID, ticker string, qty, basis float64) {
	t.Helper()
	rowKey := database.CreateRowKey(accountID, ticker)
	err := db.WriteRow(context.Background(), database.TableHoldings, rowKey, map[string]interface{}{
		"qty":   qty,
		"basis": basis,
	})
	if err != nil {
		t.Fatalf("WriteRow holding: %v", err)
	}
}

// writeTicker mirrors handlers.seedTicker — SnapshotsHandler requires this row before updating prices in production.
func writeTicker(t *testing.T, db *database.DB, symbol, company, sector string, active bool) {
	t.Helper()
	key := fmt.Sprintf("ticker#%s", symbol)
	activeStr := "False"
	if active {
		activeStr = "True"
	}
	err := db.WriteRow(context.Background(), database.TableTickers, key, map[string]interface{}{
		"company_name": company,
		"sector":       sector,
		"is_active":    activeStr,
	})
	if err != nil {
		t.Fatalf("WriteRow ticker: %v", err)
	}
}

// writeSnapshot mirrors handlers.SnapshotsHandler.UpdateSnapshot snapshot row (ticker existence not required for ledger reads).
func writeSnapshot(t *testing.T, db *database.DB, ticker string, price float64) {
	t.Helper()
	key := "snapshot#" + ticker
	err := db.WriteRow(context.Background(), database.TableSnapshots, key, map[string]interface{}{
		"price":            price,
		"daily_change_pct": 0.0,
		"last_updated":     float64(time.Now().UnixMicro()),
	})
	if err != nil {
		t.Fatalf("WriteRow snapshot: %v", err)
	}
}

func TestIntegration_LiveSummary_UsesAccountsHoldingsSnapshotsTables(t *testing.T) {
	ctx := context.Background()
	db := testDB(t)
	svc := &Service{Store: &Repository{DB: db}}

	acc := "integ-live-1"
	writeAccount(t, db, acc, "user-1", 2000)
	writeTicker(t, db, "INTX", "Integration Co", "Technology", true)
	writeHolding(t, db, acc, "INTX", 10, 100)
	writeSnapshot(t, db, "INTX", 150)

	got, err := svc.GetSummary(ctx, acc, "2025-01-01", "2025-01-07")
	if err != nil {
		t.Fatal(err)
	}
	want := models.LedgerSummary{
		NetPL:        500,
		RealizedPL:   0,
		UnrealizedPL: 500,
		CashBalance:  2000,
		AccountValue: 3500,
		BuyingPower:  2000,
	}
	if got != want {
		t.Fatalf("live summary: %+v want %+v", got, want)
	}
}

func TestIntegration_LiveSummary_SkipsZeroQtyHolding(t *testing.T) {
	ctx := context.Background()
	db := testDB(t)
	svc := &Service{Store: &Repository{DB: db}}

	acc := "integ-zeroqty"
	writeAccount(t, db, acc, "u1", 1000)
	writeHolding(t, db, acc, "GHOST", 0, 50)
	writeSnapshot(t, db, "GHOST", 999)

	got, err := svc.GetSummary(ctx, acc, "2025-01-01", "2025-01-07")
	if err != nil {
		t.Fatal(err)
	}
	if got.CashBalance != 1000 || got.AccountValue != 1000 || got.UnrealizedPL != 0 {
		t.Fatalf("zero-qty holding should not affect value: %+v", got)
	}
}

func TestIntegration_LiveSummary_UnpaddedAccountIDReadsPaddedHoldingsPrefix(t *testing.T) {
	ctx := context.Background()
	db := testDB(t)
	svc := &Service{Store: &Repository{DB: db}}

	short := "1776792641062842"
	padded := "00001776792641062842"
	writeAccount(t, db, short, "u1", 500)
	// Same physical row keys as using padded account id in CreateRowKey
	writeHolding(t, db, padded, "ZZA", 2, 40)
	writeSnapshot(t, db, "ZZA", 60)

	got, err := svc.GetSummary(ctx, short, "2025-04-01", "2025-04-07")
	if err != nil {
		t.Fatal(err)
	}
	// 2 sh @ 60 = 120 mkt; basis 40 * 2 = 80 cost; unrealized 40
	wantUnreal := 40.0
	if got.UnrealizedPL != wantUnreal || got.CashBalance != 500 || got.AccountValue != 500+120 {
		t.Fatalf("short id should resolve same rows as padded: %+v", got)
	}
}

func TestIntegration_MaterializedSummary_UnpaddedIDMatchesPaddedRow(t *testing.T) {
	ctx := context.Background()
	db := testDB(t)
	svc := &Service{Store: &Repository{DB: db}}

	short := "1776792641062842"
	padded := "00001776792641062842"
	writeAccount(t, db, padded, "u1", 0)
	want := models.LedgerSummary{NetPL: 77, CashBalance: 888}
	if err := WriteMaterializedSummary(ctx, db, padded, "2026-04-17", "2026-04-24", want); err != nil {
		t.Fatal(err)
	}

	got, err := svc.GetSummary(ctx, short, "2026-04-17", "2026-04-24")
	if err != nil {
		t.Fatal(err)
	}
	if got.NetPL != want.NetPL || got.CashBalance != want.CashBalance {
		t.Fatalf("materialized read: %+v want %+v", got, want)
	}
}

func TestIntegration_PhantomSummaryRowEmptyCellsFallsBackToAccountBalance(t *testing.T) {
	ctx := context.Background()
	db := testDB(t)
	svc := &Service{Store: &Repository{DB: db}}

	acc := "integ-phantom"
	writeAccount(t, db, acc, "u1", 2400)
	key := SummaryRowKey(acc, "2025-02-01", "2025-02-28")
	if err := db.WriteRowRaw(ctx, database.TableLedger, key, map[string][]byte{}); err != nil {
		t.Fatal(err)
	}

	got, err := svc.GetSummary(ctx, acc, "2025-02-01", "2025-02-28")
	if err != nil {
		t.Fatal(err)
	}
	if got.CashBalance != 2400 || got.AccountValue != 2400 {
		t.Fatalf("expected live fallback: %+v", got)
	}
}

func TestIntegration_GetActivityDetail_ResolvesIndexAcrossTables(t *testing.T) {
	ctx := context.Background()
	db := testDB(t)
	svc := &Service{Store: &Repository{DB: db}}

	account := "integ-detail"
	ts := time.Date(2025, 3, 15, 14, 30, 0, 0, time.UTC)
	rev := database.ReverseTimestamp(ts.UnixMicro())
	d := models.ActivityDetail{
		ActivityItem: models.ActivityItem{
			ID:        "ext-id-99",
			Timestamp: ts.UTC().Format(time.RFC3339),
			Type:      "TRADE",
			Status:    "FILLED",
			Fee:       0.5,
		},
	}
	if err := WriteActivityWithIndex(ctx, db, account, rev, d); err != nil {
		t.Fatal(err)
	}

	got, ok, err := svc.GetActivityDetail(ctx, "ext-id-99")
	if err != nil {
		t.Fatal(err)
	}
	if !ok {
		t.Fatal("expected activity found")
	}
	if got.ID != "ext-id-99" || got.Type != "TRADE" || got.Fee != 0.5 {
		t.Fatalf("detail mismatch: %+v", got)
	}
}

func TestIntegration_GetHistory_UsesListSummaryRowsRealPrefixScan(t *testing.T) {
	ctx := context.Background()
	db := testDB(t)
	svc := &Service{Store: &Repository{DB: db}}

	acc := "integ-hist"
	writeAccount(t, db, acc, "u1", 0)
	_ = WriteMaterializedSummary(ctx, db, acc, "2025-05-01", "2025-05-01", models.LedgerSummary{AccountValue: 10})
	_ = WriteMaterializedSummary(ctx, db, acc, "2025-05-02", "2025-05-02", models.LedgerSummary{AccountValue: 20})
	_ = WriteMaterializedSummary(ctx, db, acc, "2025-05-01", "2025-05-31", models.LedgerSummary{AccountValue: 9999})

	h, err := svc.GetHistory(ctx, acc, "2025-05-01", "2025-05-15")
	if err != nil {
		t.Fatal(err)
	}
	if len(h.History) != 2 {
		t.Fatalf("expected 2 daily rows, got %d (%+v)", len(h.History), h.History)
	}
	if h.History[0].Date != "2025-05-01" || h.History[0].AccountValue != 10 {
		t.Fatalf("first entry: %+v", h.History[0])
	}
	if h.History[1].Date != "2025-05-02" || h.History[1].AccountValue != 20 {
		t.Fatalf("second entry: %+v", h.History[1])
	}
}
