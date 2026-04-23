package handlers

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/go-chi/chi/v5"

	"trading-platform-api-go/database"
	"trading-platform-api-go/ledger"
	"trading-platform-api-go/models"
)

func newLedgerTestRouter(t *testing.T) (*chi.Mux, *database.DB) {
	t.Helper()
	db := newTestDB(t)
	svc := &ledger.Service{Store: &ledger.Repository{DB: db}}
	h := &LedgerHandler{Svc: svc}
	r := chi.NewRouter()
	r.Route("/api/ledger", func(r chi.Router) {
		r.Get("/summary", h.GetSummary)
		r.Get("/history", h.GetHistory)
		r.Get("/activity", h.GetActivity)
		r.Get("/activity/{id}", h.GetActivityByID)
	})
	return r, db
}

func TestLedger_GetSummary_BadRequest(t *testing.T) {
	r, _ := newLedgerTestRouter(t)

	req := httptest.NewRequest(http.MethodGet, "/api/ledger/summary?startDate=2025-01-01&endDate=2025-01-02", nil)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusBadRequest {
		t.Fatalf("expected 400 without account_id, got %d", w.Code)
	}
}

func TestLedger_GetSummary_OK(t *testing.T) {
	r, db := newLedgerTestRouter(t)
	_ = ledger.WriteMaterializedSummary(context.Background(), db, "a1", "2025-01-01", "2025-01-07", models.LedgerSummary{
		NetPL:       42,
		CashBalance: 100,
	})

	req := httptest.NewRequest(http.MethodGet, "/api/ledger/summary?account_id=a1&startDate=2025-01-01&endDate=2025-01-07", nil)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", w.Code, w.Body.String())
	}
	var s models.LedgerSummary
	json.NewDecoder(w.Body).Decode(&s)
	if s.NetPL != 42 || s.CashBalance != 100 {
		t.Fatalf("unexpected body: %+v", s)
	}
}

func TestLedger_GetActivity_SortValidation(t *testing.T) {
	r, _ := newLedgerTestRouter(t)
	req := httptest.NewRequest(http.MethodGet, "/api/ledger/activity?account_id=a1&startDate=2025-01-01&endDate=2025-01-02&sort=bad", nil)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusBadRequest {
		t.Fatalf("expected 400, got %d", w.Code)
	}
}

func TestLedger_GetActivity_PageSizeCap(t *testing.T) {
	r, _ := newLedgerTestRouter(t)
	req := httptest.NewRequest(http.MethodGet, "/api/ledger/activity?account_id=a1&startDate=2025-01-01&endDate=2025-01-02&pageSize=500", nil)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusBadRequest {
		t.Fatalf("expected 400, got %d", w.Code)
	}
}

func TestLedger_GetActivityByID_NotFound(t *testing.T) {
	r, _ := newLedgerTestRouter(t)
	req := httptest.NewRequest(http.MethodGet, "/api/ledger/activity/nope", nil)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusNotFound {
		t.Fatalf("expected 404, got %d", w.Code)
	}
}

func TestLedger_GetActivityByID_OK(t *testing.T) {
	r, db := newLedgerTestRouter(t)
	ts := time.Date(2025, 3, 10, 0, 0, 0, 0, time.UTC)
	rev := database.ReverseTimestamp(ts.UnixMicro())
	_ = ledger.WriteActivityWithIndex(context.Background(), db, "acc", rev, models.ActivityDetail{
		ActivityItem: models.ActivityItem{
			ID:        "act-99",
			Timestamp: ts.UTC().Format(time.RFC3339),
			Type:      "TRADE",
			Status:    "FILLED",
			Fee:       0.5,
		},
	})

	req := httptest.NewRequest(http.MethodGet, "/api/ledger/activity/act-99", nil)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", w.Code, w.Body.String())
	}
	var d models.ActivityDetail
	json.NewDecoder(w.Body).Decode(&d)
	if d.ID != "act-99" || d.Fee != 0.5 {
		t.Fatalf("unexpected detail %+v", d)
	}
}

func TestParseDateRangeUTC_Invalid(t *testing.T) {
	_, _, _, _, msg := parseDateRangeUTC("2025-13-01", "2025-01-02")
	if msg == "" {
		t.Fatal("expected error")
	}
}

func TestLedger_GetSummary_MissingDates(t *testing.T) {
	r, _ := newLedgerTestRouter(t)
	req := httptest.NewRequest(http.MethodGet, "/api/ledger/summary?account_id=a1", nil)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusBadRequest {
		t.Fatalf("expected 400, got %d", w.Code)
	}
}

