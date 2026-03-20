package main

import (
	"context"
	"fmt"
	"log"
	"net/http"

	"github.com/go-chi/chi/v5"
	"github.com/go-chi/chi/v5/middleware"

	"trading-platform-api-go/database"
	"trading-platform-api-go/handlers"
	"trading-platform-api-go/ledger"
)

func main() {
	cfg := LoadConfig()

	ctx := context.Background()
	db, err := database.New(ctx, cfg.ProjectID, cfg.InstanceID, cfg.UseLocalDB)
	if err != nil {
		log.Fatalf("Failed to initialize database: %v", err)
	}
	defer db.Close()

	if cfg.UseLocalDB {
		log.Println("In-memory Bigtable mock ready")
	} else {
		log.Println("Bigtable initialized")
	}

	r := chi.NewRouter()
	r.Use(middleware.Logger)
	r.Use(middleware.Recoverer)

	// CORS
	r.Use(func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			w.Header().Set("Access-Control-Allow-Origin", "*")
			w.Header().Set("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE, OPTIONS")
			w.Header().Set("Access-Control-Allow-Headers", "*")
			if r.Method == "OPTIONS" {
				w.WriteHeader(http.StatusOK)
				return
			}
			next.ServeHTTP(w, r)
		})
	})

	// Root & Health
	r.Get("/", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		w.Write([]byte(`{"message":"Trading Platform API","docs":"/docs"}`))
	})
	r.Get("/health", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		fmt.Fprintf(w, `{"status":"healthy","version":"%s"}`, cfg.APIVersion)
	})

	// Users
	usersH := &handlers.UsersHandler{DB: db}
	r.Post("/users", usersH.CreateUser)
	r.Get("/users/{user_id}", usersH.GetUser)

	// Accounts
	accountsH := &handlers.AccountsHandler{DB: db}
	r.Get("/accounts/{account_id}/balance", accountsH.GetBalance)
	r.Patch("/accounts/{account_id}/balance", accountsH.UpdateBalance)

	// Tickers
	tickersH := &handlers.TickersHandler{DB: db}
	r.Get("/tickers", tickersH.ListTickers)

	// Watchlists
	watchlistsH := &handlers.WatchlistsHandler{DB: db}
	r.Get("/watchlists/{u_id}", watchlistsH.GetWatchlist)
	r.Post("/watchlists/{u_id}", watchlistsH.AddToWatchlist)
	r.Delete("/watchlists/{u_id}/{ticker}", watchlistsH.RemoveFromWatchlist)

	// Snapshots
	snapshotsH := &handlers.SnapshotsHandler{DB: db}
	r.Get("/snapshots", snapshotsH.GetSnapshots)
	r.Put("/snapshots", snapshotsH.UpdateSnapshot)

	// Market Data
	marketDataH := &handlers.MarketDataHandler{DB: db}
	r.Post("/market-data/ticks", marketDataH.CreateTick)
	r.Get("/market-data/history", marketDataH.GetHistory)

	// Orders
	ordersH := &handlers.OrdersHandler{DB: db}
	r.Post("/orders", ordersH.CreateOrder)
	r.Get("/orders/active", ordersH.GetActiveOrders)

	// Holdings
	holdingsH := &handlers.HoldingsHandler{DB: db}
	r.Get("/holdings/{acc_id}", holdingsH.GetHoldings)
	r.Put("/holdings/{acc_id}", holdingsH.UpdateHolding)
	r.Get("/holdings/{acc_id}/{ticker}", holdingsH.GetHolding)

	// Transactions
	transactionsH := &handlers.TransactionsHandler{DB: db}
	r.Post("/transactions", transactionsH.CreateTransaction)
	r.Get("/transactions", transactionsH.GetTransactions)

	// Ledger API
	ledgerRepo := &ledger.Repository{DB: db}
	ledgerSvc := &ledger.Service{Repo: ledgerRepo}
	ledgerH := &handlers.LedgerHandler{Svc: ledgerSvc}
	r.Route("/api/ledger", func(r chi.Router) {
		r.Get("/summary", ledgerH.GetSummary)
		r.Get("/activity", ledgerH.GetActivity)
		r.Get("/activity/{id}", ledgerH.GetActivityByID)
	})

	addr := ":" + cfg.Port
	log.Printf("Starting server on %s", addr)
	if err := http.ListenAndServe(addr, r); err != nil {
		log.Fatalf("Server failed: %v", err)
	}
}
