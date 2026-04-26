package database

import (
	"context"
	"encoding/binary"
	"fmt"
	"math"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"cloud.google.com/go/bigtable"
)

const (
	TableMarketData   = "MarketData"
	TableOrders       = "Orders"
	TableHoldings     = "Holdings"
	TableUsers        = "Users"
	TableAccounts     = "Accounts"
	TableTickers      = "Tickers"
	TableWatchlists   = "Watchlists"
	TableSnapshots    = "Snapshots"
	TableLedger       = "Ledger"

	ColumnFamily = "cf_data"
	MaxTimestamp = 9223372036854775807
)

// PrefixScanRow is one entry returned by DB.PrefixScan.
type PrefixScanRow struct {
	RowKey string
	Data   map[string][]byte
}

// DB wraps Bigtable client with in-memory fallback for local development.
type DB struct {
	client   *bigtable.Client
	admin    *bigtable.AdminClient
	useLocal bool

	mu           sync.RWMutex
	localStorage map[string]map[string]map[string][]byte // table -> rowKey -> qualifier -> value
}

// New creates a new DB instance.
func New(ctx context.Context, projectID, instanceID string, useLocal bool) (*DB, error) {
	db := &DB{
		useLocal:     useLocal,
		localStorage: make(map[string]map[string]map[string][]byte),
	}

	if !useLocal {
		client, err := bigtable.NewClient(ctx, projectID, instanceID)
		if err != nil {
			return nil, fmt.Errorf("bigtable.NewClient: %w", err)
		}
		db.client = client
	}

	return db, nil
}

// Close cleans up connections.
func (db *DB) Close() error {
	if db.client != nil {
		return db.client.Close()
	}
	return nil
}

// ReverseTimestamp generates a reverse timestamp for row key ordering.
func ReverseTimestamp(ts ...int64) int64 {
	if len(ts) > 0 {
		return MaxTimestamp - ts[0]
	}
	return MaxTimestamp - time.Now().UnixMicro()
}

// CreateRowKey creates a row key from parts separated by #.
func CreateRowKey(parts ...interface{}) string {
	strs := make([]string, len(parts))
	for i, p := range parts {
		switch v := p.(type) {
		case int:
			strs[i] = fmt.Sprintf("%020d", v)
		case int64:
			strs[i] = fmt.Sprintf("%020d", v)
		case string:
			if isNumeric(v) {
				if iv, err := strconv.ParseInt(v, 10, 64); err == nil {
					strs[i] = fmt.Sprintf("%020d", iv)
				} else {
					strs[i] = v
				}
			} else {
				strs[i] = v
			}
		default:
			strs[i] = fmt.Sprintf("%v", v)
		}
	}
	return strings.Join(strs, "#")
}

func isNumeric(s string) bool {
	if s == "" {
		return false
	}
	for _, c := range s {
		if c < '0' || c > '9' {
			return false
		}
	}
	return true
}

// NormalizeNumericAccountID returns id unchanged if it is not all digits; otherwise
// it returns the 20-digit zero-padded decimal form used inside row keys.
func NormalizeNumericAccountID(id string) string {
	if id == "" || !isNumeric(id) {
		return id
	}
	if iv, err := strconv.ParseInt(id, 10, 64); err == nil {
		return fmt.Sprintf("%020d", iv)
	}
	return id
}

// EquivalentAccountIDs reports whether two account identifiers refer to the same
// account for authorization and filtering (numeric IDs compared after padding).
func EquivalentAccountIDs(a, b string) bool {
	return NormalizeNumericAccountID(a) == NormalizeNumericAccountID(b)
}

// ParseRowKey splits a row key into its component parts.
func ParseRowKey(rowKey string) []string {
	return strings.Split(rowKey, "#")
}

// EncodeFloat encodes a float64 as big-endian bytes.
func EncodeFloat(v float64) []byte {
	buf := make([]byte, 8)
	binary.BigEndian.PutUint64(buf, math.Float64bits(v))
	return buf
}

// DecodeFloat decodes big-endian bytes to float64.
func DecodeFloat(data []byte) float64 {
	if len(data) < 8 {
		return 0.0
	}
	return math.Float64frombits(binary.BigEndian.Uint64(data))
}

// EncodeInt encodes an int64 as big-endian bytes.
func EncodeInt(v int64) []byte {
	buf := make([]byte, 8)
	binary.BigEndian.PutUint64(buf, uint64(v))
	return buf
}

// DecodeInt decodes big-endian bytes to int64.
func DecodeInt(data []byte) int64 {
	if len(data) < 8 {
		return 0
	}
	return int64(binary.BigEndian.Uint64(data))
}

// EncodeString encodes a string as bytes.
func EncodeString(v string) []byte {
	return []byte(v)
}

// DecodeString decodes bytes to string.
func DecodeString(data []byte) string {
	return string(data)
}

func (db *DB) getLocalTable(tableName string) map[string]map[string][]byte {
	if _, ok := db.localStorage[tableName]; !ok {
		db.localStorage[tableName] = make(map[string]map[string][]byte)
	}
	return db.localStorage[tableName]
}