func TestLedger_GetSummary_EndBeforeStart(t *testing.T) {
	r, _ := newLedgerTestRouter(t)
	req := httptest.NewRequest(http.MethodGet, "/api/ledger/summary?account_id=a1&startDate=2025-02-01&endDate=2025-01-01", nil)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusBadRequest {
		t.Fatalf("expected 400, got %d", w.Code)
	}
}

func TestLedger_GetSummary_ZeroWhenNoRow(t *testing.T) {
	r, _ := newLedgerTestRouter(t)
	req := httptest.NewRequest(http.MethodGet, "/api/ledger/summary?account_id=newacc&startDate=2025-01-01&endDate=2025-01-07", nil)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w.Code)
	}
	var s models.LedgerSummary
	json.NewDecoder(w.Body).Decode(&s)
	if s.NetPL != 0 || s.BuyingPower != 0 {
		t.Fatalf("expected zeros, got %+v", s)
	}
}

func TestLedger_GetActivity_MissingAccountID(t *testing.T) {
	r, _ := newLedgerTestRouter(t)
	req := httptest.NewRequest(http.MethodGet, "/api/ledger/activity?startDate=2025-01-01&endDate=2025-01-02", nil)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusBadRequest {
		t.Fatalf("expected 400, got %d", w.Code)
	}
}

func TestLedger_GetActivity_OK_EmptyPage(t *testing.T) {
	r, _ := newLedgerTestRouter(t)
	req := httptest.NewRequest(http.MethodGet, "/api/ledger/activity?account_id=empty&startDate=2025-01-01&endDate=2025-01-31", nil)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w.Code)
	}
	var p models.ActivityPage
	json.NewDecoder(w.Body).Decode(&p)
	if p.TotalItems != 0 || len(p.Items) != 0 {
		t.Fatalf("expected empty page, got %+v", p)
	}
}

func TestLedger_GetSummary_InvalidDateFormat(t *testing.T) {
	r, _ := newLedgerTestRouter(t)
	req := httptest.NewRequest(http.MethodGet, "/api/ledger/summary?account_id=a1&startDate=not-a-date&endDate=2025-01-02", nil)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusBadRequest {
		t.Fatalf("expected 400, got %d", w.Code)
	}
}

func TestLedger_GetActivity_InvalidDateFormat(t *testing.T) {
	r, _ := newLedgerTestRouter(t)
	req := httptest.NewRequest(http.MethodGet, "/api/ledger/activity?account_id=a1&startDate=2025-01-01&endDate=bad", nil)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusBadRequest {
		t.Fatalf("expected 400, got %d", w.Code)
	}
}

func TestLedger_GetActivity_DefaultSortNewestFirst(t *testing.T) {
	r, db := newLedgerTestRouter(t)
	ctx := context.Background()
	acc := "sortacc"
	tsOld := time.Date(2025, 1, 1, 12, 0, 0, 0, time.UTC)
	tsNew := time.Date(2025, 1, 10, 12, 0, 0, 0, time.UTC)
	_ = ledger.WriteActivityWithIndex(ctx, db, acc, database.ReverseTimestamp(tsOld.UnixMicro()), models.ActivityDetail{
		ActivityItem: models.ActivityItem{ID: "old", Timestamp: tsOld.UTC().Format(time.RFC3339), Type: "X", Status: "S", Fee: 0},
	})
	_ = ledger.WriteActivityWithIndex(ctx, db, acc, database.ReverseTimestamp(tsNew.UnixMicro()), models.ActivityDetail{
		ActivityItem: models.ActivityItem{ID: "new", Timestamp: tsNew.UTC().Format(time.RFC3339), Type: "X", Status: "S", Fee: 0},
	})
	req := httptest.NewRequest(http.MethodGet, "/api/ledger/activity?account_id="+acc+"&startDate=2025-01-01&endDate=2025-01-31", nil)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", w.Code, w.Body.String())
	}
	var p models.ActivityPage
	json.NewDecoder(w.Body).Decode(&p)
	if len(p.Items) != 2 || p.Items[0].ID != "new" || p.Items[1].ID != "old" {
		t.Fatalf("expected newest first, got %#v", p.Items)
	}
}

