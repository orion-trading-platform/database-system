package ledger

import (
	"context"
	"fmt"

	"trading-platform-api-go/database"
)

// MaxActivityScanRows limits how many activity rows a single list request may read.
const MaxActivityScanRows = 50000

// Row is one ledger row from storage.
type Row struct {
	Key  string
	Data map[string][]byte
}

// Repository reads ledger data from the configured store.
type Repository struct {
	DB *database.DB
}

// GetSummary loads the summary row for an account and inclusive date window.
func (r *Repository) GetSummary(ctx context.Context, accountID, startDate, endDate string) (map[string][]byte, error) {
	key := SummaryRowKey(accountID, startDate, endDate)
	return r.DB.ReadRow(ctx, database.TableLedger, key)
}

// ListActivityRows scans all activity rows for the account (up to MaxActivityScanRows).
func (r *Repository) ListActivityRows(ctx context.Context, accountID string) ([]Row, error) {
	prefix := fmt.Sprintf("L#%s#%s#", SaltPrefix(accountID), accountID)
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

// ResolveActivityPrimaryKey returns the primary row key for activityID via the id index.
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

// ReadActivityRow loads an activity row by its primary key.
func (r *Repository) ReadActivityRow(ctx context.Context, primaryKey string) (map[string][]byte, error) {
	return r.DB.ReadRow(ctx, database.TableLedger, primaryKey)
}
