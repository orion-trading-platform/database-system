package handlers

import (
	"context"
	"net/http"
	"strconv"
	"time"

	"github.com/go-chi/chi/v5"

	"trading-platform-api-go/database"
	"trading-platform-api-go/ledger"
	"trading-platform-api-go/models"
)

type ledgerHTTPService interface {
	GetSummary(ctx context.Context, accountID, startDate, endDate string) (models.LedgerSummary, error)
	ListActivity(ctx context.Context, q ledger.ListActivityQuery) (models.ActivityPage, error)
	GetActivityDetail(ctx context.Context, activityID string) (models.ActivityDetail, bool, error)
	GetHistory(ctx context.Context, accountID, startDate, endDate string) (models.LedgerHistory, error)
}

// LedgerHandler serves the account ledger HTTP API.
type LedgerHandler struct {
	Svc  ledgerHTTPService
	Rows bigtableRows
}

const dateLayout = "2006-01-02"

// parseBound accepts either YYYY-MM-DD (UTC day boundary, original behavior)
// or a full ISO-8601 / RFC3339 datetime with timezone. The frontend sends
// ISO-8601 so the filter window matches the user's local day.
func parseBound(val string, isEnd bool) (time.Time, string, bool) {
	if d, err := time.Parse(dateLayout, val); err == nil {
		var t time.Time
		if isEnd {
			t = time.Date(d.Year(), d.Month(), d.Day(), 23, 59, 59, 999999999, time.UTC)
		} else {
			t = time.Date(d.Year(), d.Month(), d.Day(), 0, 0, 0, 0, time.UTC)
		}
		return t, d.Format(dateLayout), true
	}
	if t, err := time.Parse(time.RFC3339Nano, val); err == nil {
		u := t.UTC()
		return u, u.Format(dateLayout), true
	}
	if t, err := time.Parse(time.RFC3339, val); err == nil {
		u := t.UTC()
		return u, u.Format(dateLayout), true
	}
	return time.Time{}, "", false
}

func parseDateRangeUTC(startStr, endStr string) (start, end time.Time, normStart, normEnd string, errMsg string) {
	if startStr == "" || endStr == "" {
		return time.Time{}, time.Time{}, "", "", "startDate and endDate are required (YYYY-MM-DD)"
	}
	s, ns, ok := parseBound(startStr, false)
	if !ok {
		return time.Time{}, time.Time{}, "", "", "invalid startDate (use YYYY-MM-DD or ISO-8601)"
	}
	e, ne, ok := parseBound(endStr, true)
	if !ok {
		return time.Time{}, time.Time{}, "", "", "invalid endDate (use YYYY-MM-DD or ISO-8601)"
	}
	if e.Before(s) {
		return time.Time{}, time.Time{}, "", "", "endDate must be on or after startDate"
	}
	return s, e, ns, ne, ""
}

func (h *LedgerHandler) checkAccountOwner(w http.ResponseWriter, r *http.Request, accountID string) (userID string, ok bool) {
	userID, ok = UserIDFromCtx(r.Context())
	if !ok {
		writeError(w, http.StatusUnauthorized, "Unauthorized")
		return "", false
	}
	accKey := database.CreateRowKey("account", accountID)
	accData, err := h.Rows.ReadRow(r.Context(), database.TableAccounts, accKey)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return "", false
	}
	if accData == nil {
		writeError(w, http.StatusNotFound, "Account not found")
		return "", false
	}
	if database.DecodeString(accData["user_id"]) != userID {
		writeError(w, http.StatusForbidden, "Not your account")
		return "", false
	}
	return userID, true
}

// GetSummary returns P&L and balance metrics for a date range.
func (h *LedgerHandler) GetSummary(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	accountID := q.Get("account_id")
	if accountID == "" {
		writeError(w, http.StatusBadRequest, "account_id query parameter is required (Bigtable tenant scope)")
		return
	}
	if _, ok := h.checkAccountOwner(w, r, accountID); !ok {
		return
	}
	_, _, ns, ne, errMsg := parseDateRangeUTC(q.Get("startDate"), q.Get("endDate"))
	if errMsg != "" {
		writeError(w, http.StatusBadRequest, errMsg)
		return
	}

	summary, err := h.Svc.GetSummary(r.Context(), accountID, ns, ne)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	writeJSON(w, http.StatusOK, summary)
}