func TestLedger_GetActivity_StatusFilter(t *testing.T) {
	r, db := newLedgerTestRouter(t)
	ctx := context.Background()
	acc := "stfilt"
	ts := time.Date(2025, 1, 5, 12, 0, 0, 0, time.UTC)
	rev := database.ReverseTimestamp(ts.UnixMicro())
	_ = ledger.WriteActivityWithIndex(ctx, db, acc, rev, models.ActivityDetail{
		ActivityItem: models.ActivityItem{ID: "f1", Timestamp: ts.UTC().Format(time.RFC3339), Type: "T", Status: "FILLED", Fee: 0},
	})
	_ = ledger.WriteActivityWithIndex(ctx, db, acc, rev-1, models.ActivityDetail{
		ActivityItem: models.ActivityItem{ID: "p1", Timestamp: ts.UTC().Format(time.RFC3339), Type: "T", Status: "PENDING", Fee: 0},
	})
	req := httptest.NewRequest(http.MethodGet, "/api/ledger/activity?account_id="+acc+"&startDate=2025-01-01&endDate=2025-01-31&status=PENDING", nil)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w.Code)
	}
	var p models.ActivityPage
	json.NewDecoder(w.Body).Decode(&p)
	if p.TotalItems != 1 || len(p.Items) != 1 || p.Items[0].ID != "p1" {
		t.Fatalf("expected single PENDING, got %+v", p)
	}
}

func TestLedger_GetActivity_PageBeyondLast(t *testing.T) {
	r, db := newLedgerTestRouter(t)
	ctx := context.Background()
	acc := "pageacc"
	ts := time.Date(2025, 1, 3, 12, 0, 0, 0, time.UTC)
	_ = ledger.WriteActivityWithIndex(ctx, db, acc, database.ReverseTimestamp(ts.UnixMicro()), models.ActivityDetail{
		ActivityItem: models.ActivityItem{ID: "only", Timestamp: ts.UTC().Format(time.RFC3339), Type: "T", Status: "S", Fee: 0},
	})
	req := httptest.NewRequest(http.MethodGet, "/api/ledger/activity?account_id="+acc+"&startDate=2025-01-01&endDate=2025-01-31&page=99&pageSize=10", nil)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w.Code)
	}
	var p models.ActivityPage
	json.NewDecoder(w.Body).Decode(&p)
	if p.TotalItems != 1 || len(p.Items) != 0 || p.Page != 99 {
		t.Fatalf("expected empty slice but totalItems=1, got %+v", p)
	}
}

func TestLedger_GetActivityByID_OrphanIndex(t *testing.T) {
	r, db := newLedgerTestRouter(t)
	ctx := context.Background()
	fakePK := "L#0000#acc#00000000000000009999#ghost"
	if err := db.WriteRowRaw(ctx, database.TableLedger, ledger.ActivityIndexRowKey("orphan"), map[string][]byte{
		ledger.ColPK: database.EncodeString(fakePK),
	}); err != nil {
		t.Fatal(err)
	}
	req := httptest.NewRequest(http.MethodGet, "/api/ledger/activity/orphan", nil)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusNotFound {
		t.Fatalf("expected 404 when primary row missing, got %d: %s", w.Code, w.Body.String())
	}
}

func TestLedger_GetActivityByID_JSONNullOptionals(t *testing.T) {
	r, db := newLedgerTestRouter(t)
	ctx := context.Background()
	ts := time.Date(2025, 4, 1, 0, 0, 0, 0, time.UTC)
	_ = ledger.WriteActivityWithIndex(ctx, db, "acc", database.ReverseTimestamp(ts.UnixMicro()), models.ActivityDetail{
		ActivityItem: models.ActivityItem{
			ID: "nulls", Timestamp: ts.UTC().Format(time.RFC3339), Type: "FEE", Status: "POSTED", Fee: 1.0,
		},
	})
	req := httptest.NewRequest(http.MethodGet, "/api/ledger/activity/nulls", nil)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w.Code)
	}
	body := w.Body.String()
	if !strings.Contains(body, `"symbol":null`) || !strings.Contains(body, `"orderId":null`) {
		t.Fatalf("expected nulls for absent optionals, body=%s", body)
	}
}

func TestLedger_GetActivity_InvalidPageUsesDefault(t *testing.T) {
	r, db := newLedgerTestRouter(t)
	ctx := context.Background()
	acc := "pageone"
	ts := time.Date(2025, 1, 8, 12, 0, 0, 0, time.UTC)
	_ = ledger.WriteActivityWithIndex(ctx, db, acc, database.ReverseTimestamp(ts.UnixMicro()), models.ActivityDetail{
		ActivityItem: models.ActivityItem{ID: "one", Timestamp: ts.UTC().Format(time.RFC3339), Type: "T", Status: "S", Fee: 0},
	})
	req := httptest.NewRequest(http.MethodGet, "/api/ledger/activity?account_id="+acc+"&startDate=2025-01-01&endDate=2025-01-31&page=0&pageSize=10", nil)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w.Code)
	}
	var p models.ActivityPage
	json.NewDecoder(w.Body).Decode(&p)
	if len(p.Items) != 1 || p.Items[0].ID != "one" {
		t.Fatalf("page=0 should fall back to page 1, got %+v", p.Items)
	}
}

