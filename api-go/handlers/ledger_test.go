package handlers

import (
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

// Shared user id for ledger handler tests (RequireAuth is simulated via context).
const ledgerTestUserID = "ledger-test-user"

func ledgerAuthedGET(t *testing.T, urlStr string) *http.Request {
	t.Helper()
	req := httptest.NewRequest(http.MethodGet, urlStr, nil)
	return req.WithContext(context.WithValue(req.Context(), userIDKey, ledgerTestUserID))
}

func seedLedgerAccount(t *testing.T, db *database.DB, accountID string) {
	t.Helper()
	key := database.CreateRowKey("account", accountID)
	if err := db.WriteRow(context.Background(), database.TableAccounts, key, map[string]interface{}{
		"balance": 0.0, "currency": "USD", "version": int64(0), "user_id": ledgerTestUserID,
	}); err != nil {
		t.Fatal(err)
	}
}

func seedLedgerAccountBalance(t *testing.T, db *database.DB, accountID string, balance float64) {
	t.Helper()
	key := database.CreateRowKey("account", accountID)
	if err := db.WriteRow(context.Background(), database.TableAccounts, key, map[string]interface{}{
		"balance": balance, "currency": "USD", "version": int64(0), "user_id": ledgerTestUserID,
	}); err != nil {
		t.Fatal(err)
	}
}

func newLedgerTestRouter(t *testing.T) (*chi.Mux, *database.DB) {
	t.Helper()
	db := newTestDB(t)
	svc := &ledger.Service{Store: &ledger.Repository{DB: db}}
	h := &LedgerHandler{Svc: svc, Rows: db}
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
	seedLedgerAccount(t, db, "a1")
	_ = ledger.WriteMaterializedSummary(context.Background(), db, "a1", "2025-01-01", "2025-01-07", models.LedgerSummary{
		NetPL:       42,
		CashBalance: 100,
	})

	req := ledgerAuthedGET(t, "/api/ledger/summary?account_id=a1&startDate=2025-01-01&endDate=2025-01-07")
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
	r, db := newLedgerTestRouter(t)
	seedLedgerAccount(t, db, "a1")
	req := ledgerAuthedGET(t, "/api/ledger/activity?account_id=a1&startDate=2025-01-01&endDate=2025-01-02&sort=bad")
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusBadRequest {
		t.Fatalf("expected 400, got %d", w.Code)
	}
}

func TestLedger_GetActivity_PageSizeCap(t *testing.T) {
	r, db := newLedgerTestRouter(t)
	seedLedgerAccount(t, db, "a1")
	req := ledgerAuthedGET(t, "/api/ledger/activity?account_id=a1&startDate=2025-01-01&endDate=2025-01-02&pageSize=500")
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
	seedLedgerAccount(t, db, "acc")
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

	req := ledgerAuthedGET(t, "/api/ledger/activity/act-99")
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
	r, db := newLedgerTestRouter(t)
	seedLedgerAccount(t, db, "a1")
	req := ledgerAuthedGET(t, "/api/ledger/summary?account_id=a1")
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusBadRequest {
		t.Fatalf("expected 400, got %d", w.Code)
	}
}

func TestLedger_GetSummary_EndBeforeStart(t *testing.T) {
	r, db := newLedgerTestRouter(t)
	seedLedgerAccount(t, db, "a1")
	req := ledgerAuthedGET(t, "/api/ledger/summary?account_id=a1&startDate=2025-02-01&endDate=2025-01-01")
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusBadRequest {
		t.Fatalf("expected 400, got %d", w.Code)
	}
}

func TestLedger_GetSummary_ZeroWhenNoRow(t *testing.T) {
	r, db := newLedgerTestRouter(t)
	seedLedgerAccount(t, db, "newacc")
	req := ledgerAuthedGET(t, "/api/ledger/summary?account_id=newacc&startDate=2025-01-01&endDate=2025-01-07")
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
	r, db := newLedgerTestRouter(t)
	seedLedgerAccount(t, db, "empty")
	req := ledgerAuthedGET(t, "/api/ledger/activity?account_id=empty&startDate=2025-01-01&endDate=2025-01-31")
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
	r, db := newLedgerTestRouter(t)
	seedLedgerAccount(t, db, "a1")
	req := ledgerAuthedGET(t, "/api/ledger/summary?account_id=a1&startDate=not-a-date&endDate=2025-01-02")
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusBadRequest {
		t.Fatalf("expected 400, got %d", w.Code)
	}
}

func TestLedger_GetActivity_InvalidDateFormat(t *testing.T) {
	r, db := newLedgerTestRouter(t)
	seedLedgerAccount(t, db, "a1")
	req := ledgerAuthedGET(t, "/api/ledger/activity?account_id=a1&startDate=2025-01-01&endDate=bad")
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusBadRequest {
		t.Fatalf("expected 400, got %d", w.Code)
	}
}

func TestLedger_GetActivity_DefaultSortNewestFirst(t *testing.T) {
	r, db := newLedgerTestRouter(t)
	seedLedgerAccount(t, db, "sortacc")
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
	req := ledgerAuthedGET(t, "/api/ledger/activity?account_id="+acc+"&startDate=2025-01-01&endDate=2025-01-31")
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
	seedLedgerAccount(t, db, "stfilt")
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
	req := ledgerAuthedGET(t, "/api/ledger/activity?account_id="+acc+"&startDate=2025-01-01&endDate=2025-01-31&status=PENDING")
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
	seedLedgerAccount(t, db, "pageacc")
	ctx := context.Background()
	acc := "pageacc"
	ts := time.Date(2025, 1, 3, 12, 0, 0, 0, time.UTC)
	_ = ledger.WriteActivityWithIndex(ctx, db, acc, database.ReverseTimestamp(ts.UnixMicro()), models.ActivityDetail{
		ActivityItem: models.ActivityItem{ID: "only", Timestamp: ts.UTC().Format(time.RFC3339), Type: "T", Status: "S", Fee: 0},
	})
	req := ledgerAuthedGET(t, "/api/ledger/activity?account_id="+acc+"&startDate=2025-01-01&endDate=2025-01-31&page=99&pageSize=10")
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
	seedLedgerAccount(t, db, "acc")
	ctx := context.Background()
	fakePK := "L#0000#acc#00000000000000009999#ghost"
	if err := db.WriteRowRaw(ctx, database.TableLedger, ledger.ActivityIndexRowKey("orphan"), map[string][]byte{
		ledger.ColPK: database.EncodeString(fakePK),
	}); err != nil {
		t.Fatal(err)
	}
	req := ledgerAuthedGET(t, "/api/ledger/activity/orphan")
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusNotFound {
		t.Fatalf("expected 404 when primary row missing, got %d: %s", w.Code, w.Body.String())
	}
}

func TestLedger_GetActivityByID_JSONNullOptionals(t *testing.T) {
	r, db := newLedgerTestRouter(t)
	seedLedgerAccount(t, db, "acc")
	ctx := context.Background()
	ts := time.Date(2025, 4, 1, 0, 0, 0, 0, time.UTC)
	_ = ledger.WriteActivityWithIndex(ctx, db, "acc", database.ReverseTimestamp(ts.UnixMicro()), models.ActivityDetail{
		ActivityItem: models.ActivityItem{
			ID: "nulls", Timestamp: ts.UTC().Format(time.RFC3339), Type: "FEE", Status: "POSTED", Fee: 1.0,
		},
	})
	req := ledgerAuthedGET(t, "/api/ledger/activity/nulls")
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
	seedLedgerAccount(t, db, "pageone")
	ctx := context.Background()
	acc := "pageone"
	ts := time.Date(2025, 1, 8, 12, 0, 0, 0, time.UTC)
	_ = ledger.WriteActivityWithIndex(ctx, db, acc, database.ReverseTimestamp(ts.UnixMicro()), models.ActivityDetail{
		ActivityItem: models.ActivityItem{ID: "one", Timestamp: ts.UTC().Format(time.RFC3339), Type: "T", Status: "S", Fee: 0},
	})
	req := ledgerAuthedGET(t, "/api/ledger/activity?account_id="+acc+"&startDate=2025-01-01&endDate=2025-01-31&page=0&pageSize=10")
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
	r, db := newLedgerTestRouter(t)
	seedLedgerAccount(t, db, "empty")
	req := ledgerAuthedGET(t, "/api/ledger/history?account_id=empty&startDate=2025-01-01&endDate=2025-01-31")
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
	seedLedgerAccount(t, db, "hsort")
	ctx := context.Background()
	acc := "hsort"
	// Out of order writes
	_ = ledger.WriteMaterializedSummary(ctx, db, acc, "2025-01-05", "2025-01-05", models.LedgerSummary{AccountValue: 50})
	_ = ledger.WriteMaterializedSummary(ctx, db, acc, "2025-01-01", "2025-01-01", models.LedgerSummary{AccountValue: 10})
	_ = ledger.WriteMaterializedSummary(ctx, db, acc, "2025-01-10", "2025-01-10", models.LedgerSummary{AccountValue: 100})
	// Range summary should be ignored
	_ = ledger.WriteMaterializedSummary(ctx, db, acc, "2025-01-01", "2025-01-10", models.LedgerSummary{AccountValue: 999})

	req := ledgerAuthedGET(t, "/api/ledger/history?account_id="+acc+"&startDate=2025-01-01&endDate=2025-01-15")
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
	r, db := newLedgerTestRouter(t)
	seedLedgerAccount(t, db, "defacc")
	req := ledgerAuthedGET(t, "/api/ledger/history?account_id=defacc")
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

func TestLedger_GetSummary_UnpaddedAccountIDMatchesPaddedMaterializedRow(t *testing.T) {
	r, db := newLedgerTestRouter(t)
	padded := "00001776792641062842"
	short := "1776792641062842"
	seedLedgerAccount(t, db, padded)
	_ = ledger.WriteMaterializedSummary(context.Background(), db, padded, "2026-04-17", "2026-04-24", models.LedgerSummary{
		NetPL:       99,
		CashBalance: 1000,
	})

	req := ledgerAuthedGET(t, "/api/ledger/summary?account_id="+short+"&startDate=2026-04-17T05:00:00.000Z&endDate=2026-04-24T04:59:59.999Z")
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", w.Code, w.Body.String())
	}
	var s models.LedgerSummary
	json.NewDecoder(w.Body).Decode(&s)
	if s.NetPL != 99 || s.CashBalance != 1000 {
		t.Fatalf("short account_id should resolve same row as padded, got %+v", s)
	}
}

func TestLedger_GetSummary_EmptyCellsFallsBackToLiveBalance(t *testing.T) {
	r, db := newLedgerTestRouter(t)
	acc := "phantomsum"
	seedLedgerAccountBalance(t, db, acc, 1500)
	ctx := context.Background()
	key := ledger.SummaryRowKey(acc, "2025-01-01", "2025-01-07")
	if err := db.WriteRowRaw(ctx, database.TableLedger, key, map[string][]byte{}); err != nil {
		t.Fatal(err)
	}

	req := ledgerAuthedGET(t, "/api/ledger/summary?account_id="+acc+"&startDate=2025-01-01&endDate=2025-01-07")
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", w.Code, w.Body.String())
	}
	var s models.LedgerSummary
	json.NewDecoder(w.Body).Decode(&s)
	if s.CashBalance != 1500 || s.AccountValue != 1500 {
		t.Fatalf("expected live cash fallback, got %+v", s)
	}
}

