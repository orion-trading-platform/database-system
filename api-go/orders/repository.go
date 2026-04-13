// Package orders implements order persistence against the Orders Bigtable table.
package orders

import (
	"context"
	"sort"

	"trading-platform-api-go/database"
	"trading-platform-api-go/models"
	"trading-platform-api-go/orderdomain"
)

// Row is one scanned order: row key plus cf_data qualifiers.
type Row struct {
	RowKey string
	Data   map[string][]byte
}

// BigtableRepository reads and writes order rows via *database.DB.
type BigtableRepository struct {
	DB *database.DB
}

// NewRepository constructs a store backed by db.
func NewRepository(db *database.DB) *BigtableRepository {
	return &BigtableRepository{DB: db}
}

// InsertPending writes a new PENDING order at tsMicros.
func (r *BigtableRepository) InsertPending(ctx context.Context, req models.OrderCreate, tsMicros int64) error {
	rowKey := database.CreateRowKey(req.Ticker, orderdomain.StatusPending, tsMicros)
	return r.DB.WriteRow(ctx, database.TableOrders, rowKey, orderdomain.RowWritePayload(orderdomain.OrderCells{
		UserID:     req.UserID,
		AccountID:  req.AccountID,
		Side:       req.Side,
		OrderType:  req.OrderType,
		Qty:        req.Quantity,
		LimitPrice: req.LimitPrice,
		FilledQty:  0,
	}))
}

func mergeScanRows(a, b []Row, limit int) []Row {
	out := make([]Row, 0, len(a)+len(b))
	out = append(out, a...)
	out = append(out, b...)
	sort.Slice(out, func(i, j int) bool { return out[i].RowKey < out[j].RowKey })
	if len(out) > limit {
		out = out[:limit]
	}
	return out
}

func scanRowsFromDB(rows []database.PrefixScanRow) []Row {
	out := make([]Row, 0, len(rows))
	for _, row := range rows {
		out = append(out, Row{RowKey: row.RowKey, Data: row.Data})
	}
	return out
}

// ListActive returns PENDING and PARTIALLY_FILLED rows, optionally for one ticker.
func (r *BigtableRepository) ListActive(ctx context.Context, ticker string, limit int) ([]Row, error) {
	if ticker != "" {
		p1 := orderdomain.OrderStatusPrefix(ticker, orderdomain.StatusPartiallyFilled)
		r1, err := r.DB.PrefixScan(ctx, database.TableOrders, p1, limit)
		if err != nil {
			return nil, err
		}
		p2 := orderdomain.OrderStatusPrefix(ticker, orderdomain.StatusPending)
		r2, err := r.DB.PrefixScan(ctx, database.TableOrders, p2, limit)
		if err != nil {
			return nil, err
		}
		return mergeScanRows(scanRowsFromDB(r1), scanRowsFromDB(r2), limit), nil
	}
	raw, err := r.DB.PrefixScan(ctx, database.TableOrders, "", limit)
	if err != nil {
		return nil, err
	}
	var out []Row
	for _, row := range raw {
		parts := database.ParseRowKey(row.RowKey)
		if len(parts) >= 3 && orderdomain.IsActiveStatus(parts[1]) {
			out = append(out, Row{RowKey: row.RowKey, Data: row.Data})
			if len(out) >= limit {
				break
			}
		}
	}
	return out, nil
}

// ResolvePendingOrPartial loads by PENDING key, then PARTIALLY_FILLED, or returns nil data if missing.
func (r *BigtableRepository) ResolvePendingOrPartial(ctx context.Context, ticker string, tsMicros int64) (string, map[string][]byte, error) {
	pendingKey := database.CreateRowKey(ticker, orderdomain.StatusPending, tsMicros)
	data, err := r.DB.ReadRow(ctx, database.TableOrders, pendingKey)
	if err != nil {
		return "", nil, err
	}
	if data != nil {
		return pendingKey, data, nil
	}
	pfKey := database.CreateRowKey(ticker, orderdomain.StatusPartiallyFilled, tsMicros)
	data, err = r.DB.ReadRow(ctx, database.TableOrders, pfKey)
	if err != nil {
		return "", nil, err
	}
	if data != nil {
		return pfKey, data, nil
	}
	return "", nil, nil
}

// ReplaceRow deletes oldKey then writes newKey after a status change retargets the key.
func (r *BigtableRepository) ReplaceRow(ctx context.Context, oldKey, newKey string, payload map[string]interface{}) error {
	if err := r.DB.DeleteRow(ctx, database.TableOrders, oldKey); err != nil {
		return err
	}
	return r.DB.WriteRow(ctx, database.TableOrders, newKey, payload)
}

// Read returns cf_data for a single order row key.
func (r *BigtableRepository) Read(ctx context.Context, rowKey string) (map[string][]byte, error) {
	return r.DB.ReadRow(ctx, database.TableOrders, rowKey)
}

// Delete removes a single order row by row key.
func (r *BigtableRepository) Delete(ctx context.Context, rowKey string) error {
	return r.DB.DeleteRow(ctx, database.TableOrders, rowKey)
}
