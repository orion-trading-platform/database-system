package database

import (
	"context"
	"math"
	"testing"
)

func newTestDB(t *testing.T) *DB {
	t.Helper()
	db, err := New(context.Background(), "", "", true)
	if err != nil {
		t.Fatalf("Failed to create test DB: %v", err)
	}
	return db
}

// ---------------------------------------------------------------------------
// Encoding / Decoding
// ---------------------------------------------------------------------------

func TestEncodeDecodeFloat(t *testing.T) {
	cases := []float64{0.0, 1.5, -99.99, math.MaxFloat64, math.SmallestNonzeroFloat64}
	for _, v := range cases {
		got := DecodeFloat(EncodeFloat(v))
		if got != v {
			t.Errorf("EncodeFloat/DecodeFloat(%v) = %v", v, got)
		}
	}
}

func TestDecodeFloat_Short(t *testing.T) {
	if DecodeFloat([]byte{1, 2, 3}) != 0.0 {
		t.Error("DecodeFloat should return 0.0 for short data")
	}
}

func TestEncodeDecodeInt(t *testing.T) {
	cases := []int64{0, 1, -1, 9999999999, MaxTimestamp}
	for _, v := range cases {
		got := DecodeInt(EncodeInt(v))
		if got != v {
			t.Errorf("EncodeInt/DecodeInt(%d) = %d", v, got)
		}
	}
}

func TestDecodeInt_Short(t *testing.T) {
	if DecodeInt([]byte{1}) != 0 {
		t.Error("DecodeInt should return 0 for short data")
	}
}

func TestEncodeDecodeString(t *testing.T) {
	cases := []string{"", "hello", "test@email.com", "日本語"}
	for _, v := range cases {
		got := DecodeString(EncodeString(v))
		if got != v {
			t.Errorf("EncodeString/DecodeString(%q) = %q", v, got)
		}
	}
}

// ---------------------------------------------------------------------------
// Row Key Helpers
// ---------------------------------------------------------------------------

func TestCreateRowKey_StringParts(t *testing.T) {
	key := CreateRowKey("user", "email")
	if key != "user#email" {
		t.Errorf("expected user#email, got %s", key)
	}
}

func TestCreateRowKey_IntParts(t *testing.T) {
	key := CreateRowKey("user", int64(42))
	expected := "user#00000000000000000042"
	if key != expected {
		t.Errorf("expected %s, got %s", expected, key)
	}
}

func TestCreateRowKey_MixedParts(t *testing.T) {
	key := CreateRowKey("AAPL", "PENDING", int64(100))
	expected := "AAPL#PENDING#00000000000000000100"
	if key != expected {
		t.Errorf("expected %s, got %s", expected, key)
	}
}

func TestParseRowKey(t *testing.T) {
	parts := ParseRowKey("user#00000000000000000042")
	if len(parts) != 2 || parts[0] != "user" || parts[1] != "00000000000000000042" {
		t.Errorf("unexpected parts: %v", parts)
	}
}

func TestReverseTimestamp(t *testing.T) {
	ts := int64(1000000)
	rev := ReverseTimestamp(ts)
	if rev != MaxTimestamp-ts {
		t.Errorf("ReverseTimestamp(%d) = %d, expected %d", ts, rev, MaxTimestamp-ts)
	}

	// Double reverse should give back the original
	original := ReverseTimestamp(rev)
	if original != ts {
		t.Errorf("double ReverseTimestamp gave %d, expected %d", original, ts)
	}
}

func TestReverseTimestamp_NoArg(t *testing.T) {
	rev := ReverseTimestamp()
	if rev <= 0 || rev >= MaxTimestamp {
		t.Errorf("ReverseTimestamp() should be between 0 and MaxTimestamp, got %d", rev)
	}
}

// ---------------------------------------------------------------------------
// CRUD operations in local mode.
// ---------------------------------------------------------------------------

func TestWriteRowRaw(t *testing.T) {
	db := newTestDB(t)
	ctx := context.Background()

	err := db.WriteRowRaw(ctx, "RawTable", "rk1", map[string][]byte{
		"n": EncodeFloat(3.14),
		"s": EncodeString("hi"),
	})
	if err != nil {
		t.Fatalf("WriteRowRaw: %v", err)
	}
	data, err := db.ReadRow(ctx, "RawTable", "rk1")
	if err != nil || data == nil {
		t.Fatalf("ReadRow: %v", err)
	}
	if DecodeFloat(data["n"]) != 3.14 || DecodeString(data["s"]) != "hi" {
		t.Fatalf("unexpected data: %v", data)
	}
}

func TestWriteAndReadRow(t *testing.T) {
	db := newTestDB(t)
	ctx := context.Background()

	err := db.WriteRow(ctx, "TestTable", "row1", map[string]interface{}{
		"name":  "Alice",
		"score": 99.5,
		"level": int64(10),
	})
	if err != nil {
		t.Fatalf("WriteRow failed: %v", err)
	}

	data, err := db.ReadRow(ctx, "TestTable", "row1")
	if err != nil {
		t.Fatalf("ReadRow failed: %v", err)
	}
	if data == nil {
		t.Fatal("ReadRow returned nil for existing row")
	}

	if DecodeString(data["name"]) != "Alice" {
		t.Errorf("name = %q, want Alice", DecodeString(data["name"]))
	}
	if DecodeFloat(data["score"]) != 99.5 {
		t.Errorf("score = %v, want 99.5", DecodeFloat(data["score"]))
	}
	if DecodeInt(data["level"]) != 10 {
		t.Errorf("level = %d, want 10", DecodeInt(data["level"]))
	}
}

