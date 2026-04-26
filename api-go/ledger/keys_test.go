package ledger

import (
	"strings"
	"testing"

	"trading-platform-api-go/database"
)

func TestSaltPrefix_Deterministic(t *testing.T) {
	a := SaltPrefix("acc-1")
	b := SaltPrefix("acc-1")
	if a != b || len(a) != 4 {
		t.Fatalf("SaltPrefix(acc-1) = %q, want 4 hex chars stable", a)
	}
	if SaltPrefix("acc-2") == a {
		t.Fatal("different accounts should usually get different salts")
	}
}

func TestSummaryRowKey_Format(t *testing.T) {
	account := "user-42"
	start := "2025-01-01"
	end := "2025-01-31"
	key := SummaryRowKey(account, start, end)
	wantPrefix := database.CreateRowKey("S", SaltPrefix(account), account) + "#"
	if !strings.HasPrefix(key, wantPrefix) {
		t.Fatalf("key %q should have prefix %q", key, wantPrefix)
	}
}

func TestSaltPrefix_NormalizesNumericAccountIDs(t *testing.T) {
	short := "1776792641062842"
	padded := "00001776792641062842"
	if SaltPrefix(short) != SaltPrefix(padded) {
		t.Fatalf("salt should match after normalization: %q vs %q", SaltPrefix(short), SaltPrefix(padded))
	}
}

func TestSummaryRowKey_UnpaddedNumericMatchesPadded(t *testing.T) {
	start, end := "2026-04-17", "2026-04-24"
	k1 := SummaryRowKey("1776792641062842", start, end)
	k2 := SummaryRowKey("00001776792641062842", start, end)
	if k1 != k2 {
		t.Fatalf("keys differ:\n%s\n%s", k1, k2)
	}
}

func TestActivityRowKey_RoundTrip(t *testing.T) {
	account := "acc-x"
	rev := database.ReverseTimestamp(1700000000000000)
	id := "550e8400-e29b-41d4-a716-446655440000"
	key := ActivityRowKey(account, rev, id)
	acct, r2, aid, ok := ParseActivityRowKey(key)
	if !ok || acct != account || r2 != rev || aid != id {
		t.Fatalf("ParseActivityRowKey(%q) = %q %d %q ok=%v", key, acct, r2, aid, ok)
	}
}

func TestActivityRowKey_NumericAccountUsesPaddedSegment(t *testing.T) {
	short := "1776792641062842"
	rev := database.ReverseTimestamp(1700000000000000)
	id := "tx-1"
	key := ActivityRowKey(short, rev, id)
	acct, r2, aid, ok := ParseActivityRowKey(key)
	if !ok {
		t.Fatal("parse failed")
	}
	want := database.NormalizeNumericAccountID(short)
	if acct != want || r2 != rev || aid != id {
		t.Fatalf("ParseActivityRowKey(%q) = %q %d %q want acct %q", key, acct, r2, aid, want)
	}
}

func TestActivityIndexRowKey(t *testing.T) {
	if got := ActivityIndexRowKey("abc"); got != "I#abc" {
		t.Errorf("got %q", got)
	}
}
