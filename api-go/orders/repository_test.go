package orders

import (
	"context"
	"testing"

	"trading-platform-api-go/database"
	"trading-platform-api-go/orderdomain"
)

func TestBigtableRepository_ListActiveByTicker_MergesPrefixes(t *testing.T) {
	ctx := context.Background()
	db := newTestDB(t)
	repo := NewRepository(db)

	ts1 := int64(1_700_000_000_000_001)
	ts2 := int64(1_700_000_000_000_002)
	ts3 := int64(1_700_000_000_000_003)

	k1 := database.CreateRowKey("AB", orderdomain.StatusPending, ts1)
	k2 := database.CreateRowKey("AB", orderdomain.StatusPartiallyFilled, ts2)
	k3 := database.CreateRowKey("AB", orderdomain.StatusPending, ts3)
	payload := orderdomain.RowWritePayload(orderdomain.OrderCells{
		UserID: "1", AccountID: "a", Side: orderdomain.SideBuy,
		OrderType: orderdomain.TypeLimit, Qty: 10, LimitPrice: 1, FilledQty: 0,
	})
	for _, k := range []string{k1, k2, k3} {
		if err := db.WriteRow(ctx, database.TableOrders, k, payload); err != nil {
			t.Fatal(err)
		}
	}

	rows, err := repo.ListActive(ctx, "AB", 10)
	if err != nil {
		t.Fatal(err)
	}
	if len(rows) != 3 {
		t.Fatalf("want 3 active rows, got %d", len(rows))
	}
	want := []string{k2, k1, k3}
	for i := range rows {
		if rows[i].RowKey != want[i] {
			t.Fatalf("row %d: got %s want %s", i, rows[i].RowKey, want[i])
		}
	}
}

func TestBigtableRepository_ResolvePendingOrPartial(t *testing.T) {
	ctx := context.Background()
	db := newTestDB(t)
	repo := NewRepository(db)
	ts := int64(1_800_000_000_000_001)
	key := database.CreateRowKey("Z", orderdomain.StatusPartiallyFilled, ts)
	pl := orderdomain.RowWritePayload(orderdomain.OrderCells{
		UserID: "u", AccountID: "a", Side: orderdomain.SideSell,
		OrderType: orderdomain.TypeMarket, Qty: 5, LimitPrice: 0, FilledQty: 2,
	})
	if err := db.WriteRow(ctx, database.TableOrders, key, pl); err != nil {
		t.Fatal(err)
	}
	gotKey, data, err := repo.ResolvePendingOrPartial(ctx, "Z", ts)
	if err != nil {
		t.Fatal(err)
	}
	if gotKey != key || data == nil {
		t.Fatalf("resolve: key=%q dataNil=%v", gotKey, data == nil)
	}
}

func TestReadModel_RoundTrip(t *testing.T) {
	ctx := context.Background()
	db := newTestDB(t)
	ts := int64(1_900_000_000_000_007)
	key := database.CreateRowKey("QQ", orderdomain.StatusPending, ts)
	payload := orderdomain.RowWritePayload(orderdomain.OrderCells{
		UserID: "10", AccountID: "acc", Side: orderdomain.SideBuy,
		OrderType: orderdomain.TypeLimit, Qty: 100, LimitPrice: 42.5, FilledQty: 0,
	})
	if err := db.WriteRow(ctx, database.TableOrders, key, payload); err != nil {
		t.Fatal(err)
	}
	data, err := db.ReadRow(ctx, database.TableOrders, key)
	if err != nil || data == nil {
		t.Fatal(err)
	}
	m := ReadModel(key, data)
	if m.Ticker != "QQ" || m.Status != orderdomain.StatusPending || m.Timestamp != ts {
		t.Fatalf("meta: %+v", m)
	}
	if m.AccountID != "acc" || m.Quantity != 100 || m.LimitPrice != 42.5 {
		t.Fatalf("cells: %+v", m)
	}
}

func TestBigtableRepository_ReplaceRow(t *testing.T) {
	ctx := context.Background()
	db := newTestDB(t)
	repo := NewRepository(db)
	ts := int64(2_000_000_000_000_001)
	oldKey := database.CreateRowKey("X", orderdomain.StatusPending, ts)
	payload := orderdomain.RowWritePayload(orderdomain.OrderCells{
		UserID: "1", AccountID: "a", Side: orderdomain.SideBuy,
		OrderType: orderdomain.TypeLimit, Qty: 10, LimitPrice: 5, FilledQty: 0,
	})
	if err := db.WriteRow(ctx, database.TableOrders, oldKey, payload); err != nil {
		t.Fatal(err)
	}
	newKey := database.CreateRowKey("X", orderdomain.StatusFilled, ts)
	newPayload := orderdomain.RowWritePayload(orderdomain.OrderCells{
		UserID: "1", AccountID: "a", Side: orderdomain.SideBuy,
		OrderType: orderdomain.TypeLimit, Qty: 10, LimitPrice: 5, FilledQty: 10,
	})
	if err := repo.ReplaceRow(ctx, oldKey, newKey, newPayload); err != nil {
		t.Fatal(err)
	}
	oldData, _ := db.ReadRow(ctx, database.TableOrders, oldKey)
	if oldData != nil {
		t.Fatal("expected old row gone")
	}
	data, err := db.ReadRow(ctx, database.TableOrders, newKey)
	if err != nil || data == nil {
		t.Fatal(err)
	}
	if got := ReadModel(newKey, data).Status; got != orderdomain.StatusFilled {
		t.Fatalf("status = %q", got)
	}
}

func newTestDB(t *testing.T) *database.DB {
	t.Helper()
	db, err := database.New(context.Background(), "", "", true)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Close() })
	return db
}
