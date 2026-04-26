package ledger

import (
	"crypto/sha256"
	"fmt"
	"strconv"
	"strings"

	"trading-platform-api-go/database"
)

// SaltPrefix returns a short deterministic salt from accountID for balanced row keys.
// Numeric account IDs are normalized to 20-digit zero-padded form before hashing so
// this matches the Python mock API (ledger_shared.salt_prefix).
func SaltPrefix(accountID string) string {
	material := normalizeAccountIDForSalt(accountID)
	h := sha256.Sum256([]byte(material))
	return fmt.Sprintf("%x", h[:2])
}

func normalizeAccountIDForSalt(accountID string) string {
	if accountID == "" || !isAllDecimal(accountID) {
		return accountID
	}
	if iv, err := strconv.ParseInt(accountID, 10, 64); err == nil {
		return fmt.Sprintf("%020d", iv)
	}
	return accountID
}

func isAllDecimal(s string) bool {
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

// SummaryRowKey builds the row key for a precomputed summary using UTC dates YYYY-MM-DD.
func SummaryRowKey(accountID, startDate, endDate string) string {
	return database.CreateRowKey("S", SaltPrefix(accountID), accountID, startDate, endDate)
}

// ActivityRowKey builds the primary row key; reverseTS sorts newest activity first.
func ActivityRowKey(accountID string, reverseTS int64, activityID string) string {
	return database.CreateRowKey("L", SaltPrefix(accountID), accountID, reverseTS, activityID)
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
