package handlers

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"math"
	"net/http"
	"net/http/httptest"
	"strconv"
	"testing"
	"time"

	"github.com/go-chi/chi/v5"

	"trading-platform-api-go/database"
	"trading-platform-api-go/ledger"
	"trading-platform-api-go/models"
	"trading-platform-api-go/orders"
	"trading-platform-api-go/orderdomain"
)

const integrationServiceKey = "integration-test-service-key"

// integrationHarness wires the same route groups as main.go for HTTP integration tests
// (real JWT middleware, chi path params, shared in-memory DB).
type integrationHarness struct {
	t   *testing.T
	DB  *database.DB
	Mux *chi.Mux
}

func newIntegrationHarness(t *testing.T) *integrationHarness {
	t.Helper()
	db, err := database.New(context.Background(), "", "", true)
	if err != nil {
		t.Fatalf("database.New: %v", err)
	}
	t.Cleanup(func() { _ = db.Close() })

	authH := newTestAuthHandler(db)
	authH.RecaptchaSecretKey = ""

	accountsH := &AccountsHandler{Rows: db}
	orderRepo := orders.NewRepository(db)
	ordersH := &OrdersHandler{Repo: orderRepo}
	holdingsH := &HoldingsHandler{Rows: db}
	txH := &TransactionsHandler{Rows: db}
	marketH := &MarketDataHandler{Rows: db}
	snapH := &SnapshotsHandler{Rows: db}
	tickersH := &TickersHandler{Rows: db}

	ledgerRepo := &ledger.Repository{DB: db}
	ledgerSvc := &ledger.Service{Store: ledgerRepo}
	ledgerH := &LedgerHandler{Svc: ledgerSvc, Rows: db}

	serviceOrUser := authH.RequireAuthOrServiceKey(integrationServiceKey)

	r := chi.NewRouter()

	r.Route("/auth", func(r chi.Router) {
		r.Post("/register", authH.Register)
		r.Post("/login", authH.Login)
	})

	r.Post("/accounts/{account_id}/deposit", accountsH.Deposit)

	r.Get("/orders/active", ordersH.GetActiveOrders)
	r.Patch("/orders/{ticker}/{timestamp}/status", ordersH.PatchOrderStatus)
	r.Group(func(r chi.Router) {
		r.Use(serviceOrUser)
		r.Post("/orders", ordersH.CreateOrder)
	})

	r.Post("/transactions", txH.CreateTransaction)
	r.Group(func(r chi.Router) {
		r.Use(authH.RequireAuth)
		r.Get("/transactions", txH.GetTransactions)
	})

	r.Put("/holdings/{acc_id}", holdingsH.UpdateHolding)
	r.Group(func(r chi.Router) {
		r.Use(authH.RequireAuth)
		r.Get("/holdings/{acc_id}", holdingsH.GetHoldings)
	})

	r.Post("/market-data/ticks", marketH.CreateTick)
	r.Get("/market-data/history", marketH.GetHistory)

	r.Group(func(r chi.Router) {
		r.Use(RequireServiceKey(integrationServiceKey))
		r.Post("/tickers/bulk", tickersH.BulkUpsertTickers)
	})
	r.Get("/tickers", tickersH.ListTickers)
	r.Get("/snapshots", snapH.GetSnapshots)
	r.Put("/snapshots", snapH.UpdateSnapshot)

	r.Route("/api/ledger", func(r chi.Router) {
		r.Use(authH.RequireAuth)
		r.Get("/summary", ledgerH.GetSummary)
		r.Get("/activity", ledgerH.GetActivity)
	})

	return &integrationHarness{t: t, DB: db, Mux: r}
}

func (h *integrationHarness) serve(req *http.Request) *httptest.ResponseRecorder {
	h.t.Helper()
	w := httptest.NewRecorder()
	h.Mux.ServeHTTP(w, req)
	return w
}

