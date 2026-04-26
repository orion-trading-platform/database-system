package ledger

import (
	"context"
	"testing"
	"time"

	"trading-platform-api-go/database"
	"trading-platform-api-go/models"
)

func seedActivity(t *testing.T, db *database.DB, account string, ts time.Time, id, typ, status string, symbol *string) {
	t.Helper()
	rev := database.ReverseTimestamp(ts.UnixMicro())
	d := models.ActivityDetail{
		ActivityItem: models.ActivityItem{
			ID:        id,
			Timestamp: ts.UTC().Format(time.RFC3339),
			Type:      typ,
			Status:    status,
			Symbol:    symbol,
			Fee:       1.25,
		},
	}
	if err := WriteActivityWithIndex(context.Background(), db, account, rev, d); err != nil {
		t.Fatalf("WriteActivityWithIndex: %v", err)
	}
}

func TestGetSummary_MissingRow_IsZero(t *testing.T) {
	db, _ := database.New(context.Background(), "", "", true)
	repo := &Repository{DB: db}
	svc := &Service{Store: repo}

	s, err := svc.GetSummary(context.Background(), "a1", "2025-01-01", "2025-01-07")
	if err != nil {
		t.Fatal(err)
	}
	if s.NetPL != 0 || s.BuyingPower != 0 {
		t.Fatalf("expected zero summary, got %+v", s)
	}
}

func TestGetSummary_MaterializedRow(t *testing.T) {
	db, _ := database.New(context.Background(), "", "", true)
	repo := &Repository{DB: db}
	svc := &Service{Store: repo}

	want := models.LedgerSummary{
		NetPL:        10.5,
		RealizedPL:   3,
		UnrealizedPL: 7.5,
		CashBalance:  1000,
		AccountValue: 2500,
		BuyingPower:  900,
	}
	if err := WriteMaterializedSummary(context.Background(), db, "a1", "2025-01-01", "2025-01-07", want); err != nil {
		t.Fatal(err)
	}
	got, err := svc.GetSummary(context.Background(), "a1", "2025-01-01", "2025-01-07")
	if err != nil {
		t.Fatal(err)
	}
	if got != want {
		t.Fatalf("summary mismatch: %+v vs %+v", got, want)
	}
}

func TestListActivity_FilterSortPaginate(t *testing.T) {
	db, _ := database.New(context.Background(), "", "", true)
	svc := &Service{Store: &Repository{DB: db}}
	account := "acct-1"
	sym := "AAPL"
	t1 := time.Date(2025, 1, 10, 12, 0, 0, 0, time.UTC)
	t2 := time.Date(2025, 1, 11, 12, 0, 0, 0, time.UTC)
	t3 := time.Date(2025, 1, 12, 12, 0, 0, 0, time.UTC)

	seedActivity(t, db, account, t1, "id-1", "TRADE", "FILLED", &sym)
	seedActivity(t, db, account, t2, "id-2", "DEPOSIT", "COMPLETED", nil)
	seedActivity(t, db, account, t3, "id-3", "TRADE", "PENDING", &sym)

	start := time.Date(2025, 1, 1, 0, 0, 0, 0, time.UTC)
	end := time.Date(2025, 1, 31, 23, 59, 59, 999999999, time.UTC)

	page, err := svc.ListActivity(context.Background(), ListActivityQuery{
		AccountID: account,
		Start:     start,
		End:       end,
		Type:      "TRADE",
		Status:    "",
		Symbol:    "aapl",
		Page:      1,
		PageSize:  10,
		Sort:      SortTimestampAsc,
	})
	if err != nil {
		t.Fatal(err)
	}
	if page.TotalItems != 2 {
		t.Fatalf("TotalItems=%d want 2", page.TotalItems)
	}
	if len(page.Items) != 2 || page.Items[0].ID != "id-1" || page.Items[1].ID != "id-3" {
		t.Fatalf("asc order wrong: %#v", page.Items)
	}

	page2, err := svc.ListActivity(context.Background(), ListActivityQuery{
		AccountID: account,
		Start:     start,
		End:       end,
		Page:      1,
		PageSize:  1,
		Sort:      SortTimestampDesc,
	})
	if err != nil {
		t.Fatal(err)
	}
	if page2.TotalItems != 3 || page2.TotalPages != 3 || len(page2.Items) != 1 {
		t.Fatalf("pagination broken: %+v", page2)
	}
}