// GetActivity returns a filtered, sorted page of ledger activity.
func (h *LedgerHandler) GetActivity(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	accountID := q.Get("account_id")
	if accountID == "" {
		writeError(w, http.StatusBadRequest, "account_id query parameter is required (Bigtable tenant scope)")
		return
	}
	if _, ok := h.checkAccountOwner(w, r, accountID); !ok {
		return
	}
	start, end, _, _, errMsg := parseDateRangeUTC(q.Get("startDate"), q.Get("endDate"))
	if errMsg != "" {
		writeError(w, http.StatusBadRequest, errMsg)
		return
	}

	page := 1
	if v, err := strconv.Atoi(q.Get("page")); err == nil && v > 0 {
		page = v
	}
	pageSize := 20
	if v, err := strconv.Atoi(q.Get("pageSize")); err == nil && v > 0 {
		pageSize = v
	}
	if pageSize > 100 {
		writeError(w, http.StatusBadRequest, "pageSize must be at most 100")
		return
	}

	sortParam := q.Get("sort")
	if sortParam != "" && sortParam != ledger.SortTimestampAsc && sortParam != ledger.SortTimestampDesc {
		writeError(w, http.StatusBadRequest, "sort must be timestamp_asc or timestamp_desc")
		return
	}

	pageData, err := h.Svc.ListActivity(r.Context(), ledger.ListActivityQuery{
		AccountID: accountID,
		Start:     start,
		End:       end,
		Type:      q.Get("type"),
		Status:    q.Get("status"),
		Symbol:    q.Get("symbol"),
		Page:      page,
		PageSize:  pageSize,
		Sort:      sortParam,
	})
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	writeJSON(w, http.StatusOK, pageData)
}

// GetActivityByID returns one activity including execution details.
func (h *LedgerHandler) GetActivityByID(w http.ResponseWriter, r *http.Request) {
	id := chi.URLParam(r, "id")
	if id == "" {
		writeError(w, http.StatusBadRequest, "missing activity id")
		return
	}

	idxKey := ledger.ActivityIndexRowKey(id)
	idxData, err := h.Rows.ReadRow(r.Context(), database.TableLedger, idxKey)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	if idxData == nil {
		writeError(w, http.StatusNotFound, "activity not found")
		return
	}
	pk := database.DecodeString(idxData[ledger.ColPK])
	if pk == "" {
		writeError(w, http.StatusNotFound, "activity not found")
		return
	}
	accountID, _, _, pkOK := ledger.ParseActivityRowKey(pk)
	if !pkOK {
		writeError(w, http.StatusInternalServerError, "malformed activity key")
		return
	}
	if _, ok := h.checkAccountOwner(w, r, accountID); !ok {
		return
	}

	detail, ok, err := h.Svc.GetActivityDetail(r.Context(), id)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	if !ok {
		writeError(w, http.StatusNotFound, "activity not found")
		return
	}
	writeJSON(w, http.StatusOK, detail)
}

// GetHistory returns chronological daily summaries for an account.
func (h *LedgerHandler) GetHistory(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	accountID := q.Get("account_id")
	if accountID == "" {
		writeError(w, http.StatusBadRequest, "account_id query parameter is required")
		return
	}
	if _, ok := h.checkAccountOwner(w, r, accountID); !ok {
		return
	}

	startDate := q.Get("startDate")
	endDate := q.Get("endDate")

	// Default range: last 30 days
	if endDate == "" {
		endDate = time.Now().UTC().Format(dateLayout)
	}
	if startDate == "" {
		endT, _, ok := parseBound(endDate, true)
		if ok {
			startT := endT.AddDate(0, 0, -29)
			startDate = startT.Format(dateLayout)
		}
	}

	_, _, ns, ne, errMsg := parseDateRangeUTC(startDate, endDate)
	if errMsg != "" {
		writeError(w, http.StatusBadRequest, errMsg)
		return
	}

	history, err := h.Svc.GetHistory(r.Context(), accountID, ns, ne)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	writeJSON(w, http.StatusOK, history)
}
