package ledger

import (
	"crypto/sha256"
	"fmt"
	"strconv"
	"strings"
)

// SaltPrefix returns a short deterministic salt from accountID for balanced row keys.
func SaltPrefix(accountID string) string {
	h := sha256.Sum256([]byte(accountID))
	return fmt.Sprintf("%x", h[:2])
}

// SummaryRowKey builds the row key for a precomputed summary (UTC dates YYYY-MM-DD).
func SummaryRowKey(accountID, startDate, endDate string) string {
	return strings.Join([]string{"S", SaltPrefix(accountID), accountID, startDate, endDate}, "#")
}

// ActivityRowKey builds the primary row key for one activity (reverseTS for newest-first order).
func ActivityRowKey(accountID string, reverseTS int64, activityID string) string {
	return fmt.Sprintf("L#%s#%s#%020d#%s", SaltPrefix(accountID), accountID, reverseTS, activityID)
}

// ActivityIndexRowKey builds the row key for the id-to-primary-key index row.
func ActivityIndexRowKey(activityID string) string {
	return "I#" + activityID
}

// ParseActivityRowKey parses a primary activity row key.
func ParseActivityRowKey(rowKey string) (accountID string, reverseTS int64, activityID string, ok bool) {
	parts := strings.Split(rowKey, "#")
	if len(parts) != 5 || parts[0] != "L" {
		return "", 0, "", false
	}
	rev, err := strconv.ParseInt(parts[3], 10, 64)
	if err != nil {
		return "", 0, "", false
	}
	return parts[2], rev, parts[4], true
}