func TestLedger_GetHistory_Empty(t *testing.T) {
	r, _ := newLedgerTestRouter(t)
	req := httptest.NewRequest(http.MethodGet, "/api/ledger/history?account_id=empty&startDate=2025-01-01&endDate=2025-01-31", nil)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w.Code)
	}
	var h models.LedgerHistory
	json.NewDecoder(w.Body).Decode(&h)
	if h.AccountID != "empty" || len(h.History) != 0 {
		t.Fatalf("expected empty history, got %+v", h)
	}
}

func TestLedger_GetHistory_Chronological(t *testing.T) {
	r, db := newLedgerTestRouter(t)
	ctx := context.Background()
	acc := "hsort"
	// Out of order writes
	_ = ledger.WriteMaterializedSummary(ctx, db, acc, "2025-01-05", "2025-01-05", models.LedgerSummary{AccountValue: 50})
	_ = ledger.WriteMaterializedSummary(ctx, db, acc, "2025-01-01", "2025-01-01", models.LedgerSummary{AccountValue: 10})
	_ = ledger.WriteMaterializedSummary(ctx, db, acc, "2025-01-10", "2025-01-10", models.LedgerSummary{AccountValue: 100})
	// Range summary should be ignored
	_ = ledger.WriteMaterializedSummary(ctx, db, acc, "2025-01-01", "2025-01-10", models.LedgerSummary{AccountValue: 999})

	req := httptest.NewRequest(http.MethodGet, "/api/ledger/history?account_id="+acc+"&startDate=2025-01-01&endDate=2025-01-15", nil)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", w.Code, w.Body.String())
	}
	var h models.LedgerHistory
	json.NewDecoder(w.Body).Decode(&h)
	if len(h.History) != 3 {
		t.Fatalf("expected 3 entries, got %d", len(h.History))
	}
	if h.History[0].Date != "2025-01-01" || h.History[2].Date != "2025-01-10" {
		t.Fatalf("wrong sort or contents: %+v", h.History)
	}
}

func TestLedger_GetHistory_Default30Days(t *testing.T) {
	r, _ := newLedgerTestRouter(t)
	req := httptest.NewRequest(http.MethodGet, "/api/ledger/history?account_id=defacc", nil)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w.Code)
	}
	var h models.LedgerHistory
	json.NewDecoder(w.Body).Decode(&h)
	if h.AccountID != "defacc" {
		t.Fatalf("expected defacc, got %s", h.AccountID)
	}
}

func TestLedger_CreateActivity(t *testing.T) {
	db := newTestDB(t)
	h := &LedgerHandler{Rows: db}

	body := `{"account_id":"acc001","activity_id":"act-001","type":"TRADE","status":"FILLED","symbol":"AAPL","quantity":10,"price":150.25,"order_id":"ord-9","transfer_id":"tr-1","order_type":"MARKET"}`
	req := httptest.NewRequest(http.MethodPost, "/api/ledger/activity", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.CreateActivity(w, req)

	if w.Code != http.StatusCreated {
		t.Fatalf("expected 201, got %d: %s", w.Code, w.Body.String())
	}

	var got models.ActivityCreateRead
	if err := json.NewDecoder(w.Body).Decode(&got); err != nil {
		t.Fatal(err)
	}
	if got.ActivityID != "act-001" || got.Status != "FILLED" || got.Symbol == nil || *got.Symbol != "AAPL" {
		t.Fatalf("unexpected body: %+v", got)
	}

	idx, err := db.ReadRow(context.Background(), database.TableLedger, ledger.ActivityIndexRowKey("act-001"))
	if err != nil || idx == nil {
		t.Fatalf("index row missing: err=%v data=%v", err, idx)
	}
}

func TestLedger_CreateActivity_MissingRequired(t *testing.T) {
	db := newTestDB(t)
	h := &LedgerHandler{Rows: db}

	body := `{"account_id":"acc001","type":"TRADE","status":"FILLED"}`
	req := httptest.NewRequest(http.MethodPost, "/api/ledger/activity", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.CreateActivity(w, req)

	if w.Code != http.StatusUnprocessableEntity {
		t.Fatalf("expected 422, got %d: %s", w.Code, w.Body.String())
	}
}
