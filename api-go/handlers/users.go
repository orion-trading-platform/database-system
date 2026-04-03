package handlers

import (
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"net/http"
	"strconv"
	"time"

	"trading-platform-api-go/database"
	"trading-platform-api-go/models"
)

// UsersHandler handles user endpoints.
type UsersHandler struct {
	Rows bigtableRows
}

func hashPassword(password string) string {
	h := sha256.Sum256([]byte(password))
	return fmt.Sprintf("%x", h)
}

// CreateUser handles POST /users
func (h *UsersHandler) CreateUser(w http.ResponseWriter, r *http.Request) {
	var req models.UserCreate
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "Invalid request body")
		return
	}

	// Check if email already exists
	emailKey := fmt.Sprintf("user_email#%s", req.Email)
	existing, err := h.Rows.ReadRow(r.Context(), database.TableUsers, emailKey)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	if existing != nil {
		writeError(w, http.StatusConflict, "Email already registered")
		return
	}

	userID := time.Now().UnixMicro()
	createdAt := userID

	userKey := database.CreateRowKey("user", userID)
	err = h.Rows.WriteRow(r.Context(), database.TableUsers, userKey, map[string]interface{}{
		"email":         req.Email,
		"password_hash": hashPassword(req.Password),
		"created_at":    createdAt,
	})
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}

	// Write email index
	err = h.Rows.WriteRow(r.Context(), database.TableUsers, emailKey, map[string]interface{}{
		"user_id": userID,
	})
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}

	ts := time.UnixMicro(createdAt).UTC()
	writeJSON(w, http.StatusCreated, models.UserRead{
		UserID:    userID,
		Email:     req.Email,
		CreatedAt: ts.Format(time.RFC3339),
	})
}

// GetUser handles GET /users/{user_id}
func (h *UsersHandler) GetUser(w http.ResponseWriter, r *http.Request) {
	userIDStr := r.PathValue("user_id")

	uid, err := strconv.ParseInt(userIDStr, 10, 64)
	if err != nil {
		// Treat as email lookup
		emailKey := fmt.Sprintf("user_email#%s", userIDStr)
		indexData, err := h.Rows.ReadRow(r.Context(), database.TableUsers, emailKey)
		if err != nil {
			writeError(w, http.StatusInternalServerError, err.Error())
			return
		}
		if indexData == nil {
			writeError(w, http.StatusNotFound, "User not found")
			return
		}
		uid = database.DecodeInt(indexData["user_id"])
	}

	userKey := database.CreateRowKey("user", uid)
	data, err := h.Rows.ReadRow(r.Context(), database.TableUsers, userKey)
	if err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	if data == nil {
		writeError(w, http.StatusNotFound, "User not found")
		return
	}

	createdAt := database.DecodeInt(data["created_at"])
	ts := time.UnixMicro(createdAt).UTC()

	writeJSON(w, http.StatusOK, models.UserRead{
		UserID:    uid,
		Email:     database.DecodeString(data["email"]),
		CreatedAt: ts.Format(time.RFC3339),
	})
}