func TestLedger_GetSummary_ISOBoundsMatchCalendarDates(t *testing.T) {
	r, db := newLedgerTestRouter(t)
	acc := "isocal"
	seedLedgerAccount(t, db, acc)
	ctx := context.Background()
	_ = ledger.WriteMaterializedSummary(ctx, db, acc, "2025-03-10", "2025-03-15", models.LedgerSummary{
		CashBalance: 555,
		NetPL:       12.5,
	})

	decodeSummary := func(urlStr string) models.LedgerSummary {
		t.Helper()
		w := httptest.NewRecorder()
		r.ServeHTTP(w, ledgerAuthedGET(t, urlStr))
		if w.Code != http.StatusOK {
			t.Fatalf("expected 200, got %d: %s", w.Code, w.Body.String())
		}
		var out models.LedgerSummary
		json.NewDecoder(w.Body).Decode(&out)
		return out
	}
	sCal := decodeSummary("/api/ledger/summary?account_id=" + acc + "&startDate=2025-03-10&endDate=2025-03-15")
	sISO := decodeSummary("/api/ledger/summary?account_id=" + acc +
		"&startDate=2025-03-10T12:00:00.000Z&endDate=2025-03-15T12:00:00.000Z")
	if sCal != sISO {
		t.Fatalf("calendar vs ISO mid-day bounds: %+v vs %+v", sCal, sISO)
	}
	if sCal.CashBalance != 555 || sCal.NetPL != 12.5 {
		t.Fatalf("unexpected summary: %+v", sCal)
	}
}

