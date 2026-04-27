package main

import (
	"context"
	"fmt"
	"log"
	"net/http"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/go-chi/chi/v5/middleware"

	"trading-platform-api-go/database"
	"trading-platform-api-go/handlers"
	"trading-platform-api-go/ledger"
	"trading-platform-api-go/orders"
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
		seedLocalDevTickerIfEmpty(ctx, db)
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
			w.Header().Set("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Service-Key")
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

	// Auth
	tokenStore := handlers.NewTokenStore(cfg.RedisURL, cfg.UseRedis)
	authH := &handlers.AuthHandler{
		Rows:               db,
		Tokens:             tokenStore,
		AccessSecret:       []byte(cfg.AccessSecretKey),
		RefreshSecret:      []byte(cfg.RefreshSecretKey),
		AccessExpiry:       time.Duration(cfg.AccessTokenExpireMinutes) * time.Minute,
		RefreshExpiry:      time.Duration(cfg.RefreshTokenExpireDays) * 24 * time.Hour,
		ResetExpiry:        time.Duration(cfg.ResetTokenExpireMinutes) * time.Minute,
		ResendAPIKey:       cfg.ResendAPIKey,
		ResetPasswordURL:   cfg.ResetPasswordURL,
		FromEmail:          cfg.FromEmail,
		RecaptchaSecretKey: cfg.RecaptchaSecretKey,
	}
	r.Route("/auth", func(r chi.Router) {
		r.Post("/register", authH.Register)
		r.Post("/login", authH.Login)
		r.Post("/login/google", authH.LoginGoogle)
		r.Post("/token", authH.Token)
		r.Post("/refresh", authH.Refresh)
		r.Post("/logout", authH.Logout)
		r.Post("/forgot-password", authH.ForgotPassword)
		r.Post("/reset-password", authH.ResetPassword)
		r.Group(func(r chi.Router) {
			r.Use(authH.RequireAuth)
			r.Get("/me", authH.GetMe)
			r.Get("/me/accounts", authH.GetMyAccounts)
			r.Post("/change-password", authH.ChangePassword)
			r.Post("/set-password", authH.SetPassword)
			r.Delete("/me", authH.DeleteMe)
		})
	})

	// Accounts
	serviceOrUser := authH.RequireAuthOrServiceKey(cfg.ServiceAuthKey)
	accountsH := &handlers.AccountsHandler{Rows: db}
	r.Patch("/accounts/{account_id}/balance", accountsH.UpdateBalance)  // internal: trading engine
	r.Post("/accounts/{account_id}/deposit", accountsH.Deposit)         // internal: deposit flow
	r.Group(func(r chi.Router) {
		r.Use(serviceOrUser)
		r.Get("/accounts/{account_id}/balance", accountsH.GetBalance)
	})
	r.Group(func(r chi.Router) {
		r.Use(authH.RequireAuth)
		r.Delete("/accounts/{account_id}", accountsH.DeleteAccount)
	})

	// Tickers
	tickersH := &handlers.TickersHandler{Rows: db}
	r.Group(func(r chi.Router) {
		r.Use(handlers.RequireServiceKey(cfg.ServiceAuthKey))
		r.Post("/tickers/bulk", tickersH.BulkUpsertTickers)
	})
	r.Get("/tickers", tickersH.ListTickers)

	// Watchlists
	watchlistsH := &handlers.WatchlistsHandler{Rows: db}
	r.Group(func(r chi.Router) {
		r.Use(authH.RequireAuth)
		r.Get("/watchlists/{u_id}", watchlistsH.GetWatchlist)
		r.Post("/watchlists/{u_id}", watchlistsH.AddToWatchlist)
		r.Delete("/watchlists/{u_id}/{ticker}", watchlistsH.RemoveFromWatchlist)
	})

	// Snapshots
	snapshotsH := &handlers.SnapshotsHandler{Rows: db}
	r.Get("/snapshots", snapshotsH.GetSnapshots)
	r.Put("/snapshots", snapshotsH.UpdateSnapshot) // internal: market data service
	r.Put("/snapshots/bulk", snapshotsH.UpdateSnapshotsBulk) 

	// Market Data
	marketDataH := &handlers.MarketDataHandler{Rows: db}
	r.Post("/market-data/ticks", marketDataH.CreateTick) // internal: market data ingestion
	r.Get("/market-data/history", marketDataH.GetHistory)

	// Orders
	orderRepo := orders.NewRepository(db)
	ordersH := &handlers.OrdersHandler{Repo: orderRepo}
	r.Get("/orders/active", ordersH.GetActiveOrders)                    // internal: trading engine
	r.Patch("/orders/{ticker}/{timestamp}/status", ordersH.PatchOrderStatus) // internal: trading engine
	r.Group(func(r chi.Router) {
		r.Use(serviceOrUser)
		r.Post("/orders", ordersH.CreateOrder)
		r.Get("/orders/{ticker}/{timestamp}", ordersH.GetOrder)
		r.Delete("/orders/{ticker}/{timestamp}", ordersH.DeleteOrder)
	})

	// Holdings
	holdingsH := &handlers.HoldingsHandler{Rows: db}
	r.Put("/holdings/{acc_id}", holdingsH.UpdateHolding)          // internal: trading engine
	r.Group(func(r chi.Router) {
		r.Use(serviceOrUser)
		r.Get("/holdings/_active_tickers", holdingsH.GetActiveTickers) // internal: trading engine
		r.Get("/holdings/{acc_id}/{ticker}", holdingsH.GetHolding)
	})
	r.Group(func(r chi.Router) {
		r.Use(authH.RequireAuth)
		r.Get("/holdings/{acc_id}", holdingsH.GetHoldings)
	})

	// Transactions
	transactionsH := &handlers.TransactionsHandler{Rows: db}
	r.Post("/transactions", transactionsH.CreateTransaction)    // internal: trading engine
	r.Patch("/transactions", transactionsH.SettleTransaction)   // internal: trading engine
	r.Group(func(r chi.Router) {
		r.Use(authH.RequireAuth)
		r.Get("/transactions", transactionsH.GetTransactions)
	})

	// Ledger API
	ledgerRepo := &ledger.Repository{DB: db}
	ledgerSvc := &ledger.Service{Store: ledgerRepo}
	ledgerH := &handlers.LedgerHandler{Svc: ledgerSvc, Rows: db}
	r.Route("/api/ledger", func(r chi.Router) {
		r.Use(authH.RequireAuth)
		r.Get("/summary", ledgerH.GetSummary)
		r.Get("/history", ledgerH.GetHistory)
		r.Get("/activity", ledgerH.GetActivity)
		r.Get("/activity/{id}", ledgerH.GetActivityByID)
	})

	addr := ":" + cfg.Port
	log.Printf("Starting server on %s", addr)
	if err := http.ListenAndServe(addr, r); err != nil {
		log.Fatalf("Server failed: %v", err)
	}
}
