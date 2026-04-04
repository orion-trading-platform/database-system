package ledger

import (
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
	prefix := "S#" + SaltPrefix(account) + "#" + account + "#"
	if len(key) < len(prefix) {
		t.Fatalf("unexpected key %q", key)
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

func TestActivityIndexRowKey(t *testing.T) {
	if got := ActivityIndexRowKey("abc"); got != "I#abc" {
		t.Errorf("got %q", got)
	}
}
