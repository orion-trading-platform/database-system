package ledger

import (
	"context"
	"fmt"

	"trading-platform-api-go/database"
)

// MaxActivityScanRows limits how many activity rows a single list request may read.
const MaxActivityScanRows = 50000

// Row is one ledger row: primary key and cf_data cells.
type Row struct {
	Key  string
	Data map[string][]byte
}

// Store is the persistence interface consumed by ledger.Service.
type Store interface {
	GetSummary(ctx context.Context, accountID, startDate, endDate string) (map[string][]byte, error)
	ListActivityRows(ctx context.Context, accountID string) ([]Row, error)
	ResolveActivityPrimaryKey(ctx context.Context, activityID string) (string, error)
	ReadActivityRow(ctx context.Context, primaryKey string) (map[string][]byte, error)
	ListSummaryRows(ctx context.Context, accountID string) ([]Row, error)
	// Auxiliary reads used to compute a live summary when no precomputed row exists.
	ReadAccount(ctx context.Context, accountID string) (map[string][]byte, error)
	ListHoldings(ctx context.Context, accountID string) ([]Row, error)
	ReadSnapshot(ctx context.Context, symbol string) (map[string][]byte, error)
}

// Repository implements Store using *database.DB.
type Repository struct {
	DB *database.DB
}

// GetSummary reads the summary row for accountID and [startDate, endDate].
func (r *Repository) GetSummary(ctx context.Context, accountID, startDate, endDate string) (map[string][]byte, error) {
	key := SummaryRowKey(accountID, startDate, endDate)
	return r.DB.ReadRow(ctx, database.TableLedger, key)
}

// ListActivityRows scans activity for accountID, stopping at MaxActivityScanRows.
func (r *Repository) ListActivityRows(ctx context.Context, accountID string) ([]Row, error) {
	prefix := database.CreateRowKey("L", SaltPrefix(accountID), accountID) + "#"
	raw, err := r.DB.PrefixScan(ctx, database.TableLedger, prefix, MaxActivityScanRows)
	if err != nil {
		return nil, err
	}
	out := make([]Row, len(raw))
	for i := range raw {
		out[i] = Row{Key: raw[i].RowKey, Data: raw[i].Data}
	}
	return out, nil
}

// ResolveActivityPrimaryKey maps activityID to its primary row key via the index row.
func (r *Repository) ResolveActivityPrimaryKey(ctx context.Context, activityID string) (string, error) {
	idxKey := ActivityIndexRowKey(activityID)
	data, err := r.DB.ReadRow(ctx, database.TableLedger, idxKey)
	if err != nil {
		return "", err
	}
	if data == nil {
		return "", nil
	}
	pk := database.DecodeString(data[ColPK])
	return pk, nil
}

// ReadActivityRow loads one activity row by primary key.
func (r *Repository) ReadActivityRow(ctx context.Context, primaryKey string) (map[string][]byte, error) {
	return r.DB.ReadRow(ctx, database.TableLedger, primaryKey)
}

// ListSummaryRows scans all summary records for an account.
func (r *Repository) ListSummaryRows(ctx context.Context, accountID string) ([]Row, error) {
	prefix := database.CreateRowKey("S", SaltPrefix(accountID), accountID) + "#"
	raw, err := r.DB.PrefixScan(ctx, database.TableLedger, prefix, 1000) // History shouldn't exceed 1000 days usually
	if err != nil {
		return nil, err
	}
	out := make([]Row, len(raw))
	for i := range raw {
		out[i] = Row{Key: raw[i].RowKey, Data: raw[i].Data}
	}
	return out, nil
}

// ReadAccount returns the row for the given account id, or nil if it does not exist.
func (r *Repository) ReadAccount(ctx context.Context, accountID string) (map[string][]byte, error) {
	return r.DB.ReadRow(ctx, database.TableAccounts, database.CreateRowKey("account", accountID))
}

// ListHoldings scans all holdings for an account. Row keys match what HoldingsHandler writes
// (CreateRowKey(accID, symbol)), so we use the same padding here by prefixing with CreateRowKey(accID).
func (r *Repository) ListHoldings(ctx context.Context, accountID string) ([]Row, error) {
	prefix := database.CreateRowKey(accountID) + "#"
	raw, err := r.DB.PrefixScan(ctx, database.TableHoldings, prefix, 1000)
	if err != nil {
		return nil, err
	}
	out := make([]Row, len(raw))
	for i := range raw {
		out[i] = Row{Key: raw[i].RowKey, Data: raw[i].Data}
	}
	return out, nil
}

// ReadSnapshot returns the latest market snapshot for a symbol, or nil if none exists.
func (r *Repository) ReadSnapshot(ctx context.Context, symbol string) (map[string][]byte, error) {
	return r.DB.ReadRow(ctx, database.TableSnapshots, fmt.Sprintf("snapshot#%s", symbol))
}
