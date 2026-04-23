package handlers

import (
	"context"

	"trading-platform-api-go/database"
)

// bigtableRows is the row/column API most handlers use; order routes use orders.BigtableRepository instead.
type bigtableRows interface {
	ReadRow(ctx context.Context, tableName, rowKey string) (map[string][]byte, error)
	WriteRow(ctx context.Context, tableName, rowKey string, data map[string]interface{}) error
	WriteRowRaw(ctx context.Context, tableName, rowKey string, data map[string][]byte) error
	DeleteRow(ctx context.Context, tableName, rowKey string) error
	PrefixScan(ctx context.Context, tableName, prefix string, limit int) ([]database.PrefixScanRow, error)
}
