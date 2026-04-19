package ledger

import (
	"context"
	"fmt"
	"math"
	"sort"
	"strings"
	"time"

	"trading-platform-api-go/database"
	"trading-platform-api-go/models"
)

// Activity list sort query values.
const (
	SortTimestampDesc = "timestamp_desc"
	SortTimestampAsc  = "timestamp_asc"
)

// Service performs ledger reads and in-memory filtering for HTTP handlers.
type Service struct {
	Store Store
}

// GetSummary returns stored summary metrics; a missing row yields zero values.
func (s *Service) GetSummary(ctx context.Context, accountID, startDate, endDate string) (models.LedgerSummary, error) {
	data, err := s.Store.GetSummary(ctx, accountID, startDate, endDate)
	if err != nil {
		return models.LedgerSummary{}, err
	}
	if data == nil {
		return models.LedgerSummary{}, nil
	}
	return DecodeSummary(data), nil
}

// ListActivityQuery holds parameters for an activity list request.
type ListActivityQuery struct {
	AccountID string
	Start     time.Time
	End       time.Time
	Type      string
	Status    string
	Symbol    string
	Page      int
	PageSize  int
	Sort      string
}

// ListActivity filters, sorts, and paginates activity for the account.
func (s *Service) ListActivity(ctx context.Context, q ListActivityQuery) (models.ActivityPage, error) {
	rows, err := s.Store.ListActivityRows(ctx, q.AccountID)
	if err != nil {
		return models.ActivityPage{}, err
	}

	items := make([]models.ActivityItem, 0, len(rows))
	for _, row := range rows {
		_, _, aid, ok := ParseActivityRowKey(row.Key)
		if !ok {
			continue
		}
		detail := DecodeActivityDetail(aid, row.Data)
		if !activityInWindow(detail.ActivityItem, q.Start, q.End) {
			continue
		}
		if q.Type != "" && !strings.EqualFold(detail.Type, q.Type) {
			continue
		}
		if q.Status != "" && !strings.EqualFold(detail.Status, q.Status) {
			continue
		}
		if q.Symbol != "" {
			if detail.Symbol == nil || !strings.EqualFold(*detail.Symbol, q.Symbol) {
				continue
			}
		}
		items = append(items, detail.ActivityItem)
	}

	desc := q.Sort != SortTimestampAsc
	sortActivityItemsByTimestamp(items, desc)

	total := len(items)
	totalPages := 0
	if q.PageSize > 0 {
		totalPages = int(math.Ceil(float64(total) / float64(q.PageSize)))
	}
	startIdx := (q.Page - 1) * q.PageSize
	if startIdx < 0 {
		startIdx = 0
	}
	endIdx := startIdx + q.PageSize
	if startIdx > total {
		startIdx = total
	}
	if endIdx > total {
		endIdx = total
	}
	pageItems := items[startIdx:endIdx]

	return models.ActivityPage{
		Items:      pageItems,
		Page:       q.Page,
		PageSize:   q.PageSize,
		TotalItems: total,
		TotalPages: totalPages,
	}, nil
}

func parseActivityTimestamp(s string) (time.Time, bool) {
	t, err := time.Parse(time.RFC3339, s)
	if err != nil {
		return time.Time{}, false
	}
	return t, true
}

func sortActivityItemsByTimestamp(items []models.ActivityItem, desc bool) {
	sort.Slice(items, func(i, j int) bool {
		ti, okI := parseActivityTimestamp(items[i].Timestamp)
		tj, okJ := parseActivityTimestamp(items[j].Timestamp)
		switch {
		case !okI && !okJ:
			return false
		case !okI:
			return !desc
		case !okJ:
			return desc
		case desc:
			return ti.After(tj)
		default:
			return ti.Before(tj)
		}
	})
}

func activityInWindow(a models.ActivityItem, start, end time.Time) bool {
	t, ok := parseActivityTimestamp(a.Timestamp)
	if !ok {
		return false
	}
	return !t.Before(start) && !t.After(end)
}

// GetActivityDetail returns one activity by id, or false if not found.
func (s *Service) GetActivityDetail(ctx context.Context, activityID string) (models.ActivityDetail, bool, error) {
	pk, err := s.Store.ResolveActivityPrimaryKey(ctx, activityID)
	if err != nil {
		return models.ActivityDetail{}, false, err
	}
	if pk == "" {
		return models.ActivityDetail{}, false, nil
	}
	data, err := s.Store.ReadActivityRow(ctx, pk)
	if err != nil {
		return models.ActivityDetail{}, false, err
	}
	if data == nil {
		return models.ActivityDetail{}, false, nil
	}
	_, _, aid, ok := ParseActivityRowKey(pk)
	if !ok {
		aid = activityID
	}
	return DecodeActivityDetail(aid, data), true, nil
}

// WriteMaterializedSummary writes a summary row for tests and offline aggregations.
func WriteMaterializedSummary(ctx context.Context, db *database.DB, accountID, startDate, endDate string, summary models.LedgerSummary) error {
	key := SummaryRowKey(accountID, startDate, endDate)
	return db.WriteRowRaw(ctx, database.TableLedger, key, EncodedSummaryCells(summary))
}

// WriteActivityWithIndex writes the activity row and its id index in two steps.
func WriteActivityWithIndex(ctx context.Context, db *database.DB, accountID string, reverseTS int64, d models.ActivityDetail) error {
	if d.ID == "" {
		return fmt.Errorf("activity id required")
	}
	pk := ActivityRowKey(accountID, reverseTS, d.ID)
	if err := db.WriteRowRaw(ctx, database.TableLedger, pk, EncodedActivityCells(d)); err != nil {
		return err
	}
	return db.WriteRowRaw(ctx, database.TableLedger, ActivityIndexRowKey(d.ID), map[string][]byte{
		ColPK: database.EncodeString(pk),
	})
}

// GetHistory returns chronological daily summaries for an account.
func (s *Service) GetHistory(ctx context.Context, accountID, startDate, endDate string) (models.LedgerHistory, error) {
	rows, err := s.Store.ListSummaryRows(ctx, accountID)
	if err != nil {
		return models.LedgerHistory{}, err
	}

	history := make([]models.LedgerHistoryEntry, 0)
	for _, row := range rows {
		parts := strings.Split(row.Key, "#")
		if len(parts) != 5 || parts[0] != "S" {
			continue
		}
		sDate, eDate := parts[3], parts[4]
		// Daily snapshots only
		if sDate != eDate {
			continue
		}
		// Bound filter
		if (startDate != "" && sDate < startDate) || (endDate != "" && sDate > endDate) {
			continue
		}

		summary := DecodeSummary(row.Data)
		history = append(history, models.LedgerHistoryEntry{
			LedgerSummary: summary,
			Date:          sDate,
		})
	}

	// Chronological sort
	sort.Slice(history, func(i, j int) bool {
		return history[i].Date < history[j].Date
	})

	return models.LedgerHistory{
		AccountID: accountID,
		History:   history,
	}, nil
}