func TestReadRow_NotFound(t *testing.T) {
	db := newTestDB(t)
	ctx := context.Background()

	data, err := db.ReadRow(ctx, "TestTable", "nonexistent")
	if err != nil {
		t.Fatalf("ReadRow failed: %v", err)
	}
	if data != nil {
		t.Errorf("expected nil for nonexistent row, got %v", data)
	}
}

func TestWriteRow_Overwrite(t *testing.T) {
	db := newTestDB(t)
	ctx := context.Background()

	db.WriteRow(ctx, "TestTable", "row1", map[string]interface{}{"val": "first"})
	db.WriteRow(ctx, "TestTable", "row1", map[string]interface{}{"val": "second"})

	data, _ := db.ReadRow(ctx, "TestTable", "row1")
	if DecodeString(data["val"]) != "second" {
		t.Errorf("expected overwritten value 'second', got %q", DecodeString(data["val"]))
	}
}

func TestDeleteRow(t *testing.T) {
	db := newTestDB(t)
	ctx := context.Background()

	db.WriteRow(ctx, "TestTable", "row1", map[string]interface{}{"val": "hello"})

	err := db.DeleteRow(ctx, "TestTable", "row1")
	if err != nil {
		t.Fatalf("DeleteRow failed: %v", err)
	}

	data, _ := db.ReadRow(ctx, "TestTable", "row1")
	if data != nil {
		t.Error("expected nil after delete")
	}
}

func TestDeleteRow_NonExistent(t *testing.T) {
	db := newTestDB(t)
	ctx := context.Background()

	// Should not error
	err := db.DeleteRow(ctx, "TestTable", "nonexistent")
	if err != nil {
		t.Errorf("DeleteRow on nonexistent row should not error: %v", err)
	}
}

// ---------------------------------------------------------------------------
// Prefix Scan
// ---------------------------------------------------------------------------

func TestPrefixScan(t *testing.T) {
	db := newTestDB(t)
	ctx := context.Background()

	db.WriteRow(ctx, "TestTable", "user#001", map[string]interface{}{"name": "Alice"})
	db.WriteRow(ctx, "TestTable", "user#002", map[string]interface{}{"name": "Bob"})
	db.WriteRow(ctx, "TestTable", "user#003", map[string]interface{}{"name": "Charlie"})
	db.WriteRow(ctx, "TestTable", "order#001", map[string]interface{}{"item": "Widget"})

	rows, err := db.PrefixScan(ctx, "TestTable", "user#", 100)
	if err != nil {
		t.Fatalf("PrefixScan failed: %v", err)
	}
	if len(rows) != 3 {
		t.Errorf("expected 3 user rows, got %d", len(rows))
	}

	// Should be sorted
	if rows[0].RowKey != "user#001" || rows[1].RowKey != "user#002" || rows[2].RowKey != "user#003" {
		t.Errorf("rows not in sorted order: %v, %v, %v", rows[0].RowKey, rows[1].RowKey, rows[2].RowKey)
	}
}

func TestPrefixScan_WithLimit(t *testing.T) {
	db := newTestDB(t)
	ctx := context.Background()

	for i := 0; i < 10; i++ {
		db.WriteRow(ctx, "TestTable", CreateRowKey("item", int64(i)), map[string]interface{}{"v": "x"})
	}

	rows, _ := db.PrefixScan(ctx, "TestTable", "item#", 3)
	if len(rows) != 3 {
		t.Errorf("expected 3 rows with limit, got %d", len(rows))
	}
}

func TestPrefixScan_Empty(t *testing.T) {
	db := newTestDB(t)
	ctx := context.Background()

	rows, err := db.PrefixScan(ctx, "TestTable", "nothing#", 100)
	if err != nil {
		t.Fatalf("PrefixScan failed: %v", err)
	}
	if len(rows) != 0 {
		t.Errorf("expected 0 rows, got %d", len(rows))
	}
}

func TestPrefixScan_ReturnsPrefixScanRow(t *testing.T) {
	db := newTestDB(t)
	ctx := context.Background()
	db.WriteRow(ctx, "T", "p#1", map[string]interface{}{"x": "a"})
	rows, err := db.PrefixScan(ctx, "T", "p#", 10)
	if err != nil {
		t.Fatal(err)
	}
	if len(rows) != 1 || rows[0].RowKey != "p#1" {
		t.Fatalf("got %+v", rows)
	}
}

// ---------------------------------------------------------------------------
// Table Isolation
// ---------------------------------------------------------------------------

func TestTableIsolation(t *testing.T) {
	db := newTestDB(t)
	ctx := context.Background()

	db.WriteRow(ctx, "Table1", "key1", map[string]interface{}{"v": "table1"})
	db.WriteRow(ctx, "Table2", "key1", map[string]interface{}{"v": "table2"})

	data1, _ := db.ReadRow(ctx, "Table1", "key1")
	data2, _ := db.ReadRow(ctx, "Table2", "key1")

	if DecodeString(data1["v"]) != "table1" {
		t.Error("table isolation broken for Table1")
	}
	if DecodeString(data2["v"]) != "table2" {
		t.Error("table isolation broken for Table2")
	}
}

func TestClose_LocalMode(t *testing.T) {
	db := newTestDB(t)
	if err := db.Close(); err != nil {
		t.Errorf("Close() should not error in local mode: %v", err)
	}
}