func TestGetActivityDetail_IndexHop(t *testing.T) {
	db, _ := database.New(context.Background(), "", "", true)
	svc := &Service{Store: &Repository{DB: db}}
	account := "acct-2"
	ts := time.Date(2025, 2, 1, 15, 0, 0, 0, time.UTC)
	qty := 10.0
	price := 55.5
	ot := "LIMIT"
	d := models.ActivityDetail{
		ActivityItem: models.ActivityItem{
			ID:        "detail-1",
			Timestamp: ts.UTC().Format(time.RFC3339),
			Type:      "TRADE",
			Status:    "FILLED",
			Quantity:  &qty,
			Price:     &price,
			Fee:       0,
		},
		FilledQuantity: &qty,
		AvgFillPrice:   &price,
		OrderType:      &ot,
	}
	rev := database.ReverseTimestamp(ts.UnixMicro())
	if err := WriteActivityWithIndex(context.Background(), db, account, rev, d); err != nil {
		t.Fatal(err)
	}

	got, ok, err := svc.GetActivityDetail(context.Background(), "detail-1")
	if err != nil || !ok {
		t.Fatalf("GetActivityDetail: ok=%v err=%v", ok, err)
	}
	if got.ID != "detail-1" || got.OrderType == nil || *got.OrderType != "LIMIT" {
		t.Fatalf("detail mismatch: %+v", got)
	}
}

func TestGetActivityDetail_NotFound(t *testing.T) {
	db, _ := database.New(context.Background(), "", "", true)
	svc := &Service{Store: &Repository{DB: db}}
	_, ok, err := svc.GetActivityDetail(context.Background(), "missing")
	if err != nil || ok {
		t.Fatalf("expected not found, ok=%v err=%v", ok, err)
	}
}

func TestGetActivityDetail_OrphanIndex(t *testing.T) {
	db, _ := database.New(context.Background(), "", "", true)
	svc := &Service{Store: &Repository{DB: db}}
	ctx := context.Background()
	fakePK := "L#0000#z#00000000000000008888#x"
	if err := db.WriteRowRaw(ctx, database.TableLedger, ActivityIndexRowKey("orph"), map[string][]byte{
		ColPK: database.EncodeString(fakePK),
	}); err != nil {
		t.Fatal(err)
	}
	_, ok, err := svc.GetActivityDetail(ctx, "orph")
	if err != nil || ok {
		t.Fatalf("expected not found when primary row missing, ok=%v err=%v", ok, err)
	}
}

func TestListActivity_ExcludesOutsideDateWindow(t *testing.T) {
	db, _ := database.New(context.Background(), "", "", true)
	svc := &Service{Store: &Repository{DB: db}}
	account := "win"
	in := time.Date(2025, 1, 15, 12, 0, 0, 0, time.UTC)
	out := time.Date(2024, 6, 1, 12, 0, 0, 0, time.UTC)
	seedActivity(t, db, account, in, "inside", "T", "S", nil)
	seedActivity(t, db, account, out, "outside", "T", "S", nil)
	start := time.Date(2025, 1, 1, 0, 0, 0, 0, time.UTC)
	end := time.Date(2025, 1, 31, 23, 59, 59, 999999999, time.UTC)
	page, err := svc.ListActivity(context.Background(), ListActivityQuery{
		AccountID: account, Start: start, End: end, Page: 1, PageSize: 10, Sort: SortTimestampAsc,
	})
	if err != nil {
		t.Fatal(err)
	}
	if page.TotalItems != 1 || len(page.Items) != 1 || page.Items[0].ID != "inside" {
		t.Fatalf("got %+v", page.Items)
	}
}

func TestListActivity_StatusFilter(t *testing.T) {
	db, _ := database.New(context.Background(), "", "", true)
	svc := &Service{Store: &Repository{DB: db}}
	account := "sf"
	ts := time.Date(2025, 2, 1, 12, 0, 0, 0, time.UTC)
	seedActivity(t, db, account, ts, "a", "T", "OPEN", nil)
	seedActivity(t, db, account, ts, "b", "T", "DONE", nil)
	start := time.Date(2025, 2, 1, 0, 0, 0, 0, time.UTC)
	end := time.Date(2025, 2, 28, 23, 59, 59, 999999999, time.UTC)
	page, err := svc.ListActivity(context.Background(), ListActivityQuery{
		AccountID: account, Start: start, End: end, Status: "done", Page: 1, PageSize: 10, Sort: SortTimestampAsc,
	})
	if err != nil {
		t.Fatal(err)
	}
	if page.TotalItems != 1 || page.Items[0].ID != "b" {
		t.Fatalf("got %+v", page.Items)
	}
}

type fakeLedgerStore struct {
	summary     map[string][]byte
	activities  []Row
	resolvePK   string
	activityRow map[string][]byte
	summaries   []Row
	account     map[string][]byte
	holdings    []Row
	snapshots   map[string]map[string][]byte
}

func (f *fakeLedgerStore) GetSummary(_ context.Context, _, _, _ string) (map[string][]byte, error) {
	return f.summary, nil
}

func (f *fakeLedgerStore) ListActivityRows(_ context.Context, _ string) ([]Row, error) {
	return f.activities, nil
}

