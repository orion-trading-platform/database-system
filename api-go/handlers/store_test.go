package handlers

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"

	"trading-platform-api-go/database"
)

func stubKey(table, rowKey string) string { return table + "|" + rowKey }

// stubRows is an in-memory bigtableRows for handler tests.
type stubRows struct {
	reads    map[string]map[string][]byte
	writes   int
	deletes  int
	scans    int
	scanOut  []database.PrefixScanRow
	readErr  error
	writeErr error
}

func (s *stubRows) ReadRow(_ context.Context, tableName, rowKey string) (map[string][]byte, error) {
	if s.readErr != nil {
		return nil, s.readErr
	}
	if s.reads == nil {
		return nil, nil
	}
	return s.reads[stubKey(tableName, rowKey)], nil
}

func (s *stubRows) WriteRow(_ context.Context, tableName, rowKey string, data map[string]interface{}) error {
	s.writes++
	if s.writeErr != nil {
		return s.writeErr
	}
	if s.reads == nil {
		s.reads = make(map[string]map[string][]byte)
	}
	cells := make(map[string][]byte)
	for q, v := range data {
		switch x := v.(type) {
		case string:
			cells[q] = database.EncodeString(x)
		case int64:
			cells[q] = database.EncodeInt(x)
		case int:
			cells[q] = database.EncodeInt(int64(x))
		case float64:
			cells[q] = database.EncodeFloat(x)
		default:
			cells[q] = database.EncodeString("")
		}
	}
	s.reads[stubKey(tableName, rowKey)] = cells
	return nil
}

func (s *stubRows) WriteRowRaw(_ context.Context, tableName, rowKey string, data map[string][]byte) error {
	s.writes++
	if s.writeErr != nil {
		return s.writeErr
	}
	if s.reads == nil {
		s.reads = make(map[string]map[string][]byte)
	}
	cells := make(map[string][]byte, len(data))
	for q, v := range data {
		cp := make([]byte, len(v))
		copy(cp, v)
		cells[q] = cp
	}
	s.reads[stubKey(tableName, rowKey)] = cells
	return nil
}

func (s *stubRows) DeleteRow(_ context.Context, tableName, rowKey string) error {
	s.deletes++
	if s.reads != nil {
		delete(s.reads, stubKey(tableName, rowKey))
	}
	return nil
}

func (s *stubRows) PrefixScan(_ context.Context, _, _ string, _ int) ([]database.PrefixScanRow, error) {
	s.scans++
	return s.scanOut, nil
}

func TestAccountsHandler_GetBalance_StructuralTypingFake(t *testing.T) {
	accID := "42"
	accKey := database.CreateRowKey("account", accID)
	st := &stubRows{
		reads: map[string]map[string][]byte{
			stubKey(database.TableAccounts, accKey): {
				"balance":  database.EncodeFloat(99.5),
				"currency": database.EncodeString("USD"),
				"version":  database.EncodeInt(3),
				"user_id":  database.EncodeString("1"),
			},
		},
	}
	h := &AccountsHandler{Rows: st}
	req := httptest.NewRequest(http.MethodGet, "/accounts/"+accID+"/balance", nil)
	req.SetPathValue("account_id", accID)
	req = withTestUser(req, seedTestUserID)
	w := httptest.NewRecorder()
	h.GetBalance(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("status %d", w.Code)
	}
	var got map[string]interface{}
	if err := json.Unmarshal(w.Body.Bytes(), &got); err != nil {
		t.Fatal(err)
	}
	if got["balance"].(float64) != 99.5 || got["currency"] != "USD" {
		t.Fatalf("body %+v", got)
	}
}

func TestAuthHandler_GetMe_StructuralTypingFake(t *testing.T) {
	uid := "7"
	userKey := database.CreateRowKey("user", uid)
	created := int64(1_700_000_000_000_001)
	st := &stubRows{
		reads: map[string]map[string][]byte{
			stubKey(database.TableUsers, userKey): {
				"email":      database.EncodeString("x@y.z"),
				"created_at": database.EncodeInt(created),
			},
		},
	}
	h := &AuthHandler{Rows: st, Tokens: newInMemoryTokenStore()}
	req := httptest.NewRequest(http.MethodGet, "/auth/me", nil)
	ctx := context.WithValue(req.Context(), userIDKey, uid)
	req = req.WithContext(ctx)
	w := httptest.NewRecorder()
	h.GetMe(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("status %d body %s", w.Code, w.Body.String())
	}
}
