// Package orderdomain provides validation and column/status constants for order rows in Bigtable.
package orderdomain

import (
	"errors"
	"fmt"
	"math"

	"trading-platform-api-go/models"
)

// OrderQtyEpsilon is the tolerance when comparing quantities such as filled amount to order size.
const OrderQtyEpsilon = 1e-9

// Order cf_data column qualifiers.
const (
	ColUserID       = "u_id"
	ColAccountID    = "acc_id"
	ColSide         = "side"
	ColOrderType    = "order_type"
	ColQty          = "qty"
	ColLimitPrice   = "limit_price"
	ColFilledQty    = "filled_qty"
	ColAvgFillPrice = "avg_fill_price"
)

const (
	StatusPending         = "PENDING"
	StatusPartiallyFilled = "PARTIALLY_FILLED"
	StatusFilled          = "FILLED"
)

const (
	SideBuy  = "BUY"
	SideSell = "SELL"
)

const (
	TypeMarket = "MARKET"
	TypeLimit  = "LIMIT"
)

var activeStatuses = map[string]struct{}{
	StatusPending:         {},
	StatusPartiallyFilled: {},
}

// IsActiveStatus reports whether s is PENDING or PARTIALLY_FILLED.
func IsActiveStatus(s string) bool {
	_, ok := activeStatuses[s]
	return ok
}

// OrderStatusPrefix builds TICKER#STATUS# for prefix scans.
func OrderStatusPrefix(ticker, status string) string {
	return fmt.Sprintf("%s#%s#", ticker, status)
}

// OrderCells holds decoded fields for writing one order row.
type OrderCells struct {
	UserID       string
	AccountID    string
	Side         string
	OrderType    string
	Qty          float64
	LimitPrice   float64
	FilledQty    float64
	AvgFillPrice *float64
}

// RowWritePayload builds the qualifier map for Bigtable WriteRow on Orders.
func RowWritePayload(o OrderCells) map[string]interface{} {
	payload := map[string]interface{}{
		ColUserID:     o.UserID,
		ColAccountID:  o.AccountID,
		ColSide:       o.Side,
		ColOrderType:  o.OrderType,
		ColQty:        o.Qty,
		ColLimitPrice: o.LimitPrice,
		ColFilledQty:  o.FilledQty,
	}
	if o.AvgFillPrice != nil {
		payload[ColAvgFillPrice] = *o.AvgFillPrice
	}
	return payload
}

// ValidateOrderCreate checks create-order input before persistence.
func ValidateOrderCreate(req models.OrderCreate) error {
	if req.Ticker == "" {
		return errors.New("ticker is required")
	}
	if !isValidSide(req.Side) {
		return errors.New("side must be BUY or SELL")
	}
	if !isValidOrderType(req.OrderType) {
		return errors.New("order_type must be MARKET or LIMIT")
	}
	if req.Quantity <= 0 {
		return errors.New("quantity must be greater than 0")
	}
	if req.LimitPrice < 0 {
		return errors.New("limit_price must be non-negative")
	}
	if req.AccountID == "" {
		return errors.New("account_id is required")
	}
	return nil
}

func isValidSide(side string) bool {
	return side == SideBuy || side == SideSell
}

func isValidOrderType(ot string) bool {
	return ot == TypeMarket || ot == TypeLimit
}

type patchCtx struct {
	qty    float64
	stored float64
	new    float64
}

type transitionKey struct {
	from, to string
}

var patchValidators = map[transitionKey]func(patchCtx) string{
	{StatusPending, StatusPartiallyFilled}:         validatePendingToPartial,
	{StatusPending, StatusFilled}:                  validateToFilled,
	{StatusPartiallyFilled, StatusPartiallyFilled}: validatePartialToPartial,
	{StatusPartiallyFilled, StatusFilled}:          validateToFilled,
}

func validatePendingToPartial(c patchCtx) string {
	if c.new+OrderQtyEpsilon >= c.qty {
		return "PARTIALLY_FILLED requires filled_qty strictly less than quantity"
	}
	return ""
}

func validatePartialToPartial(c patchCtx) string {
	if c.new+OrderQtyEpsilon < c.stored || math.Abs(c.new-c.stored) < OrderQtyEpsilon {
		return "PARTIALLY_FILLED update requires increased filled_qty"
	}
	if c.new+OrderQtyEpsilon >= c.qty {
		return "PARTIALLY_FILLED requires filled_qty strictly less than quantity"
	}
	return ""
}

func validateToFilled(c patchCtx) string {
	if math.Abs(c.new-c.qty) > OrderQtyEpsilon {
		return "FILLED requires filled_qty equal to quantity"
	}
	return ""
}

// PatchTransitionMessage validates PATCH .../status transitions. Empty string means valid.
func PatchTransitionMessage(current, target string, qty, storedFilled, newFilled float64) string {
	if target != StatusPartiallyFilled && target != StatusFilled {
		return "new_status must be PARTIALLY_FILLED or FILLED"
	}
	if newFilled <= 0 {
		return "filled_qty must be greater than 0"
	}
	if newFilled > qty+OrderQtyEpsilon {
		return "filled_qty cannot exceed quantity"
	}
	if newFilled+OrderQtyEpsilon < storedFilled {
		return "filled_qty cannot decrease"
	}
	f, ok := patchValidators[transitionKey{current, target}]
	if !ok {
		return "invalid status transition"
	}
	return f(patchCtx{qty: qty, stored: storedFilled, new: newFilled})
}