func (f *fakeLedgerStore) ResolveActivityPrimaryKey(_ context.Context, _ string) (string, error) {
	return f.resolvePK, nil
}

func (f *fakeLedgerStore) ReadActivityRow(_ context.Context, _ string) (map[string][]byte, error) {
	return f.activityRow, nil
}

func (f *fakeLedgerStore) ListSummaryRows(_ context.Context, _ string) ([]Row, error) {
	return f.summaries, nil
}

func (f *fakeLedgerStore) ReadAccount(_ context.Context, _ string) (map[string][]byte, error) {
	return f.account, nil
}

func (f *fakeLedgerStore) ListHoldings(_ context.Context, _ string) ([]Row, error) {
	return f.holdings, nil
}

func (f *fakeLedgerStore) ReadSnapshot(_ context.Context, symbol string) (map[string][]byte, error) {
	return f.snapshots[symbol], nil
}

func TestService_GetSummary_EmptyStore(t *testing.T) {
	svc := &Service{Store: &fakeLedgerStore{}}
	sum, err := svc.GetSummary(context.Background(), "acct", "2025-01-01", "2025-01-07")
	if err != nil {
		t.Fatal(err)
	}
	if sum.NetPL != 0 || sum.BuyingPower != 0 {
		t.Fatalf("nil summary map should decode zeros, got %+v", sum)
	}
}

func TestService_GetSummary_NonNilRowWithoutMetricsUsesLive(t *testing.T) {
	// Bigtable can return a row key with zero cells; we must not treat that as a hit.
	store := &fakeLedgerStore{
		summary: map[string][]byte{},
		account: map[string][]byte{accountBalanceCol: database.EncodeFloat(777)},
	}
	svc := &Service{Store: store}
	got, err := svc.GetSummary(context.Background(), "acct", "2025-01-01", "2025-01-07")
	if err != nil {
		t.Fatal(err)
	}
	if got.CashBalance != 777 || got.AccountValue != 777 {
		t.Fatalf("expected live fallback, got %+v", got)
	}
}

func TestService_GetSummary_FallbackFromLiveState(t *testing.T) {
	// No precomputed summary → service should compute from accounts + holdings + snapshots.
	// AAPL: qty 10, basis 100, price 150  → market 1500, unrealized +500
	// MSFT: qty  5, basis 200, price 180  → market  900, unrealized -100
	// Cash: 2000. Expected: accountValue=4400, unrealized=400, netPL=400.
	store := &fakeLedgerStore{
		account: map[string][]byte{
			accountBalanceCol: database.EncodeFloat(2000),
		},
		holdings: []Row{
			{Key: "acct#AAPL", Data: map[string][]byte{
				holdingQtyCol:   database.EncodeFloat(10),
				holdingBasisCol: database.EncodeFloat(100),
			}},
			{Key: "acct#MSFT", Data: map[string][]byte{
				holdingQtyCol:   database.EncodeFloat(5),
				holdingBasisCol: database.EncodeFloat(200),
			}},
		},
		snapshots: map[string]map[string][]byte{
			"AAPL": {snapshotPriceCol: database.EncodeFloat(150)},
			"MSFT": {snapshotPriceCol: database.EncodeFloat(180)},
		},
	}
	svc := &Service{Store: store}
	got, err := svc.GetSummary(context.Background(), "acct", "2025-01-01", "2025-01-07")
	if err != nil {
		t.Fatal(err)
	}
	want := models.LedgerSummary{
		NetPL:        400,
		RealizedPL:   0,
		UnrealizedPL: 400,
		CashBalance:  2000,
		AccountValue: 4400,
		BuyingPower:  2000,
	}
	if got != want {
		t.Fatalf("live summary mismatch:\n got %+v\nwant %+v", got, want)
	}
}

