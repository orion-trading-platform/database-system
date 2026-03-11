package models

// ===========================================================================
// User Models
// ===========================================================================

type UserCreate struct {
	Email    string `json:"email"`
	Password string `json:"password"`
}

type UserRead struct {
	UserID    int64  `json:"user_id"`
	Email     string `json:"email"`
	CreatedAt string `json:"created_at"`
}

// ===========================================================================
// Account Models
// ===========================================================================

type BalanceUpdate struct {
	Amount  float64 `json:"amount"`
	Version int64   `json:"version"`
}

type BalanceRead struct {
	AccountID int64   `json:"account_id"`
	Balance   float64 `json:"balance"`
	Currency  string  `json:"currency"`
	Version   int64   `json:"version"`
}

// ===========================================================================
// Ticker Models
// ===========================================================================

type TickerRead struct {
	TickerSymbol string `json:"ticker_symbol"`
	CompanyName  string `json:"company_name"`
	Sector       string `json:"sector,omitempty"`
	IsActive     bool   `json:"is_active"`
}

type TickerList struct {
	Tickers []TickerRead `json:"tickers"`
	Total   int          `json:"total"`
}

// ===========================================================================
// Watchlist Models
// ===========================================================================

type WatchlistAdd struct {
	Ticker string `json:"ticker"`
}

type WatchlistItem struct {
	ID     int64  `json:"id"`
	Ticker string `json:"ticker"`
}

type WatchlistRead struct {
	UID   int64           `json:"u_id"`
	Items []WatchlistItem `json:"items"`
}

// ===========================================================================
// Market Snapshot Models
// ===========================================================================

type MarketSnapshotRead struct {
	TickerSymbol   string   `json:"ticker_symbol"`
	Price          float64  `json:"price"`
	DailyChangePct *float64 `json:"daily_change_pct"`
	LastUpdated    *string  `json:"last_updated"`
}

type MarketSnapshotUpdate struct {
	TickerSymbol   string   `json:"ticker_symbol"`
	Price          float64  `json:"price"`
	DailyChangePct *float64 `json:"daily_change_pct,omitempty"`
}

type MarketSnapshotList struct {
	Snapshots []MarketSnapshotRead `json:"snapshots"`
	Total     int                  `json:"total"`
}

// ===========================================================================
// Market Data Models
// ===========================================================================

type MarketTickCreate struct {
	Ticker string  `json:"ticker"`
	Price  float64 `json:"price"`
	Volume int64   `json:"volume"`
	Source string  `json:"source"`
}

type MarketTickRead struct {
	Ticker    string  `json:"ticker"`
	Timestamp int64   `json:"timestamp"`
	Price     float64 `json:"price"`
	Volume    int64   `json:"volume"`
	Source    string  `json:"source"`
}

type MarketHistoryRead struct {
	Ticker string           `json:"ticker"`
	Ticks  []MarketTickRead `json:"ticks"`
}

// ===========================================================================
// Order Models
// ===========================================================================

type OrderCreate struct {
	Ticker     string  `json:"ticker"`
	UserID     string  `json:"user_id"`
	Side       string  `json:"side"`
	Quantity   float64 `json:"quantity"`
	LimitPrice float64 `json:"limit_price"`
}

type OrderRead struct {
	Ticker     string  `json:"ticker"`
	Status     string  `json:"status"`
	Timestamp  int64   `json:"timestamp"`
	UserID     string  `json:"user_id"`
	Side       string  `json:"side"`
	Quantity   float64 `json:"quantity"`
	LimitPrice float64 `json:"limit_price"`
}

type ActiveOrdersList struct {
	Orders []OrderRead `json:"orders"`
	Total  int         `json:"total"`
}

// ===========================================================================
// Holdings Models
// ===========================================================================

type HoldingRead struct {
	Ticker    string  `json:"ticker"`
	Quantity  float64 `json:"quantity"`
	CostBasis float64 `json:"cost_basis"`
}

type HoldingUpdate struct {
	Ticker    string  `json:"ticker"`
	Quantity  float64 `json:"quantity"`
	CostBasis float64 `json:"cost_basis"`
}

type PortfolioRead struct {
	AccountID string        `json:"account_id"`
	Holdings  []HoldingRead `json:"holdings"`
}

// ===========================================================================
// Transaction Models
// ===========================================================================

type TransactionCreate struct {
	AccountID     string  `json:"account_id"`
	Type          string  `json:"type"`
	Amount        float64 `json:"amount"`
	TransactionID string  `json:"transaction_id"`
}

type TransactionRead struct {
	AccountID     string  `json:"account_id"`
	Timestamp     int64   `json:"timestamp"`
	Type          string  `json:"type"`
	Amount        float64 `json:"amount"`
	TransactionID string  `json:"transaction_id"`
}

type TransactionList struct {
	AccountID    string            `json:"account_id"`
	Transactions []TransactionRead `json:"transactions"`
	Total        int               `json:"total"`
}

// ===========================================================================
// Generic Error
// ===========================================================================

type ErrorResponse struct {
	Detail string `json:"detail"`
}
