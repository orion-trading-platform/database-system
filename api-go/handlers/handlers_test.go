package handlers

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/go-chi/chi/v5"

	"trading-platform-api-go/database"
	"trading-platform-api-go/ledger"
	"trading-platform-api-go/models"
	"trading-platform-api-go/orders"
)

// newTestDB creates a local in-memory DB for handler tests.
func newTestDB(t *testing.T) *database.DB {
	t.Helper()
	db, err := database.New(context.Background(), "", "", true)
	if err != nil {
		t.Fatalf("Failed to create test DB: %v", err)
	}
	return db
}

// Health/root: call handlers directly (not only main router).

func newTestAuthHandler(db *database.DB) *AuthHandler {
	return &AuthHandler{
		Rows:          db,
		Tokens:        newInMemoryTokenStore(),
		AccessSecret:  []byte("test-access-secret"),
		RefreshSecret: []byte("test-refresh-secret"),
		AccessExpiry:  15 * 60 * 1e9, // 15 min as Duration
		RefreshExpiry: 30 * 24 * 60 * 60 * 1e9,
		ResetExpiry:   30 * 60 * 1e9,
	}
}

func TestRegister(t *testing.T) {
	db := newTestDB(t)
	h := newTestAuthHandler(db)

	body := `{"email":"test@example.com","password":"securepass123"}`
	req := httptest.NewRequest(http.MethodPost, "/auth/register", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()

	h.Register(w, req)

	if w.Code != http.StatusCreated {
		t.Fatalf("expected 201, got %d: %s", w.Code, w.Body.String())
	}

	var user models.UserRead
	json.NewDecoder(w.Body).Decode(&user)
	if user.Email != "test@example.com" {
		t.Errorf("email = %q, want test@example.com", user.Email)
	}
	if user.UserID == "" {
		t.Error("user_id should not be empty")
	}
}

func TestRegister_DuplicateEmail(t *testing.T) {
	db := newTestDB(t)
	h := newTestAuthHandler(db)

	body := `{"email":"dup@example.com","password":"securepass123"}`

	// First create
	req := httptest.NewRequest(http.MethodPost, "/auth/register", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.Register(w, req)
	if w.Code != http.StatusCreated {
		t.Fatalf("first create failed: %d", w.Code)
	}

	// Duplicate
	req = httptest.NewRequest(http.MethodPost, "/auth/register", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w = httptest.NewRecorder()
	h.Register(w, req)
	if w.Code != http.StatusConflict {
		t.Errorf("expected 409 for duplicate, got %d", w.Code)
	}
}

func TestGetMe(t *testing.T) {
	db := newTestDB(t)
	h := newTestAuthHandler(db)

	// Register first
	body := `{"email":"me@example.com","password":"securepass123"}`
	req := httptest.NewRequest(http.MethodPost, "/auth/register", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.Register(w, req)

	var created models.UserRead
	json.NewDecoder(w.Body).Decode(&created)

	// Call GetMe with user ID in context (simulates RequireAuth)
	req = httptest.NewRequest(http.MethodGet, "/auth/me", nil)
	ctx := context.WithValue(req.Context(), userIDKey, created.UserID)
	req = req.WithContext(ctx)
	w = httptest.NewRecorder()
	h.GetMe(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", w.Code, w.Body.String())
	}

	var user models.UserRead
	json.NewDecoder(w.Body).Decode(&user)
	if user.Email != "me@example.com" {
		t.Errorf("email = %q, want me@example.com", user.Email)
	}
}

func TestGetMe_NotFound(t *testing.T) {
	db := newTestDB(t)
	h := newTestAuthHandler(db)

	req := httptest.NewRequest(http.MethodGet, "/auth/me", nil)
	ctx := context.WithValue(req.Context(), userIDKey, "999999")
	req = req.WithContext(ctx)
	w := httptest.NewRecorder()
	h.GetMe(w, req)

	if w.Code != http.StatusNotFound {
		t.Errorf("expected 404, got %d", w.Code)
	}
}

// seedTestUserID is the owner written by seedAccount; use withTestUser(..., seedTestUserID) on authed reads.
const seedTestUserID = "1"

func withTestUser(req *http.Request, userID string) *http.Request {
	return req.WithContext(context.WithValue(req.Context(), userIDKey, userID))
}

func seedAccount(t *testing.T, db *database.DB, accountID string, balance float64, version int64) {
	t.Helper()
	key := database.CreateRowKey("account", accountID)
	db.WriteRow(context.Background(), database.TableAccounts, key, map[string]interface{}{
		"balance":  balance,
		"currency": "USD",
		"version":  version,
		"user_id":  seedTestUserID,
	})
}

func TestGetBalance(t *testing.T) {
	db := newTestDB(t)
	h := &AccountsHandler{Rows: db}
	seedAccount(t, db, "1001", 5000.0, 1)

	req := httptest.NewRequest(http.MethodGet, "/accounts/1001/balance", nil)
	req.SetPathValue("account_id", "1001")
	req = withTestUser(req, seedTestUserID)
	w := httptest.NewRecorder()
	h.GetBalance(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", w.Code, w.Body.String())
	}

	var bal models.BalanceRead
	json.NewDecoder(w.Body).Decode(&bal)
	if bal.Balance != 5000.0 {
		t.Errorf("balance = %v, want 5000", bal.Balance)
	}
	if bal.Currency != "USD" {
		t.Errorf("currency = %q, want USD", bal.Currency)
	}
}

func TestGetBalance_NotFound(t *testing.T) {
	db := newTestDB(t)
	h := &AccountsHandler{Rows: db}

	req := httptest.NewRequest(http.MethodGet, "/accounts/9999/balance", nil)
	req.SetPathValue("account_id", "9999")
	w := httptest.NewRecorder()
	h.GetBalance(w, req)

	if w.Code != http.StatusNotFound {
		t.Errorf("expected 404, got %d", w.Code)
	}
}

func TestUpdateBalance(t *testing.T) {
	db := newTestDB(t)
	h := &AccountsHandler{Rows: db}
	seedAccount(t, db, "2001", 1000.0, 1)

	body := `{"amount":500.0,"version":1}`
	req := httptest.NewRequest(http.MethodPatch, "/accounts/2001/balance", bytes.NewBufferString(body))
	req.SetPathValue("account_id", "2001")
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.UpdateBalance(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", w.Code, w.Body.String())
	}

	var bal models.BalanceRead
	json.NewDecoder(w.Body).Decode(&bal)
	if bal.Balance != 1500.0 {
		t.Errorf("balance = %v, want 1500", bal.Balance)
	}
	if bal.Version != 2 {
		t.Errorf("version = %d, want 2", bal.Version)
	}
}

func TestUpdateBalance_VersionConflict(t *testing.T) {
	db := newTestDB(t)
	h := &AccountsHandler{Rows: db}
	seedAccount(t, db, "3001", 1000.0, 5)

	body := `{"amount":100.0,"version":3}`
	req := httptest.NewRequest(http.MethodPatch, "/accounts/3001/balance", bytes.NewBufferString(body))
	req.SetPathValue("account_id", "3001")
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.UpdateBalance(w, req)

	if w.Code != http.StatusConflict {
		t.Errorf("expected 409 for version conflict, got %d", w.Code)
	}
}

func TestUpdateBalance_InsufficientFunds(t *testing.T) {
	db := newTestDB(t)
	h := &AccountsHandler{Rows: db}
	seedAccount(t, db, "4001", 100.0, 1)

	body := `{"amount":-500.0,"version":1}`
	req := httptest.NewRequest(http.MethodPatch, "/accounts/4001/balance", bytes.NewBufferString(body))
	req.SetPathValue("account_id", "4001")
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.UpdateBalance(w, req)

	if w.Code != http.StatusBadRequest {
		t.Errorf("expected 400 for insufficient funds, got %d", w.Code)
	}
}

func TestDeposit(t *testing.T) {
	db := newTestDB(t)
	h := &AccountsHandler{Rows: db}
	seedAccount(t, db, "acc_dep1", 1000.0, 1)

	body := `{"amount":250.0}`
	req := httptest.NewRequest(http.MethodPost, "/accounts/acc_dep1/deposit", bytes.NewBufferString(body))
	req.SetPathValue("account_id", "acc_dep1")
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.Deposit(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", w.Code, w.Body.String())
	}

	var bal models.BalanceRead
	json.NewDecoder(w.Body).Decode(&bal)
	if bal.Balance != 1250.0 {
		t.Errorf("balance = %v, want 1250", bal.Balance)
	}
	if bal.Version != 2 {
		t.Errorf("version = %d, want 2", bal.Version)
	}
	if bal.Currency != "USD" {
		t.Errorf("currency = %q, want USD", bal.Currency)
	}
}

func TestDeposit_NotFound(t *testing.T) {
	db := newTestDB(t)
	h := &AccountsHandler{Rows: db}

	body := `{"amount":100.0}`
	req := httptest.NewRequest(http.MethodPost, "/accounts/no_such/deposit", bytes.NewBufferString(body))
	req.SetPathValue("account_id", "no_such")
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.Deposit(w, req)

	if w.Code != http.StatusNotFound {
		t.Errorf("expected 404, got %d", w.Code)
	}
}

func TestDeposit_ZeroAmount(t *testing.T) {
	db := newTestDB(t)
	h := &AccountsHandler{Rows: db}
	seedAccount(t, db, "acc_dep2", 1000.0, 1)

	body := `{"amount":0}`
	req := httptest.NewRequest(http.MethodPost, "/accounts/acc_dep2/deposit", bytes.NewBufferString(body))
	req.SetPathValue("account_id", "acc_dep2")
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.Deposit(w, req)

	if w.Code != http.StatusUnprocessableEntity {
		t.Errorf("expected 422, got %d", w.Code)
	}
}

func TestDeposit_NegativeAmount(t *testing.T) {
	db := newTestDB(t)
	h := &AccountsHandler{Rows: db}
	seedAccount(t, db, "acc_dep3", 1000.0, 1)

	body := `{"amount":-50.0}`
	req := httptest.NewRequest(http.MethodPost, "/accounts/acc_dep3/deposit", bytes.NewBufferString(body))
	req.SetPathValue("account_id", "acc_dep3")
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.Deposit(w, req)

	if w.Code != http.StatusUnprocessableEntity {
		t.Errorf("expected 422, got %d", w.Code)
	}
}

func TestDeposit_MultipleDeposits(t *testing.T) {
	db := newTestDB(t)
	h := &AccountsHandler{Rows: db}
	seedAccount(t, db, "acc_dep4", 1000.0, 1)

	for i := range 3 {
		body := `{"amount":100.0}`
		req := httptest.NewRequest(http.MethodPost, "/accounts/acc_dep4/deposit", bytes.NewBufferString(body))
		req.SetPathValue("account_id", "acc_dep4")
		req.Header.Set("Content-Type", "application/json")
		w := httptest.NewRecorder()
		h.Deposit(w, req)
		if w.Code != http.StatusOK {
			t.Fatalf("deposit %d: expected 200, got %d: %s", i+1, w.Code, w.Body.String())
		}
	}

	req := httptest.NewRequest(http.MethodGet, "/accounts/acc_dep4/balance", nil)
	req.SetPathValue("account_id", "acc_dep4")
	req = withTestUser(req, seedTestUserID)
	w := httptest.NewRecorder()
	h.GetBalance(w, req)

	var bal models.BalanceRead
	json.NewDecoder(w.Body).Decode(&bal)
	if bal.Balance != 1300.0 {
		t.Errorf("balance = %v, want 1300", bal.Balance)
	}
	if bal.Version != 4 {
		t.Errorf("version = %d, want 4", bal.Version)
	}
}

func TestDeposit_RecordsInLedger(t *testing.T) {
	db := newTestDB(t)
	h := &AccountsHandler{Rows: db}
	txH := &TransactionsHandler{Rows: db}
	seedAccount(t, db, "acc_dep5", 500.0, 1)

	body := `{"amount":300.0}`
	req := httptest.NewRequest(http.MethodPost, "/accounts/acc_dep5/deposit", bytes.NewBufferString(body))
	req.SetPathValue("account_id", "acc_dep5")
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.Deposit(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("deposit failed: %d %s", w.Code, w.Body.String())
	}

	req = httptest.NewRequest(http.MethodGet, "/transactions?account_id=acc_dep5", nil)
	req = withTestUser(req, seedTestUserID)
	w = httptest.NewRecorder()
	txH.GetTransactions(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("get transactions failed: %d", w.Code)
	}

	var list models.TransactionList
	json.NewDecoder(w.Body).Decode(&list)
	if list.Total < 1 {
		t.Fatalf("expected at least 1 transaction, got %d", list.Total)
	}
	found := false
	for _, tx := range list.Transactions {
		if tx.Type == "DEPOSIT" && tx.Amount == 300.0 {
			found = true
			break
		}
	}
	if !found {
		t.Error("expected a DEPOSIT of 300.0 in transactions")
	}
}

func seedTicker(t *testing.T, db *database.DB, symbol, company, sector string, active bool) {
	t.Helper()
	key := fmt.Sprintf("ticker#%s", symbol)
	activeStr := "False"
	if active {
		activeStr = "True"
	}
	db.WriteRow(context.Background(), database.TableTickers, key, map[string]interface{}{
		"company_name": company,
		"sector":       sector,
		"is_active":    activeStr,
	})
}

func TestListTickers(t *testing.T) {
	db := newTestDB(t)
	h := &TickersHandler{Rows: db}

	seedTicker(t, db, "AAPL", "Apple Inc", "Technology", true)
	seedTicker(t, db, "GOOG", "Alphabet Inc", "Technology", true)
	seedTicker(t, db, "DEAD", "Dead Corp", "Energy", false)

	req := httptest.NewRequest(http.MethodGet, "/tickers", nil)
	w := httptest.NewRecorder()
	h.ListTickers(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w.Code)
	}

	var result models.TickerList
	json.NewDecoder(w.Body).Decode(&result)

	// active_only defaults to true, so DEAD should be excluded
	if result.Total != 2 {
		t.Errorf("total = %d, want 2 (active only)", result.Total)
	}
}

func TestListTickers_IncludeInactive(t *testing.T) {
	db := newTestDB(t)
	h := &TickersHandler{Rows: db}

	seedTicker(t, db, "AAPL", "Apple Inc", "Technology", true)
	seedTicker(t, db, "DEAD", "Dead Corp", "Energy", false)

	req := httptest.NewRequest(http.MethodGet, "/tickers?active_only=false", nil)
	w := httptest.NewRecorder()
	h.ListTickers(w, req)

	var result models.TickerList
	json.NewDecoder(w.Body).Decode(&result)
	if result.Total != 2 {
		t.Errorf("total = %d, want 2 (all tickers)", result.Total)
	}
}

func TestListTickers_Search(t *testing.T) {
	db := newTestDB(t)
	h := &TickersHandler{Rows: db}

	seedTicker(t, db, "AAPL", "Apple Inc", "Technology", true)
	seedTicker(t, db, "GOOG", "Alphabet Inc", "Technology", true)

	req := httptest.NewRequest(http.MethodGet, "/tickers?search=apple", nil)
	w := httptest.NewRecorder()
	h.ListTickers(w, req)

	var result models.TickerList
	json.NewDecoder(w.Body).Decode(&result)
	if result.Total != 1 {
		t.Errorf("total = %d, want 1 (only Apple)", result.Total)
	}
}

func TestBulkUpsertTickers_Direct(t *testing.T) {
	db := newTestDB(t)
	h := &TickersHandler{Rows: db}
	body := `{"symbols":["a","A","  b  "]}`
	req := httptest.NewRequest(http.MethodPost, "/tickers/bulk", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.BulkUpsertTickers(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("code %d %s", w.Code, w.Body.String())
	}
	var resp models.TickerBulkResponse
	if err := json.NewDecoder(w.Body).Decode(&resp); err != nil {
		t.Fatal(err)
	}
	if resp.Upserted != 2 {
		t.Fatalf("upserted = %d, want 2 (dedupe A + B)", resp.Upserted)
	}
}

func TestBulkUpsertTickers_EmptyAfterNormalize(t *testing.T) {
	db := newTestDB(t)
	h := &TickersHandler{Rows: db}
	req := httptest.NewRequest(http.MethodPost, "/tickers/bulk", bytes.NewBufferString(`{"symbols":["  ","\t"]}`))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.BulkUpsertTickers(w, req)
	if w.Code != http.StatusBadRequest {
		t.Fatalf("code %d want 400: %s", w.Code, w.Body.String())
	}
}

func TestRequireServiceKey_Middleware(t *testing.T) {
	db := newTestDB(t)
	h := &TickersHandler{Rows: db}
	r := chi.NewRouter()
	r.Use(RequireServiceKey("integration-secret"))
	r.Post("/tickers/bulk", h.BulkUpsertTickers)
	req := httptest.NewRequest(http.MethodPost, "/tickers/bulk", bytes.NewBufferString(`{"symbols":["Z"]}`))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusUnauthorized {
		t.Fatalf("no key: status %d", w.Code)
	}
	req.Header.Set("X-Service-Key", "wrong")
	w = httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusUnauthorized {
		t.Fatalf("wrong key: status %d", w.Code)
	}
	req.Header.Set("X-Service-Key", "integration-secret")
	w = httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("good key: status %d %s", w.Code, w.Body.String())
	}
}

func TestRequireServiceKey_MisconfiguredEmptyKey(t *testing.T) {
	db := newTestDB(t)
	h := &TickersHandler{Rows: db}
	r := chi.NewRouter()
	r.Use(RequireServiceKey(""))
	r.Post("/tickers/bulk", h.BulkUpsertTickers)
	req := httptest.NewRequest(http.MethodPost, "/tickers/bulk", bytes.NewBufferString(`{"symbols":["Z"]}`))
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("X-Service-Key", "x")
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusServiceUnavailable {
		t.Fatalf("empty configured key: status %d", w.Code)
	}
}

func TestCreateTick(t *testing.T) {
	db := newTestDB(t)
	h := &MarketDataHandler{Rows: db}

	body := `{"ticker":"AAPL","price":150.5,"volume":1000,"source":"TEST"}`
	req := httptest.NewRequest(http.MethodPost, "/market-data/ticks", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.CreateTick(w, req)

	if w.Code != http.StatusCreated {
		t.Fatalf("expected 201, got %d: %s", w.Code, w.Body.String())
	}

	var tick models.MarketTickRead
	json.NewDecoder(w.Body).Decode(&tick)
	if tick.Ticker != "AAPL" || tick.Price != 150.5 {
		t.Errorf("unexpected tick: %+v", tick)
	}
}

func TestGetHistory(t *testing.T) {
	db := newTestDB(t)
	h := &MarketDataHandler{Rows: db}

	// Create a few ticks
	for i := 0; i < 3; i++ {
		body := fmt.Sprintf(`{"ticker":"MSFT","price":%d.5,"volume":100,"source":"TEST"}`, 200+i)
		req := httptest.NewRequest(http.MethodPost, "/market-data/ticks", bytes.NewBufferString(body))
		req.Header.Set("Content-Type", "application/json")
		w := httptest.NewRecorder()
		h.CreateTick(w, req)
	}

	req := httptest.NewRequest(http.MethodGet, "/market-data/history?ticker=MSFT", nil)
	w := httptest.NewRecorder()
	h.GetHistory(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w.Code)
	}

	var result models.MarketHistoryRead
	json.NewDecoder(w.Body).Decode(&result)
	if len(result.Ticks) != 3 {
		t.Errorf("expected 3 ticks, got %d", len(result.Ticks))
	}
}

func TestGetHistory_MissingTicker(t *testing.T) {
	db := newTestDB(t)
	h := &MarketDataHandler{Rows: db}

	req := httptest.NewRequest(http.MethodGet, "/market-data/history", nil)
	w := httptest.NewRecorder()
	h.GetHistory(w, req)

	if w.Code != http.StatusBadRequest {
		t.Errorf("expected 400 for missing ticker, got %d", w.Code)
	}
}

func TestCreateOrder(t *testing.T) {
	db := newTestDB(t)
	h := &OrdersHandler{Repo: orders.NewRepository(db)}

	body := `{"ticker":"AAPL","user_id":"user1","account_id":"2000000000","side":"BUY","order_type":"LIMIT","quantity":10.0,"limit_price":150.0}`
	req := httptest.NewRequest(http.MethodPost, "/orders", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	req = withTestUser(req, "user1")
	w := httptest.NewRecorder()
	h.CreateOrder(w, req)

	if w.Code != http.StatusCreated {
		t.Fatalf("expected 201, got %d: %s", w.Code, w.Body.String())
	}

	var order models.OrderRead
	json.NewDecoder(w.Body).Decode(&order)
	if order.Status != "PENDING" {
		t.Errorf("status = %q, want PENDING", order.Status)
	}
	if order.Ticker != "AAPL" {
		t.Errorf("ticker = %q, want AAPL", order.Ticker)
	}
	if order.AccountID != "2000000000" {
		t.Errorf("account_id = %q", order.AccountID)
	}
	if order.OrderType != "LIMIT" {
		t.Errorf("order_type = %q, want LIMIT", order.OrderType)
	}
	if order.FilledQty != 0 {
		t.Errorf("filled_qty = %v, want 0", order.FilledQty)
	}
}

func TestGetActiveOrders(t *testing.T) {
	db := newTestDB(t)
	h := &OrdersHandler{Repo: orders.NewRepository(db)}

	for i := 0; i < 3; i++ {
		body := fmt.Sprintf(`{"ticker":"TSLA","user_id":"u%d","account_id":"acc%d","side":"BUY","order_type":"LIMIT","quantity":5.0,"limit_price":200.0}`, i, i)
		req := httptest.NewRequest(http.MethodPost, "/orders", bytes.NewBufferString(body))
		req.Header.Set("Content-Type", "application/json")
		req = withTestUser(req, fmt.Sprintf("u%d", i))
		w := httptest.NewRecorder()
		h.CreateOrder(w, req)
	}

	req := httptest.NewRequest(http.MethodGet, "/orders/active?ticker=TSLA", nil)
	w := httptest.NewRecorder()
	h.GetActiveOrders(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w.Code)
	}

	var result models.ActiveOrdersList
	json.NewDecoder(w.Body).Decode(&result)
	if result.Total != 3 {
		t.Errorf("expected 3 active orders, got %d", result.Total)
	}
	for _, o := range result.Orders {
		if o.AccountID == "" || o.OrderType == "" {
			t.Errorf("missing account_id or order_type on %+v", o)
		}
	}
}

func TestGetOrder_Found(t *testing.T) {
	db := newTestDB(t)
	h := &OrdersHandler{Repo: orders.NewRepository(db)}

	body := orderCreateJSON("AAPL", "u1", "acc1", 10.0, 150.0)
	req := httptest.NewRequest(http.MethodPost, "/orders", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	req = withTestUser(req, "u1")
	w := httptest.NewRecorder()
	h.CreateOrder(w, req)

	var created models.OrderRead
	json.NewDecoder(w.Body).Decode(&created)

	req = httptest.NewRequest(http.MethodGet, fmt.Sprintf("/orders/AAPL/%d", created.Timestamp), nil)
	req.SetPathValue("ticker", "AAPL")
	req.SetPathValue("timestamp", fmt.Sprintf("%d", created.Timestamp))
	req = withTestUser(req, "u1")
	w = httptest.NewRecorder()
	h.GetOrder(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", w.Code, w.Body.String())
	}

	var got models.OrderRead
	json.NewDecoder(w.Body).Decode(&got)
	if got.Ticker != "AAPL" {
		t.Errorf("ticker = %q, want AAPL", got.Ticker)
	}
	if got.Timestamp != created.Timestamp {
		t.Errorf("timestamp = %d, want %d", got.Timestamp, created.Timestamp)
	}
	if got.Status != "PENDING" {
		t.Errorf("status = %q, want PENDING", got.Status)
	}
}

func TestGetOrder_NotFound(t *testing.T) {
	db := newTestDB(t)
	h := &OrdersHandler{Repo: orders.NewRepository(db)}

	req := httptest.NewRequest(http.MethodGet, "/orders/ZZZ/1700000000000000", nil)
	req.SetPathValue("ticker", "ZZZ")
	req.SetPathValue("timestamp", "1700000000000000")
	w := httptest.NewRecorder()
	h.GetOrder(w, req)

	if w.Code != http.StatusNotFound {
		t.Errorf("expected 404, got %d", w.Code)
	}
}

func TestGetOrder_BadTimestamp(t *testing.T) {
	db := newTestDB(t)
	h := &OrdersHandler{Repo: orders.NewRepository(db)}

	req := httptest.NewRequest(http.MethodGet, "/orders/AAPL/notanumber", nil)
	req.SetPathValue("ticker", "AAPL")
	req.SetPathValue("timestamp", "notanumber")
	w := httptest.NewRecorder()
	h.GetOrder(w, req)

	if w.Code != http.StatusBadRequest {
		t.Errorf("expected 400, got %d", w.Code)
	}
}

func TestDeleteOrder_Found(t *testing.T) {
	db := newTestDB(t)
	h := &OrdersHandler{Repo: orders.NewRepository(db)}

	body := orderCreateJSON("AAPL", "u1", "acc1", 10.0, 150.0)
	req := httptest.NewRequest(http.MethodPost, "/orders", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	req = withTestUser(req, "u1")
	w := httptest.NewRecorder()
	h.CreateOrder(w, req)

	var created models.OrderRead
	json.NewDecoder(w.Body).Decode(&created)

	req = httptest.NewRequest(http.MethodDelete, fmt.Sprintf("/orders/AAPL/%d", created.Timestamp), nil)
	req.SetPathValue("ticker", "AAPL")
	req.SetPathValue("timestamp", fmt.Sprintf("%d", created.Timestamp))
	req = withTestUser(req, "u1")
	w = httptest.NewRecorder()
	h.DeleteOrder(w, req)

	if w.Code != http.StatusNoContent {
		t.Fatalf("expected 204, got %d: %s", w.Code, w.Body.String())
	}

	req = httptest.NewRequest(http.MethodGet, fmt.Sprintf("/orders/AAPL/%d", created.Timestamp), nil)
	req.SetPathValue("ticker", "AAPL")
	req.SetPathValue("timestamp", fmt.Sprintf("%d", created.Timestamp))
	req = withTestUser(req, "u1")
	w = httptest.NewRecorder()
	h.GetOrder(w, req)

	if w.Code != http.StatusNotFound {
		t.Errorf("expected 404 after delete, got %d", w.Code)
	}
}

func TestDeleteOrder_NotFound(t *testing.T) {
	db := newTestDB(t)
	h := &OrdersHandler{Repo: orders.NewRepository(db)}

	req := httptest.NewRequest(http.MethodDelete, "/orders/ZZZ/1700000000000000", nil)
	req.SetPathValue("ticker", "ZZZ")
	req.SetPathValue("timestamp", "1700000000000000")
	w := httptest.NewRecorder()
	h.DeleteOrder(w, req)

	if w.Code != http.StatusNotFound {
		t.Errorf("expected 404, got %d", w.Code)
	}
}

func TestDeleteOrder_BadTimestamp(t *testing.T) {
	db := newTestDB(t)
	h := &OrdersHandler{Repo: orders.NewRepository(db)}

	req := httptest.NewRequest(http.MethodDelete, "/orders/AAPL/notanumber", nil)
	req.SetPathValue("ticker", "AAPL")
	req.SetPathValue("timestamp", "notanumber")
	w := httptest.NewRecorder()
	h.DeleteOrder(w, req)

	if w.Code != http.StatusBadRequest {
		t.Errorf("expected 400, got %d", w.Code)
	}
}

func TestCreateOrder_MarketOrder(t *testing.T) {
	db := newTestDB(t)
	h := &OrdersHandler{Repo: orders.NewRepository(db)}
	body := `{"ticker":"MSFT","user_id":"u1","account_id":"a1","side":"SELL","order_type":"MARKET","quantity":2.0,"limit_price":0}`
	req := httptest.NewRequest(http.MethodPost, "/orders", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	req = withTestUser(req, "u1")
	w := httptest.NewRecorder()
	h.CreateOrder(w, req)
	if w.Code != http.StatusCreated {
		t.Fatalf("expected 201, got %d: %s", w.Code, w.Body.String())
	}
}

func TestCreateOrder_InvalidOrderType(t *testing.T) {
	db := newTestDB(t)
	h := &OrdersHandler{Repo: orders.NewRepository(db)}
	body := `{"ticker":"AAPL","user_id":"u1","account_id":"a1","side":"BUY","order_type":"STOP","quantity":1.0,"limit_price":1.0}`
	req := httptest.NewRequest(http.MethodPost, "/orders", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	req = withTestUser(req, "u1")
	w := httptest.NewRecorder()
	h.CreateOrder(w, req)
	if w.Code != http.StatusBadRequest {
		t.Errorf("expected 400, got %d", w.Code)
	}
}

func orderCreateJSON(ticker, userID, accID string, qty, limit float64) string {
	return fmt.Sprintf(`{"ticker":%q,"user_id":%q,"account_id":%q,"side":"BUY","order_type":"LIMIT","quantity":%v,"limit_price":%v}`, ticker, userID, accID, qty, limit)
}

func TestPatchOrderStatus_PartialFill(t *testing.T) {
	db := newTestDB(t)
	h := &OrdersHandler{Repo: orders.NewRepository(db)}
	body := orderCreateJSON("NVDA", "u1", "acc1", 10.0, 100.0)
	req := httptest.NewRequest(http.MethodPost, "/orders", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	req = withTestUser(req, "u1")
	w := httptest.NewRecorder()
	h.CreateOrder(w, req)
	var created models.OrderRead
	json.NewDecoder(w.Body).Decode(&created)

	patch := `{"new_status":"PARTIALLY_FILLED","filled_qty":4.0}`
	req = httptest.NewRequest(http.MethodPatch, "/orders/NVDA/"+fmt.Sprintf("%d", created.Timestamp)+"/status", bytes.NewBufferString(patch))
	req.SetPathValue("ticker", "NVDA")
	req.SetPathValue("timestamp", fmt.Sprintf("%d", created.Timestamp))
	req.Header.Set("Content-Type", "application/json")
	w = httptest.NewRecorder()
	h.PatchOrderStatus(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", w.Code, w.Body.String())
	}
	var updated models.OrderRead
	json.NewDecoder(w.Body).Decode(&updated)
	if updated.Status != "PARTIALLY_FILLED" || updated.FilledQty != 4.0 {
		t.Errorf("got %+v", updated)
	}
}

func TestPatchOrderStatus_FullFill(t *testing.T) {
	db := newTestDB(t)
	h := &OrdersHandler{Repo: orders.NewRepository(db)}
	body := orderCreateJSON("COIN", "u1", "acc1", 5.0, 50.0)
	req := httptest.NewRequest(http.MethodPost, "/orders", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	req = withTestUser(req, "u1")
	w := httptest.NewRecorder()
	h.CreateOrder(w, req)
	var created models.OrderRead
	json.NewDecoder(w.Body).Decode(&created)

	patch := `{"new_status":"FILLED","filled_qty":5.0}`
	req = httptest.NewRequest(http.MethodPatch, fmt.Sprintf("/orders/COIN/%d/status", created.Timestamp), bytes.NewBufferString(patch))
	req.SetPathValue("ticker", "COIN")
	req.SetPathValue("timestamp", fmt.Sprintf("%d", created.Timestamp))
	req.Header.Set("Content-Type", "application/json")
	w = httptest.NewRecorder()
	h.PatchOrderStatus(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", w.Code, w.Body.String())
	}
	var updated models.OrderRead
	json.NewDecoder(w.Body).Decode(&updated)
	if updated.Status != "FILLED" || updated.FilledQty != 5.0 {
		t.Errorf("got %+v", updated)
	}
}

func TestPatchOrderStatus_NotFound(t *testing.T) {
	db := newTestDB(t)
	h := &OrdersHandler{Repo: orders.NewRepository(db)}
	patch := `{"new_status":"FILLED","filled_qty":1.0}`
	req := httptest.NewRequest(http.MethodPatch, "/orders/ZZZ/1700000000000000/status", bytes.NewBufferString(patch))
	req.SetPathValue("ticker", "ZZZ")
	req.SetPathValue("timestamp", "1700000000000000")
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.PatchOrderStatus(w, req)
	if w.Code != http.StatusNotFound {
		t.Errorf("expected 404, got %d", w.Code)
	}
}

func TestPatchOrderStatus_FilledQtyExceedsQty(t *testing.T) {
	db := newTestDB(t)
	h := &OrdersHandler{Repo: orders.NewRepository(db)}
	body := orderCreateJSON("X", "u", "a", 2.0, 1.0)
	req := httptest.NewRequest(http.MethodPost, "/orders", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	req = withTestUser(req, "u")
	w := httptest.NewRecorder()
	h.CreateOrder(w, req)
	var created models.OrderRead
	json.NewDecoder(w.Body).Decode(&created)

	patch := `{"new_status":"PARTIALLY_FILLED","filled_qty":5.0}`
	req = httptest.NewRequest(http.MethodPatch, "/orders/X/"+fmt.Sprintf("%d", created.Timestamp)+"/status", bytes.NewBufferString(patch))
	req.SetPathValue("ticker", "X")
	req.SetPathValue("timestamp", fmt.Sprintf("%d", created.Timestamp))
	req.Header.Set("Content-Type", "application/json")
	w = httptest.NewRecorder()
	h.PatchOrderStatus(w, req)
	if w.Code != http.StatusBadRequest {
		t.Errorf("expected 400, got %d", w.Code)
	}
}

func TestPatchOrderStatus_FilledQtyRegression(t *testing.T) {
	db := newTestDB(t)
	h := &OrdersHandler{Repo: orders.NewRepository(db)}
	body := orderCreateJSON("Y", "u", "a", 10.0, 1.0)
	req := httptest.NewRequest(http.MethodPost, "/orders", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	req = withTestUser(req, "u")
	w := httptest.NewRecorder()
	h.CreateOrder(w, req)
	var created models.OrderRead
	json.NewDecoder(w.Body).Decode(&created)
	patch1 := `{"new_status":"PARTIALLY_FILLED","filled_qty":6.0}`
	req = httptest.NewRequest(http.MethodPatch, "/orders/Y/"+fmt.Sprintf("%d", created.Timestamp)+"/status", bytes.NewBufferString(patch1))
	req.SetPathValue("ticker", "Y")
	req.SetPathValue("timestamp", fmt.Sprintf("%d", created.Timestamp))
	req.Header.Set("Content-Type", "application/json")
	w = httptest.NewRecorder()
	h.PatchOrderStatus(w, req)
	patch2 := `{"new_status":"PARTIALLY_FILLED","filled_qty":3.0}`
	req = httptest.NewRequest(http.MethodPatch, "/orders/Y/"+fmt.Sprintf("%d", created.Timestamp)+"/status", bytes.NewBufferString(patch2))
	req.SetPathValue("ticker", "Y")
	req.SetPathValue("timestamp", fmt.Sprintf("%d", created.Timestamp))
	req.Header.Set("Content-Type", "application/json")
	w = httptest.NewRecorder()
	h.PatchOrderStatus(w, req)
	if w.Code != http.StatusBadRequest {
		t.Errorf("expected 400, got %d", w.Code)
	}
}

func TestGetActiveOrders_IncludesPartiallyFilled(t *testing.T) {
	db := newTestDB(t)
	h := &OrdersHandler{Repo: orders.NewRepository(db)}
	body := orderCreateJSON("AMD", "u", "a", 8.0, 20.0)
	req := httptest.NewRequest(http.MethodPost, "/orders", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	req = withTestUser(req, "u")
	w := httptest.NewRecorder()
	h.CreateOrder(w, req)
	var created models.OrderRead
	json.NewDecoder(w.Body).Decode(&created)
	patch := `{"new_status":"PARTIALLY_FILLED","filled_qty":2.0}`
	req = httptest.NewRequest(http.MethodPatch, "/orders/AMD/"+fmt.Sprintf("%d", created.Timestamp)+"/status", bytes.NewBufferString(patch))
	req.SetPathValue("ticker", "AMD")
	req.SetPathValue("timestamp", fmt.Sprintf("%d", created.Timestamp))
	req.Header.Set("Content-Type", "application/json")
	w = httptest.NewRecorder()
	h.PatchOrderStatus(w, req)

	req = httptest.NewRequest(http.MethodGet, "/orders/active?ticker=AMD", nil)
	w = httptest.NewRecorder()
	h.GetActiveOrders(w, req)
	var list models.ActiveOrdersList
	json.NewDecoder(w.Body).Decode(&list)
	if list.Total != 1 || list.Orders[0].Status != "PARTIALLY_FILLED" {
		t.Fatalf("expected 1 partial, got %+v", list)
	}

	patch2 := `{"new_status":"FILLED","filled_qty":8.0}`
	req = httptest.NewRequest(http.MethodPatch, "/orders/AMD/"+fmt.Sprintf("%d", created.Timestamp)+"/status", bytes.NewBufferString(patch2))
	req.SetPathValue("ticker", "AMD")
	req.SetPathValue("timestamp", fmt.Sprintf("%d", created.Timestamp))
	req.Header.Set("Content-Type", "application/json")
	w = httptest.NewRecorder()
	h.PatchOrderStatus(w, req)

	req = httptest.NewRequest(http.MethodGet, "/orders/active?ticker=AMD", nil)
	w = httptest.NewRecorder()
	h.GetActiveOrders(w, req)
	json.NewDecoder(w.Body).Decode(&list)
	if list.Total != 0 {
		t.Errorf("expected no active after fill, got %d", list.Total)
	}
}

func TestUpdateAndGetHolding(t *testing.T) {
	db := newTestDB(t)
	h := &HoldingsHandler{Rows: db}
	seedAccount(t, db, "acc123", 0, 0)

	body := `{"ticker":"NVDA","quantity":50.0,"cost_basis":300.0}`
	req := httptest.NewRequest(http.MethodPut, "/holdings/acc123", bytes.NewBufferString(body))
	req.SetPathValue("acc_id", "acc123")
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.UpdateHolding(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", w.Code, w.Body.String())
	}

	// Get specific holding
	req = httptest.NewRequest(http.MethodGet, "/holdings/acc123/NVDA", nil)
	req.SetPathValue("acc_id", "acc123")
	req.SetPathValue("ticker", "NVDA")
	req = withTestUser(req, seedTestUserID)
	w = httptest.NewRecorder()
	h.GetHolding(w, req)

	var holding models.HoldingRead
	json.NewDecoder(w.Body).Decode(&holding)
	if holding.Quantity != 50.0 {
		t.Errorf("quantity = %v, want 50", holding.Quantity)
	}
}

func TestGetHolding_NotFound(t *testing.T) {
	db := newTestDB(t)
	h := &HoldingsHandler{Rows: db}
	seedAccount(t, db, "acc999", 0, 0)

	req := httptest.NewRequest(http.MethodGet, "/holdings/acc999/ZZZ", nil)
	req.SetPathValue("acc_id", "acc999")
	req.SetPathValue("ticker", "ZZZ")
	req = withTestUser(req, seedTestUserID)
	w := httptest.NewRecorder()
	h.GetHolding(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200 (zero holding), got %d", w.Code)
	}

	var holding models.HoldingRead
	json.NewDecoder(w.Body).Decode(&holding)
	if holding.Quantity != 0.0 {
		t.Errorf("expected zero quantity, got %v", holding.Quantity)
	}
}

func TestGetHoldings_Portfolio(t *testing.T) {
	db := newTestDB(t)
	h := &HoldingsHandler{Rows: db}
	seedAccount(t, db, "portfolio_acc", 0, 0)

	// Seed multiple holdings
	for _, ticker := range []string{"AAPL", "GOOG", "MSFT"} {
		body := fmt.Sprintf(`{"ticker":"%s","quantity":10.0,"cost_basis":100.0}`, ticker)
		req := httptest.NewRequest(http.MethodPut, "/holdings/portfolio_acc", bytes.NewBufferString(body))
		req.SetPathValue("acc_id", "portfolio_acc")
		req.Header.Set("Content-Type", "application/json")
		w := httptest.NewRecorder()
		h.UpdateHolding(w, req)
	}

	req := httptest.NewRequest(http.MethodGet, "/holdings/portfolio_acc", nil)
	req.SetPathValue("acc_id", "portfolio_acc")
	req = withTestUser(req, seedTestUserID)
	w := httptest.NewRecorder()
	h.GetHoldings(w, req)

	var result models.PortfolioRead
	json.NewDecoder(w.Body).Decode(&result)
	if len(result.Holdings) != 3 {
		t.Errorf("expected 3 holdings, got %d", len(result.Holdings))
	}
}

func TestCreateTransaction(t *testing.T) {
	db := newTestDB(t)
	h := &TransactionsHandler{Rows: db}

	body := `{"account_id":"acc001","type":"DEPOSIT","amount":1000.0,"transaction_id":"tx-001"}`
	req := httptest.NewRequest(http.MethodPost, "/transactions", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.CreateTransaction(w, req)

	if w.Code != http.StatusCreated {
		t.Fatalf("expected 201, got %d: %s", w.Code, w.Body.String())
	}

	var tx models.TransactionRead
	json.NewDecoder(w.Body).Decode(&tx)
	if tx.Type != "DEPOSIT" {
		t.Errorf("type = %q, want DEPOSIT", tx.Type)
	}
	if tx.Amount != 1000.0 {
		t.Errorf("amount = %v, want 1000", tx.Amount)
	}
}

func TestCreateTransactionInvalidType(t *testing.T) {
	db := newTestDB(t)
	h := &TransactionsHandler{Rows: db}
	body := `{"account_id":"a","type":"INVALID","amount":1,"transaction_id":"x"}`
	req := httptest.NewRequest(http.MethodPost, "/transactions", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.CreateTransaction(w, req)
	if w.Code != http.StatusUnprocessableEntity {
		t.Fatalf("expected 422 for invalid type, got %d: %s", w.Code, w.Body.String())
	}
}

func TestTransactionsJSONContractMatchesPython(t *testing.T) {
	db := newTestDB(t)
	h := &TransactionsHandler{Rows: db}
	seedAccount(t, db, "GOCOMPAT", 0, 0)
	body := `{"account_id":"GOCOMPAT","type":"DEPOSIT","amount":99.5,"transaction_id":"go-tx-1"}`
	req := httptest.NewRequest(http.MethodPost, "/transactions", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.CreateTransaction(w, req)
	if w.Code != http.StatusCreated {
		t.Fatalf("POST: %d %s", w.Code, w.Body.String())
	}
	var postObj map[string]json.RawMessage
	if err := json.Unmarshal(w.Body.Bytes(), &postObj); err != nil {
		t.Fatal(err)
	}
	for _, k := range []string{"account_id", "timestamp", "type", "amount", "transaction_id"} {
		if _, ok := postObj[k]; !ok {
			t.Errorf("POST JSON missing key %q", k)
		}
	}
	if len(postObj) != 5 {
		t.Errorf("POST JSON want exactly 5 keys, got %d", len(postObj))
	}

	req = httptest.NewRequest(http.MethodGet, "/transactions?account_id=GOCOMPAT", nil)
	req = withTestUser(req, seedTestUserID)
	w = httptest.NewRecorder()
	h.GetTransactions(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("GET: %d %s", w.Code, w.Body.String())
	}
	var getObj map[string]json.RawMessage
	if err := json.Unmarshal(w.Body.Bytes(), &getObj); err != nil {
		t.Fatal(err)
	}
	for _, k := range []string{"account_id", "transactions", "total"} {
		if _, ok := getObj[k]; !ok {
			t.Errorf("GET JSON missing key %q", k)
		}
	}
}

func TestGetTransactionsLimitValidation(t *testing.T) {
	db := newTestDB(t)
	h := &TransactionsHandler{Rows: db}
	seedAccount(t, db, "a", 0, 0)
	req := httptest.NewRequest(http.MethodGet, "/transactions?account_id=a&limit=notint", nil)
	req = withTestUser(req, seedTestUserID)
	w := httptest.NewRecorder()
	h.GetTransactions(w, req)
	if w.Code != http.StatusUnprocessableEntity {
		t.Errorf("invalid limit: want 422, got %d", w.Code)
	}
	req = httptest.NewRequest(http.MethodGet, "/transactions?account_id=a&limit=0", nil)
	req = withTestUser(req, seedTestUserID)
	w = httptest.NewRecorder()
	h.GetTransactions(w, req)
	if w.Code != http.StatusUnprocessableEntity {
		t.Errorf("limit 0: want 422, got %d", w.Code)
	}
	req = httptest.NewRequest(http.MethodGet, "/transactions?account_id=a&limit=5000", nil)
	req = withTestUser(req, seedTestUserID)
	w = httptest.NewRecorder()
	h.GetTransactions(w, req)
	if w.Code != http.StatusUnprocessableEntity {
		t.Errorf("limit >1000: want 422, got %d", w.Code)
	}
}

func TestGetTransactions(t *testing.T) {
	db := newTestDB(t)
	h := &TransactionsHandler{Rows: db}
	seedAccount(t, db, "txacc", 0, 0)

	types := []string{"DEPOSIT", "TRADE", "WITHDRAWAL"}
	for i, txType := range types {
		body := fmt.Sprintf(`{"account_id":"txacc","type":"%s","amount":%d.0,"transaction_id":"tx-%d"}`, txType, (i+1)*100, i)
		req := httptest.NewRequest(http.MethodPost, "/transactions", bytes.NewBufferString(body))
		req.Header.Set("Content-Type", "application/json")
		w := httptest.NewRecorder()
		h.CreateTransaction(w, req)
	}

	req := httptest.NewRequest(http.MethodGet, "/transactions?account_id=txacc", nil)
	req = withTestUser(req, seedTestUserID)
	w := httptest.NewRecorder()
	h.GetTransactions(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w.Code)
	}

	var result models.TransactionList
	json.NewDecoder(w.Body).Decode(&result)
	if result.Total != 3 {
		t.Errorf("expected 3 transactions, got %d", result.Total)
	}
}

func TestGetTransactions_MissingAccountID(t *testing.T) {
	db := newTestDB(t)
	h := &TransactionsHandler{Rows: db}

	req := httptest.NewRequest(http.MethodGet, "/transactions", nil)
	w := httptest.NewRecorder()
	h.GetTransactions(w, req)

	if w.Code != http.StatusUnprocessableEntity {
		t.Errorf("expected 422 for missing account_id, got %d", w.Code)
	}
}

func TestCreateTransactionRejectedWithReason(t *testing.T) {
	db := newTestDB(t)
	h := &TransactionsHandler{Rows: db}

	body := `{"account_id":"rej1","type":"REJECTED","amount":1000.0,"transaction_id":"rej-tx-1","failure_reason":"Insufficient funds"}`
	req := httptest.NewRequest(http.MethodPost, "/transactions", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.CreateTransaction(w, req)

	if w.Code != http.StatusCreated {
		t.Fatalf("expected 201, got %d: %s", w.Code, w.Body.String())
	}
	var tx models.TransactionRead
	json.NewDecoder(w.Body).Decode(&tx)
	if tx.Type != "REJECTED" {
		t.Errorf("type = %q, want REJECTED", tx.Type)
	}
}

func TestCreateTransactionRejectedWithoutReason(t *testing.T) {
	db := newTestDB(t)
	h := &TransactionsHandler{Rows: db}

	body := `{"account_id":"rej2","type":"REJECTED","amount":50.0,"transaction_id":"rej-tx-2"}`
	req := httptest.NewRequest(http.MethodPost, "/transactions", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.CreateTransaction(w, req)

	if w.Code != http.StatusUnprocessableEntity {
		t.Fatalf("expected 422 without failure_reason, got %d: %s", w.Code, w.Body.String())
	}
}

func TestCreateTransactionRejectedBlankReason(t *testing.T) {
	db := newTestDB(t)
	h := &TransactionsHandler{Rows: db}

	body := `{"account_id":"rej3","type":"REJECTED","amount":50.0,"transaction_id":"rej-tx-3","failure_reason":"   "}`
	req := httptest.NewRequest(http.MethodPost, "/transactions", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.CreateTransaction(w, req)

	if w.Code != http.StatusUnprocessableEntity {
		t.Fatalf("expected 422 for blank failure_reason, got %d: %s", w.Code, w.Body.String())
	}
}

func TestCreateTransactionRejectedPersistsFailureReasonAndStatus(t *testing.T) {
	lr, db := newLedgerTestRouter(t)
	txH := &TransactionsHandler{Rows: db}
	seedLedgerAccount(t, db, "rej4")

	body := `{"account_id":"rej4","type":"REJECTED","amount":250.0,"transaction_id":"rej-tx-4","failure_reason":"Insufficient shares"}`
	req := httptest.NewRequest(http.MethodPost, "/transactions", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	txH.CreateTransaction(w, req)
	if w.Code != http.StatusCreated {
		t.Fatalf("expected 201, got %d: %s", w.Code, w.Body.String())
	}

	detailReq := ledgerAuthedGET(t, "/api/ledger/activity/rej-tx-4")
	detailW := httptest.NewRecorder()
	lr.ServeHTTP(detailW, detailReq)
	if detailW.Code != http.StatusOK {
		t.Fatalf("expected 200 on detail, got %d: %s", detailW.Code, detailW.Body.String())
	}
	var d models.ActivityDetail
	if err := json.NewDecoder(detailW.Body).Decode(&d); err != nil {
		t.Fatalf("decode detail: %v", err)
	}
	if d.Type != "REJECTED" {
		t.Errorf("type = %q, want REJECTED", d.Type)
	}
	if d.Status != "REJECTED" {
		t.Errorf("status = %q, want REJECTED", d.Status)
	}
	if d.FailureReason == nil || *d.FailureReason != "Insufficient shares" {
		t.Errorf("failureReason = %v, want 'Insufficient shares'", d.FailureReason)
	}
}

func TestCreateTransactionRejectedAppearsInGetTransactions(t *testing.T) {
	db := newTestDB(t)
	h := &TransactionsHandler{Rows: db}
	seedAccount(t, db, "rej5", 0, 0)

	body := `{"account_id":"rej5","type":"REJECTED","amount":500.0,"transaction_id":"rej-tx-5","failure_reason":"Insufficient funds"}`
	req := httptest.NewRequest(http.MethodPost, "/transactions", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.CreateTransaction(w, req)
	if w.Code != http.StatusCreated {
		t.Fatalf("expected 201, got %d: %s", w.Code, w.Body.String())
	}

	getReq := httptest.NewRequest(http.MethodGet, "/transactions?account_id=rej5", nil)
	getReq = withTestUser(getReq, seedTestUserID)
	getW := httptest.NewRecorder()
	h.GetTransactions(getW, getReq)
	if getW.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", getW.Code)
	}
	var list models.TransactionList
	json.NewDecoder(getW.Body).Decode(&list)
	if list.Total != 1 || list.Transactions[0].Type != "REJECTED" {
		t.Errorf("expected 1 REJECTED transaction, got %+v", list)
	}
}

func TestCreateTransactionInvalidTypeStillRejected(t *testing.T) {
	// Adding REJECTED should not loosen validation for unknown types.
	db := newTestDB(t)
	h := &TransactionsHandler{Rows: db}
	body := `{"account_id":"a","type":"REFUND","amount":1,"transaction_id":"x"}`
	req := httptest.NewRequest(http.MethodPost, "/transactions", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.CreateTransaction(w, req)
	if w.Code != http.StatusUnprocessableEntity {
		t.Fatalf("expected 422 for REFUND, got %d", w.Code)
	}
}

func TestCreateTransactionPersistsOrderFields(t *testing.T) {
	db := newTestDB(t)
	h := &TransactionsHandler{Rows: db}

	body := `{"account_id":"acc001","type":"TRADE","amount":1502.50,"transaction_id":"tx-ord-1",` +
		`"status":"FILLED","symbol":"AAPL","quantity":10,"price":150.25,` +
		`"order_id":"ord-9","transfer_id":"tr-1","order_type":"MARKET"}`
	req := httptest.NewRequest(http.MethodPost, "/transactions", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.CreateTransaction(w, req)
	if w.Code != http.StatusCreated {
		t.Fatalf("expected 201, got %d: %s", w.Code, w.Body.String())
	}

	var got models.TransactionRead
	if err := json.NewDecoder(w.Body).Decode(&got); err != nil {
		t.Fatal(err)
	}
	if got.Status == nil || *got.Status != "FILLED" {
		t.Errorf("status: want FILLED, got %v", got.Status)
	}
	if got.Symbol == nil || *got.Symbol != "AAPL" {
		t.Errorf("symbol: want AAPL, got %v", got.Symbol)
	}
	if got.OrderID == nil || *got.OrderID != "ord-9" {
		t.Errorf("order_id: want ord-9, got %v", got.OrderID)
	}
	if got.OrderType == nil || *got.OrderType != "MARKET" {
		t.Errorf("order_type: want MARKET, got %v", got.OrderType)
	}

	pk, err := (&ledger.Repository{DB: db}).ResolveActivityPrimaryKey(context.Background(), "tx-ord-1")
	if err != nil || pk == "" {
		t.Fatalf("resolve pk: err=%v pk=%q", err, pk)
	}
	row, err := db.ReadRow(context.Background(), database.TableLedger, pk)
	if err != nil || row == nil {
		t.Fatalf("read row: err=%v data=%v", err, row)
	}
	if s := database.DecodeString(row[ledger.ColSymbol]); s != "AAPL" {
		t.Errorf("stored symbol = %q, want AAPL", s)
	}
	if s := database.DecodeString(row[ledger.ColStatus]); s != "FILLED" {
		t.Errorf("stored status = %q, want FILLED", s)
	}
	if s := database.DecodeString(row[ledger.ColOrderID]); s != "ord-9" {
		t.Errorf("stored order_id = %q, want ord-9", s)
	}
	if s := database.DecodeString(row[ledger.ColOrderType]); s != "MARKET" {
		t.Errorf("stored order_type = %q, want MARKET", s)
	}
	if q := database.DecodeFloat(row[ledger.ColQuantity]); q != 10 {
		t.Errorf("stored quantity = %v, want 10", q)
	}
}

func TestSettleTransaction_CompletesPendingTrade(t *testing.T) {
	db := newTestDB(t)
	h := &TransactionsHandler{Rows: db}

	pending := `{"account_id":"acc1","type":"TRADE","amount":1502.5,"transaction_id":"tx-1",` +
		`"status":"PENDING","symbol":"AAPL","quantity":10,"price":150.25,"order_id":"ord-1","order_type":"MARKET"}`
	req := httptest.NewRequest(http.MethodPost, "/transactions", bytes.NewBufferString(pending))
	req.Header.Set("Content-Type", "application/json")
	h.CreateTransaction(httptest.NewRecorder(), req)

	settle := `{"account_id":"acc1","order_id":"ord-1","status":"COMPLETED","price":151.00,"amount":1510.00}`
	req = httptest.NewRequest(http.MethodPatch, "/transactions", bytes.NewBufferString(settle))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.SettleTransaction(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", w.Code, w.Body.String())
	}

	var list models.TransactionList
	if err := json.NewDecoder(w.Body).Decode(&list); err != nil {
		t.Fatal(err)
	}
	if list.Total != 1 || len(list.Transactions) != 1 {
		t.Fatalf("expected 1 updated tx, got %d", list.Total)
	}
	got := list.Transactions[0]
	if got.Status == nil || *got.Status != "COMPLETED" {
		t.Errorf("status = %v, want COMPLETED", got.Status)
	}
	if got.Price == nil || *got.Price != 151.00 {
		t.Errorf("price = %v, want 151.00", got.Price)
	}
	if got.Amount != 1510.00 {
		t.Errorf("amount = %v, want 1510.00", got.Amount)
	}
	if got.Symbol == nil || *got.Symbol != "AAPL" {
		t.Errorf("symbol should carry through, got %v", got.Symbol)
	}

	pk, _ := (&ledger.Repository{DB: db}).ResolveActivityPrimaryKey(context.Background(), "tx-1")
	row, _ := db.ReadRow(context.Background(), database.TableLedger, pk)
	if s := database.DecodeString(row[ledger.ColStatus]); s != "COMPLETED" {
		t.Errorf("stored status = %q, want COMPLETED", s)
	}
	if p := database.DecodeFloat(row[ledger.ColPrice]); p != 151.00 {
		t.Errorf("stored price = %v, want 151.00", p)
	}
	if a := database.DecodeFloat(row[ledger.ColAmount]); a != 1510.00 {
		t.Errorf("stored amount = %v, want 1510.00", a)
	}
	if s := database.DecodeString(row[ledger.ColSymbol]); s != "AAPL" {
		t.Errorf("stored symbol lost: %q", s)
	}
	if s := database.DecodeString(row[ledger.ColOrderID]); s != "ord-1" {
		t.Errorf("stored order_id lost: %q", s)
	}
}

func TestSettleTransaction_AmountOmittedPreservesPrevious(t *testing.T) {
	db := newTestDB(t)
	h := &TransactionsHandler{Rows: db}

	pending := `{"account_id":"acc1","type":"TRADE","amount":1502.5,"transaction_id":"tx-p",` +
		`"status":"PENDING","quantity":10,"price":150.25,"order_id":"ord-p"}`
	req := httptest.NewRequest(http.MethodPost, "/transactions", bytes.NewBufferString(pending))
	req.Header.Set("Content-Type", "application/json")
	h.CreateTransaction(httptest.NewRecorder(), req)

	settle := `{"account_id":"acc1","order_id":"ord-p","status":"COMPLETED"}`
	req = httptest.NewRequest(http.MethodPatch, "/transactions", bytes.NewBufferString(settle))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.SettleTransaction(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", w.Code, w.Body.String())
	}

	var list models.TransactionList
	json.NewDecoder(w.Body).Decode(&list)
	if list.Transactions[0].Amount != 1502.5 {
		t.Errorf("amount = %v, want 1502.5 (preserved)", list.Transactions[0].Amount)
	}
}

func TestSettleTransaction_RejectRequiresFailureReason(t *testing.T) {
	db := newTestDB(t)
	h := &TransactionsHandler{Rows: db}
	body := `{"account_id":"a","order_id":"o","status":"REJECTED"}`
	req := httptest.NewRequest(http.MethodPatch, "/transactions", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.SettleTransaction(w, req)
	if w.Code != http.StatusUnprocessableEntity {
		t.Fatalf("expected 422, got %d: %s", w.Code, w.Body.String())
	}
}

func TestSettleTransaction_InvalidStatus(t *testing.T) {
	db := newTestDB(t)
	h := &TransactionsHandler{Rows: db}
	body := `{"account_id":"a","order_id":"o","status":"PENDING"}`
	req := httptest.NewRequest(http.MethodPatch, "/transactions", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.SettleTransaction(w, req)
	if w.Code != http.StatusUnprocessableEntity {
		t.Fatalf("expected 422, got %d: %s", w.Code, w.Body.String())
	}
}

func TestSettleTransaction_NotFound(t *testing.T) {
	db := newTestDB(t)
	h := &TransactionsHandler{Rows: db}
	body := `{"account_id":"nobody","order_id":"nothing","status":"COMPLETED"}`
	req := httptest.NewRequest(http.MethodPatch, "/transactions", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.SettleTransaction(w, req)
	if w.Code != http.StatusNotFound {
		t.Fatalf("expected 404, got %d", w.Code)
	}
}

func TestSettleTransaction_IgnoresNonPendingAndWrongOrderID(t *testing.T) {
	db := newTestDB(t)
	h := &TransactionsHandler{Rows: db}

	// Already-completed trade with same order_id should be ignored.
	completed := `{"account_id":"acc2","type":"TRADE","amount":100,"transaction_id":"tx-done",` +
		`"status":"COMPLETED","order_id":"ord-x"}`
	req := httptest.NewRequest(http.MethodPost, "/transactions", bytes.NewBufferString(completed))
	req.Header.Set("Content-Type", "application/json")
	h.CreateTransaction(httptest.NewRecorder(), req)

	// Pending trade, but different order_id.
	otherOrder := `{"account_id":"acc2","type":"TRADE","amount":200,"transaction_id":"tx-other",` +
		`"status":"PENDING","order_id":"ord-y"}`
	req = httptest.NewRequest(http.MethodPost, "/transactions", bytes.NewBufferString(otherOrder))
	req.Header.Set("Content-Type", "application/json")
	h.CreateTransaction(httptest.NewRecorder(), req)

	body := `{"account_id":"acc2","order_id":"ord-x","status":"COMPLETED"}`
	req = httptest.NewRequest(http.MethodPatch, "/transactions", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.SettleTransaction(w, req)
	if w.Code != http.StatusNotFound {
		t.Fatalf("expected 404 (no PENDING for ord-x), got %d: %s", w.Code, w.Body.String())
	}
}

func TestCreateTransactionAcceptsPending(t *testing.T) {
	db := newTestDB(t)
	h := &TransactionsHandler{Rows: db}

	body := `{"account_id":"acc1","type":"TRADE","amount":1502.5,"transaction_id":"tx-pend",` +
		`"status":"PENDING","symbol":"AAPL","quantity":10,"price":150.25,"order_id":"ord-p"}`
	req := httptest.NewRequest(http.MethodPost, "/transactions", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.CreateTransaction(w, req)
	if w.Code != http.StatusCreated {
		t.Fatalf("expected 201, got %d: %s", w.Code, w.Body.String())
	}

	var got models.TransactionRead
	if err := json.NewDecoder(w.Body).Decode(&got); err != nil {
		t.Fatal(err)
	}
	if got.Status == nil || *got.Status != "PENDING" {
		t.Errorf("response status = %v, want PENDING", got.Status)
	}

	pk, _ := (&ledger.Repository{DB: db}).ResolveActivityPrimaryKey(context.Background(), "tx-pend")
	row, _ := db.ReadRow(context.Background(), database.TableLedger, pk)
	if s := database.DecodeString(row[ledger.ColStatus]); s != "PENDING" {
		t.Errorf("stored status = %q, want PENDING", s)
	}
}

func TestCreateTransactionDefaultStatusWhenOmitted(t *testing.T) {
	db := newTestDB(t)
	h := &TransactionsHandler{Rows: db}

	body := `{"account_id":"acc001","type":"DEPOSIT","amount":1000,"transaction_id":"tx-default-1"}`
	req := httptest.NewRequest(http.MethodPost, "/transactions", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.CreateTransaction(w, req)
	if w.Code != http.StatusCreated {
		t.Fatalf("expected 201, got %d: %s", w.Code, w.Body.String())
	}

	pk, _ := (&ledger.Repository{DB: db}).ResolveActivityPrimaryKey(context.Background(), "tx-default-1")
	row, _ := db.ReadRow(context.Background(), database.TableLedger, pk)
	if s := database.DecodeString(row[ledger.ColStatus]); s != "COMPLETED" {
		t.Errorf("stored status = %q, want COMPLETED when omitted", s)
	}
}

func seedSnapshot(t *testing.T, db *database.DB, symbol string, price, change float64) {
	t.Helper()
	key := fmt.Sprintf("snapshot#%s", symbol)
	db.WriteRow(context.Background(), database.TableSnapshots, key, map[string]interface{}{
		"price":            price,
		"daily_change_pct": change,
		"last_updated":     float64(1700000000000000),
	})
}

func TestGetSnapshots(t *testing.T) {
	db := newTestDB(t)
	h := &SnapshotsHandler{Rows: db}

	seedSnapshot(t, db, "AAPL", 150.0, 2.5)
	seedSnapshot(t, db, "GOOG", 140.0, -1.0)
	seedSnapshot(t, db, "TSLA", 200.0, 5.0)

	req := httptest.NewRequest(http.MethodGet, "/snapshots", nil)
	w := httptest.NewRecorder()
	h.GetSnapshots(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w.Code)
	}

	var result models.MarketSnapshotList
	json.NewDecoder(w.Body).Decode(&result)
	if result.Total != 3 {
		t.Errorf("expected 3 snapshots, got %d", result.Total)
	}

	// Default sort is daily_change_pct desc; TSLA at 5.0% should sort first.
	if result.Snapshots[0].TickerSymbol != "TSLA" {
		t.Errorf("expected TSLA first (highest change), got %s", result.Snapshots[0].TickerSymbol)
	}
}

func TestUpdateSnapshot(t *testing.T) {
	db := newTestDB(t)
	h := &SnapshotsHandler{Rows: db}

	// Need a ticker to exist first
	seedTicker(t, db, "AMZN", "Amazon", "Technology", true)

	body := `{"ticker_symbol":"AMZN","price":180.5,"daily_change_pct":3.2}`
	req := httptest.NewRequest(http.MethodPut, "/snapshots", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.UpdateSnapshot(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", w.Code, w.Body.String())
	}

	var snap models.MarketSnapshotRead
	json.NewDecoder(w.Body).Decode(&snap)
	if snap.Price != 180.5 {
		t.Errorf("price = %v, want 180.5", snap.Price)
	}
}

func TestUpdateSnapshot_TickerNotFound(t *testing.T) {
	db := newTestDB(t)
	h := &SnapshotsHandler{Rows: db}

	body := `{"ticker_symbol":"FAKE","price":100.0}`
	req := httptest.NewRequest(http.MethodPut, "/snapshots", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.UpdateSnapshot(w, req)

	if w.Code != http.StatusNotFound {
		t.Errorf("expected 404, got %d", w.Code)
	}
}

func snapshotGet(t *testing.T, h *SnapshotsHandler, rawQuery string) (models.MarketSnapshotList, int) {
	t.Helper()
	path := "/snapshots"
	if rawQuery != "" {
		path += "?" + rawQuery
	}
	req := httptest.NewRequest(http.MethodGet, path, nil)
	w := httptest.NewRecorder()
	h.GetSnapshots(w, req)
	var out models.MarketSnapshotList
	if w.Body.Len() > 0 {
		_ = json.NewDecoder(w.Body).Decode(&out)
	}
	return out, w.Code
}

func snapshotPut(t *testing.T, h *SnapshotsHandler, body string) *httptest.ResponseRecorder {
	t.Helper()
	req := httptest.NewRequest(http.MethodPut, "/snapshots", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.UpdateSnapshot(w, req)
	return w
}

func TestGetSnapshots_EmptyResponseShape(t *testing.T) {
	db := newTestDB(t)
	h := &SnapshotsHandler{Rows: db}
	out, code := snapshotGet(t, h, "")
	if code != http.StatusOK {
		t.Fatalf("status %d", code)
	}
	if out.Total != 0 || len(out.Snapshots) != 0 {
		t.Fatalf("want empty list, got %+v", out)
	}
}

func TestGetSnapshots_ReturnsSnapshotAfterUpdate(t *testing.T) {
	db := newTestDB(t)
	h := &SnapshotsHandler{Rows: db}
	seedTicker(t, db, "ZSNAP", "Z Snap", "Technology", true)
	w := snapshotPut(t, h, `{"ticker_symbol":"ZSNAP","price":175.5}`)
	if w.Code != http.StatusOK {
		t.Fatalf("put: %d %s", w.Code, w.Body.String())
	}
	out, code := snapshotGet(t, h, "")
	if code != http.StatusOK {
		t.Fatal(code)
	}
	var found *models.MarketSnapshotRead
	for i := range out.Snapshots {
		if out.Snapshots[i].TickerSymbol == "ZSNAP" {
			found = &out.Snapshots[i]
			break
		}
	}
	if found == nil || found.Price != 175.5 {
		t.Fatalf("ZSNAP snapshot: %+v", found)
	}
}

func TestGetSnapshots_MultipleAfterPut(t *testing.T) {
	db := newTestDB(t)
	h := &SnapshotsHandler{Rows: db}
	prices := map[string]float64{"ZSN1": 175, "ZSN2": 250, "ZSN3": 140}
	for sym, p := range prices {
		seedTicker(t, db, sym, sym+" Co", "Technology", true)
		w := snapshotPut(t, h, fmt.Sprintf(`{"ticker_symbol":%q,"price":%v}`, sym, p))
		if w.Code != http.StatusOK {
			t.Fatalf("put %s: %d %s", sym, w.Code, w.Body.String())
		}
	}
	out, _ := snapshotGet(t, h, "")
	got := make(map[string]struct{})
	for _, s := range out.Snapshots {
		got[s.TickerSymbol] = struct{}{}
	}
	for _, sym := range []string{"ZSN1", "ZSN2", "ZSN3"} {
		if _, ok := got[sym]; !ok {
			t.Fatalf("missing %s in %+v", sym, got)
		}
	}
}

func TestGetSnapshots_SortedByDailyChangeDescending(t *testing.T) {
	db := newTestDB(t)
	h := &SnapshotsHandler{Rows: db}
	seedSnapshot(t, db, "AAPL", 150, 2.5)
	seedSnapshot(t, db, "GOOG", 140, -1.0)
	seedSnapshot(t, db, "TSLA", 200, 5.0)
	out, code := snapshotGet(t, h, "sort_by_change=true")
	if code != http.StatusOK {
		t.Fatal(code)
	}
	var changes []float64
	for _, s := range out.Snapshots {
		if s.DailyChangePct != nil {
			changes = append(changes, *s.DailyChangePct)
		}
	}
	for i := 1; i < len(changes); i++ {
		if changes[i-1] < changes[i] {
			t.Fatalf("not descending: %v", changes)
		}
	}
}

func TestGetSnapshots_SortedAlphabeticallyWhenRequested(t *testing.T) {
	db := newTestDB(t)
	h := &SnapshotsHandler{Rows: db}
	seedSnapshot(t, db, "ZZZ", 1, 0)
	seedSnapshot(t, db, "AAA", 1, 0)
	seedSnapshot(t, db, "MMM", 1, 0)
	out, code := snapshotGet(t, h, "sort_by_change=false")
	if code != http.StatusOK {
		t.Fatal(code)
	}
	syms := make([]string, len(out.Snapshots))
	for i, s := range out.Snapshots {
		syms[i] = s.TickerSymbol
	}
	for i := 1; i < len(syms); i++ {
		if syms[i-1] > syms[i] {
			t.Fatalf("not alphabetical: %v", syms)
		}
	}
}

func TestGetSnapshots_PaginationLimit(t *testing.T) {
	db := newTestDB(t)
	h := &SnapshotsHandler{Rows: db}
	for i := 0; i < 5; i++ {
		seedSnapshot(t, db, fmt.Sprintf("PG%d", i), float64(i), 0)
	}
	out, code := snapshotGet(t, h, "sort_by_change=false&limit=3")
	if code != http.StatusOK {
		t.Fatal(code)
	}
	if len(out.Snapshots) > 3 {
		t.Fatalf("len=%d want <=3", len(out.Snapshots))
	}
	if out.Total < 5 {
		t.Fatalf("total should be full count before slice: %d", out.Total)
	}
}

func TestGetSnapshots_PaginationOffsetDisjointPages(t *testing.T) {
	db := newTestDB(t)
	h := &SnapshotsHandler{Rows: db}
	for _, sym := range []string{"PGA", "PGB", "PGC", "PGD"} {
		seedSnapshot(t, db, sym, 1, 0)
	}
	r1, c1 := snapshotGet(t, h, "sort_by_change=false&limit=2&offset=0")
	r2, c2 := snapshotGet(t, h, "sort_by_change=false&limit=2&offset=2")
	if c1 != http.StatusOK || c2 != http.StatusOK {
		t.Fatalf("codes %d %d", c1, c2)
	}
	s1 := make(map[string]struct{})
	for _, s := range r1.Snapshots {
		s1[s.TickerSymbol] = struct{}{}
	}
	s2 := make(map[string]struct{})
	for _, s := range r2.Snapshots {
		s2[s.TickerSymbol] = struct{}{}
	}
	for sym := range s1 {
		if _, dup := s2[sym]; dup {
			t.Fatalf("overlap on %s: page1=%v page2=%v", sym, s1, s2)
		}
	}
}

func TestGetSnapshots_LastUpdatedSetAfterPut(t *testing.T) {
	db := newTestDB(t)
	h := &SnapshotsHandler{Rows: db}
	seedTicker(t, db, "ZLUPD", "ZL", "Technology", true)
	w := snapshotPut(t, h, `{"ticker_symbol":"ZLUPD","price":175}`)
	if w.Code != http.StatusOK {
		t.Fatal(w.Body.String())
	}
	out, _ := snapshotGet(t, h, "")
	var z *models.MarketSnapshotRead
	for i := range out.Snapshots {
		if out.Snapshots[i].TickerSymbol == "ZLUPD" {
			z = &out.Snapshots[i]
			break
		}
	}
	if z == nil || z.LastUpdated == nil || *z.LastUpdated == "" {
		t.Fatalf("last_updated: %+v", z)
	}
}

func TestUpdateSnapshot_WithDailyChangePct(t *testing.T) {
	db := newTestDB(t)
	h := &SnapshotsHandler{Rows: db}
	seedTicker(t, db, "UCHG", "Co", "Technology", true)
	w := snapshotPut(t, h, `{"ticker_symbol":"UCHG","price":175.5,"daily_change_pct":1.25}`)
	if w.Code != http.StatusOK {
		t.Fatalf("%d %s", w.Code, w.Body.String())
	}
	var snap models.MarketSnapshotRead
	json.NewDecoder(w.Body).Decode(&snap)
	if snap.TickerSymbol != "UCHG" || snap.Price != 175.5 {
		t.Fatalf("%+v", snap)
	}
	if snap.DailyChangePct == nil || *snap.DailyChangePct != 1.25 {
		t.Fatalf("daily_change_pct: %+v", snap)
	}
}

func TestUpdateSnapshot_WithoutDailyChangePctStoresZero(t *testing.T) {
	db := newTestDB(t)
	h := &SnapshotsHandler{Rows: db}
	seedTicker(t, db, "NOCHG", "Co", "Technology", true)
	w := snapshotPut(t, h, `{"ticker_symbol":"NOCHG","price":100}`)
	if w.Code != http.StatusOK {
		t.Fatalf("%d %s", w.Code, w.Body.String())
	}
}

func TestUpdateSnapshot_OverwritesPrevious(t *testing.T) {
	db := newTestDB(t)
	h := &SnapshotsHandler{Rows: db}
	seedTicker(t, db, "ZOVWR", "Co", "Technology", true)
	if snapshotPut(t, h, `{"ticker_symbol":"ZOVWR","price":100}`).Code != http.StatusOK {
		t.Fatal("first put")
	}
	if snapshotPut(t, h, `{"ticker_symbol":"ZOVWR","price":200}`).Code != http.StatusOK {
		t.Fatal("second put")
	}
	out, _ := snapshotGet(t, h, "")
	var n int
	var price float64
	for _, s := range out.Snapshots {
		if s.TickerSymbol == "ZOVWR" {
			n++
			price = s.Price
		}
	}
	if n != 1 || price != 200 {
		t.Fatalf("count=%d price=%v", n, price)
	}
}

func TestUpdateSnapshot_NegativeDailyChange(t *testing.T) {
	db := newTestDB(t)
	h := &SnapshotsHandler{Rows: db}
	seedTicker(t, db, "NDCHG", "Co", "Technology", true)
	w := snapshotPut(t, h, `{"ticker_symbol":"NDCHG","price":150,"daily_change_pct":-2.5}`)
	if w.Code != http.StatusOK {
		t.Fatalf("%d %s", w.Code, w.Body.String())
	}
	var snap models.MarketSnapshotRead
	json.NewDecoder(w.Body).Decode(&snap)
	if snap.DailyChangePct == nil || *snap.DailyChangePct != -2.5 {
		t.Fatalf("%+v", snap)
	}
}

func TestUpdateSnapshot_MissingPriceRejected(t *testing.T) {
	db := newTestDB(t)
	h := &SnapshotsHandler{Rows: db}
	seedTicker(t, db, "NOPRC", "Co", "Technology", true)
	w := snapshotPut(t, h, `{"ticker_symbol":"NOPRC"}`)
	if w.Code != http.StatusUnprocessableEntity {
		t.Fatalf("want 422, got %d: %s", w.Code, w.Body.String())
	}
}

func seedUserForWatchlist(t *testing.T, db *database.DB, userID string) {
	t.Helper()
	key := database.CreateRowKey("user", userID)
	db.WriteRow(context.Background(), database.TableUsers, key, map[string]interface{}{
		"email":      "wl@test.com",
		"created_at": time.Now().UnixMicro(),
	})
}

func TestWatchlist_AddAndGet(t *testing.T) {
	db := newTestDB(t)
	h := &WatchlistsHandler{Rows: db}
	userID := "100001"
	seedUserForWatchlist(t, db, userID)
	seedTicker(t, db, "AAPL", "Apple", "Tech", true)

	// Add to watchlist
	body := `{"ticker":"AAPL"}`
	req := httptest.NewRequest(http.MethodPost, fmt.Sprintf("/watchlists/%s", userID), bytes.NewBufferString(body))
	req.SetPathValue("u_id", userID)
	req.Header.Set("Content-Type", "application/json")
	req = withTestUser(req, userID)
	w := httptest.NewRecorder()
	h.AddToWatchlist(w, req)

	if w.Code != http.StatusCreated {
		t.Fatalf("expected 201, got %d: %s", w.Code, w.Body.String())
	}

	// Get watchlist
	req = httptest.NewRequest(http.MethodGet, fmt.Sprintf("/watchlists/%s", userID), nil)
	req.SetPathValue("u_id", userID)
	req = withTestUser(req, userID)
	w = httptest.NewRecorder()
	h.GetWatchlist(w, req)

	var wl models.WatchlistRead
	json.NewDecoder(w.Body).Decode(&wl)
	if len(wl.Items) != 1 {
		t.Errorf("expected 1 watchlist item, got %d", len(wl.Items))
	}
	if wl.Items[0].Ticker != "AAPL" {
		t.Errorf("ticker = %q, want AAPL", wl.Items[0].Ticker)
	}
}

func TestWatchlist_DuplicateAdd(t *testing.T) {
	db := newTestDB(t)
	h := &WatchlistsHandler{Rows: db}
	userID := "100002"
	seedUserForWatchlist(t, db, userID)
	seedTicker(t, db, "GOOG", "Alphabet", "Tech", true)

	body := `{"ticker":"GOOG"}`
	for i := 0; i < 2; i++ {
		req := httptest.NewRequest(http.MethodPost, fmt.Sprintf("/watchlists/%s", userID), bytes.NewBufferString(body))
		req.SetPathValue("u_id", userID)
		req.Header.Set("Content-Type", "application/json")
		req = withTestUser(req, userID)
		w := httptest.NewRecorder()
		h.AddToWatchlist(w, req)
		if i == 1 && w.Code != http.StatusConflict {
			t.Errorf("expected 409 for duplicate add, got %d", w.Code)
		}
	}
}

func TestWatchlist_Remove(t *testing.T) {
	db := newTestDB(t)
	h := &WatchlistsHandler{Rows: db}
	userID := "100003"
	seedUserForWatchlist(t, db, userID)
	seedTicker(t, db, "MSFT", "Microsoft", "Tech", true)

	// Add
	body := `{"ticker":"MSFT"}`
	req := httptest.NewRequest(http.MethodPost, fmt.Sprintf("/watchlists/%s", userID), bytes.NewBufferString(body))
	req.SetPathValue("u_id", userID)
	req.Header.Set("Content-Type", "application/json")
	req = withTestUser(req, userID)
	w := httptest.NewRecorder()
	h.AddToWatchlist(w, req)

	// Remove
	req = httptest.NewRequest(http.MethodDelete, fmt.Sprintf("/watchlists/%s/MSFT", userID), nil)
	req.SetPathValue("u_id", userID)
	req.SetPathValue("ticker", "MSFT")
	req = withTestUser(req, userID)
	w = httptest.NewRecorder()
	h.RemoveFromWatchlist(w, req)

	if w.Code != http.StatusNoContent {
		t.Errorf("expected 204, got %d", w.Code)
	}

	// Verify empty
	req = httptest.NewRequest(http.MethodGet, fmt.Sprintf("/watchlists/%s", userID), nil)
	req.SetPathValue("u_id", userID)
	req = withTestUser(req, userID)
	w = httptest.NewRecorder()
	h.GetWatchlist(w, req)

	var wl models.WatchlistRead
	json.NewDecoder(w.Body).Decode(&wl)
	if len(wl.Items) != 0 {
		t.Errorf("expected 0 items after remove, got %d", len(wl.Items))
	}
}

func TestWatchlist_RemoveNotFound(t *testing.T) {
	db := newTestDB(t)
	h := &WatchlistsHandler{Rows: db}
	userID := "100004"
	seedUserForWatchlist(t, db, userID)

	req := httptest.NewRequest(http.MethodDelete, fmt.Sprintf("/watchlists/%s/FAKE", userID), nil)
	req.SetPathValue("u_id", userID)
	req.SetPathValue("ticker", "FAKE")
	req = withTestUser(req, userID)
	w := httptest.NewRecorder()
	h.RemoveFromWatchlist(w, req)

	if w.Code != http.StatusNotFound {
		t.Errorf("expected 404, got %d", w.Code)
	}
}

func TestRegister_InvalidJSON(t *testing.T) {
	db := newTestDB(t)
	h := newTestAuthHandler(db)

	req := httptest.NewRequest(http.MethodPost, "/auth/register", bytes.NewBufferString("not json"))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.Register(w, req)

	if w.Code != http.StatusBadRequest {
		t.Errorf("expected 400 for invalid JSON, got %d", w.Code)
	}
}

func TestCreateOrder_InvalidJSON(t *testing.T) {
	db := newTestDB(t)
	h := &OrdersHandler{Repo: orders.NewRepository(db)}

	req := httptest.NewRequest(http.MethodPost, "/orders", bytes.NewBufferString("{broken"))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.CreateOrder(w, req)

	if w.Code != http.StatusBadRequest {
		t.Errorf("expected 400 for invalid JSON, got %d", w.Code)
	}
}

func TestTokenInvalidation(t *testing.T) {
	type session struct {
		h            *AuthHandler
		uid          string
		accessToken  string
		refreshToken string
	}

	newSession := func(t *testing.T) session {
		t.Helper()
		db := newTestDB(t)
		h := newTestAuthHandler(db)

		req := httptest.NewRequest(http.MethodPost, "/auth/register",
			bytes.NewBufferString(`{"email":"user@example.com","password":"password123"}`))
		req.Header.Set("Content-Type", "application/json")
		w := httptest.NewRecorder()
		h.Register(w, req)
		if w.Code != http.StatusCreated {
			t.Fatalf("register: %d %s", w.Code, w.Body.String())
		}
		var ur models.UserRead
		json.NewDecoder(w.Body).Decode(&ur)

		req = httptest.NewRequest(http.MethodPost, "/auth/login",
			bytes.NewBufferString(`{"email":"user@example.com","password":"password123"}`))
		req.Header.Set("Content-Type", "application/json")
		w = httptest.NewRecorder()
		h.Login(w, req)
		if w.Code != http.StatusOK {
			t.Fatalf("login: %d %s", w.Code, w.Body.String())
		}
		var pair models.TokenPair
		json.NewDecoder(w.Body).Decode(&pair)

		return session{h: h, uid: ur.UserID, accessToken: pair.AccessToken, refreshToken: pair.RefreshToken}
	}

	checkAccessToken := func(t *testing.T, h *AuthHandler, token string) int {
		t.Helper()
		req := httptest.NewRequest(http.MethodGet, "/auth/me", nil)
		req.Header.Set("Authorization", "Bearer "+token)
		w := httptest.NewRecorder()
		h.RequireAuth(http.HandlerFunc(func(rw http.ResponseWriter, r *http.Request) {
			rw.WriteHeader(http.StatusOK)
		})).ServeHTTP(w, req)
		return w.Code
	}

	t.Run("AccessTokenInvalidatedAfterChangePassword", func(t *testing.T) {
		s := newSession(t)
		req := httptest.NewRequest(http.MethodPost, "/auth/change-password",
			bytes.NewBufferString(`{"current_password":"password123","new_password":"newpassword456"}`))
		req.Header.Set("Content-Type", "application/json")
		req = req.WithContext(context.WithValue(req.Context(), userIDKey, s.uid))
		w := httptest.NewRecorder()
		s.h.ChangePassword(w, req)
		if w.Code != http.StatusNoContent {
			t.Fatalf("change password: %d %s", w.Code, w.Body.String())
		}
		if code := checkAccessToken(t, s.h, s.accessToken); code != http.StatusUnauthorized {
			t.Errorf("expected 401 for old access token, got %d", code)
		}
	})

	t.Run("RefreshTokenInvalidatedAfterChangePassword", func(t *testing.T) {
		s := newSession(t)
		req := httptest.NewRequest(http.MethodPost, "/auth/change-password",
			bytes.NewBufferString(`{"current_password":"password123","new_password":"newpassword456"}`))
		req.Header.Set("Content-Type", "application/json")
		req = req.WithContext(context.WithValue(req.Context(), userIDKey, s.uid))
		w := httptest.NewRecorder()
		s.h.ChangePassword(w, req)

		refreshBody := fmt.Sprintf(`{"refresh_token":%q}`, s.refreshToken)
		req = httptest.NewRequest(http.MethodPost, "/auth/refresh", bytes.NewBufferString(refreshBody))
		req.Header.Set("Content-Type", "application/json")
		w = httptest.NewRecorder()
		s.h.Refresh(w, req)
		if w.Code != http.StatusUnauthorized {
			t.Errorf("expected 401 for old refresh token, got %d", w.Code)
		}
	})

	t.Run("NewTokensValidAfterChangePassword", func(t *testing.T) {
		s := newSession(t)
		req := httptest.NewRequest(http.MethodPost, "/auth/change-password",
			bytes.NewBufferString(`{"current_password":"password123","new_password":"newpassword456"}`))
		req.Header.Set("Content-Type", "application/json")
		req = req.WithContext(context.WithValue(req.Context(), userIDKey, s.uid))
		w := httptest.NewRecorder()
		s.h.ChangePassword(w, req)

		req = httptest.NewRequest(http.MethodPost, "/auth/login",
			bytes.NewBufferString(`{"email":"user@example.com","password":"newpassword456"}`))
		req.Header.Set("Content-Type", "application/json")
		w = httptest.NewRecorder()
		s.h.Login(w, req)
		if w.Code != http.StatusOK {
			t.Fatalf("login with new password: %d %s", w.Code, w.Body.String())
		}
		var pair models.TokenPair
		json.NewDecoder(w.Body).Decode(&pair)
		if code := checkAccessToken(t, s.h, pair.AccessToken); code != http.StatusOK {
			t.Errorf("expected 200 for new access token, got %d", code)
		}
	})

	t.Run("AccessTokenInvalidatedAfterResetPassword", func(t *testing.T) {
		s := newSession(t)
		rawToken := "abcd1234deadbeef"
		storeKey := fmt.Sprintf("pr:%s", sha256hex(rawToken))
		_ = s.h.Tokens.Set(context.Background(), storeKey, s.uid, s.h.ResetExpiry)

		req := httptest.NewRequest(http.MethodPost, "/auth/reset-password",
			bytes.NewBufferString(fmt.Sprintf(`{"token":%q,"new_password":"resetpassword456"}`, rawToken)))
		req.Header.Set("Content-Type", "application/json")
		w := httptest.NewRecorder()
		s.h.ResetPassword(w, req)
		if w.Code != http.StatusNoContent {
			t.Fatalf("reset password: %d %s", w.Code, w.Body.String())
		}
		if code := checkAccessToken(t, s.h, s.accessToken); code != http.StatusUnauthorized {
			t.Errorf("expected 401 for old access token, got %d", code)
		}
	})

	t.Run("RefreshTokenInvalidatedAfterResetPassword", func(t *testing.T) {
		s := newSession(t)
		rawToken := "abcd1234deadbeef"
		storeKey := fmt.Sprintf("pr:%s", sha256hex(rawToken))
		_ = s.h.Tokens.Set(context.Background(), storeKey, s.uid, s.h.ResetExpiry)

		req := httptest.NewRequest(http.MethodPost, "/auth/reset-password",
			bytes.NewBufferString(fmt.Sprintf(`{"token":%q,"new_password":"resetpassword456"}`, rawToken)))
		req.Header.Set("Content-Type", "application/json")
		w := httptest.NewRecorder()
		s.h.ResetPassword(w, req)

		refreshBody := fmt.Sprintf(`{"refresh_token":%q}`, s.refreshToken)
		req = httptest.NewRequest(http.MethodPost, "/auth/refresh", bytes.NewBufferString(refreshBody))
		req.Header.Set("Content-Type", "application/json")
		w = httptest.NewRecorder()
		s.h.Refresh(w, req)
		if w.Code != http.StatusUnauthorized {
			t.Errorf("expected 401 for old refresh token, got %d", w.Code)
		}
	})

	t.Run("NewTokensValidAfterResetPassword", func(t *testing.T) {
		s := newSession(t)
		rawToken := "abcd1234deadbeef"
		storeKey := fmt.Sprintf("pr:%s", sha256hex(rawToken))
		_ = s.h.Tokens.Set(context.Background(), storeKey, s.uid, s.h.ResetExpiry)

		req := httptest.NewRequest(http.MethodPost, "/auth/reset-password",
			bytes.NewBufferString(fmt.Sprintf(`{"token":%q,"new_password":"resetpassword456"}`, rawToken)))
		req.Header.Set("Content-Type", "application/json")
		w := httptest.NewRecorder()
		s.h.ResetPassword(w, req)

		req = httptest.NewRequest(http.MethodPost, "/auth/login",
			bytes.NewBufferString(`{"email":"user@example.com","password":"resetpassword456"}`))
		req.Header.Set("Content-Type", "application/json")
		w = httptest.NewRecorder()
		s.h.Login(w, req)
		if w.Code != http.StatusOK {
			t.Fatalf("login after reset: %d %s", w.Code, w.Body.String())
		}
		var pair models.TokenPair
		json.NewDecoder(w.Body).Decode(&pair)
		if code := checkAccessToken(t, s.h, pair.AccessToken); code != http.StatusOK {
			t.Errorf("expected 200 for new access token, got %d", code)
		}
	})
}