func TestService_GetSummary_Fallback_CombinesRealizedAndUnrealized(t *testing.T) {
	acc := "pl-live"
	sym := "AAPL"
	tBuy := time.Date(2025, 1, 1, 10, 0, 0, 0, time.UTC)
	tSell := time.Date(2025, 1, 2, 10, 0, 0, 0, time.UTC)
	p := func(f float64) *float64 { return &f }
	actRows := []Row{
		{
			Key: ActivityRowKey(acc, database.ReverseTimestamp(tBuy.UnixMicro()), "b1"),
			Data: EncodedActivityCells(models.ActivityDetail{
				ActivityItem: models.ActivityItem{
					ID: "b1", Timestamp: tBuy.UTC().Format(time.RFC3339), Type: "TRADE",
					Status: "COMPLETED", Symbol: &sym, Amount: p(-1000), Fee: 0,
				},
				FilledQuantity: p(10), AvgFillPrice: p(100),
			}),
		},
		{
			Key: ActivityRowKey(acc, database.ReverseTimestamp(tSell.UnixMicro()), "s1"),
			Data: EncodedActivityCells(models.ActivityDetail{
				ActivityItem: models.ActivityItem{
					ID: "s1", Timestamp: tSell.UTC().Format(time.RFC3339), Type: "TRADE",
					Status: "COMPLETED", Symbol: &sym, Amount: p(600), Fee: 0,
				},
				FilledQuantity: p(5), AvgFillPrice: p(120),
			}),
		},
	}
	store := &fakeLedgerStore{
		account:    map[string][]byte{accountBalanceCol: database.EncodeFloat(2000)},
		activities: actRows,
		holdings: []Row{{
			Key: "acct#AAPL",
			Data: map[string][]byte{
				holdingQtyCol:   database.EncodeFloat(5),
				holdingBasisCol: database.EncodeFloat(100),
			},
		}},
		snapshots: map[string]map[string][]byte{
			"AAPL": {snapshotPriceCol: database.EncodeFloat(150)},
		},
	}
	svc := &Service{Store: store}
	got, err := svc.GetSummary(context.Background(), "any", "2025-01-01", "2025-01-07")
	if err != nil {
		t.Fatal(err)
	}
	// Realized: 5 sold @120 vs 100 basis = 100. Unreal: 5*(150-100)=250. Net: 350.
	if got.UnrealizedPL < 249.9 || got.UnrealizedPL > 250.1 {
		t.Fatalf("unrealized want ~250, got %v", got.UnrealizedPL)
	}
	if got.RealizedPL < 99.9 || got.RealizedPL > 100.1 {
		t.Fatalf("realized want ~100, got %v", got.RealizedPL)
	}
	if got.NetPL < 349.9 || got.NetPL > 350.1 {
		t.Fatalf("net want ~350, got %v", got.NetPL)
	}
}

func TestService_GetSummary_FallbackSkipsMissingSnapshot(t *testing.T) {
	// Holding for a symbol with no snapshot is skipped; we don't fabricate value.
	store := &fakeLedgerStore{
		account: map[string][]byte{accountBalanceCol: database.EncodeFloat(500)},
		holdings: []Row{
			{Key: "acct#GHOST", Data: map[string][]byte{
				holdingQtyCol:   database.EncodeFloat(7),
				holdingBasisCol: database.EncodeFloat(50),
			}},
		},
		// no snapshot for GHOST
	}
	svc := &Service{Store: store}
	got, err := svc.GetSummary(context.Background(), "acct", "2025-01-01", "2025-01-07")
	if err != nil {
		t.Fatal(err)
	}
	if got.CashBalance != 500 || got.AccountValue != 500 || got.UnrealizedPL != 0 {
		t.Fatalf("unpriced holding should be skipped, got %+v", got)
	}
}

func TestService_GetSummary_PrecomputedWinsOverLive(t *testing.T) {
	// When a precomputed summary exists, the live fallback is NOT invoked.
	store := &fakeLedgerStore{
		summary: EncodedSummaryCells(models.LedgerSummary{NetPL: 42}),
		account: map[string][]byte{accountBalanceCol: database.EncodeFloat(99999)},
	}
	svc := &Service{Store: store}
	got, err := svc.GetSummary(context.Background(), "acct", "2025-01-01", "2025-01-07")
	if err != nil {
		t.Fatal(err)
	}
	if got.NetPL != 42 || got.CashBalance != 0 {
		t.Fatalf("expected precomputed row, got %+v", got)
	}
}

func TestService_GetHistory_FilterAndSort(t *testing.T) {
	acc := "hacc"
	rows := []Row{
		{Key: "S#salt#" + acc + "#2025-01-05#2025-01-05", Data: map[string][]byte{ColAccountValue: database.EncodeFloat(50)}},
		{Key: "S#salt#" + acc + "#2025-01-01#2025-01-01", Data: map[string][]byte{ColAccountValue: database.EncodeFloat(10)}},
		{Key: "S#salt#" + acc + "#2025-01-10#2025-01-10", Data: map[string][]byte{ColAccountValue: database.EncodeFloat(100)}},
		{Key: "S#salt#" + acc + "#2025-01-01#2025-01-15", Data: map[string][]byte{ColAccountValue: database.EncodeFloat(999)}}, // Non-daily
	}
	svc := &Service{Store: &fakeLedgerStore{summaries: rows}}

	h, err := svc.GetHistory(context.Background(), acc, "2025-01-01", "2025-01-15")
	if err != nil {
		t.Fatal(err)
	}
	if len(h.History) != 3 {
		t.Fatalf("expected 3 entries, got %d", len(h.History))
	}
	if h.History[0].Date != "2025-01-01" || h.History[2].Date != "2025-01-10" {
		t.Fatalf("sort or filtering failed: %+v", h.History)
	}
}
