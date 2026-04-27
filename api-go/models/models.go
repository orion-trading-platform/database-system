package models

// Auth request types
type RegisterRequest struct {
	Email          string `json:"email"`
	Password       string `json:"password"`
	RecaptchaToken string `json:"recaptcha_token"`
}

type LoginRequest struct {
	Email          string `json:"email"`
	Password       string `json:"password"`
	RecaptchaToken string `json:"recaptcha_token"`
}

type RefreshRequest struct {
	RefreshToken string `json:"refresh_token"`
}

type ChangePasswordRequest struct {
	CurrentPassword string `json:"current_password"`
	NewPassword     string `json:"new_password"`
}

type ForgotPasswordRequest struct {
	Email          string `json:"email"`
	RecaptchaToken string `json:"recaptcha_token"`
}

type ResetPasswordRequest struct {
	Token       string `json:"token"`
	NewPassword string `json:"new_password"`
}

type GoogleLoginRequest struct {
	GoogleAccessToken string `json:"google_access_token"`
}

// Auth response types
type UserRead struct {
	UserID             string `json:"user_id"`
	Email              string `json:"email"`
	CreatedAt          string `json:"created_at"`
	HasPassword        bool   `json:"has_password"`
	ProfilePictureURL  string `json:"profile_picture_url,omitempty"`
}

type SetPasswordRequest struct {
	NewPassword string `json:"new_password"`
}

type TokenPair struct {
	AccessToken  string `json:"access_token"`
	RefreshToken string `json:"refresh_token"`
	TokenType    string `json:"token_type"`
}

type AccessTokenResponse struct {
	AccessToken string `json:"access_token"`
	TokenType   string `json:"token_type"`
}

type DepositRequest struct {
	Amount float64 `json:"amount"`
}

type BalanceUpdate struct {
	Amount  float64 `json:"amount"`
	Version int64   `json:"version"`
}

type BalanceRead struct {
	AccountID string  `json:"account_id"`
	Balance   float64 `json:"balance"`
	Currency  string  `json:"currency"`
	Version   int64   `json:"version"`
}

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

// TickerBulkRequest is the body for POST /tickers/bulk (internal; service key).
type TickerBulkRequest struct {
	Symbols []string `json:"symbols"`
}

// TickerBulkResponse reports how many ticker rows were upserted after deduplication.
type TickerBulkResponse struct {
	Upserted int `json:"upserted"`
}

type WatchlistAdd struct {
	Ticker string `json:"ticker"`
}

type WatchlistItem struct {
	ID     string `json:"id"`
	Ticker string `json:"ticker"`
}

type WatchlistRead struct {
	UID   string          `json:"u_id"`
	Items []WatchlistItem `json:"items"`
}

type MarketSnapshotRead struct {
	TickerSymbol   string   `json:"ticker_symbol"`
	Price          float64  `json:"price"`
	DailyChangePct *float64 `json:"daily_change_pct"`
	LastUpdated    *string  `json:"last_updated"`
}

type MarketSnapshotUpdate struct {
	TickerSymbol   string   `json:"ticker_symbol"`
	Price          *float64 `json:"price"`
	DailyChangePct *float64 `json:"daily_change_pct,omitempty"`
}

type MarketSnapshotBulkUpdate struct {
	Snapshots []MarketSnapshotUpdate `json:"snapshots"`
}

type MarketSnapshotBulkResponse struct {
	Upserted      int `json:"upserted"`
	TotalReceived int `json:"total_received"`
}

type MarketSnapshotList struct {
	Snapshots []MarketSnapshotRead `json:"snapshots"`
	Total     int                  `json:"total"`
}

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
	Ticker       string   `json:"ticker"`
	Status       string   `json:"status"`
	Timestamp    int64    `json:"timestamp"`
	UserID       string   `json:"user_id"`
	AccountID    string   `json:"account_id"`
	Side         string   `json:"side"`
	OrderType    string   `json:"order_type"`
	Quantity     float64  `json:"quantity"`
	LimitPrice   float64  `json:"limit_price"`
	FilledQty    float64  `json:"filled_qty"`
	AvgFillPrice *float64 `json:"avg_fill_price"`
}

type OrderStatusPatch struct {
	NewStatus    string   `json:"new_status"`
	FilledQty    float64  `json:"filled_qty"`
	AvgFillPrice *float64 `json:"avg_fill_price"`
}

type ActiveOrdersList struct {
	Orders []OrderRead `json:"orders"`
	Total  int         `json:"total"`
}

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

type TransactionCreate struct {
	AccountID     string   `json:"account_id"`
	Type          string   `json:"type"`
	Amount        float64  `json:"amount"`
	TransactionID string   `json:"transaction_id"`
	FailureReason *string  `json:"failure_reason,omitempty"`
	Status        *string  `json:"status,omitempty"`
	Symbol        *string  `json:"symbol,omitempty"`
	Quantity      *float64 `json:"quantity,omitempty"`
	Price         *float64 `json:"price,omitempty"`
	OrderID       *string  `json:"order_id,omitempty"`
	TransferID    *string  `json:"transfer_id,omitempty"`
	OrderType     *string  `json:"order_type,omitempty"`
}

type TransactionRead struct {
	AccountID     string   `json:"account_id"`
	Timestamp     int64    `json:"timestamp"`
	Type          string   `json:"type"`
	Amount        float64  `json:"amount"`
	TransactionID string   `json:"transaction_id"`
	Status        *string  `json:"status,omitempty"`
	Symbol        *string  `json:"symbol,omitempty"`
	Quantity      *float64 `json:"quantity,omitempty"`
	Price         *float64 `json:"price,omitempty"`
	OrderID       *string  `json:"order_id,omitempty"`
	TransferID    *string  `json:"transfer_id,omitempty"`
	OrderType     *string  `json:"order_type,omitempty"`
}

type TransactionSettle struct {
	AccountID     string   `json:"account_id"`
	OrderID       string   `json:"order_id"`
	Status        string   `json:"status"`
	Price         *float64 `json:"price,omitempty"`
	Amount        *float64 `json:"amount,omitempty"`
	FailureReason *string  `json:"failure_reason,omitempty"`
}

type TransactionList struct {
	AccountID    string            `json:"account_id"`
	Transactions []TransactionRead `json:"transactions"`
	Total        int               `json:"total"`
}

// LedgerSummary is P&L and cash metrics for a date range. When the live (non-materialized)
// path is used, netPL is realizedPL + unrealizedPL (cumulative trading P&L).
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

// LedgerHistoryEntry is a daily summary snapshot.
type LedgerHistoryEntry struct {
	LedgerSummary
	Date string `json:"date"`
}

// LedgerHistory is a chronological list of daily summaries.
type LedgerHistory struct {
	AccountID string               `json:"accountId"`
	History   []LedgerHistoryEntry `json:"history"`
}

type ErrorResponse struct {
	Detail string `json:"detail"`
}