func encodeValue(value interface{}) []byte {
	switch v := value.(type) {
	case float64:
		return EncodeFloat(v)
	case int:
		return EncodeInt(int64(v))
	case int64:
		return EncodeInt(v)
	case string:
		return EncodeString(v)
	default:
		return EncodeString(fmt.Sprintf("%v", v))
	}
}

// WriteRow writes a row to the table.
func (db *DB) WriteRow(ctx context.Context, tableName, rowKey string, data map[string]interface{}) error {
	if db.useLocal {
		db.mu.Lock()
		defer db.mu.Unlock()

		table := db.getLocalTable(tableName)
		encoded := make(map[string][]byte, len(data))
		for k, v := range data {
			encoded[k] = encodeValue(v)
		}
		table[rowKey] = encoded
		return nil
	}

	tbl := db.client.Open(tableName)
	mut := bigtable.NewMutation()
	for qualifier, value := range data {
		mut.Set(ColumnFamily, qualifier, bigtable.Now(), encodeValue(value))
	}
	return tbl.Apply(ctx, rowKey, mut)
}

// WriteRowRaw writes pre-encoded cell values from EncodeFloat, EncodeString, or EncodeInt.
func (db *DB) WriteRowRaw(ctx context.Context, tableName, rowKey string, data map[string][]byte) error {
	if db.useLocal {
		db.mu.Lock()
		defer db.mu.Unlock()

		table := db.getLocalTable(tableName)
		encoded := make(map[string][]byte, len(data))
		for k, v := range data {
			cp := make([]byte, len(v))
			copy(cp, v)
			encoded[k] = cp
		}
		table[rowKey] = encoded
		return nil
	}

	tbl := db.client.Open(tableName)
	mut := bigtable.NewMutation()
	for qualifier, value := range data {
		val := make([]byte, len(value))
		copy(val, value)
		mut.Set(ColumnFamily, qualifier, bigtable.Now(), val)
	}
	return tbl.Apply(ctx, rowKey, mut)
}

// ReadRow reads a single row.
func (db *DB) ReadRow(ctx context.Context, tableName, rowKey string) (map[string][]byte, error) {
	if db.useLocal {
		db.mu.RLock()
		defer db.mu.RUnlock()

		table := db.getLocalTable(tableName)
		data, ok := table[rowKey]
		if !ok {
			return nil, nil
		}
		return data, nil
	}

	tbl := db.client.Open(tableName)
	row, err := tbl.ReadRow(ctx, rowKey, bigtable.RowFilter(bigtable.LatestNFilter(1)))
	if err != nil {
		return nil, err
	}
	if row == nil {
		return nil, nil
	}

	result := make(map[string][]byte)
	for _, items := range row {
		for _, item := range items {
			// Column is "family:qualifier" — extract qualifier
			parts := strings.SplitN(item.Column, ":", 2)
			qualifier := parts[len(parts)-1]
			result[qualifier] = item.Value
		}
	}
	return result, nil
}

// PrefixScan scans rows with a given prefix.
func (db *DB) PrefixScan(ctx context.Context, tableName, prefix string, limit int) ([]PrefixScanRow, error) {
	if db.useLocal {
		db.mu.RLock()
		defer db.mu.RUnlock()

		table := db.getLocalTable(tableName)
		// Collect and sort keys
		keys := make([]string, 0, len(table))
		for k := range table {
			keys = append(keys, k)
		}
		sort.Strings(keys)

		var results []PrefixScanRow
		for _, k := range keys {
			if strings.HasPrefix(k, prefix) {
				results = append(results, PrefixScanRow{RowKey: k, Data: table[k]})
				if len(results) >= limit {
					break
				}
			}
		}
		return results, nil
	}

	tbl := db.client.Open(tableName)
	var results []PrefixScanRow

	err := tbl.ReadRows(ctx, bigtable.PrefixRange(prefix),
		func(row bigtable.Row) bool {
			data := make(map[string][]byte)
			for _, items := range row {
				for _, item := range items {
					parts := strings.SplitN(item.Column, ":", 2)
					qualifier := parts[len(parts)-1]
					data[qualifier] = item.Value
				}
			}
			results = append(results, PrefixScanRow{RowKey: row.Key(), Data: data})
			return len(results) < limit
		},
		bigtable.RowFilter(bigtable.LatestNFilter(1)),
	)
	if err != nil {
		return nil, err
	}

	return results, nil
}

// DeleteRow deletes a row from the table.
func (db *DB) DeleteRow(ctx context.Context, tableName, rowKey string) error {
	if db.useLocal {
		db.mu.Lock()
		defer db.mu.Unlock()

		table := db.getLocalTable(tableName)
		delete(table, rowKey)
		return nil
	}

	tbl := db.client.Open(tableName)
	mut := bigtable.NewMutation()
	mut.DeleteRow()
	return tbl.Apply(ctx, rowKey, mut)
}