// Range-only materialized summary (start != end) is used by GetSummary but excluded from GetHistory,
// which only lists daily rows — documents prod behavior when no per-day S# rows exist.
func TestLedger_GetHistory_EmptyWhenOnlyRangeSummaryExists(t *testing.T) {
	r, db := newLedgerTestRouter(t)
	acc := "rangeonly"
	seedLedgerAccount(t, db, acc)
	ctx := context.Background()
	_ = ledger.WriteMaterializedSummary(ctx, db, acc, "2025-06-01", "2025-06-30", models.LedgerSummary{
		CashBalance: 888,
		NetPL:       3,
	})

	req := ledgerAuthedGET(t, "/api/ledger/history?account_id="+acc+"&startDate=2025-06-01&endDate=2025-06-30")
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", w.Code, w.Body.String())
	}
	var h models.LedgerHistory
	json.NewDecoder(w.Body).Decode(&h)
	if len(h.History) != 0 {
		t.Fatalf("expected no daily history rows, got %+v", h.History)
	}

	w2 := httptest.NewRecorder()
	r.ServeHTTP(w2, ledgerAuthedGET(t, "/api/ledger/summary?account_id="+acc+"&startDate=2025-06-01&endDate=2025-06-30"))
	if w2.Code != http.StatusOK {
		t.Fatalf("summary: %d %s", w2.Code, w2.Body.String())
	}
	var s models.LedgerSummary
	json.NewDecoder(w2.Body).Decode(&s)
	if s.CashBalance != 888 || s.NetPL != 3 {
		t.Fatalf("summary should use range row, got %+v", s)
	}
}
