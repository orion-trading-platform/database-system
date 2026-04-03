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
	AccountID  string  `json:"account_id"`
	Side       string  `json:"side"`
	OrderType  string  `json:"order_type"`
	Quantity   float64 `json:"quantity"`
	LimitPrice float64 `json:"limit_price"`
}

type OrderRead struct {
	Ticker     string  `json:"ticker"`
	Status     string  `json:"status"`
	Timestamp  int64   `json:"timestamp"`
	UserID     string  `json:"user_id"`
	AccountID  string  `json:"account_id"`
	Side       string  `json:"side"`
	OrderType  string  `json:"order_type"`
	Quantity   float64 `json:"quantity"`
	LimitPrice float64 `json:"limit_price"`
	FilledQty  float64 `json:"filled_qty"`
}

type OrderStatusPatch struct {
	NewStatus string  `json:"new_status"`
	FilledQty float64 `json:"filled_qty"`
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
// Ledger API: JSON keys follow client contracts.
// ===========================================================================

// LedgerSummary is P&L and cash metrics for a date range.
type LedgerSummary struct {
	NetPL        float64 `json:"netPL"`
	RealizedPL   float64 `json:"realizedPL"`
	UnrealizedPL float64 `json:"unrealizedPL"`
	CashBalance  float64 `json:"cashBalance"`
	AccountValue float64 `json:"accountValue"`
	BuyingPower  float64 `json:"buyingPower"`
}

// ActivityItem is one entry on the activity feed.
type ActivityItem struct {
	ID         string   `json:"id"`
	Timestamp  string   `json:"timestamp"`
	Type       string   `json:"type"`
	Subtype    *string  `json:"subtype"`
	Symbol     *string  `json:"symbol"`
	Quantity   *float64 `json:"quantity"`
	Price      *float64 `json:"price"`
	Amount     *float64 `json:"amount"`
	Fee        float64  `json:"fee"`
	Status     string   `json:"status"`
	Notes      *string  `json:"notes"`
	OrderID    *string  `json:"orderId"`
	TransferID *string  `json:"transferId"`
}

// ActivityDetail adds execution fields for a single activity.
type ActivityDetail struct {
	ActivityItem
	FilledQuantity *float64 `json:"filledQuantity"`
	AvgFillPrice   *float64 `json:"avgFillPrice"`
	OrderType      *string  `json:"orderType"`
	FailureReason  *string  `json:"failureReason"`
}

// ActivityPage is a page of activity with pagination metadata.
type ActivityPage struct {
	Items      []ActivityItem `json:"items"`
	Page       int            `json:"page"`
	PageSize   int            `json:"pageSize"`
	TotalItems int            `json:"totalItems"`
	TotalPages int            `json:"totalPages"`
}

// ===========================================================================
// Generic Error
// ===========================================================================

type ErrorResponse struct {
	Detail string `json:"detail"`
}
