package ledger

import (
	"sort"
	"strings"
	"time"

	"trading-platform-api-go/models"
)

// RealizedPlFromActivityRows returns cumulative realized P&L from terminal TRADE
// rows (status COMPLETED or FILLED) using per-symbol FIFO. Rows must be L# activity
// primary keys with the usual column layout (see DecodeActivityDetail).
func RealizedPlFromActivityRows(rows []Row) float64 {
	type stamped struct {
		t   time.Time
		key string
		d   models.ActivityDetail
	}
	events := make([]stamped, 0, len(rows))
	for _, row := range rows {
		_, _, aid, ok := ParseActivityRowKey(row.Key)
		if !ok {
			continue
		}
		d := DecodeActivityDetail(aid, row.Data)
		if !strings.EqualFold(d.Type, "TRADE") {
			continue
		}
		if !tradeStatusTerminalForPL(d.Status) {
			continue
		}
		if d.Symbol == nil || *d.Symbol == "" {
			continue
		}
		ts, err := time.Parse(time.RFC3339Nano, d.Timestamp)
		if err != nil {
			ts, err = time.Parse(time.RFC3339, d.Timestamp)
		}
		if err != nil {
			continue
		}
		events = append(events, stamped{t: ts, key: row.Key, d: d})
	}
	sort.SliceStable(events, func(i, j int) bool {
		if !events[i].t.Equal(events[j].t) {
			return events[i].t.Before(events[j].t)
		}
		return events[i].key < events[j].key
	})

	lots := make(map[string][]lot) // symbol -> FIFO queue
	var realized float64
	for _, ev := range events {
		sym := strings.ToUpper(*ev.d.Symbol)
		d := ev.d
		if d.Amount == nil {
			continue
		}
		amt := *d.Amount
		if amt < 0 {
			// Buy: cost outflow, amount is negative; build average cost.
			cost := -amt
			qty := fillQtyForTrade(&d)
			if qty <= 0 {
				continue
			}
			uc := cost / qty
			lots[sym] = append(lots[sym], lot{qty: qty, unitCost: uc})
			continue
		}
		if amt > 0 {
			// Sell: cash inflow, release FIFO lots at sell price.
			qty := fillQtyForTrade(&d)
			if qty <= 0 {
				continue
			}
			sellPx := sellPriceForTrade(&d, amt, qty)
			if sellPx <= 0 {
				continue
			}
			q := lots[sym]
			realized += takeFIFO(&q, qty, sellPx)
			lots[sym] = q
		}
	}
	return realized
}

func tradeStatusTerminalForPL(status string) bool {
	s := strings.TrimSpace(status)
	if s == "" {
		return false
	}
	switch strings.ToUpper(s) {
	case "COMPLETED", "FILLED":
		return true
	default:
		return false
	}
}

type lot struct {
	qty, unitCost float64
}

func fillQtyForTrade(d *models.ActivityDetail) float64 {
	if d.FilledQuantity != nil && *d.FilledQuantity > 0 {
		return *d.FilledQuantity
	}
	if d.Quantity != nil && *d.Quantity > 0 {
		return *d.Quantity
	}
	return 0
}

// sell price per share for a sell line.
func sellPriceForTrade(d *models.ActivityDetail, amount float64, qty float64) float64 {
	if d.AvgFillPrice != nil && *d.AvgFillPrice > 0 {
		return *d.AvgFillPrice
	}
	if d.Price != nil && *d.Price > 0 {
		return *d.Price
	}
	if qty > 0 {
		return amount / qty
	}
	return 0
}

// takeFIFO consumes up to needQty share-units at sellPx from FIFO, returning realized.
func takeFIFO(q *[]lot, needQty, sellPx float64) float64 {
	if needQty <= 0 {
		return 0
	}
	var r float64
	remaining := needQty
	for remaining > 0 && len(*q) > 0 {
		front := &(*q)[0]
		m := front.qty
		if m > remaining {
			m = remaining
		}
		r += m * (sellPx - front.unitCost)
		front.qty -= m
		remaining -= m
		if front.qty < 1e-9 {
			*q = (*q)[1:]
		}
	}
	return r
}