func (h *integrationHarness) registerLogin(email, password string) (userID, access string) {
	h.t.Helper()
	body := fmt.Sprintf(`{"email":%q,"password":%q}`, email, password)
	req := httptest.NewRequest(http.MethodPost, "/auth/register", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w := h.serve(req)
	if w.Code != http.StatusCreated {
		h.t.Fatalf("register: status %d: %s", w.Code, w.Body.String())
	}
	var u models.UserRead
	if err := json.NewDecoder(w.Body).Decode(&u); err != nil {
		h.t.Fatal(err)
	}
	userID = u.UserID

	req = httptest.NewRequest(http.MethodPost, "/auth/login", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	w = h.serve(req)
	if w.Code != http.StatusOK {
		h.t.Fatalf("login: status %d: %s", w.Code, w.Body.String())
	}
	var pair models.TokenPair
	if err := json.NewDecoder(w.Body).Decode(&pair); err != nil {
		h.t.Fatal(err)
	}
	access = pair.AccessToken
	return userID, access
}

func ledgerDateBracketingNow() (start, end string) {
	n := time.Now().UTC()
	start = n.AddDate(0, -2, 0).Format("2006-01-02")
	end = n.AddDate(0, 2, 0).Format("2006-01-02")
	return start, end
}

func approxEq(a, b, eps float64) bool {
	return math.Abs(a-b) <= eps
}

func TestIntegration_HTTP_RegisterLoginDepositLedgerSummary(t *testing.T) {
	h := newIntegrationHarness(t)
	email := fmt.Sprintf("integ_%d@example.com", time.Now().UnixNano())
	userID, token := h.registerLogin(email, "securepass123")

	depBody := `{"amount":1234.56}`
	req := httptest.NewRequest(http.MethodPost, "/accounts/"+userID+"/deposit", bytes.NewBufferString(depBody))
	req.Header.Set("Content-Type", "application/json")
	w := h.serve(req)
	if w.Code != http.StatusOK {
		t.Fatalf("deposit: %d %s", w.Code, w.Body.String())
	}

	start, end := ledgerDateBracketingNow()
	url := fmt.Sprintf("/api/ledger/summary?account_id=%s&startDate=%s&endDate=%s", userID, start, end)
	req = httptest.NewRequest(http.MethodGet, url, nil)
	req.Header.Set("Authorization", "Bearer "+token)
	w = h.serve(req)
	if w.Code != http.StatusOK {
		t.Fatalf("summary: %d %s", w.Code, w.Body.String())
	}
	var sum models.LedgerSummary
	if err := json.NewDecoder(w.Body).Decode(&sum); err != nil {
		t.Fatal(err)
	}
	if !approxEq(sum.CashBalance, 1234.56, 0.02) || !approxEq(sum.AccountValue, 1234.56, 0.02) {
		t.Fatalf("expected cash/account ~ 1234.56, got %+v", sum)
	}
	if !approxEq(sum.BuyingPower, 1234.56, 0.02) {
		t.Fatalf("buyingPower: %+v", sum)
	}
}

func TestIntegration_HTTP_RegisterLoginDepositLedgerActivity(t *testing.T) {
	h := newIntegrationHarness(t)
	email := fmt.Sprintf("integ_act_%d@example.com", time.Now().UnixNano())
	userID, token := h.registerLogin(email, "securepass123")

	depBody := `{"amount":500}`
	req := httptest.NewRequest(http.MethodPost, "/accounts/"+userID+"/deposit", bytes.NewBufferString(depBody))
	req.Header.Set("Content-Type", "application/json")
	w := h.serve(req)
	if w.Code != http.StatusOK {
		t.Fatalf("deposit: %d %s", w.Code, w.Body.String())
	}

	start, end := ledgerDateBracketingNow()
	url := fmt.Sprintf("/api/ledger/activity?account_id=%s&startDate=%s&endDate=%s&pageSize=50", userID, start, end)
	req = httptest.NewRequest(http.MethodGet, url, nil)
	req.Header.Set("Authorization", "Bearer "+token)
	w = h.serve(req)
	if w.Code != http.StatusOK {
		t.Fatalf("activity: %d %s", w.Code, w.Body.String())
	}
	var page models.ActivityPage
	if err := json.NewDecoder(w.Body).Decode(&page); err != nil {
		t.Fatal(err)
	}
	found := false
	for _, it := range page.Items {
		if it.Type == "DEPOSIT" && it.Amount != nil && approxEq(*it.Amount, 500, 0.01) {
			found = true
			break
		}
	}
	if !found {
		t.Fatalf("expected DEPOSIT 500 in activity, got %#v", page.Items)
	}
}

func TestIntegration_HTTP_LedgerSummaryShortVsPaddedAccountID(t *testing.T) {
	h := newIntegrationHarness(t)
	email := fmt.Sprintf("integ_pad_%d@example.com", time.Now().UnixNano())
	userID, token := h.registerLogin(email, "securepass123")

	n, err := strconv.ParseInt(userID, 10, 64)
	if err != nil {
		t.Fatalf("user id not numeric: %v", err)
	}
	padded := fmt.Sprintf("%020d", n)

	req := httptest.NewRequest(http.MethodPost, "/accounts/"+userID+"/deposit", bytes.NewBufferString(`{"amount":99.5}`))
	req.Header.Set("Content-Type", "application/json")
	w := h.serve(req)
	if w.Code != http.StatusOK {
		t.Fatalf("deposit: %d %s", w.Code, w.Body.String())
	}

	start, end := ledgerDateBracketingNow()
	get := func(accountID string) models.LedgerSummary {
		t.Helper()
		url := fmt.Sprintf("/api/ledger/summary?account_id=%s&startDate=%s&endDate=%s", accountID, start, end)
		r := httptest.NewRequest(http.MethodGet, url, nil)
		r.Header.Set("Authorization", "Bearer "+token)
		w := h.serve(r)
		if w.Code != http.StatusOK {
			t.Fatalf("summary account_id=%s: %d %s", accountID, w.Code, w.Body.String())
		}
		var s models.LedgerSummary
		if err := json.NewDecoder(w.Body).Decode(&s); err != nil {
			t.Fatal(err)
		}
		return s
	}
	a := get(userID)
	b := get(padded)
	if a != b {
		t.Fatalf("short vs padded mismatch: %+v vs %+v", a, b)
	}
}

func TestIntegration_HTTP_JWT_CreateOrderPatchFilled(t *testing.T) {
	h := newIntegrationHarness(t)
	email := fmt.Sprintf("integ_ord_%d@example.com", time.Now().UnixNano())
	userID, token := h.registerLogin(email, "securepass123")
	accountID := userID

	oc := models.OrderCreate{
		Ticker:     "IGORD",
		UserID:     userID,
		AccountID:  accountID,
		Side:       orderdomain.SideBuy,
		OrderType:  orderdomain.TypeLimit,
		Quantity:   2,
		LimitPrice: 10.5,
	}
	body, _ := json.Marshal(oc)
	req := httptest.NewRequest(http.MethodPost, "/orders", bytes.NewBuffer(body))
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+token)
	w := h.serve(req)
	if w.Code != http.StatusCreated {
		t.Fatalf("create order: %d %s", w.Code, w.Body.String())
	}
	var created models.OrderRead
	if err := json.NewDecoder(w.Body).Decode(&created); err != nil {
		t.Fatal(err)
	}
	ts := created.Timestamp

	req = httptest.NewRequest(http.MethodGet, "/orders/active?ticker=IGORD", nil)
	w = h.serve(req)
	if w.Code != http.StatusOK {
		t.Fatalf("active: %d %s", w.Code, w.Body.String())
	}
	var active models.ActiveOrdersList
	if err := json.NewDecoder(w.Body).Decode(&active); err != nil {
		t.Fatal(err)
	}
	if active.Total < 1 {
		t.Fatalf("expected active orders, got %+v", active)
	}

	patch := models.OrderStatusPatch{NewStatus: orderdomain.StatusFilled, FilledQty: 2}
	pb, _ := json.Marshal(patch)
	patchPath := fmt.Sprintf("/orders/IGORD/%d/status", ts)
	req = httptest.NewRequest(http.MethodPatch, patchPath, bytes.NewBuffer(pb))
	req.Header.Set("Content-Type", "application/json")
	w = h.serve(req)
	if w.Code != http.StatusOK {
		t.Fatalf("patch: %d %s", w.Code, w.Body.String())
	}

	req = httptest.NewRequest(http.MethodGet, "/orders/active?ticker=IGORD", nil)
	w = h.serve(req)
	if w.Code != http.StatusOK {
		t.Fatal(w.Code, w.Body.String())
	}
	if err := json.NewDecoder(w.Body).Decode(&active); err != nil {
		t.Fatal(err)
	}
	if active.Total != 0 {
		t.Fatalf("expected no active orders after FILLED, got %+v", active)
	}
}

func TestIntegration_HTTP_ServiceKey_CreateOrder(t *testing.T) {
	h := newIntegrationHarness(t)
	email := fmt.Sprintf("integ_svc_%d@example.com", time.Now().UnixNano())
	userID, _ := h.registerLogin(email, "securepass123")

	oc := models.OrderCreate{
		Ticker:     "ISVC",
		UserID:     userID,
		AccountID:  userID,
		Side:       orderdomain.SideBuy,
		OrderType:  orderdomain.TypeLimit,
		Quantity:   1,
		LimitPrice: 5,
	}
	body, _ := json.Marshal(oc)
	req := httptest.NewRequest(http.MethodPost, "/orders", bytes.NewBuffer(body))
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("X-Service-Key", integrationServiceKey)
	w := h.serve(req)
	if w.Code != http.StatusCreated {
		t.Fatalf("create order with service key: %d %s", w.Code, w.Body.String())
	}
}

func TestIntegration_HTTP_TransactionsAndHoldingsPortfolio(t *testing.T) {
	h := newIntegrationHarness(t)
	email := fmt.Sprintf("integ_pf_%d@example.com", time.Now().UnixNano())
	userID, token := h.registerLogin(email, "securepass123")
	acc := userID

	tx1 := models.TransactionCreate{
		AccountID:     acc,
		Type:          "DEPOSIT",
		Amount:        10000,
		TransactionID: "TX-DEP-1",
	}
	b1, _ := json.Marshal(tx1)
	req := httptest.NewRequest(http.MethodPost, "/transactions", bytes.NewBuffer(b1))
	req.Header.Set("Content-Type", "application/json")
	w := h.serve(req)
	if w.Code != http.StatusCreated {
		t.Fatalf("tx deposit: %d %s", w.Code, w.Body.String())
	}

	hu := models.HoldingUpdate{Ticker: "PFAP", Quantity: 5, CostBasis: 100}
	hb, _ := json.Marshal(hu)
	req = httptest.NewRequest(http.MethodPut, "/holdings/"+acc, bytes.NewBuffer(hb))
	req.Header.Set("Content-Type", "application/json")
	w = h.serve(req)
	if w.Code != http.StatusOK {
		t.Fatalf("put holding: %d %s", w.Code, w.Body.String())
	}

	req = httptest.NewRequest(http.MethodGet, "/holdings/"+acc, nil)
	req.Header.Set("Authorization", "Bearer "+token)
	w = h.serve(req)
	if w.Code != http.StatusOK {
		t.Fatalf("get holdings: %d %s", w.Code, w.Body.String())
	}
	var port models.PortfolioRead
	if err := json.NewDecoder(w.Body).Decode(&port); err != nil {
		t.Fatal(err)
	}
	if len(port.Holdings) != 1 || port.Holdings[0].Ticker != "PFAP" {
		t.Fatalf("holdings: %+v", port)
	}

	req = httptest.NewRequest(http.MethodGet, "/transactions?account_id="+acc, nil)
	req.Header.Set("Authorization", "Bearer "+token)
	w = h.serve(req)
	if w.Code != http.StatusOK {
		t.Fatalf("get transactions: %d %s", w.Code, w.Body.String())
	}
	var list models.TransactionList
	if err := json.NewDecoder(w.Body).Decode(&list); err != nil {
		t.Fatal(err)
	}
	if list.Total < 1 {
		t.Fatalf("expected transactions, got %+v", list)
	}
}

func TestIntegration_HTTP_MarketTicksAndSnapshots(t *testing.T) {
	h := newIntegrationHarness(t)

	for _, price := range []float64{10.0, 10.5, 11.0} {
		tick := models.MarketTickCreate{Ticker: "SNPT", Price: price, Volume: 100, Source: "TEST"}
		tb, _ := json.Marshal(tick)
		req := httptest.NewRequest(http.MethodPost, "/market-data/ticks", bytes.NewBuffer(tb))
		req.Header.Set("Content-Type", "application/json")
		w := h.serve(req)
		if w.Code != http.StatusCreated {
			t.Fatalf("tick %v: %d %s", price, w.Code, w.Body.String())
		}
	}

	req := httptest.NewRequest(http.MethodGet, "/market-data/history?ticker=SNPT&limit=10", nil)
	w := h.serve(req)
	if w.Code != http.StatusOK {
		t.Fatalf("history: %d %s", w.Code, w.Body.String())
	}
	var hist models.MarketHistoryRead
	if err := json.NewDecoder(w.Body).Decode(&hist); err != nil {
		t.Fatal(err)
	}
	if len(hist.Ticks) != 3 {
		t.Fatalf("expected 3 ticks, got %d", len(hist.Ticks))
	}

	err := h.DB.WriteRow(context.Background(), database.TableTickers, "ticker#SNPT", map[string]interface{}{
		"company_name": "Snap Test Inc",
		"sector":       "Technology",
		"is_active":    "True",
	})
	if err != nil {
		t.Fatal(err)
	}

	su := models.MarketSnapshotUpdate{TickerSymbol: "SNPT", Price: ptrFloat64(11.0), DailyChangePct: ptrFloat64(1.5)}
	sb, _ := json.Marshal(su)
	req = httptest.NewRequest(http.MethodPut, "/snapshots", bytes.NewBuffer(sb))
	req.Header.Set("Content-Type", "application/json")
	w = h.serve(req)
	if w.Code != http.StatusOK {
		t.Fatalf("put snapshot: %d %s", w.Code, w.Body.String())
	}

	req = httptest.NewRequest(http.MethodGet, "/snapshots?limit=100&sort_by_change=false", nil)
	w = h.serve(req)
	if w.Code != http.StatusOK {
		t.Fatalf("get snapshots: %d %s", w.Code, w.Body.String())
	}
	var snapList models.MarketSnapshotList
	if err := json.NewDecoder(w.Body).Decode(&snapList); err != nil {
		t.Fatal(err)
	}
	found := false
	for _, s := range snapList.Snapshots {
		if s.TickerSymbol == "SNPT" && approxEq(s.Price, 11.0, 0.01) {
			found = true
			break
		}
	}
	if !found {
		t.Fatalf("SNPT snapshot not in list: %+v", snapList)
	}
}

func TestIntegration_HTTP_BulkTickersThenPutSnapshot(t *testing.T) {
	h := newIntegrationHarness(t)
	body := `{"symbols":["ZZBULK1","zzbulk1"," MSFT "]}`
	req := httptest.NewRequest(http.MethodPost, "/tickers/bulk", bytes.NewBufferString(body))
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("X-Service-Key", integrationServiceKey)
	w := h.serve(req)
	if w.Code != http.StatusOK {
		t.Fatalf("bulk: %d %s", w.Code, w.Body.String())
	}
	var br models.TickerBulkResponse
	if err := json.NewDecoder(w.Body).Decode(&br); err != nil {
		t.Fatal(err)
	}
	if br.Upserted != 2 {
		t.Fatalf("upserted want 2 got %d", br.Upserted)
	}
	su := models.MarketSnapshotUpdate{TickerSymbol: "ZZBULK1", Price: ptrFloat64(100.0)}
	sb, _ := json.Marshal(su)
	req = httptest.NewRequest(http.MethodPut, "/snapshots", bytes.NewBuffer(sb))
	req.Header.Set("Content-Type", "application/json")
	w = h.serve(req)
	if w.Code != http.StatusOK {
		t.Fatalf("put snapshot: %d %s", w.Code, w.Body.String())
	}
}

func ptrFloat64(v float64) *float64 {
	return &v
}
