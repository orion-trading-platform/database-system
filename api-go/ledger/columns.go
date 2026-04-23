package ledger

// Bigtable cf_data column qualifiers for the Ledger table.
const (
	ColPK            = "pk"
	ColTimestamp     = "ts_iso"
	ColType          = "ledger_type"
	ColSubtype       = "subtype"
	ColSymbol        = "symbol"
	ColQuantity      = "quantity"
	ColPrice         = "price"
	ColAmount        = "amount"
	ColFee           = "fee"
	ColStatus        = "status"
	ColNotes         = "notes"
	ColOrderID       = "order_id"
	ColTransferID    = "transfer_id"
	ColFilledQty     = "filled_qty"
	ColAvgFillPrice  = "avg_fill_price"
	ColOrderType     = "order_type"
	ColFailureReason = "failure_reason"
	ColNetPL         = "net_pl"
	ColRealizedPL    = "realized_pl"
	ColUnrealizedPL  = "unrealized_pl"
	ColCashBalance   = "cash_balance"
	ColAccountValue  = "account_value"
	ColBuyingPower   = "buying_power"
	ColSource        = "source"
)

// Value stored in ColSource for POST /transactions rows.
const TransactionsAPISource = "transactions_api"

// Value stored in ColSource for POST /api/ledger/activity rows.
const ActivitiesAPISource = "activities_api"
